"""Offline real chat/router/validator/executor, synthetic approved relationships.

Production catalog edges remain disabled. Only driver rows and provider output
are fixtures; personal SQL grants are checked by the real catalog access gate.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_incident_count_chat_acceptance as total_contract
import json
import sqlite3
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID
import sqlglot
from app.sql_agent import catalog
from app.sql_agent.executor import CatalogIncidentSqlService

NAME = 'نمونه الف'
ACCOUNT = str(UUID(int=101))
CONTACT = str(UUID(int=201))


class CustomerCountContract(unittest.TestCase):
    ask = total_contract.CountChatAcceptance.ask

    def setUp(self):
        total_contract.CountChatAcceptance.setUp(self)
        original = catalog.get_active_sources()
        edges = [dict(r, pilot_enabled=True) for r in catalog.load_catalog()['relationships']
                 if r['name'] in ('incident_customer_account', 'incident_customer_contact')]
        self.snapshot = replace(original, relationships=tuple(edges))
        self.current_snapshot = self.snapshot
        p = patch.object(catalog, 'get_active_sources', side_effect=lambda: self.current_snapshot)
        p.start(); self.addCleanup(p.stop)
        self.db_fixture = sqlite3.connect(':memory:', check_same_thread=False)
        self.addCleanup(self.db_fixture.close)
        self.db_fixture.executescript('''ATTACH DATABASE ':memory:' AS dbo;
            CREATE TABLE dbo.Account (AccountId TEXT, Name TEXT);
            CREATE TABLE dbo.Contact (ContactId TEXT, FullName TEXT);
            CREATE TABLE dbo.Incident (IncidentId TEXT, CustomerId TEXT,
                CustomerIdType INTEGER, CustomerIdName TEXT);''')
        self.db_fixture.executemany('INSERT INTO dbo.Account VALUES (?,?)',
            [(ACCOUNT, NAME), (str(UUID(int=103)), 'نمونه صفر')])
        self.db_fixture.execute('INSERT INTO dbo.Contact VALUES (?,?)', (CONTACT, 'نمونه ب'))
        for i in range(10):
            cid, kind = (ACCOUNT, 1) if i < 7 else (CONTACT, 2)
            self.db_fixture.execute('INSERT INTO dbo.Incident VALUES (?,?,?,?)',
                (str(UUID(int=1000+i)), cid, kind, 'نام نمایشی مشترک'))
        # A row with a different discriminator must not inflate the account count.
        self.db_fixture.execute('INSERT INTO dbo.Incident VALUES (?,?,?,?)',
            (str(UUID(int=2000)), ACCOUNT, 2, 'نام نمایشی مشترک'))

    def execute(self, sql, params=None, max_rows=None, timeout=None):
        self.calls.append((sql, list(params or []), max_rows, timeout))
        if self.failure and (not getattr(self,'fail_count_only',False) or 'COUNT_BIG' in sql):
            raise self.failure
        if 'COUNT_BIG' in sql and hasattr(self,'count_payload'):
            return {'columns':['total_count'], 'rows':self.count_payload, 'truncated':False}
        cursor = self.db_fixture.execute(sqlglot.parse_one(sql, read='tsql').sql(dialect='sqlite'), params or [])
        columns = [c[0] for c in cursor.description]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        return {'columns': columns, 'rows': rows, 'truncated': False}

    def assert_no_model(self):
        self.provider.assert_not_called()
        self.agent.answer.assert_not_called()

    def test_unique_customer_count_is_bound_and_keeps_customer_type(self):
        for stream in (False, True):
            self.calls.clear()
            result, text, terminal = self.ask(stream, 'تعداد تیکت‌های مشتری '+NAME)
            self.assertEqual(result['meta']['template_id'], 'INCIDENT_CUSTOMER_COUNT_SQL')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(result['meta']['resolution'], 'unique')
            self.assertEqual(result['table']['rows'], [{'total_count': 7}])
            self.assertIn('7', text)
            self.assertEqual(len(self.calls), 3)
            sql, params, _, timeout = self.calls[-1]
            self.assertIn('COUNT_BIG([IncidentId]) AS [total_count]', sql)
            self.assertIn('[CustomerId] = ? AND [CustomerIdType] = ?', sql)
            self.assertEqual(params, [ACCOUNT, 1])
            self.assertNotIn('CustomerIdName', sql)
            self.assertTrue(all(NAME not in call[0] for call in self.calls))
            self.assertEqual(timeout, self.settings.sql_agent_timeout)
            if terminal: self.assertEqual(terminal['status'], 'done')
        self.assert_no_model()

    def test_unique_customer_with_no_tickets_is_valid_zero(self):
        for stream in (False, True):
            result, text, terminal = self.ask(stream, 'تعداد تیکت‌های مشتری نمونه صفر')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(result['table']['rows'], [{'total_count': 0}])
            self.assertIn('0', text)
            if terminal: self.assertEqual(terminal['status'], 'done')
        self.assert_no_model()

    def test_production_relationships_block_before_any_lookup(self):
        self.current_snapshot = replace(self.snapshot, relationships=())
        for stream in (False, True):
            result, _, terminal = self.ask(stream, 'تعداد تیکت‌های مشتری '+NAME)
            self.assertEqual(result['meta']['status'], 'unsupported')
            self.assertEqual(result['meta']['reason'], 'customer_relationship_unverified')
            self.assertFalse(result['meta']['query_executed'])
            if terminal: self.assertEqual(terminal['status'], 'unsupported')
        self.assertEqual(self.calls, [])
        self.assert_no_model()

    def test_bare_names_and_honorifics_clarify_role_without_sql(self):
        for stream in (False, True):
            for question in ('تعداد تیکت‌های '+NAME, 'تعداد تیکت‌های خانم نمونه',
                             'شمارش تیکت‌های '+NAME,
                             'تعداد تیکت‌های نام نمونه آزمایشی بیشتر طولانی'):
                result, text, _ = self.ask(stream, question)
                self.assertEqual(result['meta']['status'], 'clarify')
                self.assertEqual(result['meta']['reason'], 'role_ambiguous')
                self.assertIn('مشتری', text)
                self.assertIn('مالک', text)
        self.assertEqual(self.calls, [])
        self.assert_no_model()

    def test_explicit_owner_or_my_scope_never_becomes_customer_or_total(self):
        for stream in (False, True):
            for question in ('تعداد تیکت‌های مالک نمونه', 'تعداد تیکت‌های من'):
                result, _, _ = self.ask(stream, question)
                self.assertEqual(result['meta']['status'], 'unsupported')
                self.assertEqual(result['meta']['reason'], 'identity_scope_unverified' if question.endswith('من') else 'relationship_unsupported')
                self.assertFalse(result['meta']['query_executed'])
        self.assertEqual(self.calls, [])
        self.assert_no_model()

    def test_extra_customer_filter_is_not_dropped(self):
        for stream in (False, True):
            result, _, _ = self.ask(stream, 'تعداد تیکت‌های مشتری '+NAME+' با اولویت بالا')
            self.assertEqual(result['meta']['reason'], 'relationship_unsupported')
            self.assertNotEqual(result['meta']['status'], 'done')
            self.assertFalse(result['meta']['query_executed'])
        self.assertEqual(self.calls, [])
        self.assert_no_model()

    def test_missing_name_and_insufficient_lookup_bound_stop_without_sql(self):
        for stream in (False, True):
            result, _, _ = self.ask(stream, 'تعداد تیکت‌های مشتری')
            self.assertNotEqual(result['meta']['status'], 'done')
            self.assertFalse(result['meta']['query_executed'])
            with patch.object(self.settings, 'sql_agent_max_rows', 1):
                result, _, _ = self.ask(stream, 'تعداد تیکت‌های مشتری '+NAME)
            self.assertEqual(result['meta']['reason'], 'customer_resolution_limit_unverified')
        self.assertEqual(self.calls, [])
        self.assert_no_model()

    def test_nullable_count_id_is_not_assumed_safe(self):
        sources = {key: dict(spec) for key,spec in self.snapshot.sources.items()}
        metadata = {key: dict(spec) for key,spec in sources['incident']['column_metadata'].items()}
        metadata['IncidentId']['is_nullable'] = True
        sources['incident']['column_metadata'] = metadata
        self.current_snapshot = replace(self.snapshot, sources=sources)
        for stream in (False, True):
            result, _, terminal = self.ask(stream, 'تعداد تیکت‌های مشتری '+NAME)
            self.assertEqual(result['meta']['status'], 'validation_rejected')
            self.assertFalse(result['meta']['query_executed'])
            if terminal: self.assertEqual(terminal['status'], 'validation_rejected')
        self.assertEqual(self.calls, [])

    def test_duplicate_and_missing_names_are_not_counts_or_zero(self):
        for duplicate in (False, True):
            if duplicate:
                self.db_fixture.execute('INSERT INTO dbo.Contact VALUES (?,?)', (str(UUID(int=202)), NAME))
            name = NAME if duplicate else 'نمونه ناموجود'
            for stream in (False, True):
                self.calls.clear()
                result, text, terminal = self.ask(stream, 'تعداد تیکت‌های مشتری '+name)
                expected = 'customer_ambiguous' if duplicate else 'customer_not_found'
                self.assertEqual(result['meta']['reason'], expected)
                self.assertEqual(result['meta']['status'], 'clarify')
                self.assertFalse(result['meta']['query_executed'])
                self.assertEqual(len(self.calls), 2)
                self.assertFalse(any('COUNT' in call[0] for call in self.calls))
                self.assertNotIn('تعداد تیکت: 0', text)
                if terminal: self.assertEqual(terminal['status'], 'clarify')
        self.assert_no_model()

    def test_lookup_input_is_bound_even_when_it_contains_sql_punctuation(self):
        approved = replace(self.snapshot, access_grant=self.principal.sql_grant)
        service = CatalogIncidentSqlService(self.settings, approved, self.executor, 'synthetic_bind')
        value = "SYNTHETIC' OR 1=1--"
        count, details = service.count_customer_incidents(value)
        self.assertIsNone(count)
        self.assertEqual(details['resolution'], 'customer_not_found')
        self.assertEqual(len(self.calls), 2)
        for sql, params, *_ in self.calls:
            self.assertNotIn(value, sql)
            self.assertIn(value, params)

    def test_db_failures_normal_and_sse_are_not_successful_zero(self):
        for error in (PermissionError('PRIVATE_DB_ERROR'), TimeoutError('PRIVATE_DB_TIMEOUT')):
            self.failure = error
            for count_stage in (False,True):
                self.fail_count_only = count_stage
                for stream in (False, True):
                    self.calls.clear()
                    result, text, terminal = self.ask(stream, 'تعداد تیکت‌های مشتری '+NAME)
                    self.assertEqual(result['meta']['status'], 'execution_failed')
                    self.assertFalse(result['meta']['query_executed'])
                    self.assertEqual(len(self.calls), 3 if count_stage else 1)
                    self.assertNotIn('PRIVATE_DB', text)
                    self.assertNotIn('تعداد تیکت: 0', text)
                    self.assertEqual(self.service._sessions.get(result['session_id']), [])
                    if terminal: self.assertEqual(terminal['status'], 'execution_failed')
        self.assert_no_model()

    def test_malformed_customer_count_never_becomes_successful_zero(self):
        for payload in ([],[{}],[{'total_count':None}],[{'total_count':True}],
                        [{'total_count':-1}],[{'total_count':'7'}],
                        [{'total_count':1.5}],[{'total_count':7},{'total_count':8}]):
            self.count_payload = payload
            for stream in (False,True):
                result, text, terminal = self.ask(stream, 'تعداد تیکت‌های مشتری '+NAME)
                self.assertEqual(result['meta']['status'], 'execution_failed')
                self.assertFalse(result['meta']['query_executed'])
                self.assertNotIn('تعداد تیکت: 0', text)
                self.assertEqual(self.service._sessions.get(result['session_id']), [])
                if terminal: self.assertEqual(terminal['status'], 'execution_failed')
        self.assert_no_model()


class GeneratedCountContract(unittest.TestCase):
    ask = total_contract.CountChatAcceptance.ask
    execute = total_contract.CountChatAcceptance.execute

    def setUp(self):
        total_contract.CountChatAcceptance.setUp(self)
        self.provider.side_effect = None
        self.synthetic = SimpleNamespace(name='local', model='ModelA:1', generate=Mock())
        self.provider.return_value = self.synthetic
        # Explicit synthetic deployment meaning; production has no such binding.
        original = catalog.get_active_sources()
        sources = {key: dict(spec) for key, spec in original.sources.items()}
        sources['incident']['crm_semantics'] = dict(
            sources['incident'].get('crm_semantics', {}), grouping_columns={'وضعیت': 'StatusCode'})
        fixture_snapshot = replace(original, sources=sources)
        p = patch.object(catalog, 'get_active_sources', return_value=fixture_snapshot)
        p.start(); self.addCleanup(p.stop)
        p = patch('app.sql_agent.agent.write_run_log')
        p.start(); self.addCleanup(p.stop)

    def test_count_list_and_unapproved_join_reject_before_executor_with_safe_code(self):
        cases = [
            ('SELECT TOP 5 Title FROM dbo.Incident', 'COUNT_PROJECTION_REQUIRED'),
            ('SELECT COUNT(*) OVER() AS n, Title FROM dbo.Incident', 'COUNT_PROJECTION_REQUIRED'),
            ('SELECT COUNT(PRIVATE_COLUMN_SENTINEL) FROM dbo.Incident', 'COLUMN_NOT_ALLOWED'),
            ('SELECT COUNT(*) AS n FROM dbo.Incident i JOIN dbo.Contact c ON i.CustomerId=c.ContactId',
             'MULTI_SOURCE_NOT_APPROVED')]
        for stream in (False, True):
            for sql, code in cases:
                self.calls.clear()
                self.synthetic.generate.reset_mock()
                self.synthetic.generate.return_value = SimpleNamespace(content=json.dumps({
                    'intent': 'DATA', 'answer_type': 'list', 'sql': [sql], 'clarify': None}), usage={})
                with self.assertLogs('app.sql_agent.trace', level='INFO') as captured:
                    result, text, terminal = self.ask(stream, 'تعداد تیکت‌ها به تفکیک وضعیت')
                self.assertEqual(result['meta']['status'], 'validation_rejected')
                self.assertFalse(result['meta']['query_executed'])
                self.assertEqual(self.calls, [])
                self.synthetic.generate.assert_called_once()
                rejected = [json.loads(r.getMessage().split('[CRM_TRACE] ', 1)[1])
                    for r in captured.records if '"event": "sql_validation_rejected"' in r.getMessage()]
                self.assertEqual(len(rejected), 1)
                self.assertEqual(rejected[0]['rule_code'], code)
                self.assertEqual(rejected[0]['request_id'], result['meta']['request_id'])
                self.assertEqual(set(rejected[0]), {'event','request_id','phase','rule_code'})
                self.assertNotIn('PRIVATE_COLUMN_SENTINEL', '\n'.join(captured.output))
                if terminal: self.assertEqual(terminal['status'], 'validation_rejected')

    def test_valid_generated_count_still_succeeds(self):
        self.rows = [{'total_count': 7}]
        self.synthetic.generate.return_value = SimpleNamespace(content=json.dumps({
            'intent':'DATA', 'answer_type':'count',
            'sql':['SELECT COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident'], 'clarify':None}), usage={})
        for stream in (False, True):
            self.calls.clear()
            result, _, terminal = self.ask(stream, 'تیکت‌ها را بشمار')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(result['table']['rows'], [{'total_count': 7}])
            if terminal: self.assertEqual(terminal['status'], 'done')

    def test_list_in_repair_never_reaches_executor(self):
        def response(sql):
            return SimpleNamespace(content=json.dumps({'intent':'DATA','answer_type':'count',
                'sql':[sql],'clarify':None}), usage={})
        for stream in (False, True):
            self.calls.clear()
            self.synthetic.generate.reset_mock()
            self.synthetic.generate.side_effect = [
                response('SELECT COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident'),
                response('SELECT TOP 5 Title FROM dbo.Incident')]
            self.failure = TimeoutError('PRIVATE_DB_TIMEOUT')
            with self.assertLogs('app.sql_agent.trace',level='INFO') as captured:
                result, text, terminal = self.ask(stream, 'تیکت‌ها را بشمار')
            self.assertEqual(result['meta']['status'], 'validation_rejected')
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(self.synthetic.generate.call_count, 2)
            self.assertNotIn('PRIVATE_DB_TIMEOUT', text)
            self.assertTrue(any('COUNT_PROJECTION_REQUIRED' in r.getMessage() for r in captured.records))
            if terminal: self.assertEqual(terminal['status'], 'validation_rejected')

    def test_combined_count_latest_cannot_omit_the_count(self):
        self.synthetic.generate.return_value = SimpleNamespace(content=json.dumps({
            'intent':'DATA', 'answer_type':'list',
            'sql':['SELECT TOP 1 TicketNumber FROM dbo.Incident ORDER BY CreatedOn DESC'],
            'clarify':None}), usage={})
        for stream in (False,True):
            result, _, terminal = self.ask(stream, 'تعداد و آخرین تیکت را بگو')
            self.assertEqual(result['meta']['status'], 'validation_rejected')
            self.assertEqual(self.calls, [])
            if terminal: self.assertEqual(terminal['status'], 'validation_rejected')


if __name__ == '__main__': unittest.main(verbosity=2)
