"""No .env, DB or service sockets; only Windows asyncio's control self-pipe.

Unrelated factories/container and the data-authorization boundary are test fixtures.
Model selection, Ollama serialization, SQL agent and normal/SSE wrappers are real.
"""
import sys
import socket
from threading import local
_stdlib_pair, _stdlib_connect = socket.socketpair, socket.socket.connect
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_sql_agent_chat_contract as isolation
# Windows asyncio's self-pipe uses a stdlib loopback socketpair. Permit only
# that operation on its creating thread; all service sockets remain denied.
_pipe = local()
def self_pipe(*args, **kwargs):
    _pipe.active = True
    try: return _stdlib_pair(*args, **kwargs)
    finally: _pipe.active = False
def guarded_connect(sock, address):
    if getattr(_pipe, 'active', False) and address[0] in ('127.0.0.1', '::1'):
        return _stdlib_connect(sock, address)
    raise AssertionError('Forbidden service socket')
socket.socketpair, socket.socket.connect = self_pipe, guarded_connect
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Barrier, Lock
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from app.core.config import Settings
from app.core import config
from app.providers.ollama import OllamaProvider
from app.providers.base import ModelServiceError
from app.services.model_registry import ModelRegistry, _INSTALLED_CACHE
from app.core.provider_policy import validate_provider_request, ProviderPolicyViolation
from app.sql_agent import agent as agent_module, catalog
from app.sql_agent.executor import ExecutionResult
from app.services.chat_service import ChatService, SessionStore
from app.services.question_router import get_question_router, QuestionRoute

# No heavy/real provider factory is needed to instantiate the real local client.
factory_module = ModuleType('app.providers.factory')
factory_module.ProviderFactory = object
sys.modules['app.providers.factory'] = factory_module
from app.services.model_router import ModelRouter
settings = Settings(_env_file=None, pilot_mode=True, pilot_dynamic_local_models=True,
                    ollama_base_url='http://127.0.0.1:11434', ollama_model='ModelA:1')
config.get_settings = lambda: settings
container_module = ModuleType('app.core.container')
container_module.Container = object
container_module.get_container = lambda: None
sys.modules['app.core.container'] = container_module
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api import chat as api
from app.core.auth import get_authorized_principal

REAL_CLIENT = httpx.Client


class ModelSelectionContract(unittest.TestCase):
    def setUp(self):
        _INSTALLED_CACHE.clear()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.wire = []
        self.lock = Lock()
        self.transport_failure = None
        self.discovery_fail = None
        self.barrier = None
        self.agent_output = None
        self.executor = Mock()
        self.executor.execute.return_value = ExecutionResult(True, ['n'], [{'n': 7}], False, '', 1)
        self.patches = [
            patch.object(catalog, '_CONFIG_PATH', Path(temporary.name) / 'absent-selection.json'),
            patch.object(httpx, 'Client', side_effect=lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(self.transport), **kw)),
            patch.object(catalog, 'require_pilot_data_access', return_value=None),
            patch.object(agent_module, 'provider_call', side_effect=lambda *a, **k: nullcontext()),
            patch.object(agent_module, 'write_run_log'),
            patch('app.services.chat_service.provider_call', side_effect=lambda *a, **k: nullcontext()),
            patch('app.services.model_router.get_settings', return_value=settings),
        ]
        for item in self.patches:
            item.start(); self.addCleanup(item.stop)
        factory = SimpleNamespace(create=lambda name, model=None: OllamaProvider(settings, model=model))
        resolver = ModelRouter(factory)
        router = SimpleNamespace(get_selected_provider=lambda mode, *a, **kw: resolver.resolve(
            kw.get('question', ''), provider_mode=mode, model_override=kw.get('model_override')))
        self.agent = agent_module.SqlAgent(settings, router=router, executor=self.executor)
        self.service = ChatService.__new__(ChatService)
        self.service._settings = settings
        self.service._sessions = SessionStore()
        self.service._repo = SimpleNamespace(list=lambda: [])
        self.service._router = router
        self.service._sql_agent_service = self.agent
        self.app = FastAPI()
        self.app.include_router(api.router, prefix='/api')
        self.app.dependency_overrides[api.get_container] = lambda: SimpleNamespace(chat_service=self.service)
        self.app.dependency_overrides[get_authorized_principal] = lambda: SimpleNamespace(
            user_id='fixture', organization_id='fixture', sql_grant=object(), week_start=5,
            pair_key=lambda: 'fixture:fixture')
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def transport(self, request):
        if request.method == 'GET':
            if self.discovery_fail: raise self.discovery_fail('PRIVATE_DRIVER_TEXT', request=request)
            names = ['ModelA:1', 'ModelB:1', 'qwen2.5:14B'] if request.url.host == '127.0.0.1' else ['Other:1']
            return httpx.Response(200, json={'models': [{'name': n} for n in names]})
        payload = json.loads(request.content)
        with self.lock: self.wire.append(payload)
        if self.barrier: self.barrier.wait(5)
        if self.transport_failure == 'timeout': raise httpx.ReadTimeout('PRIVATE_DRIVER_TEXT', request=request)
        if self.transport_failure == 'down': raise httpx.ConnectError('PRIVATE_DRIVER_TEXT', request=request)
        if self.transport_failure == 'incompatible': return httpx.Response(400, json={'error': 'PRIVATE_DRIVER_TEXT'})
        if self.transport_failure == 'http500': return httpx.Response(500, json={'error': 'PRIVATE_DRIVER_TEXT'})
        model = 'wrong' if self.transport_failure == 'mismatch' else payload['model']
        value = json.dumps({'intent': 'DATA', 'answer_type': 'count', 'answer_fields': ['n'],
                            'sql': ['SELECT COUNT(*) AS n FROM Contact'], 'clarify': None})
        if self.agent_output is not None:
            value = json.dumps(self.agent_output)
        if not any('تو SQL Agent' in m['content'] for m in payload['messages']):
            value = 'سلام! من دستیار فارسی CRM هستم. چطور می‌توانم کمک کنم؟'
        return httpx.Response(200, json={'model': model, 'message': {'content': value}})

    def ask(self, model='ModelA:1', stream=False, question='تعداد کل اشخاص را بشمار', session_id=None, request_id=None):
        payload = {'question': question, 'provider_mode': 'local', 'model': model, 'date_filter': 'all'}
        if session_id: payload['session_id'] = session_id
        if request_id: payload['request_id'] = request_id
        response = self.client.post('/api/chat/stream' if stream else '/api/chat', json=payload)
        if response.status_code != 200: return response.status_code, response.json(), []
        if not stream: return 200, response.json(), []
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        self.assertEqual(sum(e.get('type') == 'done' for e in events), 1)
        self.assertEqual(events[-1]['type'], 'done')
        return 200, next(e for e in events if e.get('type') == 'meta'), events

    def test_a_b_normal_and_sse_wire_matches_selection(self):
        for stream in (False, True):
            for model in ('ModelA:1', 'ModelB:1'):
                with self.subTest(stream=stream, model=model):
                    code, result, events = self.ask(model, stream)
                    self.assertEqual(code, 200)
                    self.assertEqual(result['model'], model)
                    self.assertEqual(result['meta']['status'], 'done')
                    self.assertEqual(result['table']['rows'], [{'n': 7}])
                    self.assertEqual(self.wire[-1]['model'], model)
                    if events: self.assertEqual(events[-1]['status'], 'done')

    def test_repair_same_provider_and_snapshot(self):
        self.executor.execute.side_effect = [ExecutionResult(False, [], [], False, 'fixture error', 1),
                                             ExecutionResult(True, ['n'], [{'n': 7}], False, '', 1)]
        with patch.object(self.agent, '_validate_batch', wraps=self.agent._validate_batch) as validations:
            _, result, _ = self.ask('ModelB:1')
        self.assertEqual(result['meta']['status'], 'done')
        self.assertEqual([v['model'] for v in self.wire], ['ModelB:1', 'ModelB:1'])
        self.assertIs(validations.call_args_list[0].kwargs['snapshot'], validations.call_args_list[1].kwargs['snapshot'])

    def test_concurrency_records_actual_wire_arguments(self):
        self.barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.ask, model, stream) for model, stream in [('ModelA:1', False), ('ModelB:1', True)]]
            results = [f.result(timeout=10) for f in futures]
        self.assertEqual([r[1]['model'] for r in results], ['ModelA:1', 'ModelB:1'])
        self.assertCountEqual([p['model'] for p in self.wire], ['ModelA:1', 'ModelB:1'])

    def test_unknown_discovery_down_and_timeout_prevent_inference(self):
        for stream in (False, True):
            self.assertEqual(self.ask('missing:99', stream)[0], 400)
            for error, expected in [(httpx.ConnectError, 503), (httpx.ReadTimeout, 504)]:
                self.discovery_fail = error
                self.assertEqual(self.ask('ModelA:1', stream)[0], expected)
                self.discovery_fail = None
        self.assertEqual(self.wire, [])
        self.executor.execute.assert_not_called()

    def test_generation_failures_are_terminal_safe_and_not_empty(self):
        for stream in (False, True):
            for failure in ('timeout', 'down', 'incompatible', 'mismatch', 'http500'):
                self.transport_failure = failure
                before = len(self.wire)
                _, result, events = self.ask(stream=stream)
                expected_status = 'timeout' if failure == 'timeout' else 'generation_failed'
                self.assertEqual(result['meta']['status'], expected_status)
                self.assertIsNone(result['table'])
                self.assertNotIn('PRIVATE_DRIVER_TEXT', str(result))
                self.assertEqual(len(self.wire), before + 1)  # No format retry on infrastructure failure.
                self.assertEqual(self.service._sessions.get(result['session_id']), [])
                if events: self.assertEqual(events[-1]['status'], expected_status)
        self.executor.execute.assert_not_called()

    def test_early_clarify_reports_requested_not_executed_model(self):
        for stream in (False, True):
            _, result, _ = self.ask('ModelB:1', stream, 'تیکت‌های پاسخ‌نگرفته')
            self.assertEqual(result['model'], '')
            self.assertEqual(result['meta']['requested_model'], 'ModelB:1')
            self.assertFalse(result['meta']['query_executed'])
        self.assertEqual(self.wire, [])

    def test_snapshot_retry_uses_same_model_without_provider_mutation(self):
        first = self.transport
        count = [0]
        def broken_first(request):
            response = first(request)
            if request.method == 'POST':
                count[0] += 1
                if count[0] == 1:
                    return httpx.Response(200, json={'model': 'ModelB:1', 'message': {'content': 'not json'}})
            return response
        with patch.object(self, 'transport', side_effect=broken_first), patch.object(self.agent, '_validate_batch', wraps=self.agent._validate_batch):
            _, result, _ = self.ask('ModelB:1')
        self.assertEqual(result['meta']['status'], 'done')
        self.assertEqual([p['model'] for p in self.wire], ['ModelB:1', 'ModelB:1'])

    def test_registry_cache_is_endpoint_scoped_exact_names(self):
        first = ModelRegistry(settings)
        other = ModelRegistry(settings.model_copy(update={'ollama_base_url': 'http://localhost:11434'}))
        self.assertIn('modela:1', first.installed_models())
        self.assertEqual(set(other.installed_models()), {'other:1'})
        self.assertIn('ModelA:1', [m['id'] for m in first.list()])
        self.assertIn('qwen2.5:14B', [m['id'] for m in first.list()])

    def test_other_environments_keep_static_policy(self):
        static = settings.model_copy(update={'pilot_dynamic_local_models': False, 'pilot_allowed_models': 'only-approved'})
        with self.assertRaises(ProviderPolicyViolation): validate_provider_request('local', 'ModelA:1', static)
        with self.assertRaises(ProviderPolicyViolation): validate_provider_request('cloud', 'ModelA:1', settings)
        secret_url = settings.model_copy(update={'ollama_base_url': 'http://user:PRIVATE_SECRET@127.0.0.1:11434'})
        with self.assertRaises(ProviderPolicyViolation) as rejected:
            validate_provider_request('local', 'ModelA:1', secret_url)
        self.assertNotIn('PRIVATE_SECRET', str(rejected.exception))

    def test_local_greeting_and_capabilities_use_existing_general_route(self):
        router = get_question_router()
        for stream in (False, True):
            for question, category in [('سلام', 'general'), ('درود دوست من!', 'general'),
                                       ('چه کارهایی می‌تونی بکنی؟', 'capabilities'),
                                       ('توانایی‌هایت را بگو', 'capabilities')]:
                with self.subTest(stream=stream, question=question), patch.object(
                        router, 'classify', wraps=router.classify) as classify, patch.object(
                        self.agent, 'answer', wraps=self.agent.answer) as agent, patch.object(
                        self.service, '_sql_agent_sources', wraps=self.service._sql_agent_sources) as sources:
                    before = len(self.wire)
                    _, result, events = self.ask('ModelB:1', stream, question)
                    self.assertEqual(result['kind'], 'general', result)
                    self.assertEqual(result['meta']['route'], 'GENERAL')
                    self.assertFalse(result['meta']['query_executed'])
                    classify.assert_called_once()
                    agent.assert_not_called()
                    sources.assert_not_called()
                    self.assertEqual(router._classify(question).route, QuestionRoute.GENERAL)
                    answer = ''.join(e['content'] for e in events if e['type'] == 'token') if stream else result['answer']
                    self.assertTrue(answer)
                    self.assertNotIn('پاسخ معتبر از SQL Agent', answer)
                    if category == 'general':
                        self.assertIn('سلام', answer)
                        self.assertEqual(result['provider'], 'system')
                        self.assertEqual(result['meta']['requested_model'], 'ModelB:1')
                        self.assertEqual(len(self.wire), before)
                    else:
                        self.assertEqual(result['meta']['category'], category)
                        self.assertEqual(result['meta']['requested_model'], 'ModelB:1')
                        self.assertEqual(len(self.wire), before)  # Deterministic capabilities, no model claim.
                        self.assertIn('منابع و ستون‌های مجاز', answer)
                        self.assertIn('تأیید اتصال', answer)
        self.executor.execute.assert_not_called()

    def test_local_ambiguous_and_crm_questions_keep_separate_routes(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                before = len(self.wire)
                _, result, events = self.ask('ModelA:1', stream, 'لیست کن')
                self.assertEqual(result['kind'], 'clarification')
                self.assertEqual(result['meta']['route'], 'CLARIFY')
                self.assertFalse(result['meta']['query_executed'])
                self.assertEqual(len(self.wire), before)
                self.executor.execute.assert_not_called()
                _, result, events = self.ask('ModelA:1', stream)
                self.assertEqual(result['meta']['source_type'], 'sql_agent')
                self.assertEqual(result['meta']['status'], 'done')
                self.assertEqual(result['meta']['route'], 'SQL_AGENT')
                self.assertEqual(result['table']['rows'], [{'n': 7}])
                self.assertIn('COUNT(*)', self.executor.execute.call_args.args[0])
                self.executor.reset_mock()

    def test_invalid_agent_intent_is_failure_without_sql_or_history(self):
        for stream in (False, True):
            for intent in ('DATA|DOCS|CHAT', 'UNKNOWN', None):
                for queries in ([], ['SELECT COUNT(*) AS n FROM Account']):
                    with self.subTest(stream=stream, intent=intent, queries=bool(queries)):
                        self.agent_output = {'intent': intent, 'sql': queries}
                        _, result, events = self.ask(stream=stream)
                        self.assertEqual(result['meta']['status'], 'generation_failed')
                        self.assertFalse(result['meta']['query_executed'])
                        self.assertEqual(self.service._sessions.get(result['session_id']), [])
                        self.executor.execute.assert_not_called()

    def test_general_service_failures_are_errors_not_success_or_history(self):
        for stream in (False, True):
            for failure, status in [('down', 503), ('timeout', 504), ('incompatible', 400)]:
                self.transport_failure = failure
                response = self.client.post('/api/chat/stream' if stream else '/api/chat', json={
                    'question': 'یادگیری ماشین چیست؟', 'provider_mode': 'local', 'model': 'ModelB:1'})
                if stream:
                    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
                    self.assertEqual(events[-1]['type'], 'error')
                    self.assertEqual(events[-1]['status'], status)
                    self.assertFalse(any(e['type'] == 'done' for e in events))
                    self.assertTrue(events[-1]['code'].startswith('MODEL_'))
                else:
                    self.assertEqual(response.status_code, status)
                self.assertNotIn('PRIVATE_DRIVER_TEXT', response.text)
                self.assertNotIn('پاسخ معتبر از SQL Agent', response.text)
                self.assertFalse(any(self.service._sessions.get(k) for k in self.service._sessions._sessions))
        self.executor.execute.assert_not_called()

    def test_general_concurrency_preserves_wire_model_and_session(self):
        self.barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.ask, model, stream, question) for model, stream, question in
                       [('ModelA:1', False, 'یادگیری ماشین چیست؟'), ('ModelB:1', True, 'یادگیری عمیق چیست؟')]]
            results = [f.result(timeout=10) for f in futures]
        self.assertCountEqual([p['model'] for p in self.wire], ['ModelA:1', 'ModelB:1'])
        for result, model, question in zip(results, ('ModelA:1', 'ModelB:1'), ('یادگیری ماشین چیست؟', 'یادگیری عمیق چیست؟')):
            self.assertEqual(result[1]['model'], model)
            self.assertEqual(result[1]['meta']['route'], 'GENERAL')
            self.assertEqual(self.service._sessions.get(result[1]['session_id'])[0]['content'], question)
        self.assertNotEqual(results[0][1]['session_id'], results[1][1]['session_id'])
        self.executor.execute.assert_not_called()


if __name__ == '__main__': unittest.main(verbosity=2)
