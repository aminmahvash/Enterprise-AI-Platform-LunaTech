"""Agent-level integration: real prompt/parser/formatter; no claim of chat routing."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_sql_agent_chat_contract as chat_tests  # installs isolation first
ROOT = chat_tests.ROOT
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import json
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from app.providers.base import ModelResponse
from app.sql_agent import agent as module, catalog
from app.sql_agent.executor import ExecutionResult


def response(sql):
    return json.dumps({'intent': 'DATA', 'answer_type': 'single_value',
                       'answer_fields': ['value'], 'sql': [sql], 'clarify': None})


class MockPath(unittest.TestCase):
    def test_personal_approval_expiring_during_generation_never_executes(self):
        from dataclasses import replace
        from datetime import datetime,timedelta,timezone
        current=datetime.now(timezone.utc)
        snapshot=catalog.get_active_sources()
        grant=catalog.PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,
            tuple((f"{s['schema']}.{s['physical_name']}",tuple(s['columns'])) for s in snapshot.sources.values()),
            current+timedelta(seconds=1))
        snapshot=replace(snapshot,access_grant=grant)
        agent,provider,executor=self.make([response('SELECT COUNT(*) AS n FROM Account')],[])
        with patch.object(catalog,'require_pilot_data_access',chat_tests.REAL_DATA_ACCESS_GATE),patch.object(catalog,'datetime') as clock:
            clock.now.side_effect=[current,current+timedelta(seconds=2)]
            result=agent.answer('تعداد مشتریان',snapshot=snapshot)
        self.assertEqual(result['meta']['status'],'pipeline_failed')
        executor.execute.assert_not_called()

    def test_nested_sql_objects_are_format_failure_and_retry_uses_real_validator(self):
        invalid=json.dumps({'intent':'DATA','sql':[{'sql':'SELECT Name FROM Account'}]})
        good=response('SELECT COUNT(*) AS n FROM Account')
        result=ExecutionResult(True,['n'],[{'n':1}],False,'',1)
        agent,provider,executor=self.make([invalid,good],[result])
        payload=agent.answer('تعداد مشتریان',model_override='explicit')
        self.assertEqual(payload['meta']['status'],'done')
        self.assertEqual(provider.generate.call_count,2)
        self.assertEqual(executor.execute.call_count,1)
        self.assertIn('COUNT(*)',executor.execute.call_args.args[0])
        self.assertEqual(agent._router.get_selected_provider.call_args.kwargs['model_override'],'explicit')
        agent,provider,executor=self.make([invalid,invalid],[])
        self.assertEqual(agent.answer('تعداد مشتریان')['meta']['status'],'generation_failed')
        executor.execute.assert_not_called()

    def setUp(self):
        p = patch.object(catalog, 'require_pilot_data_access', return_value=None)
        p.start(); self.addCleanup(p.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'selection.json'
        for target, value in [(catalog, self.path)]:
            p = patch.object(target, '_CONFIG_PATH', value)
            p.start(); self.addCleanup(p.stop)
        for name, value in [('provider_call', lambda *a, **k: nullcontext()), ('write_run_log', Mock())]:
            p = patch.object(module, name, value)
            p.start(); self.addCleanup(p.stop)

    def make(self, contents, results):
        provider = Mock(name='synthetic_provider', model='synthetic')
        provider.generate.side_effect = [ModelResponse(content=c, provider='fake') for c in contents]
        router = Mock()
        router.get_selected_provider.return_value = provider
        executor = Mock()
        executor.execute.side_effect = results
        settings = SimpleNamespace(sql_agent_enabled=True, sql_agent_provider_mode='auto',
            sql_agent_sql_max_tokens=400, sql_agent_repair_max_tokens=400,
            sql_agent_timeout=15, sql_agent_max_rows=200, sql_agent_max_queries=3,
            sql_agent_max_sql_length=4000, sql_agent_max_sql_executions=2)
        return module.SqlAgent(settings=settings, router=router, executor=executor), provider, executor

    def ok(self, value):
        return ExecutionResult(True, ['value'], [] if value == 'EMPTY' else [{'value': value}], False, '', 1)

    def select(self, source):
        self.path.write_text(json.dumps({'sources': {source: {'enabled': True, 'columns': None}}}), encoding='utf-8')

    def test_domains_empty_zero_null_and_errors(self):
        for sql in ['SELECT Name FROM Account', 'SELECT FullName FROM Contact',
            'SELECT Subject FROM LeadBase', 'SELECT EstimatedValue FROM OpportunityBase',
            'SELECT i.Title FROM Incident i JOIN SystemUser u ON i.OwnerId=u.SystemUserId',
            'SELECT a.Subject FROM ActivityPointerBase a JOIN Incident i ON a.RegardingObjectId=i.IncidentId WHERE a.RegardingObjectTypeCode=112']:
            for value in [7, 0, None, 'EMPTY']:
                with self.subTest(sql=sql, value=value):
                    agent, provider, executor = self.make([response(sql)], [self.ok(value)])
                    # These JOIN cases check parser mechanics with synthetic
                    # relation approvals, not this installation's CRM metadata.
                    with patch.object(module, 'get_active_sources', return_value=self.synthetic_snapshot()):
                        payload = agent.answer('پرسش مصنوعی')
                    self.assertEqual(payload['meta']['status'], 'done')
                    self.assertEqual(payload['meta']['row_count'], 0 if value == 'EMPTY' else 1)
                    executor.execute.assert_called_once()
        agent, _, executor = self.make([response('DELETE FROM Account')], [])
        self.assertEqual(agent.answer('پرسش')['meta']['status'], 'validation_rejected')
        executor.execute.assert_not_called()
        error = ExecutionResult(False, [], [], False, 'synthetic failure', 1)
        agent, _, executor = self.make([response('SELECT Name FROM Account')]*2, [error, error])
        self.assertEqual(agent.answer('پرسش')['meta']['status'], 'execution_failed')
        self.assertEqual(executor.execute.call_count, 2)

    def test_invalid_exists_never_executes_in_generation_or_repair(self):
        invalid = response('SELECT i.TicketNumber FROM Incident i WHERE EXISTS '
                           '(SELECT 1 FROM Account a WHERE (a.AccountId=i.CustomerId AND i.CustomerIdType=1) OR 1=1)')
        valid = response('SELECT Name FROM Account')
        for generation in [True, False]:
            with self.subTest(generation=generation):
                agent, provider, executor = self.make([invalid] if generation else [valid, invalid],
                    [] if generation else [ExecutionResult(False, [], [], False, 'synthetic', 1)])
                self.assertEqual(agent.answer('پرسش')['meta']['status'], 'validation_rejected')
                self.assertEqual(executor.execute.call_count, 0 if generation else 1)
                if not generation:
                    self.assertNotIn('EXISTS', executor.execute.call_args.args[0])

    def test_wrapper_config_before_lookup(self):
        from app.services.company_360 import Company360Service
        from app.services.incident_sql import IncidentSqlService
        cases = {'broken': '{', 'empty': '{"sources":{}}',
                 'inactive': '{"sources":{"incident":{"enabled":true,"columns":null}}}',
                 'partial': json.dumps({'sources': {'account': {'enabled': True, 'columns': ['AccountId', 'Name']}}}),
                 'missing': None, 'valid': json.dumps({'sources': {
                     name: {'enabled': True, 'columns': None} for name in ['account', 'incident']}})}
        for stream in [False, True]:
            for case, raw in cases.items():
                with self.subTest(stream=stream, case=case):
                    self.path.unlink(missing_ok=True)
                    if raw is not None:
                        self.path.write_text(raw, encoding='utf-8')
                    sql = response('SELECT COUNT(*) AS value FROM Incident')
                    agent, provider, executor = self.make([sql, sql], [
                        ExecutionResult(False, [], [], False, 'synthetic', 1), self.ok(1)])
                    svc = chat_tests.ChatContract().service(None)
                    svc._sql_agent_service = agent
                    svc._settings.sql_default_database = svc._settings.sql_database = ''
                    def lookup_rows(*args, **kwargs):
                        if case == 'valid':
                            self.path.write_text('{"sources":{}}', encoding='utf-8')
                        return [{'account_id': '11111111-1111-1111-1111-111111111111',
                                 'name': 'SYNTHETIC_CUSTOMER', 'telephone': None, 'city': None}]
                    load_sources = catalog.get_active_sources
                    with patch.object(Company360Service, '_read', side_effect=lookup_rows) as lookup, \
                         patch.object(IncidentSqlService, 'extract_entity_candidate', return_value=('customer', 'SYNTHETIC_CUSTOMER')), \
                         patch.object(catalog, 'get_active_sources', wraps=load_sources) as reads, \
                         patch.object(module, 'get_active_sources', wraps=load_sources) as agent_reads:
                        answer, meta = chat_tests.ChatContract().run_wrapper(svc, stream, date_filter=None)
                        print('CONFIG_BOUNDARY', stream, case, lookup.call_count, provider.generate.call_count, executor.execute.call_count, meta['status'])
                        if case in ['missing', 'valid']:
                            self.assertEqual(meta['status'], 'done')
                            lookup.assert_called()
                            self.assertEqual(provider.generate.call_count, 2)
                            self.assertEqual(executor.execute.call_count, 2)
                            self.assertEqual(reads.call_count + agent_reads.call_count, 1)
                        else:
                            lookup.assert_not_called()
                            provider.generate.assert_not_called()
                            executor.execute.assert_not_called()
                            self.assertEqual(meta['status'], 'pipeline_failed')
                            self.assertEqual(svc._sessions.get('test'), [])

    def test_snapshot_repair_and_next_request(self):
        self.select('account')
        error = ExecutionResult(False, [], [], False, 'synthetic', 1)
        sql = response('SELECT Name FROM Account')
        agent, provider, executor = self.make([sql, sql, sql], [error, self.ok(3)])
        replies = iter([sql, sql, sql])
        def generate(*args, **kwargs):
            self.assertIn('SQL=dbo.Account', kwargs['system'])
            self.path.write_text('{"sources":{}}', encoding='utf-8')
            return ModelResponse(content=next(replies), provider='fake')
        provider.generate.side_effect = generate
        with patch.object(module, 'get_active_sources', wraps=catalog.get_active_sources) as reads:
            self.assertEqual(agent.answer('پرسش')['meta']['status'], 'done')
            self.assertEqual(reads.call_count, 1)
        self.assertEqual(provider.generate.call_count, 2)
        provider.generate.reset_mock()
        provider.generate.side_effect = [ModelResponse(content=sql, provider='fake')]
        self.assertEqual(agent.answer('پرسش بعد')['meta']['status'], 'pipeline_failed')
        provider.generate.assert_not_called()
        self.assertEqual(executor.execute.call_count, 2)

    def test_retry_and_config_failure(self):
        agent, provider, executor = self.make(['bad json', response('SELECT Name FROM Account')], [self.ok(1)])
        with patch.object(module, 'get_active_sources', wraps=catalog.get_active_sources) as reads:
            self.assertEqual(agent.answer('پرسش')['meta']['status'], 'done')
            self.assertEqual(reads.call_count, 1)
        self.path.write_text('null', encoding='utf-8')
        agent, provider, executor = self.make([], [])
        self.assertEqual(agent.answer('پرسش')['meta']['status'], 'pipeline_failed')
        provider.generate.assert_not_called(); executor.execute.assert_not_called()
        agent._router.get_selected_provider.assert_not_called()

    def test_existing_range_binding_is_preserved(self):
        self.select('account')
        sql = "SELECT Name FROM Account WHERE CreatedOn >= '2026-01-01' AND CreatedOn < '2026-02-01'"
        agent, provider, executor = self.make([response(sql)], [self.ok(1)])
        # Parameter binding is tested with an explicitly approved synthetic
        # time basis. Production's unconfirmed basis must no longer execute.
        from dataclasses import replace
        snapshot=catalog.get_active_sources()
        sources={k:dict(v) for k,v in snapshot.sources.items()}
        sources['account']['crm_semantics']=dict(sources['account']['crm_semantics'],timezone='UTC')
        result = agent.answer('پرسش بازه‌دار', start_date='2026-01-01', end_date='2026-02-01',
                              snapshot=replace(snapshot,sources=sources))
        self.assertEqual(result['meta']['status'], 'done')
        executed, params = executor.execute.call_args.args
        self.assertEqual(params, ['2026-01-01', '2026-02-01'])
        self.assertIn('CreatedOn >= ?', executed)
        self.assertNotIn('against incident', provider.generate.call_args.kwargs['system'])

    def test_concurrent_request_snapshots(self):
        self.select('account')
        entered, release = Event(), Event()
        agent, provider, executor = self.make([], [])
        def generate(question, **kwargs):
            if question == 'A':
                entered.set()
                self.assertTrue(release.wait(5))
                self.assertIn('SQL=dbo.Account', kwargs['system'])
                sql = 'SELECT Name FROM Account'
            else:
                self.assertIn('SQL=dbo.Contact', kwargs['system'])
                self.assertNotIn('SQL=dbo.Account', kwargs['system'])
                sql = 'SELECT FullName FROM Contact'
            return ModelResponse(content=response(sql), provider='fake')
        provider.generate.side_effect = generate
        executor.execute.side_effect = lambda *a, **k: self.ok(1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(agent.answer, 'A', session_id='A')
            try:
                self.assertTrue(entered.wait(5)); self.select('contact')
                self.assertEqual(agent.answer('B', session_id='B')['meta']['status'], 'done')
            finally:
                release.set()
            self.assertEqual(first.result(timeout=5)['meta']['status'], 'done')

    def test_existing_agent_regressions(self):
        import test_sql_agent as existing
        import test_routing_safety as routing
        for test in [existing.test_correction_slot, existing.test_intent_routing,
                     existing.test_chat_service_wiring, existing.test_prompt_context, existing.test_validator,
                     existing.test_formatter, existing.test_catalog_guardrails, routing.main]:
            with self.subTest(test=test.__name__):
                self.assertEqual(test(), 0)

    def synthetic_snapshot(self):
        return catalog.ActiveSourcesSnapshot(catalog.get_active_sources().sources,
            tuple(dict(r, pilot_enabled=True) for r in catalog.relationships()))

    def test_access_denied_before_provider_lookup_or_execution(self):
        agent, provider, executor = self.make([], [])
        with patch.object(catalog, 'require_pilot_data_access', side_effect=chat_tests.REAL_DATA_ACCESS_GATE):
            result = agent.answer('نام مشتریان', session_id='unmapped')
        self.assertEqual(result['meta']['status'], 'pipeline_failed')
        self.assertIs(result['meta']['query_executed'], False)
        provider.generate.assert_not_called()
        agent._router.get_selected_provider.assert_not_called()
        executor.execute.assert_not_called()
        self.assertFalse(agent._history)

    def test_repair_cannot_add_removed_column_or_unconfirmed_relation(self):
        for invalid in [
            'SELECT CloseBy FROM OpportunityBase',
            'SELECT OwnerIdName FROM OpportunityBase',
            'SELECT c.FullName FROM Contact c JOIN Account a ON c.ParentCustomerId=a.AccountId',
        ]:
            agent, provider, executor = self.make([
                response('SELECT Name FROM Account'), response(invalid)],
                [ExecutionResult(False, [], [], False, 'synthetic failure', 1)])
            result = agent.answer('پرسش مصنوعی')
            self.assertEqual(result['meta']['status'], 'validation_rejected')
            self.assertEqual(provider.generate.call_count, 2)
            executor.execute.assert_called_once()
            self.assertNotIn('CloseBy', executor.execute.call_args.args[0])
            import sqlglot
            from sqlglot import exp
            tables = list(sqlglot.parse_one(executor.execute.call_args.args[0], read='tsql').find_all(exp.Table))
            self.assertEqual([(t.db, t.name) for t in tables], [('dbo', 'Account')])
            self.assertFalse(agent._history)

    def test_truncated_result_keeps_limit_notice(self):
        row = ExecutionResult(True, ['Name'], [{'Name': 'SYNTHETIC'}], True, '', 1)
        agent, provider, executor = self.make([response('SELECT TOP 1 Name FROM Account')], [row])
        result = agent.answer('پرسش مصنوعی')
        self.assertEqual(result['meta']['status'], 'done')
        self.assertIs(result['meta']['truncated'], True)
        self.assertIn('محدود', result['answer'])
        for kind, columns, values in [
            ('single_value', ['value'], [0]), ('single_value', ['value'], [None]),
            ('count', ['value'], [2]), ('single_record', ['Name'], ['SYNTHETIC']),
            ('list', ['Name'], ['SYNTHETIC']), ('general', ['a', 'b'], [2, 1]),
        ]:
            payload = {'columns': columns, 'rows': [dict(zip(columns, values))], 'truncated': True}
            with self.subTest(kind=kind, values=values):
                self.assertIn('محدود', module.format_results(kind, [payload]))

    def test_cancellation_does_not_start_next_query(self):
        cancelled = Event()
        batch = json.loads(response('SELECT Name FROM Account'))
        batch['sql'].append('SELECT AccountId FROM Account')
        agent, provider, executor = self.make([json.dumps(batch)], [])
        def execute(*args, **kwargs):
            cancelled.set()
            return self.ok(1)
        executor.execute.side_effect = execute
        result = agent.answer('پرسش مصنوعی', cancel_event=cancelled)
        self.assertEqual(result['meta']['status'], 'cancelled')
        self.assertEqual(executor.execute.call_count, 1)
        self.assertEqual(provider.generate.call_count, 1)
        self.assertFalse(agent._history)
        cancelled = Event()
        cancelled.set()
        agent, provider, executor = self.make([], [])
        self.assertEqual(agent.answer('پرسش', cancel_event=cancelled)['meta']['status'], 'cancelled')
        provider.generate.assert_not_called()
        executor.execute.assert_not_called()


if __name__ == '__main__':
    unittest.main()
