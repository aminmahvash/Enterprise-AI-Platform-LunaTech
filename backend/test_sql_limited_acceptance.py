"""Limited SQL freeze: actual ASGI/dispatch/AST, synthetic providers and I/O.

No live CRM, secrets, external embedding, application startup or network.
The existing support guards run before application imports. Raw result keys
and values remain the executor's contract; display mappings are supplemental.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_crm_general_contract as support
import json
import threading
import unittest
from contextlib import ExitStack
from dataclasses import dataclass, replace
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch
import httpx
from app.sql_agent import catalog
from app.sql_agent.executor import ExecutionResult, SqlExecutor
from app.sql.client import SqlClient
from app.providers.openai import OpenAIProvider


class LimitedSqlAcceptance(unittest.TestCase):
    setUp = support.GeneralCrmContract.setUp
    ask = support.GeneralCrmContract.ask
    transport = support.GeneralCrmContract.transport
    execute_fixture = support.GeneralCrmContract.execute_fixture
    generate = support.GeneralCrmContract.generate
    execute = support.GeneralCrmContract.execute
    execute_all_sources_fixture = support.GeneralCrmContract.execute_all_sources_fixture

    def test_selected_matrix_normal_and_sse(self):
        self.executor.execute.side_effect = self.execute_all_sources_fixture
        for stream in (False, True):
            for question, sql, expected in [
                ('تعداد مشتریان را بشمار', 'SELECT COUNT_BIG(AccountId) AS n FROM dbo.Account', [{'n': 3}]),
                ('فهرست 2 مشتریان را نشان بده', 'SELECT TOP 2 AccountId FROM dbo.Account ORDER BY AccountId', [{'AccountId': '0'}, {'AccountId': '1'}]),
                ('تعداد مشتریان به تفکیک StateCode', 'SELECT StateCode,COUNT_BIG(AccountId) AS n FROM dbo.Account GROUP BY StateCode ORDER BY StateCode', [{'StateCode': 0, 'n': 2}, {'StateCode': 1, 'n': 1}]),
                ('تعداد مشتریان فعال که نامشان با پ شروع می شود را بشمار', "SELECT COUNT_BIG(AccountId) AS n FROM dbo.Account WHERE StateCode=0 AND Name LIKE N'پ%'", [{'n': 1}]),
                ('مشتریان فعال که نامشان با ققپ شروع می شود را فهرست کن', "SELECT TOP 5 AccountId FROM dbo.Account WHERE StateCode=0 AND Name LIKE N'ققپ%' ORDER BY AccountId", []),
            ]:
                with self.subTest(stream=stream, question=question):
                    self.queries = [sql]
                    _, result, events = self.ask(question=question, stream=stream)
                    self.assertEqual(result['meta']['status'], 'done', result)
                    self.assertEqual(result['table']['rows'], expected)
                    self.assertEqual(result['meta']['llm_calls'], 1)
                    self.assertEqual(result['meta']['data_reads'], 1)
                    if stream:
                        self.assertEqual(events[-1]['status'], 'done')

    def test_display_aliases_and_labels_keep_raw_data_and_request_identity(self):
        for stream in (False, True):
            self.queries = ['SELECT StateCode AS state,COUNT_BIG(AccountId) AS n FROM dbo.Account GROUP BY StateCode']
            raw = [{'state': 0, 'n': 2}, {'state': 1, 'n': 3}]
            self.executor.execute.side_effect = lambda *a, **kw: ExecutionResult(True, ['state', 'n'], raw, False, '', 1)
            _, result, events = self.ask(question='تعداد مشتریان به تفکیک StateCode', stream=stream, request_id='display-fixture-'+str(stream))
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(result['table']['columns'], ['state', 'n'])
            self.assertEqual(result['table']['rows'], raw)
            self.assertEqual(result['table'].get('column_labels'), {'state': 'وضعیت کلی', 'n': 'تعداد'})
            labels = result['table'].get('value_labels', {}).get('state', {})
            self.assertIn('0', labels)
            self.assertIn('کد 0', labels['0'])
            self.assertIn(labels['0'], result.get('answer') or ''.join(e.get('content', '') for e in events))
            self.assertEqual(result['meta']['request_id'], 'display-fixture-'+str(stream))

    def test_single_group_is_not_a_numeric_winner_comparison(self):
        for stream in (False, True):
            self.queries = ['SELECT StateCode,COUNT_BIG(AccountId) AS n FROM dbo.Account GROUP BY StateCode']
            self.executor.execute.side_effect = lambda *a, **kw: ExecutionResult(True, ['StateCode', 'n'], [{'StateCode': 77, 'n': 3}], False, '', 1)
            _, result, events = self.ask(question='تعداد مشتریان به تفکیک StateCode', stream=stream)
            answer = result.get('answer') or ''.join(e.get('content', '') for e in events)
            self.assertNotIn('اختلاف:', answer)
            self.assertNotIn('برتری', answer)
            self.assertIn('77', answer)
            self.assertIn('برچسب معتبر', answer)
            self.assertNotIn('77', result['table'].get('value_labels', {}).get('StateCode', {}))

    def test_status_labels_require_unambiguous_same_source_metadata(self):
        initial = catalog.get_active_sources()
        for info in (
            dict(status='unconfirmed', language_id=1065, values=[dict(value=0, label='UNAPPROVED')]),
            dict(status='observed_metadata_unambiguous', language_id=1065, values=[dict(value=0, label='CONFLICT_A'), dict(value=0, label='CONFLICT_B')]),
        ):
            sources = {k: dict(v) for k, v in initial.sources.items()}
            sources['account']['option_values'] = {'StateCode': info}
            snapshot = replace(initial, sources=sources)
            with patch.object(catalog, 'get_active_sources', return_value=snapshot):
                self.queries = ['SELECT StateCode,COUNT_BIG(AccountId) AS n FROM dbo.Account GROUP BY StateCode']
                self.executor.execute.side_effect = lambda *a, **kw: ExecutionResult(True, ['StateCode', 'n'], [{'StateCode': 0, 'n': 3}], False, '', 1)
                _, result, _ = self.ask(question='تعداد مشتریان به تفکیک StateCode')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertNotIn('0', result['table'].get('value_labels', {}).get('StateCode', {}))
            self.assertNotIn('UNAPPROVED', result['answer'])
            self.assertNotIn('CONFLICT_', result['answer'])
            if info['status'] == 'observed_metadata_unambiguous':
                # The filter-basis sentence must use the SAME conflict check
                # as the table; a dictionary's last value is not an approval.
                self.queries = ['SELECT COUNT_BIG(AccountId) AS n FROM dbo.Account WHERE StateCode=0']
                self.executor.execute.side_effect = lambda *a, **kw: ExecutionResult(True, ['n'], [{'n': 3}], False, '', 1)
                with patch.object(catalog, 'get_active_sources', return_value=snapshot):
                    _, filtered, _ = self.ask(question='تعداد مشتریان CONFLICT_A')
                self.assertEqual(filtered['meta']['status'], 'done')
                self.assertNotIn('CONFLICT_', filtered['answer'])

    def custom_wire(self, transport):
        import app.providers.factory as factory_module
        profile = dict(provider='custom', model='openai/gpt-oss-120b', base_url='https://synthetic.invalid/v1', api_key='SYNTHETIC_KEY')
        provider = OpenAIProvider(self.service._settings, model=profile['model'], base_url=profile['base_url'], api_key=profile['api_key'], provider_name='custom')
        store = SimpleNamespace(get_profile=lambda *a: dict(profile), _read_state=lambda *a: {'consent_given': True})
        stack = ExitStack()
        stack.enter_context(patch('app.services.cloud_connection.CloudConnectionStore', return_value=store))
        stack.enter_context(patch.object(factory_module, 'ProviderFactory', return_value=SimpleNamespace(create_from_profile=lambda selected: provider)))
        stack.enter_context(patch.object(self.service._settings, 'sql_agent_cloud_schema_approved', True))
        stack.enter_context(patch.object(httpx, 'Client', side_effect=lambda **kw: support.dispatch.model_contract.REAL_CLIENT(transport=httpx.MockTransport(transport), **kw)))
        return stack, profile

    def test_provider_429_and_timeout_are_terminal_no_retry_no_sql_no_history(self):
        for failure in ('429', 'timeout'):
            wire = []
            def transport(request):
                wire.append(json.loads(request.content))
                if failure == 'timeout':
                    raise httpx.ReadTimeout('PRIVATE_NETWORK_SENTINEL', request=request)
                return httpx.Response(429, headers={'Retry-After': '13'}, json={'error': {'message': 'PRIVATE_ERROR_SENTINEL'}})
            stack, profile = self.custom_wire(transport)
            with stack:
                for stream in (False, True):
                    rid = 'provider-fixture-'+failure+'-'+str(stream)
                    before = len(wire)
                    response = self.client.post('/api/chat/stream' if stream else '/api/chat', json=dict(question='تعداد مشتریان را بشمار', request_id=rid, provider_mode='custom', model=profile['model'], connection_id='fixture'))
                    self.assertEqual(response.status_code, 200)
                    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')] if stream else []
                    result = next(e for e in events if e['type'] == 'meta') if stream else response.json()
                    answer = ''.join(e.get('content', '') for e in events) if stream else result['answer']
                    expected = 'timeout' if failure == 'timeout' else 'generation_failed'
                    self.assertEqual(result['meta']['status'], expected)
                    self.assertEqual(result['meta']['code'], 'OPENAI_TIMEOUT' if failure == 'timeout' else 'OPENAI_QUOTA')
                    self.assertEqual(result['meta']['request_id'], rid)
                    self.assertEqual(len(wire), before+1)
                    self.assertEqual(result['meta']['external_model_attempts'], 1)
                    self.assertEqual(result['meta']['data_reads'], 0)
                    self.assertIsNone(result.get('table'))
                    self.assertEqual(self.service._sessions.get(result['session_id']), [])
                    self.assertNotIn('PRIVATE_', answer)
                    self.assertNotIn('SYNTHETIC_KEY', answer)
                    if failure == '429': self.assertIn('429', answer)
                    if stream:
                        self.assertEqual(events[-1]['status'], expected)
                        self.assertNotIn(rid, support.dispatch.model_contract.api._ACTIVE_STREAMS)
            self.assertEqual(self.calls, [])

    def test_two_concurrent_questions_keep_distinct_filters_sources_and_context(self):
        barrier = threading.Barrier(2)
        questions = ['تعداد مشتریان فعال که نامشان با پ شروع می شود را بشمار', 'تعداد اشخاص فعال که نامشان با ققپ شروع می شود را بشمار']
        def generate(question, **kwargs):
            barrier.wait(timeout=5)
            source, name, identifier, prefix = ('Account', 'Name', 'AccountId', 'پ') if question == questions[0] else ('Contact', 'FullName', 'ContactId', 'ققپ')
            sql = f"SELECT COUNT_BIG({identifier}) AS n FROM dbo.{source} WHERE StateCode=0 AND {name} LIKE N'{prefix}%'"
            return support.ModelResponse(json.dumps(dict(intent='DATA', answer_type='count', answer_fields=['n'], sql=[sql], clarify=None)))
        self.provider.generate.side_effect = generate
        self.executor.execute.side_effect = self.execute_all_sources_fixture
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.ask, question=q, stream=bool(i), request_id='parallel-fixture-'+str(i)) for i, q in enumerate(questions)]
            results = [f.result(timeout=10)[1] for f in futures]
        self.assertNotEqual(results[0]['session_id'], results[1]['session_id'])
        for i, result in enumerate(results):
            self.assertEqual(result['meta']['status'], 'done', result)
            self.assertEqual(result['meta']['entity'], ('account', 'contact')[i])
            self.assertEqual(result['table']['rows'], [{'n': (1, 0)[i]}])
            self.assertEqual(result['meta']['llm_calls'], 1)
            self.assertEqual(result['meta']['data_reads'], 1)
            self.assertEqual(result['meta']['request_id'], 'parallel-fixture-'+str(i))
            self.assertEqual(len(self.service._sessions.get(result['session_id'])), 2)

    def test_sse_cancel_during_driver_execute_keeps_task_and_cleanup_observable(self):
        api = support.dispatch.model_contract.api
        from app.core import auth
        @dataclass(frozen=True)
        class Operator(auth.Principal):
            sql_grant: object = None
            week_start: int = 5
        # This endpoint requires a server-trusted Principal, not the legacy
        # support SimpleNamespace. Only synthetic authentication is substituted.
        operator = Operator('fixture', 'fixture', 'offline_fixture', object())
        self.app.dependency_overrides[auth.get_authorized_principal] = lambda: operator
        rid = 'driver-cancel-fixture'
        entered, release = threading.Event(), threading.Event()
        calls = []
        class Cursor:
            closed = False
            description = [('n',)]
            fetched = False
            def execute(self, sql, params):
                calls.append((sql, params))
                entered.set()
                if not release.wait(timeout=5): raise AssertionError('Synthetic driver not released')
            def fetchmany(self, limit):
                if self.fetched: return []
                self.fetched = True
                return [(7,)]
            def close(self): self.closed = True
        cursor = Cursor()
        class Connection:
            closed = False
            timeout = None
            def cursor(self): return cursor
            def close(self): self.closed = True
        connection = Connection()
        client = SqlClient.__new__(SqlClient)
        client._settings = self.service._settings
        client._connect = lambda: connection
        executor = SqlExecutor(self.service._settings, client=client)
        self.queries = ['SELECT COUNT_BIG(AccountId) AS n FROM dbo.Account']
        with patch.object(self.agent, '_executor', executor):
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(self.ask, question='تعداد مشتریان را بشمار', stream=True, request_id=rid)
                try:
                    self.assertTrue(entered.wait(timeout=5))
                    entry = api._ACTIVE_STREAMS[rid]
                    self.assertEqual(entry['state'], 'active')
                    self.assertFalse(entry['slot'].released)
                    cancellation = self.client.post(f'/api/chat/stream/{rid}/cancel')
                    self.assertTrue(cancellation.json()['cancelled'])
                    self.assertTrue(entry['event'].is_set())
                    self.assertFalse(connection.closed, 'Cancellation is not an immediate driver abort')
                finally:
                    release.set()
                _, result, events = future.result(timeout=10)
        self.assertEqual(events[-1]['status'], 'cancelled')
        self.assertTrue(events[-1]['cancelled'])
        self.assertEqual(result['meta']['status'], 'cancelled')
        self.assertIsNone(result.get('table'))
        self.assertEqual(self.service._sessions.get(result['session_id']), [])
        self.assertEqual(len(calls), 1)
        self.assertEqual(connection.timeout, self.service._settings.sql_agent_timeout)
        self.assertTrue(cursor.closed)
        self.assertTrue(connection.closed)
        self.assertNotIn(rid, api._ACTIVE_STREAMS)
        self.assertTrue(entry['slot'].released)
        for thread in threading.enumerate():
            if thread.name == 'chat-stream-'+rid:
                thread.join(timeout=2)
                self.assertFalse(thread.is_alive())


if __name__ == '__main__':
    unittest.main(verbosity=2)
