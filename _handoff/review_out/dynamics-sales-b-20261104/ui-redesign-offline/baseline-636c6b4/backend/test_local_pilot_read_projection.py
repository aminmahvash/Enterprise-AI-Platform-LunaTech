"""Offline regression for minimal latest-ticket reads; never a live CRM test."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_incident_count_chat_acceptance as support
import unittest
from datetime import datetime
from app.services.incident_sql import IncidentSqlService
from test_incident_count_fix import MockClient
import sqlglot


class MinimalLatestContract(unittest.TestCase):
    ask = support.CountChatAcceptance.ask
    execute = support.CountChatAcceptance.execute

    def setUp(self):
        support.CountChatAcceptance.setUp(self)
        self.rows = [{'incident_id': '00000000-0000-0000-0000-000000000001',
                      'ticket': 'SYNTH-001', 'title': 'عنوان مصنوعی',
                      'created': '2026-01-01T10:00:00'}]

    def assert_minimal_sql(self, sql):
        tree = sqlglot.parse_one(sql, read='tsql')
        self.assertEqual({e.alias_or_name for e in tree.expressions},
                         {'incident_id', 'ticket', 'title', 'created'})
        self.assertEqual({c.name for e in tree.expressions for c in e.find_all(sqlglot.exp.Column)},
                         {'IncidentId', 'TicketNumber', 'Title', 'CreatedOn'})

    def test_prepared_latest_normal_and_sse_read_only_minimal_fields(self):
        from app.services.question_router import get_question_router
        router = get_question_router()
        decision = router.classify('پنج تیکت آخر را نشان بده')
        self.assertIsNotNone(router.match_prepared('پنج تیکت آخر را نشان بده', decision), str(decision))
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.calls.clear()
                result, text, terminal = self.ask(stream, 'پنج تیکت آخر را نشان بده')
                self.assertEqual(result['meta']['status'], 'done')
                self.assertEqual(result['meta']['template_id'], 'INCIDENT_N_LATEST_SQL')
                self.assertEqual(result['meta']['llm_calls'], 0)
                self.assertEqual(len(self.calls), 1)
                self.assert_minimal_sql(self.calls[0][0])
                self.assertEqual(self.calls[0][1], [])
                self.assertEqual(self.calls[0][2], self.settings.sql_agent_max_rows)
                self.assertEqual(self.calls[0][3], self.settings.sql_agent_timeout)
                self.assertEqual(result['table']['rows'], self.rows)
                self.assertEqual(result['meta']['response_row_count'], len(self.rows))
                self.provider.assert_not_called()
                self.agent.answer.assert_not_called()
                if terminal:
                    self.assertEqual(terminal['status'], 'done')

    def test_latest_keeps_limit_order_and_bound_date_params(self):
        db = MockClient(return_rows=self.rows)
        service = IncidentSqlService(self.settings, db)
        start, end = datetime(2026, 1, 1), datetime(2026, 1, 2)
        rows, meta = service.latest_incidents(5, start, end)
        sql, params, cap, timeout = db.calls[-1]
        self.assert_minimal_sql(sql)
        self.assertIn('SELECT TOP 5 ', sql)
        self.assertIn('[CreatedOn] >= ? AND [CreatedOn] < ?', sql)
        self.assertIn('ORDER BY [CreatedOn] DESC, [TicketNumber] DESC', sql)
        self.assertEqual(params, [start.isoformat(), end.isoformat()])
        self.assertEqual(cap, 5)
        self.assertTrue(meta['query_executed'])
        self.assertEqual(rows, self.rows)

    def test_named_or_filtered_latest_never_becomes_a_global_list(self):
        from app.services.question_router import get_question_router
        router = get_question_router()
        for question in ('پنج تیکت آخر مشتری نمونه',
                         'پنج تیکت باز آخر', 'پنج تیکت آخر با اولویت بالا'):
            with self.subTest(question=question):
                decision = router.classify(question)
                self.assertIsNone(router.match_prepared(question, decision))

    def test_cardinal_and_digit_limits_share_the_existing_template(self):
        from app.services.question_router import get_question_router
        router = get_question_router()
        for question, limit in (('پنج تیکت آخر', 5), ('آخرین ۵ تیکت', 5),
                                ('سه تیکت آخر را نمایش بده', 3)):
            with self.subTest(question=question):
                decision = router.classify(question)
                matched = router.match_prepared(question, decision)
                self.assertIsNotNone(matched)
                self.assertEqual(matched['method'], 'latest_incidents')
                self.assertEqual(matched['limit'], limit)

    def test_display_verbs_are_not_customer_identity(self):
        from app.services.question_router import get_question_router
        router = get_question_router()
        for question in ('آخرین تیکت را نشان بده', 'آخرین تیکت نشان بده',
                         'آخرین تیکت را نمایش بده', 'آخرین تیکت بگو'):
            with self.subTest(question=question):
                matched = router.match_prepared(question, router.classify(question))
                self.assertIsNotNone(matched)
                self.assertEqual(matched['method'], 'latest_incidents')
                self.assertEqual(matched['limit'], 1)
        question = 'آخرین تیکت مشتری نمونه را نشان بده'
        matched = router.match_prepared(question, router.classify(question))
        self.assertEqual(matched['method'], 'latest_customer_incident')
        self.assertEqual(matched['name'], 'نمونه')

    def test_single_latest_display_normal_and_sse_never_resolves_customer(self):
        for stream in (False, True):
            self.calls.clear()
            result, _, terminal = self.ask(stream, 'آخرین تیکت را نشان بده')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(result['meta']['template_id'], 'INCIDENT_LATEST_SQL')
            self.assertEqual(result['table']['rows'], self.rows)
            self.assertEqual(len(self.calls), 1)
            self.assertIn('TOP 1', self.calls[0][0])
            self.assert_minimal_sql(self.calls[0][0])
            self.provider.assert_not_called()
            self.agent.answer.assert_not_called()
            if terminal: self.assertEqual(terminal['status'], 'done')


if __name__ == '__main__':
    unittest.main(verbosity=2)
