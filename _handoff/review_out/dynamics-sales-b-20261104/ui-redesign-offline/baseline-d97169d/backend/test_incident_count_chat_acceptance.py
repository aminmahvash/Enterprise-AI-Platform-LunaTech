"""Count-only acceptance: real handlers/router/validator, mocked DB and identity.

The malformed-result tests retain their strict acceptance expectations;
empty/missing/NULL count results must fail rather than fabricate valid zero.
No network, .env, CRM or provider inference is allowed. All counts are fixtures.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# Existing import guards precede application imports. This also permits only
# Windows asyncio's internal control socketpair, never service connections.
import test_model_selection_contract as isolation

import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from app.sql_agent.agent import SqlAgent
from app.sql_agent.catalog import PersonalSqlGrant, get_active_sources
from app.sql_agent.executor import SqlExecutor
from app.services.incident_sql import IncidentSqlService
from test_incident_count_fix import MockClient


class CountChatAcceptance(unittest.TestCase):
    def setUp(self):
        self.settings = isolation.settings.model_copy(update={
            'pilot_dynamic_local_models': False,
            'pilot_allowed_models': 'ModelA:1',
        })
        snapshot = get_active_sources()
        grant = PersonalSqlGrant(
            'LunaGroup_MSCRM', snapshot.catalog_version,
            tuple((f"{s['schema']}.{s['physical_name']}", tuple(s['columns']))
                  for s in snapshot.sources.values()),
            datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        # Principal is server-side test data, not a trusted browser claim.
        self.principal = SimpleNamespace(
            user_id='count_fixture', organization_id='count_fixture_org',
            auth_source='test_dependency', sql_grant=grant, week_start=5,
            pair_key=lambda: 'count_fixture:count_fixture_org',
        )
        self.calls = []
        self.rows = [{'total_count': 1834}]
        self.failure = None
        self.db = SimpleNamespace(exec_readonly=self.execute)
        self.executor = SqlExecutor(self.settings)
        self.executor._client = self.db
        self.provider = Mock(side_effect=AssertionError('LLM forbidden'))
        router = SimpleNamespace(get_selected_provider=self.provider)
        self.agent = SqlAgent(self.settings, router=router, executor=self.executor)
        self.agent.answer = Mock(wraps=self.agent.answer)
        self.service = isolation.ChatService.__new__(isolation.ChatService)
        self.service._settings = self.settings
        self.service._sessions = isolation.SessionStore()
        self.service._repo = SimpleNamespace(list=lambda: [])
        self.service._router = router
        self.service._sql_agent_service = self.agent
        self.app = isolation.FastAPI()
        self.app.include_router(isolation.api.router, prefix='/api')
        self.app.dependency_overrides[isolation.api.get_container] = lambda: SimpleNamespace(chat_service=self.service)
        self.app.dependency_overrides[isolation.api.get_settings] = lambda: self.settings
        self.app.dependency_overrides[isolation.get_authorized_principal] = lambda: self.principal
        self.client = isolation.TestClient(self.app)
        self.addCleanup(self.client.close)

    def execute(self, sql, params=None, max_rows=None, timeout=None):
        self.calls.append((sql, params, max_rows, timeout))
        if self.failure:
            raise self.failure
        return {'columns': ['total_count'], 'rows': self.rows, 'truncated': False}

    def ask(self, stream, question='چند تیکت داریم؟', request_id=None):
        payload = {
            'question': question, 'provider_mode': 'local',
            'model': 'ModelA:1', 'date_filter': 'all',
        }
        if request_id:
            payload['request_id'] = request_id
        response = self.client.post('/api/chat/stream' if stream else '/api/chat', json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        if not stream:
            return response.json(), response.json()['answer'], None
        events = [json.loads(line[6:]) for line in response.text.splitlines()
                  if line.startswith('data: ')]
        self.assertTrue(events)
        self.assertEqual(events[-1]['type'], 'done')
        self.assertEqual(sum(e['type'] == 'done' for e in events), 1)
        result = next(e for e in events if e['type'] == 'meta')
        text = ''.join(e.get('content', '') for e in events if e['type'] in ('chunk', 'token'))
        return result, text, events[-1]

    def assert_template_only(self, result):
        self.assertEqual(result['meta']['route'], 'INCIDENT_COUNT_SQL')
        self.assertEqual(result['meta']['template_id'], 'INCIDENT_COUNT_SQL')
        self.assertEqual(result['meta']['llm_calls'], 0)
        self.provider.assert_not_called()
        self.agent.answer.assert_not_called()
        self.assertTrue(self.calls)
        sql, params, _, timeout = self.calls[-1]
        self.assertIn('COUNT_BIG([IncidentId]) AS [total_count]', sql)
        self.assertNotIn('COUNT(*)', sql)
        self.assertFalse(params)
        self.assertEqual(timeout, self.settings.sql_agent_timeout)

    def test_correct_count_normal_and_sse(self):
        self.check_success(1834)

    def test_explicit_total_variants_normal_and_sse_without_model(self):
        self.rows = [{'total_count': 47}]
        questions = ('تعداد تیکتها', 'تعداد تیکت ها چند تاست؟',
                     'تعداد کل تیکت‌ها', 'شمارش کل تیکت‌ها',
                     'تعداد کل Incident', 'چند تیکت داریم؟')
        for stream in (False, True):
            for question in questions:
                with self.subTest(stream=stream, question=question):
                    self.calls.clear()
                    result, text, terminal = self.ask(stream, question)
                    self.assert_template_only(result)
                    self.assertEqual(len(self.calls), 1)
                    self.assertEqual(self.calls[0][0],
                        'SELECT COUNT_BIG([IncidentId]) AS [total_count] FROM [dbo].[Incident]')
                    self.assertEqual(result['meta']['status'], 'done')
                    self.assertEqual(result['table']['rows'], [{'total_count': 47}])
                    self.assertIn('تعداد تیکت: 47', text)
                    if terminal:
                        self.assertEqual(terminal['status'], 'done')

    def test_filtered_and_noncount_requests_never_match_unfiltered_total(self):
        from app.services.question_router import get_question_router, QuestionRoute, RouteDecision
        router = get_question_router()
        for question in ('تعداد تیکتهای باز', 'تعداد تیکت‌های من',
                         'شمارش کل تیکت‌های من', 'تعداد تیکت‌های ساتین',
                         'تعداد تیکتهای مالک نظری', 'تعداد تیکتهای این هفته',
                         'شمارش کل تیکت‌های بسته', 'تعداد تیکت‌ها با اولویت بالا',
                         'آخرین تیکت', 'تیکت‌ها را نمایش بده',
                         'تعداد تیکت‌هایی که عنوانشان با پ شروع می‌شود'):
            with self.subTest(question=question):
                decision = router.classify(question, allow_data_lookup=False)
                matched = router.match_prepared(question, decision)
                self.assertNotEqual((matched or {}).get('method'), 'count_incidents')
                # A broad classifier verdict alone must not drop any condition.
                forced = RouteDecision(QuestionRoute.INCIDENT_COUNT_SQL, 1.0, 'test broad verdict')
                self.assertIsNone(router.match_prepared(question, forced))
        for params in ({'required_customer_scope': True}, {'is_inherited_context': True},
                       {'name': 'SYNTHETIC_CUSTOMER'}):
            decision = RouteDecision(QuestionRoute.INCIDENT_COUNT_SQL, 1.0, 'test scope', params)
            self.assertIsNone(router.match_prepared('تعداد کل تیکت‌ها', decision))
        self.provider.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_expired_or_incomplete_grant_stops_before_count(self):
        from dataclasses import replace
        original = self.principal.sql_grant
        for grant in (replace(original, expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)),
                      replace(original, sources=())):
            self.principal.sql_grant = grant
            for stream in (False, True):
                with self.subTest(stream=stream, grant_expired=grant.expires_at < datetime.now(timezone.utc)):
                    result, text, terminal = self.ask(stream, 'تعداد کل تیکت‌ها')
                    self.assertNotEqual(result['meta']['status'], 'done')
                    self.assertFalse(result['meta']['query_executed'])
                    self.assertNotIn('تعداد تیکت: 0', text)
                    self.assertEqual(self.calls, [])
                    if terminal:
                        self.assertNotEqual(terminal['status'], 'done')
        self.provider.assert_not_called()
        self.agent.answer.assert_not_called()

    def test_parallel_totals_keep_request_results_and_sessions_separate(self):
        from concurrent.futures import ThreadPoolExecutor
        from app.sql_agent.trace import _measurement
        counts = {'total_a': 7, 'total_b': 13}
        def execute(sql, params=None, max_rows=None, timeout=None):
            rid = _measurement.get()['request_id']
            self.assertEqual(sql,
                'SELECT COUNT_BIG([IncidentId]) AS [total_count] FROM [dbo].[Incident]')
            return {'columns': ['total_count'], 'rows': [{'total_count': counts[rid]}], 'truncated': False}
        self.db.exec_readonly = execute
        for stream in (False, True):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = {rid: pool.submit(self.ask, stream, 'تعداد کل تیکت‌ها', rid) for rid in counts}
                results = {rid: future.result(timeout=15) for rid, future in futures.items()}
            self.assertNotEqual(results['total_a'][0]['session_id'], results['total_b'][0]['session_id'])
            for rid, (result, text, terminal) in results.items():
                self.assertEqual(result['meta']['request_id'], rid)
                self.assertEqual(result['meta']['status'], 'done')
                self.assertEqual(result['meta']['llm_calls'], 0)
                self.assertEqual(result['table']['rows'], [{'total_count': counts[rid]}])
                self.assertIn(f'تعداد تیکت: {counts[rid]}', text)
                if terminal:
                    self.assertEqual(terminal['status'], 'done')
        self.provider.assert_not_called()
        self.agent.answer.assert_not_called()

    def test_real_zero_normal_and_sse(self):
        self.check_success(0)

    def test_bigint_normal_and_sse(self):
        self.check_success(2147483648)

    def check_success(self, count):
        self.rows = [{'total_count': count}]
        for stream in (False, True):
            with self.subTest(stream=stream):
                result, text, terminal = self.ask(stream)
                self.assert_template_only(result)
                self.assertEqual(result['meta']['status'], 'done')
                self.assertTrue(result['meta']['query_executed'])
                self.assertEqual(result['table']['rows'], [{'total_count': count}])
                self.assertIn(f'تعداد تیکت: {count}', text)
                if terminal:
                    self.assertEqual(terminal['status'], 'done')
                    self.assertFalse(terminal.get('cancelled'))

    def test_permission_error_normal_and_sse(self):
        self.check_failure(PermissionError('PRIVATE_DRIVER_PERMISSION_230'))

    def test_timeout_normal_and_sse(self):
        self.check_failure(TimeoutError('PRIVATE_DRIVER_TIMEOUT'))

    def test_legacy_permission_error_propagates(self):
        error = PermissionError('SYNTHETIC_PERMISSION_230')
        service = IncidentSqlService(self.settings, MockClient(error=error))
        with self.assertRaises(PermissionError) as caught:
            service.count_incidents()
        self.assertIs(caught.exception, error)

    def test_legacy_timeout_propagates(self):
        error = TimeoutError('SYNTHETIC_QUERY_TIMEOUT')
        service = IncidentSqlService(self.settings, MockClient(error=error))
        with self.assertRaises(TimeoutError) as caught:
            service.count_incidents()
        self.assertIs(caught.exception, error)

    def check_failure(self, error):
        self.failure = error
        for stream in (False, True):
            with self.subTest(stream=stream):
                result, text, terminal = self.ask(stream)
                self.assert_template_only(result)
                self.assertEqual(result['meta']['status'], 'execution_failed')
                self.assertFalse(result['meta']['query_executed'])
                self.assertFalse((result.get('table') or {}).get('rows'))
                self.assertNotIn('تعداد تیکت: 0', text)
                self.assertNotIn('PRIVATE_DRIVER', text)
                self.assertEqual(self.service._sessions.get(result['session_id']), [])
                if terminal:
                    self.assertEqual(terminal['status'], 'execution_failed')

    def test_empty_rows_must_not_be_success(self):
        self.check_malformed_count([])

    def test_missing_count_must_not_be_success(self):
        self.check_malformed_count([{}])

    def test_null_count_must_not_be_success(self):
        self.check_malformed_count([{'total_count': None}])

    def check_malformed_count(self, rows):
        self.rows = rows
        for stream in (False, True):
            with self.subTest(stream=stream):
                result, text, terminal = self.ask(stream)
                self.assert_template_only(result)
                # Preserve the original strict assertions; no expectedFailure.
                self.assertNotEqual(result['meta']['status'], 'done')
                self.assertNotIn('تعداد تیکت: 0', text)
                self.assertEqual(result['meta']['status'], 'execution_failed')
                self.assertFalse(result['meta']['query_executed'])
                self.assertFalse((result.get('table') or {}).get('rows'))
                self.assertEqual(self.service._sessions.get(result['session_id']), [])
                if terminal:
                    self.assertNotEqual(terminal['status'], 'done')
                    self.assertEqual(terminal['status'], 'execution_failed')


if __name__ == '__main__':
    unittest.main(verbosity=2)
