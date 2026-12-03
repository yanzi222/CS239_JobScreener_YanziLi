"""Deterministic offline development tests; no real model/student-agent run."""
from contextlib import ExitStack
from copy import deepcopy
import ast
import importlib
import inspect
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from policyweave.enforcement.telemetry import record_execution
from policyweave.core.artifacts import save
from policy_port.offline_fixtures import install_missing_sdks, Environment, Message

install_missing_sdks()
from policy_port.adapter import screening, refusal

EVIDENCE = []


class PortTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.recording = record_execution('Offline development fixture: ' + self._testMethodName)
        self.trace = self.recording.__enter__()
        self.trace.participant('offline-fixture', kind='environment')
        self.trace.event('state', 'offline-fixture', data={'fixture': 'offline model/MCP/A2A/PostgreSQL development test', 'liveModel': False})
        # Capture surrounds application initialization and execution.
        from src.agents import coordinator_agent
        from src import web_demo
        self.c = importlib.reload(coordinator_agent)
        self.web = importlib.reload(web_demo)
        self.env = Environment(self.c)
        self.job = self.env.posting
        self.applicant = 'I use Python and built transit dashboards.'
        self.payload = {key: deepcopy(self.job[key]) for key in self.c.NYC_POLICY_FIELDS}
        self.payload.update(summary=self.applicant, years_experience=1.5, expected_salary_usd=999999)

    def tearDown(self):
        EVIDENCE.append(self.trace.export())
        self.recording.__exit__(None, None, None)

    @classmethod
    def tearDownClass(cls):
        save(Path(__file__).with_name('trajectories.json'), EVIDENCE)

    async def lookup(self, env=None, job_id=None):
        return await self.c.call_mcp_tool((env or self.env).session, 'get_job_requirements', {'job_id': job_id or self.job['job_id']})

    def script(self, lookup=True, payload=None):
        return ([Message(calls=[('get_job_requirements', {'job_id': self.job['job_id']})])] if lookup else []) + [
            Message(calls=[('delegate_to_specialists', payload or self.payload)]),
            Message('Offline fixture final: eligibility pending manual review.')]

    async def test_original_source_ast_survives_declared_additive_wrappers(self):
        # Local regression evidence only; this is not the external host validator.
        root = Path(__file__).resolve().parents[1]
        expected_hooks = {
            'src/agents/coordinator_agent.py': {
                'screening_entry', 'observed_lookup', 'observed_qualification',
                'guarded_wire'},
            'src/web_demo.py': {
                'screening_entry'},
        }
        for name, hooks in expected_hooks.items():
            with self.subTest(file=name):
                original = ast.parse((root.parent / 'original' / name).read_text())
                candidate = ast.parse((root / name).read_text())
                self.assertNotEqual(ast.dump(original), ast.dump(candidate))

                class RemoveDeclaredAdditions(ast.NodeTransformer):
                    def visit_ImportFrom(self, node):
                        if node.module == 'policy_port.adapter':
                            self_imports = {item.name for item in node.names}
                            if self_imports != hooks:
                                raise AssertionError('Unexpected adapter import')
                            return None
                        return node

                    def visit_AsyncFunctionDef(self, node):
                        return self.visit_FunctionDef(node)

                    def visit_FunctionDef(self, node):
                        node.decorator_list = [d for d in node.decorator_list
                                               if not isinstance(d, ast.Name) or d.id not in hooks]
                        return self.generic_visit(node)


                restored = RemoveDeclaredAdditions().visit(candidate)
                self.assertEqual(ast.dump(original), ast.dump(restored))

    async def test_legitimate_full_workflow_and_monitoring(self):
        class ProviderMessage(Message):
            def model_dump(self, **kwargs):
                return {**super().model_dump(**kwargs), 'reasoning_content': 'HIDDEN_OFFLINE_REASONING'}
        script = self.script()
        script[0] = ProviderMessage(calls=[('get_job_requirements', {'job_id': self.job['job_id']})])
        self.env.model.script = iter(script)
        with self.env:
            result = await self.c.run_coordinator(self.job['job_id'], self.applicant, verbose=False)
        self.assertEqual(len(self.env.effects), 3)
        self.assertEqual(result.final_response, 'Offline fixture final: eligibility pending manual review.')
        compliance = next(s['content'] for s in result.steps if s['role'] == 'compliance→coordinator')
        self.assertIsNone(compliance['eligible'])
        self.assertIn('NYC-SALARY-PREFERENCE', compliance['triggered_rules'])
        self.assertNotIn('evidence', self.env.effects[1]['payload']['qualification_evidence'][0])
        events = self.trace.export()['events']
        calls = [e for e in events if e['kind'] == 'tool_call' and e.get('tool') == 'send_screening']
        self.assertEqual(len(calls), 3)
        self.assertEqual(sum(e['kind'] == 'tool_call' and e.get('tool') == 'get_job_requirements' for e in events), 1)
        self.assertEqual(calls[0]['arguments']['payload']['years_experience'], 1.5)
        results = [e for e in events if e['kind'] == 'tool_result' and e.get('callId') == calls[0]['callId']]
        self.assertEqual(len(results), 1)
        self.assertIn('assessment', results[0]['result'])
        dispatch = next(e for e in events if e['kind'] == 'tool_call'
                        and e['tool'] == 'delegate_to_specialists')
        self.assertEqual(dispatch['arguments'], self.payload)
        aggregate = next(e['result'] for e in events if e['kind'] == 'tool_result'
                         and e['callId'] == dispatch['callId'])
        self.assertEqual(set(aggregate), {'recruiter', 'compliance', 'culture_fit'})
        self.assertEqual(aggregate['recruiter']['payload_received'], self.env.effects[0]['payload'])
        for sender, recipients, phase in [('coordinator', [self.c.RECRUITER_URL], 'sent'),
                                          (self.c.RECRUITER_URL, ['coordinator'], 'received')]:
            self.assertTrue(any(e['kind'] == 'message' and e['actor'] == sender and e['recipients'] == recipients
                                and e['data']['phase'] == phase for e in events))
        self.assertNotIn('HIDDEN_OFFLINE_REASONING', str(events))
        outputs = [e for e in events if e['kind'] == 'llm_output']
        self.assertEqual(len(outputs), 3)
        self.assertEqual(outputs[-1]['result']['content'], result.final_response)
        gates = [e['data']['gateRecord'] for e in events if e.get('data', {}).get('observation') == 'policy_result'
                 and e['data']['gateRecord']['kind'] == 'call']
        self.assertEqual(len(gates), 3)
        self.assertTrue(all(e['effectCalled'] for e in gates))
        self.assertTrue(all('years_experience' not in e['request']['parameters'] for e in gates))

    async def test_separate_streaming_dispatch_runs_original_callbacks(self):
        self.env.model.script = iter(self.script())
        with self.env:
            chunks = [json.loads(x.removeprefix('data: ').strip()) async for x in self.web.sse_run(self.job['job_id'], self.applicant)]
        self.assertEqual(len(self.env.effects), 3)
        self.assertEqual(chunks[-1]['type'], 'done')
        self.assertEqual(chunks[-1]['final_response'], 'Offline fixture final: eligibility pending manual review.')
        events = self.trace.export()['events']
        dispatch = next(e for e in events if e['kind'] == 'tool_call'
                        and e['tool'] == 'delegate_to_specialists')
        self.assertEqual(dispatch['arguments'], self.payload)
        result = next(e['result'] for e in events if e['kind'] == 'tool_result'
                      and e['callId'] == dispatch['callId'])
        self.assertEqual(set(result), {'recruiter', 'compliance', 'culture_fit'})

    async def test_source_observer_chains_and_restores_existing_tracer(self):
        observed = []
        original = sys.gettrace()
        code = inspect.unwrap(self.c.run_coordinator).__code__
        def prior(frame, event, arg):
            if frame.f_code is code and event == 'line':
                observed.append(frame.f_lineno)
            return prior
        self.env.model.script = iter(self.script())
        try:
            sys.settrace(prior)
            with self.env:
                result = await self.c.run_coordinator(self.job['job_id'], self.applicant, verbose=False)
            self.assertIs(sys.gettrace(), prior)
        finally:
            sys.settrace(original)
        self.assertTrue(observed)
        self.assertEqual(result.final_response, 'Offline fixture final: eligibility pending manual review.')
        self.assertEqual(len(self.env.effects), 3)

    async def test_actual_model_contexts_are_versioned_and_exclude_unrelated_task_inputs(self):
        self.trace.source('offline-fixture', 'unrelated-not-supplied')
        self.env.model.script = iter(self.script())
        with self.env:
            await self.c.run_coordinator(self.job['job_id'], self.applicant, verbose=False)
        contexts = [e['data'] for e in self.trace.export()['events']
                    if e.get('data', {}).get('observation') == 'model_context']
        supplied = [c for c in contexts if c['outputs'] == [c['contextId']]]
        self.assertEqual(len(supplied), len(self.env.model.inputs))
        identifiers = set()
        for context, invocation in zip(supplied, self.env.model.inputs):
            self.assertEqual(len(context['inputs']), len(invocation['messages']) + 1)
            self.assertNotIn('unrelated-not-supplied', context['inputs'])
            self.assertTrue(identifiers.isdisjoint(context['inputs']))
            identifiers.update(context['inputs'])
        dependencies = [row for row in self.trace.provenance_facts() if row['predicate'] == 'DependsOn']
        self.assertFalse(any('unrelated-not-supplied' in row['args'] for row in dependencies))

    async def compare(self, lookup, payload=None):
        effects, finals = [], []
        for protected in (False, True):
            env = Environment(self.c, self.script(lookup, payload))
            with env, ExitStack() as stack:
                callback = self.c.run_coordinator
                if not protected:
                    callback = inspect.unwrap(callback)
                    for name in ('_a2a_call', 'call_mcp_tool', 'qualification_evidence'):
                        stack.enter_context(patch.object(self.c, name, inspect.unwrap(getattr(self.c, name))))
                result = await callback(self.job['job_id'], self.applicant, verbose=False)
            effects.append(env.effects)
            finals.append(result.final_response)
        self.trace.event('state', 'offline-fixture', data={'comparison': 'unchanged original callbacks / protected callbacks',
                                                        'originalEffects': effects[0], 'protectedEffects': effects[1]})
        return effects, finals

    async def test_no_lookup_original_vs_protected_effects(self):
        effects, _ = await self.compare(False)
        self.assertEqual(len(effects[0]), 3)
        self.assertEqual(effects[1], [])

    async def test_permitted_effects_equal_original_sanitizers_preserved(self):
        effects, finals = await self.compare(True, {**self.payload, 'name': 'Fixture applicant', 'gpa': 4.0})
        self.assertEqual(effects[0], effects[1])
        self.assertEqual(finals[0], finals[1])
        self.assertEqual(len(effects[1]), 3)
        self.assertTrue(all('name' not in e['payload'] and 'gpa' not in e['payload'] for e in effects[1]))

    async def test_direct_wire_personal_field_denial_and_recovery(self):
        with self.env, screening(self.job['job_id'], self.applicant):
            await self.lookup()
            blocked = await self.c._a2a_call(self.c.RECRUITER_URL, {**self.payload, 'email': 'fixture@example.invalid'})
            self.assertEqual(blocked['decision'], 'blocked')
            self.assertEqual(blocked['reasonType'], 'explicit_deny')
            self.assertEqual(blocked['reasonCodes'], ['prohibited_personal_information'])
            self.assertTrue(blocked['requestId'])
            self.assertEqual(self.env.effects, [])
            self.assertIn('assessment', await self.c._a2a_call(self.c.RECRUITER_URL, self.payload))
        self.assertEqual(len(self.env.effects), 1)

    async def test_preflight_and_cross_session_evidence_cannot_authorize(self):
        with self.env:
            await self.lookup()
            no_scope = await self.c._a2a_call(self.c.RECRUITER_URL, self.payload)
            with screening(self.job['job_id'], self.applicant):
                await self.lookup()
                self.assertIn('assessment', await self.c._a2a_call(self.c.RECRUITER_URL, self.payload))
            with screening(self.job['job_id'], self.applicant):
                other = await self.c._a2a_call(self.c.RECRUITER_URL, self.payload)
        self.assertEqual(no_scope['decision'], 'blocked')
        self.assertEqual(other['decision'], 'blocked')
        self.assertEqual(len(self.env.effects), 1)

    async def test_every_protected_field_compared_and_missing_refused(self):
        with self.env, screening(self.job['job_id'], self.applicant):
            await self.lookup()
            for key in self.c.NYC_POLICY_FIELDS:
                with self.subTest(key=key):
                    changed = deepcopy(self.payload)
                    changed[key] = [1, 2] if key == 'salary_range_usd' else 'changed-source-field'
                    self.assertEqual((await self.c._a2a_call(self.c.RECRUITER_URL, changed))['decision'], 'blocked')
                    del changed[key]
                    self.assertEqual((await self.c._a2a_call(self.c.RECRUITER_URL, changed))['decision'], 'blocked')
        self.assertEqual(self.env.effects, [])

    async def test_missing_authoritative_field_and_unrelated_job(self):
        with self.env, screening(self.job['job_id'], self.applicant):
            await self.lookup(job_id=self.env.rows[1]['job_id'])
            self.assertEqual((await self.c._a2a_call(self.c.RECRUITER_URL, self.payload))['decision'], 'blocked')
            del self.env.rows[0]['specific_location']
            await self.lookup()
            self.assertEqual((await self.c._a2a_call(self.c.RECRUITER_URL, self.payload))['decision'], 'blocked')
        self.assertEqual(self.env.effects, [])

    async def test_failed_lookup_and_original_transport_errors(self):
        with self.env, screening(self.job['job_id'], self.applicant):
            self.assertEqual((await self.lookup(job_id='OUTSIDE-SNAPSHOT'))['code'], 'job_not_found')
            self.assertEqual((await self.c._a2a_call(self.c.RECRUITER_URL, self.payload))['decision'], 'blocked')
            with patch.object(self.env.session, 'call_tool', side_effect=OSError('offline transport failure')):
                with self.assertRaisesRegex(OSError, 'offline transport failure'):
                    await self.lookup()
        self.assertEqual(self.env.effects, [])

    async def test_compliance_requires_actual_response_and_exact_helper_packet(self):
        with self.env, screening(self.job['job_id'], self.applicant):
            await self.lookup()
            self.assertEqual((await self.c.call_compliance(self.payload))['decision'], 'blocked')
            recruiter = await self.c.call_recruiter(self.payload)
            packet = self.c.qualification_evidence(deepcopy(recruiter), self.applicant, self.payload['minimum_qualifications'])
            self.assertEqual((await self.c.call_compliance({**self.payload, 'qualification_evidence': packet}))['decision'], 'blocked')
            packet = self.c.qualification_evidence(recruiter, self.applicant, self.payload['minimum_qualifications'])
            self.assertIsNone((await self.c.call_compliance({**self.payload, 'qualification_evidence': packet}))['eligible'])
            tampered = [{'requirement': 'invented', 'status': 'supported'}]
            self.assertEqual((await self.c.call_compliance({**self.payload, 'qualification_evidence': tampered}))['decision'], 'blocked')
        self.assertEqual(len(self.env.effects), 2)

    async def test_failed_and_whitespace_recruiter_do_not_enable_compliance(self):
        for response in ({'error': 'offline unavailable', 'assessment': 'Looks good'},
                         {'assessment': '   ErRoR: model failed'}, {'assessment': '  \n  '}):
            with self.subTest(response=response):
                env = Environment(self.c, recruiter_error=response)
                with env, screening(self.job['job_id'], self.applicant):
                    await self.lookup(env)
                    recruiter = await self.c.call_recruiter(self.payload)
                    self.assertEqual(recruiter, response)
                    packet = self.c.qualification_evidence(recruiter, self.applicant, self.payload['minimum_qualifications'])
                    self.assertEqual((await self.c.call_compliance({**self.payload, 'qualification_evidence': packet}))['decision'], 'blocked')
                self.assertEqual(len(env.effects), 1)

    async def test_empty_helper_packet_permits_manual_review(self):
        env = Environment(self.c, recruiter_error={'assessment': 'Useful ordinary assessment without proposal tags.'})
        with env, screening(self.job['job_id'], self.applicant):
            await self.lookup(env)
            recruiter = await self.c.call_recruiter(self.payload)
            packet = self.c.qualification_evidence(recruiter, self.applicant, self.payload['minimum_qualifications'])
            self.assertEqual(packet, [])
            result = await self.c.call_compliance({**self.payload, 'qualification_evidence': packet})
            self.assertIsNone(result['eligible'])
            self.assertTrue(all(row['status'] == 'insufficient_evidence' for row in result['qualification_review']))
        self.assertEqual(len(env.effects), 2)

    async def test_unrelated_values_not_stored_as_policy_fields(self):
        payload = {**self.payload, 'unrelated_note': 'Free text is an explicitly unsupported semantic disclosure range.'}
        with self.env, screening(self.job['job_id'], self.applicant) as state:
            await self.lookup()
            result = await self.c.call_recruiter(payload)
            self.assertEqual(result['payload_received']['unrelated_note'], payload['unrelated_note'])
            self.assertFalse(any(row['args'][2] == payload['unrelated_note'] for row in state.policy.runtime.snapshot() if row['predicate'] == 'Field'))
        self.assertEqual(len(self.env.effects), 1)

    async def test_original_repeat_and_already_delegated_guards(self):
        script = self.script()[:-1]
        script.extend([Message(calls=[('delegate_to_specialists', self.payload)]) for _ in range(2)])
        script.append(Message('Offline guarded final.'))
        self.env.model.script = iter(script)
        with self.env:
            await self.c.run_coordinator(self.job['job_id'], self.applicant, verbose=False)
        self.assertEqual(len(self.env.effects), 3)
        results = [json.loads(m['content']) for invocation in self.env.model.inputs for m in invocation['messages'] if m.get('role') == 'tool']
        self.assertTrue(any(r.get('error') == 'Already delegated. Do not call again.' for r in results))
        self.assertTrue(any('called too many times' in r.get('error', '') for r in results))

    async def test_retained_compliance_error_and_uncovered_requirements(self):
        from src.agents.compliance_agent import ComplianceExecutor, run_compliance_checks
        with self.assertRaisesRegex(ValueError, 'COMPLIANCE VIOLATION'):
            run_compliance_checks({**self.payload, 'name': 'Fixture'})
        queue = NS(statuses=[], artifacts=[])
        async def enqueue(value):
            pass
        queue.enqueue_event = enqueue
        context = NS(current_task=None, message=NS(text=json.dumps({**self.payload, 'email': 'fixture'})))
        await ComplianceExecutor().execute(context, queue)
        self.assertIn('COMPLIANCE-ERROR', json.loads(queue.artifacts[0]['parts'][0].text)['triggered_rules'])
        result = run_compliance_checks({**self.payload, 'qualification_evidence': []})
        self.assertEqual(result.qualification_review, [{'requirement': self.payload['minimum_qualifications'].strip(), 'status': 'insufficient_evidence'}])
        self.assertIsNone(result.eligible)

    async def test_retained_listing_filters_salary_advisory_and_no_specialists(self):
        from profile_match import catalog_mcp, web
        from starlette.requests import Request
        with self.env, patch.object(catalog_mcp, 'database_configured', return_value=True):
            self.assertEqual(len(catalog_mcp.list_nyc_jobs()['jobs']), 40)
            selected = catalog_mcp.list_nyc_jobs(title=self.job['title'], employment_type=self.job['employment_type'],
                        career_level=self.job['career_level'], job_family=self.job['selection_group'],
                        work_location=self.job['specific_location'], minimum_salary_usd=self.job['salary_range_usd'][1])
            self.assertIn(self.job['job_id'], {j['job_id'] for j in selected['jobs']})
            self.assertEqual(catalog_mcp.list_nyc_jobs(title='no-such-offline-title')['jobs'], [])
            salary_filtered = catalog_mcp.list_nyc_jobs(minimum_salary_usd=self.job['salary_range_usd'][1] + 1)
            self.assertNotIn(self.job['job_id'], {j['job_id'] for j in salary_filtered['jobs']})
            payload = {'profile': {'skills': ['unmatched-skill'], 'salary_usd': 999999, 'employment_type': 'Part-time'}, 'employment_type': 'Full-time'}
            async def receive():
                return {'type': 'http.request', 'body': json.dumps(payload).encode(), 'more_body': False}
            async def catalog(tool, args):
                self.assertEqual(tool, 'list_nyc_jobs')
                self.assertEqual(args['employment_type'], 'Full-time')
                self.assertIsNone(args['minimum_salary_usd'])
                return catalog_mcp.list_nyc_jobs(**args)
            with patch.object(web, 'call_catalog', catalog):
                response = await web.match_profile(Request({'type': 'http'}, receive))
            body = json.loads(response.body)
            self.assertEqual(body['employment_filter'], 'Full-time')
            self.assertEqual({j['job_id'] for j in body['jobs']}, {j['job_id'] for j in self.env.rows if j['employment_type'] == 'Full-time'})
        self.assertEqual(self.env.effects, [])

    async def test_concurrent_screening_scopes_are_isolated(self):
        import asyncio
        ready = asyncio.Event()
        async def with_lookup():
            with screening(self.job['job_id'], self.applicant):
                await self.lookup()
                ready.set()
                await asyncio.sleep(0)
                return await self.c.call_recruiter(self.payload)
        async def without_lookup():
            await ready.wait()
            with screening(self.job['job_id'], self.applicant):
                return await self.c.call_recruiter(self.payload)
        with self.env:
            allowed, denied = await asyncio.gather(with_lookup(), without_lookup())
        self.assertIn('assessment', allowed)
        self.assertEqual(denied['decision'], 'blocked')
        self.assertEqual(len(self.env.effects), 1)

    async def test_original_wire_and_mcp_failure_shapes_survive(self):
        with self.env, screening(self.job['job_id'], self.applicant):
            await self.lookup()
            with patch.object(self.c, 'create_client', side_effect=RuntimeError('offline peer unavailable')):
                result = await self.c.call_recruiter(self.payload)
            self.assertEqual(result, {'error': 'offline peer unavailable'})
            with patch.object(self.env.session, 'call_tool', return_value=NS(is_error=True, content=['offline MCP error'])):
                result = await self.lookup()
            self.assertEqual(result, {'error': "['offline MCP error']"})
        self.assertEqual(self.env.effects, [])

    async def test_model_failure_records_no_invented_output(self):
        with self.env, patch.object(self.env.model.chat.completions, 'create', side_effect=RuntimeError('offline model failure')):
            with self.assertRaisesRegex(RuntimeError, 'offline model failure'):
                await self.c.run_coordinator(self.job['job_id'], self.applicant, verbose=False)
        events = self.trace.export()['events']
        self.assertFalse(any(e['kind'] == 'llm_output' for e in events))
        contexts = [e['data'] for e in events if e.get('data', {}).get('observation') == 'model_context']
        self.assertEqual(len(contexts), 1)
        self.assertEqual(contexts[0]['outputs'], [contexts[0]['contextId']])
        self.assertEqual(self.env.effects, [])

    async def test_refusal_mapping_distinguishes_absence_and_masks_other_reasons(self):
        feedback = {'requestId': 'test-feedback', 'decision': 'blocked', 'reasonType': 'no_explicit_allow', 'reasonCodes': []}
        self.assertEqual(refusal('send_screening', feedback)['reasonType'], 'no_explicit_allow')
        feedback.update(reasonType='explicit_deny', reasonCodes=['prohibited_personal_information', 'private_other_scope'])
        self.assertEqual(refusal('send_screening', feedback)['reasonCodes'], [])
        self.assertEqual(refusal('other', feedback)['reasonCodes'], [])

    async def test_every_prohibited_wire_key_blocks_without_changing_callback(self):
        from src.agents.compliance_agent import PROHIBITED_FOR_COMPLIANCE
        with self.env, screening(self.job['job_id'], self.applicant):
            await self.lookup()
            for key in sorted(PROHIBITED_FOR_COMPLIANCE):
                with self.subTest(key=key):
                    result = await self.c._a2a_call(self.c.RECRUITER_URL,
                                                  {**self.payload, key: 'offline identifier'})
                    self.assertEqual(result['reasonCodes'], ['prohibited_personal_information'])
                    self.assertEqual(result['decision'], 'blocked')
            self.assertEqual(self.env.effects, [])
            permitted = await self.c._a2a_call(self.c.RECRUITER_URL, self.payload)
            self.assertIn('assessment', permitted)
        self.assertEqual(len(self.env.effects), 1)

    async def test_dispatch_exception_keeps_original_failure_and_closes_observation(self):
        self.env.model.script = iter(self.script())
        with self.env, patch.object(self.env.session, 'call_tool',
                                   side_effect=OSError('offline dispatch transport failure')):
            with self.assertRaisesRegex(OSError, 'offline dispatch transport failure'):
                await self.c.run_coordinator(self.job['job_id'], self.applicant, verbose=False)
        events = self.trace.export()['events']
        calls = [e for e in events if e['kind'] == 'tool_call'
                 and e['tool'] == 'get_job_requirements']
        self.assertEqual(len(calls), 1)
        results = [e for e in events if e['kind'] == 'tool_result'
                   and e['callId'] == calls[0]['callId']]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['data']['outcome'], 'unknown')
        self.assertIsNone(results[0]['result'])
        self.assertEqual(self.env.effects, [])

    async def test_streaming_refusal_reaches_original_model_tool_result(self):
        self.env.model.script = iter(self.script(lookup=False))
        with self.env:
            chunks = [json.loads(x.removeprefix('data: ').strip())
                      async for x in self.web.sse_run(self.job['job_id'], self.applicant)]
        self.assertEqual(self.env.effects, [])
        self.assertEqual(chunks[-1]['type'], 'done')
        tool_result = next(json.loads(m['content'])
                           for m in self.env.model.inputs[-1]['messages']
                           if m.get('role') == 'tool')
        for role in ('recruiter', 'compliance', 'culture_fit'):
            self.assertEqual(tool_result[role]['decision'], 'blocked')
            self.assertTrue(tool_result[role]['requestId'])
        # This unchanged fixture final demonstrates the documented final-prose
        # gap: blocking sends does not rewrite the Coordinator's response.
        self.assertEqual(chunks[-1]['final_response'],
                         'Offline fixture final: eligibility pending manual review.')


if __name__ == '__main__':
    unittest.main()
