"""M1: real chat/router/AST validator/executor, synthetic driver-only fixture.

No provider, CRM, secrets or network. The fixture explicitly approves Persian
StateCode meanings; it does not assert the meanings of a live installation.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_incident_count_chat_acceptance as support
import sqlite3
import unittest
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from unittest.mock import patch
import sqlglot
from app.sql_agent import catalog
from app.services.question_router import get_question_router


class IncidentStatusTemplates(unittest.TestCase):
    ask = support.CountChatAcceptance.ask

    def setUp(self):
        support.CountChatAcceptance.setUp(self)
        self.settings.pilot_incident_status_templates = True
        self.snapshot = catalog.get_active_sources()
        self.current_snapshot = self.snapshot
        p = patch.object(catalog, 'get_active_sources', side_effect=lambda: self.current_snapshot)
        p.start(); self.addCleanup(p.stop)
        self.fixture = sqlite3.connect(':memory:', check_same_thread=False)
        self.lock = Lock()
        self.addCleanup(self.fixture.close)
        self.fixture.executescript('''ATTACH DATABASE ':memory:' AS dbo;
            CREATE TABLE dbo.Incident (IncidentId TEXT, StateCode INTEGER,
                StatusCode INTEGER, CreatedOn TEXT);
            CREATE TABLE dbo.StringMapBase (StringMapId TEXT, ObjectTypeCode INTEGER,
                AttributeName TEXT, AttributeValue INTEGER, Value TEXT, LangId INTEGER);''')
        self.fixture.executemany('INSERT INTO dbo.Incident VALUES (?,?,?,?)',
            [(str(i), state, reason, '2026-01-02') for i, (state, reason) in
             enumerate([(0,10),(0,10),(1,20),(1,20),(1,21)])])
        # A duplicate label and another language/entity/attribute must not
        # multiply aggregates or overwrite the Persian mapping.
        self.fixture.executemany('INSERT INTO dbo.StringMapBase VALUES (?,?,?,?,?,?)', [
            ('m1',112,'statecode',0,'فعال',1065),
            ('m2',112,'statecode',1,'حل‌شدهٔ مصنوعی',1065),
            ('m3',112,'statecode',0,'فعال',1065),
            ('m4',112,'statecode',0,'Active',1033),
            ('m5',3,'statecode',0,'برچسب موجودیت دیگر',1065),
            ('m6',112,'statuscode',10,'دلیل مصنوعی الف',1065),
            ('m7',112,'statuscode',20,'دلیل مصنوعی ب',1065)])

    def execute(self, sql, params=None, max_rows=None, timeout=None):
        with self.lock:
            self.calls.append((sql, list(params or []), max_rows, timeout))
            if self.failure:
                raise self.failure
            if getattr(self, 'payload_override', None) is not None and 'StringMapBase' not in sql:
                return {'columns': [], 'rows': self.payload_override, 'truncated': False}
            tree = sqlglot.parse_one(sql, read='tsql')
            cursor = self.fixture.execute(tree.sql(dialect='sqlite'), params or [])
            columns = [c[0] for c in cursor.description]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
            if getattr(self, 'wrong_total', False) and not tree.args.get('group') and 'StringMapBase' not in sql:
                rows = [{'total_count': 99}]
            return {'columns': columns, 'rows': rows, 'truncated': False}

    def assert_no_model(self):
        self.provider.assert_not_called()
        self.agent.answer.assert_not_called()

    def change_incident(self, **updates):
        sources = {k: dict(v) for k,v in self.snapshot.sources.items()}
        sources['incident'].update(updates)
        self.current_snapshot = replace(self.snapshot, sources=sources)

    def test_natural_status_summary_normal_and_sse(self):
        for stream in (False, True):
            for question in ('وضعیت تیکت‌ها چطوره؟', 'تعداد تیکت‌ها به تفکیک وضعیت',
                             'تعداد تیکتها بر اساس وضعیت کلی را بگو', 'وضعیت کلی اینسیدنت ها را نمایش بده'):
                with self.subTest(stream=stream, question=question):
                    self.calls.clear()
                    result, text, terminal = self.ask(stream, question)
                    self.assertEqual(result['meta']['status'], 'done', result)
                    self.assertEqual(result['meta']['template_id'], 'INCIDENT_STATUS_SUMMARY_SQL')
                    self.assertEqual(result['table']['rows'], [
                        {'وضعیت':'فعال','کد وضعیت':0,'تعداد تیکت':2},
                        {'وضعیت':'حل‌شدهٔ مصنوعی','کد وضعیت':1,'تعداد تیکت':3}])
                    self.assertIn('بر اساس وضعیت کلی تیکت‌ها', text)
                    self.assertEqual(result['meta']['total_count'], 5)
                    self.assertTrue(result['meta']['group_sum_verified'])
                    self.assertEqual(result['meta']['data_reads'], 3)
                    self.assertEqual(len(self.calls), 3)
                    self.assertEqual(self.calls[0][1], [112,'statecode',1065])
                    self.assertIn('GROUP BY [StateCode]', self.calls[1][0])
                    self.assertNotIn('JOIN', self.calls[1][0])
                    self.assertTrue(all(c[3] == self.settings.sql_agent_timeout for c in self.calls))
                    if terminal: self.assertEqual(terminal['status'], 'done')
        self.assert_no_model()

    def test_active_is_bound_from_metadata_not_assumed_code(self):
        self.fixture.execute('UPDATE dbo.StringMapBase SET AttributeValue=7 WHERE AttributeName="statecode" AND AttributeValue=0')
        self.fixture.execute('UPDATE dbo.Incident SET StateCode=7 WHERE StateCode=0')
        for stream in (False, True):
            self.calls.clear()
            result, text, terminal = self.ask(stream, 'چند تیکت فعال داریم؟')
            self.assertEqual(result['meta']['status'], 'done', result)
            self.assertEqual(result['table']['rows'], [{'total_count':2}])
            self.assertEqual(result['meta']['active_status_code'], 7)
            self.assertIn('تیکت‌های فعال', text)
            self.assertEqual(self.calls[-1][1], [7])
            self.assertIn('[StateCode] = ?', self.calls[-1][0])
            self.assertEqual(result['meta']['data_reads'], 2)
            if terminal: self.assertEqual(terminal['status'], 'done')
        self.assert_no_model()

    def test_owner_open_definition_uses_numeric_state_without_label_join(self):
        for stream in (False, True):
            for question in ('چند تیکت باز داریم؟', 'تعداد تیکت‌های باز',
                             'شمارش تیکت های باز را بگو'):
                with self.subTest(stream=stream, question=question):
                    self.calls.clear()
                    result, text, terminal = self.ask(stream, question)
                    self.assertEqual(result['meta']['status'], 'done')
                    self.assertTrue(result['meta']['query_executed'])
                    self.assertEqual(result['table']['rows'],[{'total_count':2}])
                    self.assertEqual(len(self.calls),1)
                    self.assertEqual(self.calls[0][1],[0])
                    self.assertIn('[StateCode] = ?',self.calls[0][0])
                    self.assertNotIn('JOIN',self.calls[0][0])
                    self.assertNotIn('StringMap',self.calls[0][0])
                    if terminal:
                        self.assertEqual(terminal['status'], 'done')
                        self.assertFalse(terminal.get('cancelled'))
        self.assert_no_model()

    def test_open_template_does_not_discard_other_conditions(self):
        router = get_question_router()
        for question in ('تعداد تیکت های باز مشتری آلفا', 'چند تیکت باز این هفته داریم؟',
                         'تعداد تیکت های باز من', 'تعداد تیکت های باز و فعال',
                         'تعداد تیکت های باز به تفکیک مالک'):
            with self.subTest(question=question):
                self.assertIsNone(router._match_incident_status(question))

    def test_explicit_reason_uses_statuscode_and_preserves_missing_label(self):
        for stream in (False, True):
            self.calls.clear()
            result, text, terminal = self.ask(stream, 'تعداد تیکت‌ها به تفکیک دلیل وضعیت')
            self.assertEqual(result['meta']['status'], 'done', result)
            self.assertEqual(result['meta']['status_column'], 'StatusCode')
            self.assertEqual(self.calls[0][1], [112,'statuscode',1065])
            self.assertIn('GROUP BY [StatusCode]', self.calls[1][0])
            self.assertEqual([r['تعداد تیکت'] for r in result['table']['rows']], [2,2,1])
            self.assertEqual(result['meta']['unmapped_groups'], 1)
            self.assertIn('دلیل و جزئیات وضعیت', text)
            self.assertIn('حذف نشده', text)
            if terminal: self.assertEqual(terminal['status'], 'done')
        self.assert_no_model()

    def test_missing_default_meaning_clarifies_before_executor_normal_sse(self):
        semantics = dict(self.snapshot.sources['incident']['crm_semantics'])
        semantics.pop('grouping_columns', None)
        self.change_incident(crm_semantics=semantics)
        for stream in (False, True):
            result, text, terminal = self.ask(stream, 'تعداد تیکت‌ها به تفکیک وضعیت')
            self.assertEqual(result['meta']['status'], 'clarify')
            self.assertIn('وضعیت کلی', text)
            self.assertNotIn('StateCode', text)
            self.assertNotIn('StatusCode', text)
            if terminal: self.assertEqual(terminal['status'], 'clarify')
        self.assertEqual(self.calls, [])
        self.assert_no_model()

    def test_unknown_language_stops_before_metadata_or_count(self):
        self.change_incident(option_values={})
        for stream in (False, True):
            result, _, terminal = self.ask(stream, 'وضعیت تیکت‌ها چطوره؟')
            self.assertEqual(result['meta']['status'], 'clarify')
            if terminal: self.assertEqual(terminal['status'], 'clarify')
        self.assertEqual(self.calls, [])
        self.assert_no_model()

    def test_reason_cannot_become_an_implicit_default(self):
        semantics = dict(self.snapshot.sources['incident']['crm_semantics'])
        semantics['grouping_columns'] = {'وضعیت':'StatusCode'}
        self.change_incident(crm_semantics=semantics)
        for stream in (False, True):
            result, _, terminal = self.ask(stream, 'وضعیت تیکت‌ها چطوره؟')
            self.assertEqual(result['meta']['status'], 'clarify')
            if terminal: self.assertEqual(terminal['status'], 'clarify')
        self.assertEqual(self.calls, [])
        self.assert_no_model()

    def test_missing_active_mapping_or_conflict_does_not_guess(self):
        for mode in ('absent', 'conflict', 'multiple_codes'):
            with self.subTest(mode=mode):
                if mode == 'absent':
                    self.fixture.execute('DELETE FROM dbo.StringMapBase WHERE AttributeName="statecode"')
                else:
                    self.fixture.execute('INSERT INTO dbo.StringMapBase VALUES (?,?,?,?,?,?)',
                        ('conflict',112,'statecode',0 if mode=='conflict' else 1,'فعال' if mode=='multiple_codes' else 'متعارض',1065))
                    if mode == 'conflict':
                        self.fixture.execute('INSERT INTO dbo.StringMapBase VALUES (?,?,?,?,?,?)', ('active',112,'statecode',0,'فعال',1065))
                    else:
                        self.fixture.execute('INSERT INTO dbo.StringMapBase VALUES (?,?,?,?,?,?)', ('active',112,'statecode',0,'فعال',1065))
                self.calls.clear()
                for stream in (False, True):
                    result, text, terminal = self.ask(stream, 'تعداد تیکت‌های فعال')
                    self.assertEqual(result['meta']['status'], 'clarify')
                    self.assertFalse(result['meta']['query_executed'])
                    self.assertNotIn('تعداد تیکت: 0', text)
                    if terminal: self.assertEqual(terminal['status'], 'clarify')
                self.assertTrue(all('StringMapBase' in c[0] for c in self.calls))
                self.fixture.execute('DELETE FROM dbo.StringMapBase WHERE AttributeName="statecode"')
        self.assert_no_model()

    def test_unmapped_and_conflicting_groups_are_not_removed(self):
        self.fixture.execute('INSERT INTO dbo.Incident VALUES (?,?,?,?)', ('unknown',8,80,'2026-01-02'))
        self.fixture.execute('INSERT INTO dbo.StringMapBase VALUES (?,?,?,?,?,?)', ('conflict',112,'statecode',0,'متعارض',1065))
        for stream in (False, True):
            result, text, _ = self.ask(stream, 'وضعیت تیکت‌ها چطوره؟')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(result['meta']['total_count'], 6)
            self.assertEqual([r['تعداد تیکت'] for r in result['table']['rows']], [2,3,1])
            self.assertEqual(result['meta']['unmapped_groups'], 2)
            self.assertIn('حذف نشده', text)
        self.assert_no_model()

    def test_true_empty_and_active_zero_are_valid(self):
        self.fixture.execute('DELETE FROM dbo.Incident')
        for stream in (False, True):
            result, text, terminal = self.ask(stream, 'تعداد تیکت‌ها به تفکیک وضعیت')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(result['meta']['total_count'], 0)
            self.assertEqual(result['table']['rows'], [])
            if terminal: self.assertEqual(terminal['status'], 'done')
            result, _, _ = self.ask(stream, 'چند تیکت فعال داریم؟')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(result['table']['rows'], [{'total_count':0}])
        self.assert_no_model()

    def test_metadata_truncation_is_failure_not_missing_labels(self):
        self.settings.sql_agent_max_rows = 2
        for stream in (False, True):
            result, text, terminal = self.ask(stream, 'وضعیت تیکت‌ها چطوره؟')
            self.assertEqual(result['meta']['status'], 'execution_failed')
            self.assertNotIn('تعداد تیکت: 0', text)
            self.assertFalse(result['meta']['query_executed'])
            if terminal: self.assertEqual(terminal['status'], 'execution_failed')
        self.assertTrue(all('StringMapBase' in c[0] for c in self.calls))
        self.assert_no_model()

    def test_group_sum_mismatch_is_not_success(self):
        self.wrong_total = True
        for stream in (False, True):
            result, text, terminal = self.ask(stream, 'وضعیت تیکت‌ها چطوره؟')
            self.assertEqual(result['meta']['status'], 'execution_failed')
            self.assertFalse((result.get('table') or {}).get('rows'))
            self.assertNotIn('تطبیق دارد', text)
            if terminal: self.assertEqual(terminal['status'], 'execution_failed')
        self.assert_no_model()

    def test_permission_and_timeout_are_not_zero_or_success(self):
        for error in (PermissionError('SENSITIVE_SENTINEL'), TimeoutError('SENSITIVE_SENTINEL')):
            self.failure = error
            for stream in (False, True):
                result, text, terminal = self.ask(stream, 'چند تیکت فعال داریم؟')
                self.assertEqual(result['meta']['status'], 'execution_failed')
                self.assertNotIn('SENSITIVE_SENTINEL', text)
                self.assertNotIn('تعداد تیکت: 0', text)
                self.assertEqual(self.service._sessions.get(result['session_id']), [])
                if terminal: self.assertEqual(terminal['status'], 'execution_failed')
        self.assert_no_model()

    def test_malformed_active_count_is_not_success(self):
        for payload in ([], [{}], [{'total_count':None}], [{'total_count':True}], [{'total_count':-1}]):
            self.payload_override = payload
            for stream in (False, True):
                result, text, terminal = self.ask(stream, 'چند تیکت فعال داریم؟')
                self.assertEqual(result['meta']['status'], 'execution_failed')
                self.assertNotIn('تعداد تیکت: 0', text)
                if terminal: self.assertEqual(terminal['status'], 'execution_failed')
        self.assert_no_model()

    def test_extras_names_dates_lists_and_open_are_not_simplified(self):
        router = get_question_router()
        for question in ('چند تیکت باز داریم؟', 'تعداد تیکت‌های فعال مشتری نمونه',
                         'وضعیت تیکت‌های من', 'تعداد تیکت‌ها به تفکیک وضعیت این هفته',
                         'تعداد تیکت‌ها به تفکیک وضعیت و مالک', '۵ تیکت فعال را نشان بده',
                         'تعداد تیکت فعال به تفکیک وضعیت', 'وضعیتش چیست؟',
                         'تعداد و آخرین تیکت', 'تعداد تیکت‌ها به تفکیک ۲ وضعیت',
                         'تعداد تیکت‌های با وضعیت ۰'):
            with self.subTest(question=question):
                decision = router.classify(question, allow_data_lookup=False)
                match = router.match_prepared(question, decision, status_templates=True)
                self.assertNotIn((match or {}).get('method'), ('incident_status_summary','count_active_incidents'))
        self.assert_no_model()

    def test_date_panel_guard_is_not_bypassed(self):
        for stream in (False, True):
            payload = {'question':'وضعیت تیکت‌ها چطوره؟', 'provider_mode':'local',
                       'model':'ModelA:1','date_filter':'7d'}
            response = self.client.post('/api/chat/stream' if stream else '/api/chat', json=payload)
            self.assertIn('date_configuration_unverified', response.text)
        self.assertEqual(self.calls, [])
        self.assert_no_model()

    def test_concurrent_requests_keep_ids_results_and_snapshots_separate(self):
        for stream in (False, True):
            with ThreadPoolExecutor(max_workers=2) as pool:
                a = pool.submit(self.ask, stream, 'چند تیکت فعال داریم؟', 'active-fixture')
                b = pool.submit(self.ask, stream, 'وضعیت تیکت‌ها چطوره؟', 'groups-fixture')
                active, grouped = a.result(timeout=15), b.result(timeout=15)
            self.assertEqual(active[0]['meta']['request_id'], 'active-fixture')
            self.assertEqual(active[0]['table']['rows'], [{'total_count':2}])
            self.assertEqual(grouped[0]['meta']['request_id'], 'groups-fixture')
            self.assertEqual(grouped[0]['meta']['total_count'], 5)
            self.assertNotEqual(active[0]['session_id'], grouped[0]['session_id'])
            self.assertTrue(all(r[0]['meta']['llm_calls']==0 for r in (active,grouped)))
        self.assert_no_model()


if __name__ == '__main__':
    unittest.main(verbosity=2)
