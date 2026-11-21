"""Required scope/output shape: real semantic/SQL checks, synthetic boundaries."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_sql_agent_stabilization_intents as fixture
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from app.sql_agent import catalog
from app.sql_agent.semantic_request import parse_request, validate_semantics, SemanticRequest
from app.sql_agent.validator import SqlValidationError
from app.sql_agent.executor import ExecutionResult


class ConstraintAcceptance(unittest.TestCase):
    setUp = fixture.IntentAcceptance.setUp
    ask = fixture.IntentAcceptance.ask
    visible = fixture.IntentAcceptance.visible
    generate = fixture.IntentAcceptance.generate
    execute = fixture.IntentAcceptance.execute
    transport = fixture.IntentAcceptance.transport
    execute_fixture = fixture.IntentAcceptance.execute_fixture

    def test_Q027_Q362_Q363_names_before_and_after_never_become_totals(self):
        # نمونه is a synthetic abbreviated company name, not CRM data.
        self.queries = ['SELECT COUNT(*) AS n FROM dbo.Incident'] * 30
        for qid, question in [('Q027','شرکت نمونه چند تیکت دارد؟'),
                ('Q362','شرکت نمونه چندتا فرصت باز داره؟'), ('Q363','شرکت نمونه چنتا تیکت داره'),
                ('Q027-prefix','نمونه چند تیکت دارد؟'), ('Q363-prefix','نمونه چنتا تیکت داره'),
                ('Q362-prefix','نمونه چندتا فرصت باز داره؟'),
                ('Q027-tail','چند تیکت نمونه دارد؟'), ('Q362-tail','چندتا فرصت باز نمونه داره؟')]:
            for stream in (False, True):
                with self.subTest(qid=qid, stream=stream):
                    result, answer, _ = self.visible(question, stream)
                    self.assertIn(result['meta']['status'], ('clarify','unsupported'), result)
                    self.assertFalse(result['meta']['query_executed'])
                    self.assertEqual(result['meta']['llm_calls'], 0)
                    self.assertEqual(result['meta']['data_reads'], 0)
                    self.assertTrue(answer)
        self.provider.generate.assert_not_called()
        self.executor.execute.assert_not_called()

    def test_count_variants_are_contract_counts_and_lists_are_rejected(self):
        snapshot = catalog.get_active_sources()
        for word in ('چند','چندتا','چند تا','چنتا','چندتاست','تعداد','چقدر'):
            question = word + ' اشخاص داریم؟'
            with self.subTest(word=word):
                request = parse_request(question, snapshot)
                self.assertEqual(request.operation, 'count')
                self.assertFalse(request.issue, request)
                self.queries = ['SELECT TOP 2 FullName FROM dbo.Contact ORDER BY ContactId']
                result = self.agent.answer(question, snapshot=snapshot)
                self.assertEqual(result['meta']['status'], 'validation_rejected')
        self.executor.execute.assert_not_called()

    def test_structural_count_cannot_accept_a_list(self):
        with self.assertRaises(SqlValidationError):
            validate_semantics('SELECT TOP 2 FullName FROM dbo.Contact ORDER BY ContactId',
                SemanticRequest(entity='contact',operation='count'), catalog.get_active_sources())

    def test_open_ticket_count_without_a_name_keeps_fixture_status(self):
        self.queries = ['SELECT COUNT(*) AS n FROM dbo.Incident WHERE StateCode=0']
        result = self.agent.answer('چند تیکت باز داریم؟', snapshot=catalog.get_active_sources())
        self.assertEqual(result['meta']['status'], 'done', result)
        self.assertEqual(result['meta']['answer_type'], 'count')
        self.assertEqual(self.provider.generate.call_count, 1)
        self.assertEqual(self.executor.execute.call_count, 1)

    def test_money_chaghadr_is_not_count(self):
        request = parse_request('مبلغ فرصت‌ها چقدر است؟', catalog.get_active_sources())
        self.assertEqual(request.operation, 'sum')
        # The inherited fixture explicitly approves this amount/currency.
        self.assertFalse(request.issue)
        self.queries = ['SELECT COUNT(*) AS n FROM dbo.OpportunityBase']
        result = self.agent.answer('مبلغ فرصت‌ها چقدر است؟', snapshot=catalog.get_active_sources())
        self.assertEqual(result['meta']['status'], 'validation_rejected')
        self.executor.execute.assert_not_called()

    def test_generation_and_repair_cannot_drop_name_status_or_count(self):
        question = 'تعداد فرصت‌های باز با نام «نمونه» را بشمار'
        good = "SELECT COUNT(*) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND Name=N'نمونه'"
        bad = ["SELECT COUNT(*) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (1,2)",
               "SELECT COUNT(*) AS n FROM dbo.OpportunityBase WHERE Name=N'نمونه'",
               "SELECT TOP 2 Name FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND Name=N'نمونه' ORDER BY OpportunityId",
               "SELECT COUNT(*) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) OR Name=N'نمونه'",
               "SELECT COUNT(*) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND N'نمونه'=N'نمونه'"]
        for repair in (False, True):
            for sql in bad:
                with self.subTest(repair=repair, sql=sql):
                    self.provider.generate.reset_mock(); self.executor.execute.reset_mock()
                    self.queries = [good,sql] if repair else [sql]
                    self.executor.execute.side_effect = lambda *a, **k: ExecutionResult(False,[],[],False,'synthetic failure',1)
                    with patch.object(self.agent, '_call_generate', wraps=self.agent._call_generate) as gen, \
                         patch.object(self.agent, '_call_repair', wraps=self.agent._call_repair) as fix:
                        result = self.agent.answer(question, snapshot=catalog.get_active_sources())
                    self.assertEqual(result['meta']['status'], 'validation_rejected', result)
                    self.assertEqual(self.executor.execute.call_count, int(repair))
                    self.assertEqual(self.provider.generate.call_count, 2 if repair else 1)
                    if repair:
                        self.assertIs(gen.call_args.kwargs['snapshot'], fix.call_args.kwargs['snapshot'])
                        self.assertIs(gen.call_args.kwargs['semantic_request'], fix.call_args.kwargs['semantic_request'])

    def test_two_requests_keep_distinct_constraints(self):
        import json
        from app.providers.base import ModelResponse
        from threading import Barrier
        barrier = Barrier(2)
        def generate(question, **kwargs):
            barrier.wait(5)
            sql = ("SELECT COUNT(*) AS n FROM dbo.Contact WHERE FullName=N'مخاطب نمونه'" if 'مخاطب' in question else
                   "SELECT COUNT(*) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND Name=N'نمونه'")
            return ModelResponse(json.dumps(dict(intent='DATA',answer_type='count',sql=[sql],clarify=None)),provider='local',model='fixture-model')
        self.provider.generate.side_effect = generate
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.agent.answer, q, session_id=str(i)) for i,q in enumerate((
                'تعداد مخاطبان با نام «مخاطب نمونه»', 'تعداد فرصت‌های باز با نام «نمونه»'))]
            results = [f.result(10) for f in futures]
        self.assertEqual([r['meta']['status'] for r in results], ['done','done'])
        self.assertIn('FullName', results[0]['meta']['generated_sql'])
        self.assertIn('StatusCode', results[1]['meta']['generated_sql'])
        self.assertNotIn('StatusCode', results[0]['meta']['generated_sql'])


if __name__ == '__main__': unittest.main()
