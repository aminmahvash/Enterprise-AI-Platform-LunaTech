"""Finding C: scalar versus explicitly grouped counts, real HTTP/agent/AST."""
import unittest
from dataclasses import replace
from unittest.mock import patch
import test_sql_agent_finding_a as support
from app.sql_agent import catalog
from app.sql_agent.executor import ExecutionResult

TOTAL = 'SELECT COUNT(*) AS n FROM dbo.Contact'
GROUPED = 'SELECT StateCode, COUNT(*) AS n FROM dbo.Contact GROUP BY StateCode'


class CountShapeFinding(support.OfflineFixture, unittest.TestCase):
    def assert_terminal(self, result, answer, events, status, models, reads):
        self.assertEqual(result['meta']['status'], status, result)
        self.assertEqual(self.provider.generate.call_count, models)
        self.assertEqual(self.executor.execute.call_count, reads)
        self.assertEqual(result['meta']['query_executed'], bool(reads))
        history = self.service._sessions.get(result['session_id'])
        if status == 'done':
            self.assertEqual(history[-1]['content'], answer)
            self.assertEqual(history[-1]['role'], 'assistant')
            self.assertEqual(result['meta']['context_status'], 'committed')
        else:
            self.assertEqual(history, [])
        if events:
            self.assertEqual(events[-1]['status'], status)

    def test_total_rejects_outer_grouping_and_multiple_count_columns(self):
        queries = (GROUPED, TOTAL + ' GROUP BY StateCode',
                   'SELECT COUNT(*) AS n, COUNT(ContactId) AS m FROM dbo.Contact')
        for sql in queries:
            for stream in (False, True):
                with self.subTest(sql=sql, stream=stream):
                    self.reset_spies([sql])
                    result, answer, events = self.visible('تعداد اشخاص را بشمار', stream)
                    self.assert_terminal(result, answer, events, 'validation_rejected', 1, 0)

    def test_total_result_requires_one_row_and_one_count_column(self):
        shapes = ((['n'], [{'n': 2}, {'n': 3}]), (['n', 'extra'], [{'n': 2, 'extra': 1}]),
                  (['n'], [{'n': 2, 'extra': 1}]), (['n'], [{'n': None}]),
                  (['n'], [{'n': True}]), (['n'], []))
        for columns, rows in shapes:
            for stream in (False, True):
                with self.subTest(columns=columns, rows=rows, stream=stream):
                    self.reset_spies([TOTAL])
                    self.executor.execute.side_effect = lambda *a, **k: ExecutionResult(True, columns, rows, False, '', 1)
                    result, answer, events = self.visible('تعداد اشخاص را بشمار', stream)
                    self.assert_terminal(result, answer, events, 'execution_failed', 1, 1)

    def test_explicit_grouping_markers_keep_only_the_requested_dimension(self):
        for marker in ('به تفکیک', 'بر اساس', 'برای هر', 'هرکدام', 'گروه‌بندی', 'per'):
            for stream in (False, True):
                with self.subTest(marker=marker, stream=stream):
                    self.reset_spies([GROUPED])
                    self.executor.execute.side_effect = lambda *a, **k: ExecutionResult(True, ['StateCode', 'n'],
                        [{'StateCode': 0, 'n': 2}, {'StateCode': 1, 'n': 3}], False, '', 1)
                    result, answer, events = self.visible('تعداد اشخاص ' + marker + ' StateCode', stream)
                    self.assert_terminal(result, answer, events, 'done', 1, 1)
                    self.assertEqual(len(result['table']['rows']), 2)
                    self.assertIn('"count_mode": "grouped"', self.provider.generate.call_args.kwargs['system'])

    def test_incomplete_or_wrong_dimension_never_executes(self):
        for question, sql, models in (
                ('تعداد اشخاص برای هر', TOTAL, 0),
                ('تعداد اشخاص گروه‌بندی ماه', TOTAL, 0),
                ('تعداد اشخاص برای هر StateCode', GROUPED.replace('StateCode', 'StatusCode'), 1)):
            for stream in (False, True):
                with self.subTest(question=question, stream=stream):
                    self.reset_spies([sql])
                    result, answer, events = self.visible(question, stream)
                    self.assertIn(result['meta']['status'], ('clarify', 'validation_rejected'), result)
                    self.assertEqual(self.provider.generate.call_count, models)
                    self.executor.execute.assert_not_called()
                    history = self.service._sessions.get(result['session_id'])
                    if models == 0:
                        self.assertEqual([item['role'] for item in history], ['user', 'assistant'])
                        self.assertEqual(history[0]['content'], question)
                        self.assertEqual(history[1]['content'], answer)
                        self.assertEqual(history[1]['meta']['status'], 'clarify')
                    else:
                        self.assertEqual(history, [])
                    if events:self.assertEqual(events[-1]['status'], result['meta']['status'])

    def test_repair_cannot_change_total_into_groups(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.reset_spies([TOTAL, GROUPED])
                self.executor.execute.side_effect = lambda *a, **k: ExecutionResult(False, [], [], False, 'synthetic_failure', 1)
                result, answer, events = self.visible('تعداد اشخاص را بشمار', stream)
                self.assert_terminal(result, answer, events, 'validation_rejected', 2, 1)
                for call in self.provider.generate.call_args_list:
                    self.assertIn('"count_mode": "total"', call.kwargs['system'])

    def test_scalar_total_and_amount_controls(self):
        for stream in (False, True):
            self.reset_spies([TOTAL])
            self.executor.execute.side_effect = lambda *a, **k: ExecutionResult(True, ['n'], [{'n': 0}], False, '', 1)
            result, answer, events = self.visible('تعداد اشخاص را بشمار', stream)
            self.assert_terminal(result, answer, events, 'done', 1, 1)
            self.assertEqual(result['meta']['answer_type'], 'count')
            self.reset_spies([TOTAL])
            snapshot = catalog.get_active_sources()
            sources = {k: dict(v) for k, v in snapshot.sources.items()}
            sources['opportunity']['semantic'] = dict(sources['opportunity']['semantic'], amount_columns={})
            # Make the existing fixture's financial approval explicitly absent.
            # A valid approved SUM would legitimately call the model.
            with patch.object(catalog, 'get_active_sources', return_value=replace(snapshot, sources=sources)):
                result, answer, events = self.visible('مبلغ فرصت‌ها چقدر است؟', stream)
            self.assertNotEqual(result['meta']['status'], 'done')
            self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()


if __name__ == '__main__':unittest.main()
