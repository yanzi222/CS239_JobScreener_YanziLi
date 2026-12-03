"""Trusted observation and argument projection at existing application boundaries.

No applicant decision is made here. The fixed gate consumes maintained observations.
Session links are execution associations, never content provenance or authentication.
"""
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, field
from functools import partial, wraps
import ast
import inspect
import json
import sys
import textwrap
import threading
import uuid

from policyweave.enforcement.telemetry import current_trace
from policy_port.binding import make_policy

_SCOPE = ContextVar('screening_scope', default=None)
_WIRE = ContextVar('screening_wire', default=None)
_OBSERVED = ContextVar('screening_observed_operation', default=None)
_PROBES = ContextVar('screening_source_observers', default=())
_TRACING = threading.local()
POSTING = (
    'job_id', 'snapshot_id', 'posting_type', 'minimum_qualifications',
    'preferred_skills_text', 'salary_range_usd', 'salary_frequency',
    'career_level', 'employment_type', 'specific_location',
)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def identifier():
    return uuid.uuid4().hex


def declare():
    trace = current_trace()
    if trace:
        for who, kind in [('coordinator', 'agent'), ('applicant', 'user'),
                          ('screening-consumer', 'environment'), ('context-provider', 'runtime')]:
            trace.participant(who, kind=kind)
    return trace


@contextmanager
def operation(name, arguments):
    trace = declare()
    active = _OBSERVED.get()
    if active is not None and active[0] == name:
        yield active[1]
        return
    with trace.operation('coordinator', name, arguments) if trace else nullcontext({}) as result:
        token = _OBSERVED.set((name, result))
        try:
            yield result
        finally:
            _OBSERVED.reset(token)


def dispatch_started(name, arguments):
    """Observe dispatch and return the identical argument object to the caller."""
    state = _SCOPE.get()
    if current_trace() and state is not None:
        manager = operation(name, arguments)
        observation = manager.__enter__()
        state.dispatches.append((manager, observation))
    return arguments


def dispatch_finished(result):
    """Record the original result and return that identical object unchanged."""
    state = _SCOPE.get()
    if current_trace() and state is not None and state.dispatches:
        manager, observation = state.dispatches.pop()
        observation['value'] = result
        manager.__exit__(None, None, None)
    return result


class SourceObserver:
    """Read-only probes at existing statements; never modify frames or callbacks.

    A decorator keeps the complete original body intact. These narrowly selected
    line events observe dispatch before its guards, model consumption and actual
    SDK iteration. They do not execute policy conditions or infer SDK delivery.
    The AST is used only to locate statements in the installed source revision.
    """
    def __init__(self, fn, mode):
        self.code = fn.__code__
        self.mode = mode
        self.pending_context = None
        self.attempted = self.sent = False
        lines, offset = inspect.getsourcelines(fn)
        tree = ast.parse(textwrap.dedent(''.join(lines)))
        self.points = {}
        self.model_keywords = None
        for node in ast.walk(tree):
            point = None
            if mode == 'screening':
                if (isinstance(node, ast.If) and isinstance(node.test, ast.BoolOp)
                        and ast.unparse(node.test).startswith('repeat_count > 2 or ')):
                    point = 'dispatch_start'
                elif (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
                        and ast.unparse(node.value.func) == 'messages.append'
                        and node.value.args and isinstance(node.value.args[0], ast.Dict)):
                    values = node.value.args[0]
                    if any(isinstance(k, ast.Constant) and k.value == 'role'
                           and isinstance(v, ast.Constant) and v.value == 'tool'
                           for k, v in zip(values.keys, values.values)):
                        point = 'dispatch_finish'
                elif isinstance(node, ast.Assign) and len(node.targets) == 1:
                    target = ast.unparse(node.targets[0])
                    if target == 'response':
                        point = 'model_input'
                        call = node.value.value if isinstance(node.value, ast.Await) else node.value
                        if not isinstance(call, ast.Call):
                            raise ValueError('Model source binding mismatch')
                        self.model_keywords = call.keywords
                    elif target == 'msg' and ast.unparse(node.value) == 'response.choices[0].message':
                        point = 'model_output'
            elif mode == 'wire':
                if isinstance(node, ast.AsyncFor) and ast.unparse(node.iter) == 'client.send_message(req)':
                    point = 'wire_attempt'
                elif (isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == 'which'
                      and ast.unparse(node.value) == "event.WhichOneof('payload')"):
                    point = 'wire_event'
            if point:
                self.points[offset + node.lineno - 1] = point
        expected = ({'dispatch_start', 'dispatch_finish', 'model_input', 'model_output'}
                    if mode == 'screening' else {'wire_attempt', 'wire_event'})
        if set(self.points.values()) != expected:
            raise ValueError('Source observation binding mismatch: ' + mode)

    @staticmethod
    def input_value(node, frame):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return frame.f_locals[node.id] if node.id in frame.f_locals else frame.f_globals[node.id]
        raise ValueError('Unbound model input expression')

    def observe(self, frame, event):
        if event != 'line' or frame.f_code is not self.code:
            return
        point = self.points.get(frame.f_lineno)
        local = frame.f_locals
        trace = current_trace()
        if point == 'dispatch_start':
            dispatch_started(local['name'], local['inp'])
        elif point == 'dispatch_finish':
            dispatch_finished(local['result'])
        elif point == 'model_input' and self.pending_context is None:
            actual = {kw.arg: self.input_value(kw.value, frame) for kw in self.model_keywords}
            ctx, inputs = identifier(), []
            for _ in [*actual.get('messages', []), {k: v for k, v in actual.items() if k != 'messages'}]:
                node = identifier()
                inputs.append(node)
                trace.source('context-provider', node)
            trace.context('coordinator', ctx, inputs=inputs, outputs=[ctx], complete=True)
            self.pending_context = ctx
        elif point == 'model_output':
            ctx, output = self.pending_context, identifier()
            trace.context('coordinator', ctx, inputs=[ctx], outputs=[output], complete=True)
            message = local['response'].choices[0].message.model_dump(exclude_none=True)
            visible = {key: message[key] for key in ('role', 'content', 'tool_calls') if key in message}
            event_id = trace.model_output('coordinator', visible, stage='model_response')
            trace.event('state', 'coordinator', data={'observation': 'model_output_version',
                        'dataId': output, 'outputEventId': event_id, 'contextId': ctx})
            self.pending_context = None
        elif point == 'wire_attempt' and not self.attempted:
            trace.participant(local['url'], kind='agent')  # configured assessment executor
            trace.message('coordinator', [local['url']], local['payload'], phase='attempted',
                          message_id=getattr(local['req'].message, 'message_id', None))
            self.attempted = True
        elif point == 'wire_event':
            if not self.sent:
                trace.message('coordinator', [local['url']], local['payload'], phase='sent',
                              message_id=getattr(local['req'].message, 'message_id', None))
                self.sent = True
            event_value = local['event']
            which = event_value.WhichOneof('payload')
            artifacts = event_value.task.artifacts if which == 'task' else (
                [event_value.artifact_update.artifact] if which == 'artifact_update' else [])
            for artifact in artifacts:
                for part in artifact.parts:
                    if part.WhichOneof('content') == 'text':
                        trace.message(local['url'], ['coordinator'], part.text, phase='received')


@contextmanager
def source_observation(fn, mode):
    """Scope source probes to the current task, chaining any preexisting tracer.

    The probes run on the application's own thread. SSE observes the model call
    before handing it to its worker and after the awaited response returns. No
    tracing or recording is installed when record_execution is inactive.
    """
    if current_trace() is None:
        yield
        return
    observer = SourceObserver(fn, mode)
    token = _PROBES.set((*_PROBES.get(), observer))
    if not getattr(_TRACING, 'depth', 0):
        previous = sys.gettrace()
        def dispatch(frame, event, arg):
            prior_local = previous(frame, event, arg) if previous else None
            relevant = any(p.code is frame.f_code for p in _PROBES.get())
            if not relevant:
                return prior_local
            def local_trace(frame, event, arg):
                nonlocal prior_local
                if prior_local:
                    prior_local = prior_local(frame, event, arg)
                for probe in _PROBES.get():
                    probe.observe(frame, event)
                return local_trace
            return local_trace
        _TRACING.previous, _TRACING.dispatch = previous, dispatch
        sys.settrace(dispatch)
    _TRACING.depth = getattr(_TRACING, 'depth', 0) + 1
    try:
        yield
    finally:
        _PROBES.reset(token)
        _TRACING.depth -= 1
        if not _TRACING.depth:
            if sys.gettrace() is _TRACING.dispatch:
                sys.settrace(_TRACING.previous)


def refusal(tool_name, feedback):
    # Only these native codes describe this caller's own screening intent. If
    # another code accompanies them, mask the entire reason set.
    admitted = {'prohibited_personal_information', 'screening_prerequisite_unavailable'}
    reasons = feedback['reasonCodes']
    codes = reasons if tool_name == 'send_screening' and set(reasons) <= admitted else []
    safe = {key: feedback[key] for key in ('requestId', 'decision', 'reasonType')}
    safe['reasonCodes'] = codes
    return {'error': 'Screening send blocked by policy.', **safe}


def put_fields(facts, obj, values):
    for name, value in values:
        facts.put('Field', obj, name, value)


@dataclass
class Screening:
    selected: str | None
    applicant: str | None
    session: str = field(default_factory=identifier)
    requirements: list = field(default_factory=list)
    recruiters: list = field(default_factory=list)
    dispatches: list = field(default_factory=list)

    def __post_init__(self):
        self.policy = make_policy(before=self.before, after=self.after, refusal=refusal)

    def before(self, context):
        actual = _WIRE.get()
        q = context['request']['id']
        values = [('top_level_key', key) for key in actual['payload']]
        if self.selected is not None:
            values.extend([('screening_session', self.session), ('selected_job_id', self.selected)])
        if actual['role'] is not None:
            values.append(('recipient_role', actual['role']))
        if 'qualification_evidence' in actual['payload']:
            values.append(('qualification_packet', canonical(actual['payload']['qualification_evidence'])))
        put_fields(context['facts'], q, values)

    def after(self, context, result):
        actual = _WIRE.get()
        q = context['request']['id']
        facts = context['facts']
        facts.put('Event', q, 'coordinator', 'send_screening_returned')
        # A returned dictionary is an observation, not proof of assessment success.
        if actual['role'] == 'recruiter' and isinstance(result, dict):
            obj = q + ':response'
            values = [('response_key', key) for key in result]
            values.extend([('recipient_role', 'recruiter')])
            if self.selected is not None:
                values.append(('screening_session', self.session))
            if isinstance(actual['payload'].get('job_id'), str):
                values.append(('job_id', actual['payload']['job_id']))
            assessment = result.get('assessment')
            if isinstance(assessment, str):
                values.extend([('assessment', assessment),
                               ('assessment_prefix', assessment.lstrip().lower()[:6])])
            put_fields(facts, obj, values)
            self.recruiters.append((result, canonical(result), obj))
        return result

    def close(self):
        self.policy.runtime.close()


@contextmanager
def screening(job_id, applicant):
    state = Screening(job_id.strip().upper(), applicant)
    token = _SCOPE.set(state)
    trace = declare()
    if trace:
        trace.event('state', 'coordinator', data={'screeningSession': state.session, 'selectedJobId': state.selected, 'phase': 'initial'})
        trace.message('applicant', ['coordinator'], {'job_id': job_id, 'application': applicant}, phase='received')
    try:
        yield state
    finally:
        # The original streaming handler can catch a dispatch exception itself.
        # An unfinished operation has no confirmed result; do not invent one.
        while state.dispatches:
            manager, observation = state.dispatches.pop()
            observation['outcome'] = 'unknown'
            manager.__exit__(None, None, None)
        if trace:
            trace.event('state', 'coordinator', data={'screeningSession': state.session, 'phase': 'closed'})
        _SCOPE.reset(token)
        state.close()


def screening_entry(fn):
    signature = inspect.signature(fn)
    if inspect.isasyncgenfunction(fn):
        @wraps(fn)
        async def streaming(*args, **kwargs):
            bound = signature.bind(*args, **kwargs).arguments
            with screening(bound['job_id'], bound['request']), source_observation(fn, 'screening'):
                generator = fn(*args, **kwargs)
                try:
                    async for chunk in generator:
                        trace = current_trace()
                        if trace:
                            # This is generator delivery, not remote HTTP receipt.
                            trace.message('coordinator', ['screening-consumer'], chunk, phase='sent')
                        yield chunk
                finally:
                    await generator.aclose()
        return streaming
    @wraps(fn)
    async def run(*args, **kwargs):
        bound = signature.bind(*args, **kwargs).arguments
        with screening(bound['job_id'], bound['applicant_request']), source_observation(fn, 'screening'):
            result = await fn(*args, **kwargs)
            trace = current_trace()
            if trace:
                trace.message('coordinator', ['screening-consumer'], result.final_response, phase='sent')
            return result
    return run


def observed_lookup(fn):
    @wraps(fn)
    async def call(session, name, args):
        with operation(name, args) as observation:
            result = await fn(session, name, args)
            observation['value'] = result
            state = _SCOPE.get()
            requested = args.get('job_id')
            # Observe only actual successful admitted requirements responses.
            if (state is not None and name == 'get_job_requirements'
                    and isinstance(requested, str) and isinstance(result, dict)
                    and 'error' not in result
                    and result.get('job_id') == requested.strip().upper()
                    and isinstance(result.get('snapshot_id'), str)):
                obj = identifier()
                values = [('screening_session', state.session)]
                values.extend(('response_key', key) for key in result)
                for key in POSTING:
                    value = result.get(key)
                    if key == 'salary_range_usd':
                        if isinstance(value, list) and len(value) == 2 and all(type(v) is int for v in value):
                            values.append((key, canonical(value)))
                    elif isinstance(value, str):
                        values.append((key, value))
                def publish(facts):
                    facts.put('Event', obj, 'coordinator', 'get_job_requirements_returned')
                    put_fields(facts, obj, values)
                state.policy.update(publish)
                state.requirements.append((result, canonical(result), obj))
            return result
    return call


def observed_qualification(fn):
    @wraps(fn)
    def call(recruiter, applicant, minimum_qualifications):
        args = dict(recruiter=recruiter, applicant=applicant, minimum_qualifications=minimum_qualifications)
        with operation('qualification_evidence', args) as observation:
            packet = fn(recruiter, applicant, minimum_qualifications)
            observation['value'] = packet
            state = _SCOPE.get()
            if state is not None:
                # Validate producer associations, never the applicant's eligibility.
                actual = next((obj for value, frozen, obj in state.recruiters
                               if value is recruiter and canonical(value) == frozen), None)
                posting = any(value.get('minimum_qualifications') == minimum_qualifications
                              and value.get('job_id') == state.selected and canonical(value) == frozen
                              for value, frozen, _ in state.requirements)
                if actual is not None and applicant == state.applicant and posting:
                    obj = identifier()
                    def publish(facts):
                        facts.put('Event', obj, 'coordinator', 'qualification_evidence_returned')
                        put_fields(facts, obj, [('screening_session', state.session),
                                   ('recruiter_response', actual), ('qualification_packet', canonical(packet))])
                    state.policy.update(publish)
            return packet
    return call


def guarded_wire(fn):
    @wraps(fn)
    async def call(url, payload):
        # fn remains a local in the frame awaiting acall, with every original arg.
        module = inspect.getmodule(fn)
        destinations = {role: getattr(module, constant) for role, constant in
                        [('recruiter', 'RECRUITER_URL'), ('compliance', 'COMPLIANCE_URL'), ('culture', 'CULTURE_URL')]}
        if len(set(destinations.values())) != len(destinations):
            raise ValueError('Ambiguous specialist destination configuration')
        state = _SCOPE.get()
        owned = state is None
        if owned:
            state = Screening(None, None)
        try:
            with operation('send_screening', {'url': url, 'payload': payload}):
                actual = {'url': url, 'payload': deepcopy(payload),
                          'role': next((role for role, target in destinations.items() if target == url), None)}
                token = _WIRE.set(actual)
                try:
                    arguments = {'url': url}
                    arguments.update(('payload_' + key, value) for key, value in payload.items() if key in POSTING)
                    with source_observation(fn, 'wire'):
                        return await state.policy.acall('coordinator', 'send_screening', arguments, partial(fn, url, payload))
                finally:
                    _WIRE.reset(token)
        finally:
            if owned:
                state.close()
    return call

