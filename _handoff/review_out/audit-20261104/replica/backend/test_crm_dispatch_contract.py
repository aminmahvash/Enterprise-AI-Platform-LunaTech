"""Real HTTP parsing/router/agent/validator with synthetic SQL rows and model HTTP.

The imported model contract installs guards before app imports: no .env, CRM,
service sockets or artifacts. SQLite below is disposable synthetic fixture data.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_model_selection_contract as model_contract
from app.sql_agent import catalog
import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from unittest.mock import patch
import httpx
import sqlglot
from app.sql_agent.executor import ExecutionResult


class CrmDispatchContract(unittest.TestCase):
    ask = model_contract.ModelSelectionContract.ask

    def setUp(self):
        model_contract.ModelSelectionContract.setUp(self)
        self.observed = []
        self.executor.execute.side_effect = self.execute_fixture
        self.sql_failure = None
        self.empty = False
        snapshot = catalog.get_active_sources()
        sources = {key: dict(spec) for key, spec in snapshot.sources.items()}
        # This fixture explicitly defines the lead grouping label. Production
        # metadata is unchanged; two physical status columns alone are ambiguous.
        sources['lead']['crm_semantics'] = dict(
            sources['lead'].get('crm_semantics', {}), grouping_columns={'وضعیت': 'StatusCode'})
        # This state-isolation fixture explicitly authorizes its synthetic
        # "open" definition; production's business definition stays unverified.
        sources['incident']['semantic'] = dict(sources['incident'].get('semantic',{}),
            status_aliases={'باز':{'column':'StateCode','values':[0],'basis':'synthetic_fixture_only'}})
        sources['opportunity']['semantic'] = dict(sources['opportunity'].get('semantic',{}),
            amount_columns={'EstimatedValue':{'currency_basis':'approved_single_currency','currency_column':None}})
        from dataclasses import replace
        fixture_snapshot = replace(snapshot, sources=sources)
        p = patch.object(catalog, 'get_active_sources', return_value=fixture_snapshot)
        p.start(); self.addCleanup(p.stop)
        self.fixture_sources = fixture_snapshot.sources
        self.override_query = None
        self.repair_query = None
        self.incident_times = {}

    def execute_fixture(self, sql, params=None):
        self.observed.append((sql, list(params or [])))
        if self.sql_failure:
            return ExecutionResult(False, [], [], False, 'synthetic timeout', 0)
        with sqlite3.connect(':memory:') as db:
            db.execute("ATTACH DATABASE ':memory:' AS dbo")
            for key, spec in self.fixture_sources.items():
                columns = ','.join('"'+c+'"' for c in spec['columns'])
                db.execute('CREATE TABLE dbo."'+spec['physical_name']+'" ('+columns+')')
            for source, count, opened in [('OpportunityBase', 10, 7), ('Incident', 20, 13)]:
                for i in range(0 if self.empty else count):
                    if source == 'OpportunityBase':
                        cols = ['OpportunityId','Name','StatusCode','CreatedOn','EstimatedValue','CustomerId','CustomerIdName']
                        values = [str(i), getattr(self, 'opportunity_names', {}).get(i, 'SYNTHETIC_OPPORTUNITY_'+str(i)), 1+(i%2) if i<opened else 3+(i%3),
                                  '2026-09-02T12:00:00', 100+i, '00000000-0000-0000-0000-'+str(i).zfill(12), 'SYNTHETIC_CUSTOMER_NAME']
                    else:
                        cols = ['IncidentId','TicketNumber','Title','StateCode','StatusCode','CreatedOn','PriorityCode']
                        values = [str(i), 'SYNTHETIC_TICKET_'+str(i), 'SYNTHETIC_INCIDENT_'+str(i),
                                  0 if i<opened else 1, 1 if i<opened else 5,
                                  self.incident_times.get(i,'2026-09-02T12:00:00'), 1 if i%2 else 2]
                    db.execute('INSERT INTO dbo."'+source+'" ('+','.join(cols)+') VALUES ('+','.join('?' for _ in values)+')', values)
            tree = sqlglot.parse_one(sql, read='tsql')
            # SQLite stores Unicode strings directly and has no T-SQL N prefix.
            # Normalize only this dialect representation, retaining its value.
            from sqlglot import exp
            tree = tree.transform(lambda node: exp.Literal.string(node.this)
                                  if isinstance(node, exp.National) else node)
            sql = tree.sql(dialect='sqlite')
            cursor = db.execute(sql, params or [])
            columns = [c[0] for c in cursor.description]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
            return ExecutionResult(True, columns, rows, False, '', 1)

    def transport(self, request):
        if request.method == 'GET':
            return model_contract.ModelSelectionContract.transport(self, request)
        payload = json.loads(request.content)
        self.wire.append(payload)
        question = payload['messages'][-1]['content']
        if 'مبلغ' in question:
            query = 'SELECT TOP 20 Name, StatusCode, EstimatedValue FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND EstimatedValue > 100 ORDER BY OpportunityId'
        elif 'اولویت' in question:
            query = 'SELECT TOP 1 TicketNumber, PriorityCode, CreatedOn FROM dbo.Incident WHERE PriorityCode=1 ORDER BY CreatedOn DESC, TicketNumber DESC'
        elif 'تیکت' in question:
            query = 'SELECT TOP 20 TicketNumber, Title, StateCode FROM dbo.Incident WHERE StateCode = 0 ORDER BY TicketNumber'
        elif 'اشخاص' in question:
            query = 'SELECT TOP 20 FullName, Telephone1 FROM dbo.Contact ORDER BY ContactId'
        elif 'حساب' in question:
            query = 'SELECT TOP 20 Name, AccountNumber FROM dbo.Account ORDER BY AccountId'
        elif 'تفکیک' in question:
            query = 'SELECT StatusCode, COUNT(*) AS n FROM dbo.LeadBase GROUP BY StatusCode'
        else:
            # This previously caused the reported entity/count/filter failure.
            query = 'SELECT COUNT(*) AS n FROM dbo.OpportunityBase WHERE StatusCode=1'
        if self.override_query: query = self.override_query
        if self.repair_query and question.startswith('کوئری'): query = self.repair_query
        value = {'intent':'DATA','answer_type':'list' if 'TOP' in query else 'count',
                 'answer_fields':[], 'sql':[query], 'clarify':None}
        return httpx.Response(200, json={'model':payload['model'], 'message':{'content':json.dumps(value)}})

    def test_typo_is_ambiguous_not_customer_count(self):
        for stream in (False, True):
            for question in ('فرصت هاب باز','فرصت زولا باز'):
                _, result, _ = self.ask(stream=stream, question=question)
                self.assertEqual(result['kind'], 'clarification', result)
                self.assertFalse(result['meta']['query_executed'])
        self.executor.execute.assert_not_called()
        self.assertEqual(self.wire, [])

    def test_opportunity_variants_are_prepared_lists_with_all_open_codes(self):
        for stream in (False, True):
            for question in ('فرصت‌های باز','فرصت های باز','فرصت‌ها باز'):
                with self.subTest(stream=stream, question=question), patch.object(
                        self.agent, 'answer', wraps=self.agent.answer) as agent:
                    _, result, events = self.ask(stream=stream, question=question)
                    self.assertEqual(result['meta'].get('template_id'), 'OPPORTUNITY_LIST_SQL')
                    self.assertEqual(result['meta']['entity'], 'opportunity')
                    self.assertEqual(result['meta']['answer_type'], 'list')
                    self.assertEqual(result['meta']['status_codes'], [1,2])
                    self.assertEqual(len(result['table']['rows']), 7)
                    self.assertEqual({r['status_code'] for r in result['table']['rows']}, {1,2})
                    self.assertTrue(all(r['name'].startswith('SYNTHETIC_OPPORTUNITY_') for r in result['table']['rows']))
                    self.assertTrue(all(r['customer_id'].startswith('00000000-') for r in result['table']['rows']))
                    self.assertIn('OpportunityBase', self.observed[-1][0])
                    self.assertEqual(self.observed[-1][1], [1,2])
                    answer = ''.join(e['content'] for e in events if e['type']=='token') if stream else result['answer']
                    self.assertIn('فرصت', answer)
                    self.assertNotIn('تیکت', answer)
                    agent.assert_not_called()
        self.assertEqual(self.wire, [])

    def test_system_messages_call_neither_agent_model_nor_sql(self):
        for stream in (False, True):
            for question in ('سلام','درود','چه کارهایی می‌تونی بکنی؟'):
                with patch.object(self.agent, 'answer', wraps=self.agent.answer) as agent:
                    _, result, _ = self.ask(stream=stream, question=question)
                    self.assertEqual(result['kind'], 'general')
                    self.assertEqual(result['provider'], 'system')
                    self.assertFalse(result['meta']['query_executed'])
                    agent.assert_not_called()
        self.assertEqual(self.wire, [])
        self.executor.execute.assert_not_called()

    def test_latest_template_reuses_builder_and_orders_one_row_without_llm(self):
        for stream in (False, True):
            _, result, _ = self.ask(stream=stream, question='آخرین تیکت')
            self.assertEqual(result['meta'].get('template_id'), 'INCIDENT_LATEST_SQL')
            self.assertEqual(len(result['table']['rows']), 1)
            self.assertIn('TOP 1', self.observed[-1][0])
            self.assertIn('ORDER BY', self.observed[-1][0])
        with patch.object(self.service._settings,'sql_agent_max_rows',2):
            _, result, _ = self.ask(question='فرصت‌های باز')
        self.assertEqual(len(result['table']['rows']),2)
        self.assertIn('TOP 2',self.observed[-1][0])
        self.assertIn('محدود',result['answer'])
        self.assertEqual(self.wire, [])

    def test_unmatched_and_extra_conditions_reach_actual_agent_intact(self):
        questions = ['نام و شماره حساب مشتریان را نشان بده','نام اشخاص را با شماره تلفن فهرست کن',
                     'سرنخ‌ها را به تفکیک وضعیت بشمار','فرصت‌های باز با مبلغ بیش از 100',
                     'آخرین تیکت با اولویت بالا']
        for stream in (False, True):
            for question in questions:
                with self.subTest(question=question, stream=stream), patch.object(
                        self.agent, 'answer', wraps=self.agent.answer) as agent:
                    _, result, _ = self.ask(stream=stream, question=question)
                    agent.assert_called_once()
                    self.assertEqual(agent.call_args.args[0], question)
                    self.assertIsNone(result['meta'].get('template_id'))
                    self.assertEqual(result['meta']['route'], 'SQL_AGENT')
                    self.assertTrue(any(question == m['content'] for m in self.wire[-1]['messages']))
                    sql = self.observed[-1][0]
                    if 'مبلغ' in question:
                        self.assertIn('EstimatedValue > 100', sql)
                        self.assertIn('StatusCode IN (1, 2)', sql)
                    if 'اولویت' in question: self.assertIn('PriorityCode = 1', sql)

    def test_prepared_error_is_terminal_without_llm_fallback(self):
        self.sql_failure = True
        for stream in (False, True):
            _, result, events = self.ask(stream=stream, question='فرصت‌های باز')
            self.assertEqual(result['meta']['status'], 'execution_failed')
            self.assertFalse(result['meta']['query_executed'])
            self.assertIsNone(result['table'])
            self.assertEqual(self.service._sessions.get(result['session_id']), [])
        self.assertEqual(self.wire, [])

    def test_zero_count_empty_list_and_rejection_are_distinct(self):
        self.empty = True
        for stream in (False, True):
            _, counted, _ = self.ask(stream=stream, question='تعداد فرصت‌های باز')
            self.assertEqual(counted['meta']['status'], 'done')
            self.assertEqual(counted['table']['rows'], [{'total_count':0}])
            _, listed, _ = self.ask(stream=stream, question='فرصت‌های باز')
            self.assertEqual(listed['meta']['status'], 'done')
            self.assertEqual(listed['table']['rows'], [])
            self.assertEqual(listed['meta']['row_count'], 0)
        self.assertEqual(self.wire, [])
        for query in ['SELECT COUNT(*) FROM SecretTable','DELETE FROM dbo.Incident',
                      'SELECT COUNT(*) FROM dbo.Incident; SELECT COUNT(*) FROM dbo.Account',
                      'SELECT COUNT(*) FROM OtherDatabase.dbo.Incident']:
            self.override_query = query
            self.executor.reset_mock()
            _, result, _ = self.ask(question='نام اشخاص را فهرست کن')
            self.assertEqual(result['meta']['status'], 'validation_rejected')
            self.executor.execute.assert_not_called()

    def test_same_session_reverse_order_and_concurrent_results_do_not_mix(self):
        from uuid import uuid4
        def check(question, stream, session=None):
            rid = str(uuid4())
            _, result, events = self.ask(stream=stream, question=question, session_id=session, request_id=rid)
            self.assertEqual(result['meta']['request_id'], rid)
            if stream:
                self.assertTrue(all(e['request_id']==rid for e in events if e['type'] in ('token','done')))
            else: self.assertEqual(result['request_id'], rid)
            opportunity = 'فرصت' in question
            self.assertEqual(result['meta']['entity'], 'opportunity' if opportunity else 'incident')
            self.assertEqual(len(result['table']['rows']), 7 if opportunity else 13)
            key = 'name' if opportunity else 'Title'
            prefix = 'SYNTHETIC_OPPORTUNITY_' if opportunity else 'SYNTHETIC_INCIDENT_'
            self.assertTrue(all(row[key].startswith(prefix) for row in result['table']['rows']))
            return result['session_id']
        for stream in (False,True):
            for questions in [('تیکت‌های باز','فرصت‌های باز'),('فرصت‌های باز','تیکت‌های باز')]:
                sid = check(questions[0], stream)
                check(questions[1], stream, sid)
        sid = check('فرصت‌های باز', False)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(check, q, s, sid) for q,s in [('فرصت‌های باز',True),('تیکت‌های باز',False)]]
            for future in futures: future.result(timeout=10)

    def test_date_gate_fixed_clock_and_verified_utc_preserves_boundaries(self):
        from dataclasses import replace
        frozen = catalog.get_active_sources()
        specs = {k:dict(v) for k,v in frozen.sources.items()}
        specs['incident']['crm_semantics'] = {**specs['incident']['crm_semantics'], 'timezone':'UTC'}
        verified = replace(frozen, sources=catalog._freeze(specs))
        self.incident_times = {0:'2026-08-28T20:29:59',1:'2026-08-28T20:30:00',2:'2026-09-02T20:30:00'}
        for stream in (False, True):
            for question in ('تعداد تیکت‌های این هفته','این هفته چند تیکت ثبت شده؟'):
                with patch('app.services.timefilter.tehran_today', return_value=date(2026,9,2)):
                    _, blocked, _ = self.ask(stream=stream, question=question)
                    self.assertEqual(blocked['kind'], 'clarification')
                    self.assertFalse(blocked['meta']['query_executed'])
                    self.executor.execute.assert_not_called()
                    with patch.object(catalog, 'get_active_sources', return_value=verified):
                        _, result, _ = self.ask(stream=stream, question=question)
                self.assertEqual(result['meta']['status'], 'done')
                self.assertEqual(result['table']['rows'],[{'total_count':18}])
                self.assertEqual(self.observed[-1][1], ['2026-08-28T20:30:00','2026-09-02T20:30:00'])
                self.assertIn('>= ?', self.observed[-1][0])
                self.assertIn('< ?', self.observed[-1][0])
                self.assertEqual(result['meta']['template_id'], 'INCIDENT_DATE_COUNT_SQL')
                self.executor.reset_mock()
        self.assertEqual(self.wire, [])

    def test_unresolved_relative_period_never_runs_unfiltered_query(self):
        for stream in (False,True):
            _, result, _ = self.ask(stream=stream, question='تیکت‌ها را در این مدت فهرست کن')
            self.assertEqual(result['kind'], 'clarification')
            self.assertFalse(result['meta']['query_executed'])
        self.assertEqual(self.wire, [])
        self.executor.execute.assert_not_called()

    def test_source_column_and_config_fail_closed_without_legacy_lookup(self):
        from dataclasses import replace
        frozen = catalog.get_active_sources()
        specs = {k:dict(v) for k,v in frozen.sources.items()}
        specs['opportunity']['columns'] = tuple(c for c in specs['opportunity']['columns'] if c!='Name')
        without_name = replace(frozen, sources=catalog._freeze(specs))
        with patch.object(catalog, 'get_active_sources', return_value=without_name):
            _, result, _ = self.ask(question='فرصت‌های باز')
            self.assertEqual(result['meta']['status'], 'validation_rejected')
        self.executor.execute.assert_not_called()
        with patch('app.services.question_router._resolve_account_canonical', side_effect=AssertionError('Legacy lookup')):
            for value in [replace(frozen, sources=catalog._freeze({})), catalog.CatalogConfigError('broken')]:
                kwargs = {'side_effect':value} if isinstance(value,Exception) else {'return_value':value}
                with patch.object(catalog, 'get_active_sources', **kwargs):
                    _, result, _ = self.ask(question='اطلاعات شرکت آزمون را نشان بده')
                    self.assertFalse(result['meta']['query_executed'])
        self.assertEqual(self.wire, [])

    def test_agent_cannot_replace_explicit_entity_or_list_with_other_count(self):
        for stream in (False,True):
            for query in ['SELECT COUNT(*) AS n FROM dbo.Incident',
                          'SELECT COUNT(*) AS n FROM dbo.OpportunityBase WHERE StatusCode=1']:
                self.override_query = query
                self.executor.reset_mock()
                _, result, _ = self.ask(stream=stream, question='فرصت‌های باز با مبلغ بیش از 100')
                self.assertEqual(result['meta']['status'], 'validation_rejected')
                self.executor.execute.assert_not_called()
                self.assertEqual(self.service._sessions.get(result['session_id']), [])

    def test_repair_keeps_question_contract_snapshot_and_selected_model(self):
        self.repair_query = 'SELECT TOP 20 TicketNumber FROM dbo.Incident ORDER BY TicketNumber'
        def fail_first(sql, params=None):
            self.observed.append((sql,params))
            return ExecutionResult(False,[],[],False,'synthetic execution failure',1)
        self.executor.execute.side_effect = fail_first
        with patch.object(self.agent,'_validate_batch',wraps=self.agent._validate_batch) as validations:
            _, result, _ = self.ask('ModelB:1', question='فرصت‌های باز با مبلغ بیش از 100')
        self.assertEqual(result['meta']['status'], 'validation_rejected')
        self.executor.execute.assert_called_once()
        self.assertEqual([p['model'] for p in self.wire], ['ModelB:1','ModelB:1'])
        first, second = validations.call_args_list
        self.assertIs(first.kwargs['snapshot'], second.kwargs['snapshot'])
        self.assertEqual(first.kwargs['question_contract'], second.kwargs['question_contract'])

    def test_local_customer_lookup_uses_same_validator_reader_and_snapshot(self):
        for stream in (False,True):
            with patch('app.services.company_360.Company360Service', side_effect=AssertionError('Legacy client forbidden')):
                _, result, _ = self.ask(stream=stream, question='شرکت سینتتیک چند تیکت دارد؟')
            self.assertEqual(result['kind'], 'clarification')
            self.assertFalse(result['meta']['query_executed'])
            self.assertEqual(result['meta']['reason'], 'relationship_unsupported')
            self.assertEqual(self.observed, [])  # No approved edge: no lookup.
        self.assertEqual(self.wire, [])

    def test_explicit_requested_column_cannot_be_dropped(self):
        self.override_query = 'SELECT TOP 5 AccountId, Name FROM dbo.Account ORDER BY AccountId'
        for stream in (False, True):
            _, result, _ = self.ask(stream=stream, question='نام و شماره حساب مشتریان را نشان بده')
            self.assertEqual(result['meta']['status'], 'validation_rejected')
        self.executor.execute.assert_not_called()

    def test_grouped_count_formats_all_rows_and_values_without_scalar_label(self):
        from app.sql_agent.formatter import format_results
        rows = [{'StateCode':0,'n':7},{'StateCode':1,'n':13}]
        text = format_results('count',[{'columns':['StateCode','n'],'rows':rows}],entity='تعداد سرنخ')
        self.assertIn('| 0 | 7 |',text)
        self.assertIn('| 1 | 13 |',text)
        self.assertNotIn('تعداد سرنخ: 0',text)

    def test_agent_open_status_cannot_be_partial_missing_or_in_unrelated_or(self):
        for query in [
            'SELECT TOP 20 Name FROM dbo.OpportunityBase WHERE StatusCode=1 ORDER BY OpportunityId',
            'SELECT TOP 20 Name FROM dbo.OpportunityBase ORDER BY OpportunityId',
            "SELECT TOP 20 Name FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) OR Name='synthetic' ORDER BY OpportunityId"]:
            self.override_query = query
            self.executor.reset_mock()
            _, result, _ = self.ask(question='فرصت‌های باز با مبلغ بیش از 100')
            self.assertEqual(result['meta']['status'], 'validation_rejected')
            self.executor.execute.assert_not_called()
        self.override_query = "SELECT TOP 20 Name FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND (EstimatedValue>100 OR Name='SYNTHETIC_OPPORTUNITY_0') ORDER BY OpportunityId"
        _, result, _ = self.ask(question='فرصت‌های باز با مبلغ بیش از 100 یا نام «SYNTHETIC_OPPORTUNITY_0»')
        self.assertEqual(result['meta']['status'],'done',result)
        self.executor.execute.assert_called_once()

    def test_model_cannot_transliterate_filter_or_change_latest_order(self):
        cases = [
            ('فرصت‌های باز که نامشان با پ شروع می‌شود',
             "SELECT TOP 5 Name FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND Name LIKE 'P%' ORDER BY OpportunityId"),
            ('آخرین تیکت با اولویت بالا',
             'SELECT TOP 1 TicketNumber FROM dbo.Incident WHERE PriorityCode=1 ORDER BY ModifiedOn DESC')]
        for stream in (False,True):
            for question,query in cases:
                with self.subTest(question=question, stream=stream):
                    self.override_query = query
                    self.executor.reset_mock()
                    _, result, _ = self.ask(stream=stream, question=question)
                    self.assertEqual(result['meta']['status'],'validation_rejected')
                    self.executor.execute.assert_not_called()
        self.override_query = "SELECT TOP 5 Name FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND Name LIKE N'پ%' ORDER BY OpportunityId"
        _, result, _ = self.ask(question=cases[0][0])
        self.assertEqual(result['meta']['status'],'done')
        self.assertEqual(result['table']['rows'],[])
        self.executor.execute.assert_called_once()


if __name__ == '__main__': unittest.main(verbosity=2)
