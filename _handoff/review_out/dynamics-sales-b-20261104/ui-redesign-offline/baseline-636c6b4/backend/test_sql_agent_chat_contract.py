"""Actual ask/stream wrappers; only unrelated I/O dependencies are substituted."""
import builtins
import io
from contextlib import nullcontext
from enum import Enum
from pathlib import Path
import socket
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / '.venv/Lib/site-packages')]
_open = builtins.open
def guarded_open(file, *args, **kwargs):
    name = str(file).replace('\\', '/').lower()
    if any(part.startswith('.env') for part in name.split('/')) or '/data/' in name or '/artifacts/' in name:
        raise AssertionError('Forbidden test file access')
    return _open(file, *args, **kwargs)
builtins.open = guarded_open
io.open = guarded_open  # Path.open uses io.open, including dotenv callers.
socket.create_connection = Mock(side_effect=AssertionError('Forbidden network'))
socket.socket.connect = Mock(side_effect=AssertionError('Forbidden network'))
odbc = ModuleType('pyodbc')
odbc.connect = Mock(side_effect=AssertionError('Forbidden DB'))
odbc.Error = Exception
sys.modules['pyodbc'] = odbc
# No provider factory / torch, RAG pipeline or file parser import is needed
# to exercise these real ChatService wrappers with no selected files.
for name, attrs in {
    'app.rag.pipeline': {'RagContext': object},
    'app.services.file_service': {'FileService': object, 'is_ready': lambda r: False},
    'app.services.hybrid_router': {'HybridRouter': object,
        'TaskCategory': Enum('TaskCategory', 'DEFAULT COMPLEX SENSITIVE')},
}.items():
    module = ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
from app.core import config
config.get_settings = Mock(side_effect=AssertionError('Settings/.env forbidden'))
from app.services.chat_service import ChatService, SessionStore
from app.services.question_router import QuestionRoute
from app.services import timefilter
from app.sql_agent import catalog

REAL_DATA_ACCESS_GATE = catalog.require_pilot_data_access


class ChatContract(unittest.TestCase):
    def test_personal_operator_normal_sse_preserve_model_table_and_errors(self):
        principal=SimpleNamespace(sql_grant=object(),week_start=5)
        for stream in (False,True):
            for status in ('done','execution_failed'):
                payload=self.payload(status=status)
                payload['table']={'columns':['n'],'rows':[{'n':0}]}
                svc=self.service(payload)
                svc._maybe_continue_pending=Mock(side_effect=AssertionError('Legacy route forbidden'))
                kwargs=dict(session_id='operator',principal=principal,provider_mode='local',model_override='chosen')
                if stream:
                    events=list(svc.stream_ask('تعداد کل حساب‌ها',**kwargs))
                    table=next(e['table'] for e in events if e['type']=='meta')
                else: table=svc.ask('تعداد کل حساب‌ها',**kwargs).table
                call=svc._sql_agent_service.answer.call_args
                self.assertEqual(call.kwargs['model_override'],'chosen')
                self.assertIs(call.kwargs['snapshot'].access_grant,principal.sql_grant)
                self.assertEqual(table,payload['table'] if status=='done' else None)
                self.assertEqual(len(svc._sessions.get('operator')),2 if status=='done' else 0)

    def test_personal_operator_unknown_semantics_do_not_query_or_generate(self):
        principal=SimpleNamespace(sql_grant=object(),week_start=5)
        for stream in (False,True):
            for question in ('تیکت‌های این هفته','تیکت‌های پاسخ‌نگرفته','از بین همین‌ها کدام زودتر؟','سرنخ‌های تبدیل‌شده'):
                svc=self.service(self.payload())
                kwargs=dict(session_id='operator',principal=principal)
                if stream:
                    events=list(svc.stream_ask(question,**kwargs))
                    meta=next(e['meta'] for e in events if e['type']=='meta')
                else: meta=svc.ask(question,**kwargs).meta
                self.assertFalse(meta['query_executed'])
                svc._sql_agent_service.answer.assert_not_called()

    def test_personal_operator_does_not_ignore_panel_date_filter(self):
        for stream in (False,True):
            svc=self.service(self.payload())
            kwargs=dict(session_id='operator',principal=SimpleNamespace(sql_grant=object(),week_start=5),date_filter='30d')
            if stream: list(svc.stream_ask('تعداد کل مشتریان',**kwargs))
            else: svc.ask('تعداد کل مشتریان',**kwargs)
            svc._sql_agent_service.answer.assert_not_called()

    def setUp(self):
        # Only synthetic payloads cross this explicit data-policy boundary.
        p = patch.object(catalog, 'require_pilot_data_access', return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def service(self, payload):
        svc = ChatService.__new__(ChatService)
        svc._settings = SimpleNamespace(default_max_tokens=300, complex_task_max_tokens=4096,
                                        sql_agent_enabled=True)
        svc._sessions = SessionStore()
        svc._repo = Mock()
        svc._repo.list.return_value = []
        svc._sql_agent_service = Mock()
        svc._sql_agent_service.answer.return_value = payload
        return svc

    def payload(self, status='done', count=1, answer='VALUE'):
        return {'answer': answer, 'clarify': None, 'meta': {
            'source_type': 'sql_agent', 'status': status, 'intent': 'DATA',
            'query_executed': True, 'row_count': count}}

    def run_wrapper(self, svc, stream, route=QuestionRoute.SQL_AGENT, date_filter='30d'):
        decision = SimpleNamespace(route=route, params={}, reason='mock route boundary')
        with patch('app.services.question_router.get_question_router') as router:
            router.return_value.classify.return_value = decision
            router.return_value.is_slot_fragment.return_value = False
            if route != QuestionRoute.SQL_AGENT:
                svc._maybe_answer_incident_sql = lambda *a, **k: svc._maybe_answer_sql_agent(
                    'تعداد رکوردهای ثبت شده را محاسبه کن', [], 'test', effective_range=timefilter.ui_range('30d'))
            if stream:
                events = list(svc.stream_ask('تعداد رکوردهای ثبت شده را محاسبه کن', session_id='test', date_filter=date_filter))
                meta = next(e for e in events if e['type'] == 'meta')
                return ''.join(e.get('content', '') for e in events if e['type'] == 'chunk'), meta['meta']
            result = svc.ask('تعداد رکوردهای ثبت شده را محاسبه کن', session_id='test', date_filter=date_filter)
            return result.answer, result.meta

    def test_normal_and_sse(self):
        for stream in [False, True]:
            for status, count, text in [('done', 2, 'VALUE'), ('done', 0, 'empty'),
                ('done', 1, '0'), ('done', 1, 'NULL'), ('validation_rejected', 0, 'REJECT'),
                ('execution_failed', 0, 'TIMEOUT'), ('execution_failed', 0, 'DB ERROR'),
                ('unknown', 0, 'BAD'), ('done', None, 'BAD'), ('done', True, 'BAD')]:
                with self.subTest(stream=stream, status=status, count=count, text=text):
                    svc = self.service(self.payload(status, count, text))
                    answer, meta = self.run_wrapper(svc, stream)
                    success = status == 'done' and type(count) is int
                    if success:
                        self.assertIn(text if count else 'هیچ ردیفی', answer)
                        self.assertEqual(len(svc._sessions.get('test')), 2)
                    else:
                        self.assertEqual(svc._sessions.get('test'), [])
                        self.assertNotIn('هیچ ردیفی', answer)
                        self.assertNotIn('در این بازه', answer)
                        if status in ['validation_rejected', 'execution_failed']:
                            self.assertEqual(answer, text)

    def test_missing_status_and_driver_exception(self):
        for stream in [False, True]:
            svc = self.service(self.payload())
            del svc._sql_agent_service.answer.return_value['meta']['status']
            answer, meta = self.run_wrapper(svc, stream)
            self.assertEqual(meta['status'], 'pipeline_failed')

    def test_incomplete_success_metadata(self):
        for stream in [False, True]:
            for field, value in [('intent', None), ('intent', 'CHAT'),
                                 ('query_executed', False), ('query_executed', 1),
                                 ('row_count', -1), ('row_count', 1.0)]:
                with self.subTest(stream=stream, field=field, value=value):
                    payload = self.payload()
                    payload['meta'][field] = value
                    svc = self.service(payload)
                    answer, meta = self.run_wrapper(svc, stream)
                    self.assertEqual(meta['status'], 'pipeline_failed')
                    self.assertNotIn('VALUE', answer)
                    self.assertNotIn('هیچ ردیفی', answer)
                    self.assertEqual(svc._sessions.get('test'), [])

    def test_fallback_and_envelopes(self):
        for stream in [False, True]:
            svc = self.service(self.payload('execution_failed', 0, 'FAILURE'))
            answer, _ = self.run_wrapper(svc, stream, QuestionRoute.INCIDENT_COUNT_SQL)
            self.assertEqual(answer, 'FAILURE')
            for payload in [None, {}, {'meta': []}, self.payload('done', '1')]:
                answer, meta = self.run_wrapper(self.service(payload), stream)
                self.assertEqual(meta['status'], 'pipeline_failed')
            self.assertNotIn('VALUE', answer)
            svc = self.service(None)
            svc._sql_agent_service.answer.side_effect = RuntimeError('SECRET driver')
            answer, meta = self.run_wrapper(svc, stream)
            self.assertNotIn('SECRET', answer)
            self.assertEqual(meta['status'], 'pipeline_failed')

    def test_clarification_routing_and_capacity(self):
        for intent in ['CHAT', 'DOCS']:
            payload = self.payload('routed_' + intent.lower(), 0, '')
            payload['meta']['intent'] = intent
            payload['meta']['query_executed'] = False
            svc = self.service(payload)
            self.assertIsNone(svc._maybe_answer_sql_agent('پرسش', [], 'test'))
        for status in ['provider_busy', 'provider_wait_timeout', 'cancelled']:
            svc = self.service(self.payload(status, 0, 'CAPACITY'))
            result = svc._maybe_answer_sql_agent('پرسش', [], 'test', effective_range=timefilter.ui_range('30d'))
            self.assertEqual(result.answer, 'CAPACITY')
            self.assertEqual(svc._sessions.get('test'), [])
        payload = self.payload('clarify', 0, '')
        payload['clarify'] = 'لطفاً دامنه را مشخص کنید.'
        payload['meta']['query_executed'] = False
        svc = self.service(payload)
        result = svc._maybe_answer_sql_agent('پرسش', [], 'test', effective_range=timefilter.ui_range('30d'))
        self.assertEqual(result.answer, payload['clarify'])
        self.assertEqual(len(svc._sessions.get('test')), 2)
        payload['meta']['query_executed'] = True
        svc = self.service(payload)
        result = svc._maybe_answer_sql_agent('پرسش', [], 'test')
        self.assertEqual(result.meta['status'], 'pipeline_failed')
        self.assertEqual(svc._sessions.get('test'), [])

    def test_real_access_gate_blocks_normal_sse_and_fallback(self):
        for stream in [False, True]:
            for route in [QuestionRoute.SQL_AGENT, QuestionRoute.INCIDENT_COUNT_SQL]:
                svc = self.service(self.payload())
                svc._sessions.bind_session('test', 'synthetic_org', 'synthetic_user')
                with patch.object(catalog, 'require_pilot_data_access', side_effect=REAL_DATA_ACCESS_GATE), \
                     patch.object(svc, '_resolve_customer_canonical_strict') as lookup:
                    answer, meta = self.run_wrapper(svc, stream, route, date_filter=None)
                self.assertEqual(meta['status'], 'pipeline_failed')
                self.assertIs(meta['query_executed'], False)
                self.assertEqual(answer, catalog.SQL_ACCESS_DENIED_MESSAGE)
                lookup.assert_not_called()
                svc._sql_agent_service.answer.assert_not_called()
                self.assertEqual(svc._sessions.get('test'), [])


if __name__ == '__main__':
    unittest.main()
