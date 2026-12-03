"""Development fixtures only: no live provider, process, socket or database.

Absent optional SDK imports are explicitly stubbed here, never in production adapters.
Business callbacks and the native gate are not replaced.
"""
from contextlib import asynccontextmanager, ExitStack
from copy import deepcopy
from dataclasses import asdict
import gzip
import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import patch


def unavailable(*args, **kwargs):
    raise AssertionError('Live dependency invoked in an offline development test')


def module(name):
    value = ModuleType(name)
    value.__path__ = []
    sys.modules[name] = value
    if '.' in name:
        parent, leaf = name.rsplit('.', 1)
        if parent not in sys.modules:
            module(parent)
        setattr(sys.modules[parent], leaf, value)
    return value


class Record:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class Updater(Record):
    async def update_status(self, *args, **kwargs):
        self.event_queue.statuses.append((args, kwargs))

    async def add_artifact(self, **kwargs):
        self.event_queue.artifacts.append(kwargs)


def install_missing_sdks():
    if importlib.util.find_spec('openai') is None:
        m = module('openai')
        m.OpenAI = m.AsyncOpenAI = unavailable
        m.APIError = type('APIError', (Exception,), {})
    if importlib.util.find_spec('psycopg') is None:
        m = module('psycopg')
        m.Error = type('Error', (Exception,), {})
        m.connect = unavailable
        module('psycopg.rows').dict_row = object()
        module('psycopg.types.json').Jsonb = lambda value: value
    if importlib.util.find_spec('a2a') is None:
        module('a2a')
        m = module('a2a.client')
        m.ClientConfig = Record
        m.create_client = unavailable
        m = module('a2a.helpers')
        m.new_text_message = lambda text, **kw: Record(text=text, message_id='offline-sdk-message', **kw)
        m.get_message_text = lambda message: message.text
        m.new_task_from_user_message = lambda message: Record(id='offline-task', context_id='offline-context')
        m.new_text_part = lambda **kw: Record(**kw)
        m = module('a2a.types')
        for name in ('SendMessageRequest', 'AgentCard', 'AgentCapabilities', 'AgentInterface', 'AgentSkill'):
            setattr(m, name, Record)
        m.TaskState = NS(TASK_STATE_WORKING='working', TASK_STATE_COMPLETED='completed')
        module('a2a.types.a2a_pb2').Role = NS(ROLE_USER='user')
        m = module('a2a.server.agent_execution')
        m.AgentExecutor = type('AgentExecutor', (), {})
        m.RequestContext = Record
        module('a2a.server.events').EventQueue = Record
        m = module('a2a.server.tasks')
        m.InMemoryTaskStore = Record
        m.TaskUpdater = Updater
        module('a2a.server.request_handlers').DefaultRequestHandler = Record
        m = module('a2a.server.routes')
        m.create_agent_card_routes = m.create_jsonrpc_routes = lambda *a, **kw: []
    if importlib.util.find_spec('mcp.server.mcpserver') is None:
        class MCPServer:
            def __init__(self, *args):
                pass
            def tool(self):
                return lambda fn: fn
        module('mcp.server.mcpserver').MCPServer = MCPServer


class Message:
    def __init__(self, content=None, calls=None):
        self.content = content
        self.tool_calls = [NS(id=f'offline-tool-{n}', function=NS(name=name, arguments=json.dumps(args)))
                           for n, (name, args) in enumerate(calls or [])]

    def model_dump(self, **kwargs):
        result = {'role': 'assistant'}
        if self.content is not None:
            result['content'] = self.content
        if self.tool_calls:
            result['tool_calls'] = [{'id': tc.id, 'type': 'function',
                                    'function': vars(tc.function)} for tc in self.tool_calls]
        return result


class Model:
    """Explicitly labeled deterministic offline model fixture, not an agent run."""
    def __init__(self, script):
        self.script = iter(script)
        self.inputs = []
        self.chat = NS(completions=NS(create=self.create))

    def create(self, **kwargs):
        self.inputs.append(deepcopy(kwargs))
        msg = next(self.script)
        return NS(choices=[NS(message=msg, finish_reason='tool_calls' if msg.tool_calls else 'stop')])


class Database:
    def __init__(self, rows):
        self.rows = rows
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def execute(self, sql, args):
        version = args[0]
        rows = [row for row in self.rows if row['snapshot_id'] == version]
        if len(args) == 2:
            rows = [row for row in rows if row['job_id'] == args[1]]
        return NS(fetchone=lambda: {'posting': deepcopy(rows[0])} if rows else None,
                  fetchall=lambda: [{'posting': deepcopy(row)} for row in rows])


class MCP:
    def __init__(self, callback):
        self.callback = callback
    async def list_tools(self):
        return NS(tools=[NS(name='get_job_requirements', description='Offline fixture transport to original callback',
                            input_schema={'type': 'object', 'properties': {'job_id': {'type': 'string'}}})])
    async def call_tool(self, name, args):
        assert name == 'get_job_requirements'
        return NS(is_error=False, structured_content=self.callback(**args), content=[])


class Part:
    def __init__(self, text):
        self.text = text
    def WhichOneof(self, name):
        return 'text'


class Event:
    def __init__(self, result):
        self.task = NS(artifacts=[NS(parts=[Part(json.dumps(result))])])
    def WhichOneof(self, name):
        return 'task'


class Environment:
    def __init__(self, c, script=(), recruiter_error=None):
        from src.tools import job_db, nyc_catalog
        from src.agents.compliance_agent import run_compliance_checks
        self.c, self.job_db, self.catalog = c, job_db, nyc_catalog
        with gzip.open(nyc_catalog.ARCHIVE, 'rt') as stream:
            source = json.load(stream)
        self.rows = [{**row, 'snapshot_id': source['snapshot_id']} for row in source['postings']]
        self.posting = self.rows[0]
        self.model = Model(script)
        self.effects = []
        self.recruiter_error = recruiter_error
        self.compliance = run_compliance_checks
        self.session = MCP(job_db.get_job_requirements)

    def result(self, url, payload):
        if url == self.c.COMPLIANCE_URL:
            return {**asdict(self.compliance(payload)), 'reviewed_by': 'Compliance Agent (deterministic)'}
        if url == self.c.RECRUITER_URL:
            if self.recruiter_error is not None:
                return deepcopy(self.recruiter_error)
            rows = [{'requirement': payload['minimum_qualifications'][:60],
                     'status': 'supported', 'evidence': 'I use Python'}]
            return {'agent': 'Recruiter Agent', 'assessment': 'Offline development assessment. <qualification_evidence>'
                    + json.dumps(rows) + '</qualification_evidence>', 'payload_received': deepcopy(payload)}
        return {'agent': 'Culture Fit Agent', 'assessment': 'Offline development observation: collaboration unclear.',
                'payload_received': deepcopy(payload)}

    async def create_client(self, url, **kwargs):
        environment = self
        class Client:
            async def send_message(self, req):
                payload = json.loads(req.message.text)
                environment.effects.append({'url': url, 'payload': deepcopy(payload)})
                yield Event(environment.result(url, payload))
        return Client()

    def __enter__(self):
        self.stack = ExitStack()
        self.stack.enter_context(patch.object(self.job_db, 'database_configured', return_value=True))
        self.stack.enter_context(patch.object(self.catalog, 'connect_catalog', side_effect=lambda: Database(self.rows)))
        self.stack.enter_context(patch.object(self.c, 'create_client', self.create_client))
        self.stack.enter_context(patch.object(self.c, 'OpenAI', return_value=self.model))
        self.stack.enter_context(patch('openai.OpenAI', return_value=self.model))
        @asynccontextmanager
        async def session():
            yield self.session
        self.stack.enter_context(patch.object(self.c, 'mcp_session', session))
        # A fixed fixture flag satisfies the original SSE guard; no credential is read.
        self.stack.enter_context(patch.dict('os.environ', {'SILICONFLOW_API_KEY': 'offline-development-fixture'}))
        return self

    def __exit__(self, *args):
        self.stack.close()
