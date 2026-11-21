"""Offline grouping acceptance: real chat/agent/AST validator, mock inference/execution.

The synthetic snapshot explicitly approves StatusCode for the label «وضعیت».
This is fixture metadata, never a claim about the production catalog.
"""
import json
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_incident_customer_count_contract as support
from app.sql_agent import catalog
from app.sql_agent.executor import ExecutionResult


QUESTION = 'تعداد تیکت‌ها به تفکیک وضعیت'
TOTAL = 'SELECT COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident'
GROUPED = ('SELECT StatusCode, COUNT_BIG(IncidentId) AS total_count '
           'FROM dbo.Incident GROUP BY StatusCode ORDER BY StatusCode')
GROUPED_ALIAS = ('SELECT i.StatusCode AS status, COUNT_BIG(i.IncidentId) AS total_count '
                 'FROM dbo.Incident i GROUP BY i.StatusCode ORDER BY i.StatusCode')


class GroupingContract(unittest.TestCase):
    ask = support.GeneratedCountContract.ask
    execute = support.GeneratedCountContract.execute

    def setUp(self):
        support.GeneratedCountContract.setUp(self)
        original = catalog.get_active_sources()
        initial_sources = {k: dict(v) for k, v in original.sources.items()}
        initial_semantics = dict(initial_sources['incident'].get('crm_semantics', {}))
        initial_semantics.pop('grouping_columns', None)
        initial_sources['incident']['crm_semantics'] = initial_semantics
        self.initial_snapshot = replace(original, sources=initial_sources)
        sources = {k: dict(v) for k, v in self.initial_snapshot.sources.items()}
        semantics = dict(sources['incident'].get('crm_semantics', {}))
        # Explicit deployment meaning in this fixture; both physical codes exist.
        semantics['grouping_columns'] = {'وضعیت': 'StatusCode'}
        sources['incident']['crm_semantics'] = semantics
        self.snapshot = replace(self.initial_snapshot, sources=sources)
        self.current_snapshot = self.snapshot
        p = patch.object(catalog, 'get_active_sources', side_effect=lambda: self.current_snapshot)
        p.start(); self.addCleanup(p.stop)
        self.calls = []
        self.fail_first = False
        self.executor.execute = Mock(side_effect=self.execute_fixture)
        self.agent._validate_batch = Mock(wraps=self.agent._validate_batch)
        self.agent._call_generate = Mock(wraps=self.agent._call_generate)
        self.agent._call_repair = Mock(wraps=self.agent._call_repair)

    def execute_fixture(self, sql, params=None):
        self.calls.append((sql, params))
        if self.fail_first and len(self.calls) == 1:
            return ExecutionResult(False, [], [], False, 'synthetic_execution_failure', 1)
        # Counts are from five synthetic records: codes [1, 1, 2, 2, 2].
        # No SQL driver, local model, remote provider or CRM is contacted.
        import sqlglot
        tree = sqlglot.parse_one(sql, read='tsql')
        if tree.args.get('group'):
            field = tree.expressions[0].alias_or_name
            rows = [{field: 1, 'total_count': 2}, {field: 2, 'total_count': 3}]
        elif any(tree.find_all(sqlglot.exp.Count)):
            rows = [{'total_count': 5}]
        else:
            rows = [{'TicketNumber': 'SYNTH-005', 'Title': 'تیکت مصنوعی آخر'}]
        return ExecutionResult(True, list(rows[0]), rows, False, '', 1)

    @staticmethod
    def response(sql):
        return SimpleNamespace(content=json.dumps({
            'intent': 'DATA', 'answer_type': 'count', 'sql': [sql], 'clarify': None}), usage={})

    def run_case(self, stream, sql, question=QUESTION):
        self.calls.clear()
        self.synthetic.generate.reset_mock(side_effect=True)
        self.synthetic.generate.return_value = self.response(sql)
        self.agent._validate_batch.reset_mock()
        self.agent._call_generate.reset_mock()
        self.agent._call_repair.reset_mock()
        return self.ask(stream, question)

    def assert_rejected(self, result, terminal, query_executed=False):
        self.assertEqual(result['meta']['status'], 'validation_rejected')
        self.assertEqual(result['meta']['query_executed'], query_executed)
        if terminal:
            self.assertEqual(terminal['status'], 'validation_rejected')

    def test_total_cannot_replace_grouped_count(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                result, text, terminal = self.run_case(stream, TOTAL)
                self.assert_rejected(result, terminal)
                self.assertEqual(self.calls, [])
                self.assertNotIn('تعداد تیکت: 5', text)

    def test_wrong_or_extra_group_dimension_is_rejected(self):
        queries = [
            'SELECT PriorityCode, COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident GROUP BY PriorityCode',
            'SELECT StatusCode, PriorityCode, COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident GROUP BY StatusCode, PriorityCode',
            "SELECT StatusCode % 2 AS status, COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident GROUP BY StatusCode % 2",
        ]
        for stream in (False, True):
            for sql in queries:
                with self.subTest(stream=stream, sql=sql):
                    result, _, terminal = self.run_case(stream, sql)
                    self.assert_rejected(result, terminal)
                    self.assertEqual(self.calls, [])

    def test_dimension_must_be_projected_unmodified(self):
        for sql in [
            'SELECT COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident GROUP BY StatusCode',
            'SELECT MAX(StatusCode) AS status, COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident GROUP BY StatusCode',
        ]:
            for stream in (False, True):
                result, _, terminal = self.run_case(stream, sql)
                self.assert_rejected(result, terminal)
                self.assertEqual(self.calls, [])

    def test_nested_count_is_not_a_grouping_contract(self):
        sql = ('SELECT StatusCode, (SELECT COUNT_BIG(IncidentId) FROM dbo.Incident) AS total_count '
               'FROM dbo.Incident GROUP BY StatusCode')
        for stream in (False, True):
            result, _, terminal = self.run_case(stream, sql)
            self.assert_rejected(result, terminal)
            self.assertEqual(self.calls, [])

    def test_valid_grouping_returns_both_groups_and_same_request(self):
        for sql, key in ((GROUPED, 'StatusCode'), (GROUPED_ALIAS, 'status')):
            payloads = []
            for stream in (False, True):
                result, text, terminal = self.run_case(stream, sql)
                self.assertEqual(result['meta']['status'], 'done')
                self.assertEqual(result['meta']['route'], 'SQL_AGENT')
                self.assertEqual(len(self.calls), 1)
                expected = [{key: 1, 'total_count': 2}, {key: 2, 'total_count': 3}]
                self.assertEqual(result['table']['rows'], expected)
                self.assertEqual(result['meta']['row_count'], 2)
                self.assertIn('2', text); self.assertIn('3', text)
                self.synthetic.generate.assert_called_once()
                self.assertIn('REQUIRED_GROUPING', self.synthetic.generate.call_args.kwargs['system'])
                validation = self.agent._validate_batch.call_args.kwargs
                request_snapshot = self.agent._call_generate.call_args.kwargs['snapshot']
                self.assertIs(validation['snapshot'], request_snapshot)
                self.assertEqual(request_snapshot.sources, self.snapshot.sources)
                self.assertIs(request_snapshot.access_grant, self.principal.sql_grant)
                if terminal:
                    self.assertEqual(terminal['status'], 'done')
                    self.assertEqual(terminal['request_id'], result['meta']['request_id'])
                payloads.append((result['table'], text))
            self.assertEqual(payloads[0], payloads[1])

    def test_ambiguous_status_clarifies_before_provider_or_executor(self):
        self.current_snapshot = self.initial_snapshot
        for stream in (False, True):
            result, text, terminal = self.run_case(stream, TOTAL)
            self.assertEqual(result['meta']['status'], 'clarify')
            self.assertFalse(result['meta']['query_executed'])
            self.assertIn('StateCode', text); self.assertIn('StatusCode', text)
            self.synthetic.generate.assert_not_called()
            self.assertEqual(self.calls, [])
            if terminal: self.assertEqual(terminal['status'], 'clarify')

    def test_explicit_column_does_not_need_persian_label_mapping(self):
        self.current_snapshot = self.initial_snapshot
        for stream in (False, True):
            result, _, terminal = self.run_case(stream, GROUPED, 'تعداد تیکت‌ها به تفکیک StatusCode')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(len(result['table']['rows']), 2)
            if terminal: self.assertEqual(terminal['status'], 'done')

    def test_terminal_request_verbs_preserve_the_group_dimension(self):
        for question in ('تیکت‌ها را به تفکیک وضعیت بشمار',
                         'تعداد تیکت‌ها به تفکیک StatusCode را نشان بده'):
            for stream in (False, True):
                result, _, terminal = self.run_case(stream, GROUPED, question)
                self.assertEqual(result['meta']['status'], 'done')
                self.assertEqual(result['table']['rows'], [
                    {'StatusCode': 1, 'total_count': 2}, {'StatusCode': 2, 'total_count': 3}])
                if terminal: self.assertEqual(terminal['status'], 'done')

    def test_unavailable_or_unsupported_dimension_does_not_fall_back(self):
        sources = {k: dict(v) for k, v in self.snapshot.sources.items()}
        sources['incident']['columns'] = [c for c in sources['incident']['columns'] if c != 'StatusCode']
        self.current_snapshot = replace(self.snapshot, sources=sources)
        for question in (QUESTION, 'تعداد تیکت‌ها به تفکیک StatusCode', 'تعداد تیکت‌ها به تفکیک ماه'):
            for stream in (False, True):
                result, _, terminal = self.run_case(stream, TOTAL, question)
                self.assertEqual(result['meta']['status'], 'clarify')
                self.synthetic.generate.assert_not_called()
                self.assertEqual(self.calls, [])
                if terminal: self.assertEqual(terminal['status'], 'clarify')

    def test_invalid_repair_never_executes_its_sql(self):
        self.fail_first = True
        for repaired in (TOTAL, GROUPED.replace('StatusCode', 'PriorityCode')):
            for stream in (False, True):
                self.calls.clear(); self.synthetic.generate.reset_mock()
                self.synthetic.generate.side_effect = [self.response(GROUPED), self.response(repaired)]
                result, _, terminal = self.ask(stream, QUESTION)
                # Only the first, valid SQL was attempted and failed. The
                # query_executed flag must not erase that existing contract.
                self.assert_rejected(result, terminal, query_executed=True)
                self.assertEqual(len(self.calls), 1)
                self.assertIn('GROUP BY StatusCode', self.calls[0][0])
                self.assertEqual(self.synthetic.generate.call_count, 2)

    def test_valid_repair_keeps_provider_snapshot_and_grouping_contract(self):
        self.fail_first = True
        for stream in (False, True):
            self.calls.clear(); self.agent._validate_batch.reset_mock()
            self.synthetic.generate.reset_mock()
            def reply(question, **kwargs):
                # A later catalog read would be ambiguous; this request must
                # continue with its original immutable snapshot and contract.
                self.current_snapshot = self.initial_snapshot
                return self.response(GROUPED if len(self.calls) == 0 else GROUPED_ALIAS)
            self.current_snapshot = self.snapshot
            self.synthetic.generate.side_effect = reply
            result, text, terminal = self.ask(stream, QUESTION)
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(result['table']['rows'], [{'status': 1, 'total_count': 2}, {'status': 2, 'total_count': 3}])
            self.assertEqual(len(self.calls), 2)
            self.assertEqual(self.synthetic.generate.call_count, 2)
            for call in self.synthetic.generate.call_args_list:
                self.assertIn('REQUIRED_GROUPING', call.kwargs['system'])
                self.assertIn('StatusCode', call.kwargs['system'])
            validations = self.agent._validate_batch.call_args_list
            self.assertEqual(len(validations), 2)
            request_snapshot = self.agent._call_generate.call_args.kwargs['snapshot']
            for call in validations: self.assertIs(call.kwargs['snapshot'], request_snapshot)
            self.assertIs(self.agent._call_repair.call_args.kwargs['snapshot'], request_snapshot)
            self.assertEqual(request_snapshot.sources, self.snapshot.sources)
            self.assertEqual(validations[0].kwargs['question_contract'], validations[1].kwargs['question_contract'])
            if terminal: self.assertEqual(terminal['status'], 'done')

    def test_failure_after_valid_repair_is_not_done_or_zero(self):
        self.executor.execute.side_effect = lambda *a, **k: ExecutionResult(False, [], [], False, 'synthetic_failure', 1)
        for stream in (False, True):
            self.synthetic.generate.side_effect = None
            self.synthetic.generate.return_value = self.response(GROUPED)
            result, text, terminal = self.ask(stream, QUESTION)
            self.assertEqual(result['meta']['status'], 'execution_failed')
            self.assertNotIn('تعداد تیکت: 0', text)
            if terminal: self.assertEqual(terminal['status'], 'execution_failed')

    def test_format_retry_preserves_grouping_and_request_snapshot(self):
        for stream in (False, True):
            self.calls.clear(); self.agent._call_generate.reset_mock()
            self.synthetic.generate.reset_mock()
            self.synthetic.generate.side_effect = [
                SimpleNamespace(content='{invalid_json', usage={}), self.response(GROUPED)]
            result, _, terminal = self.ask(stream, QUESTION)
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(self.synthetic.generate.call_count, 2)
            inputs = self.agent._call_generate.call_args_list
            self.assertIs(inputs[0].kwargs['snapshot'], inputs[1].kwargs['snapshot'])
            self.assertEqual(inputs[0].kwargs['grouping'], inputs[1].kwargs['grouping'])
            for call in self.synthetic.generate.call_args_list:
                self.assertIn('REQUIRED_GROUPING', call.kwargs['system'])
            if terminal: self.assertEqual(terminal['status'], 'done')

    def test_valid_count_and_latest_batch_preserves_both_results(self):
        latest = 'SELECT TOP 1 TicketNumber, Title FROM dbo.Incident ORDER BY CreatedOn DESC'
        for stream in (False, True):
            self.calls.clear()
            self.synthetic.generate.return_value = SimpleNamespace(content=json.dumps({
                'intent': 'DATA', 'answer_type': 'list', 'sql': [TOTAL, latest], 'clarify': None}), usage={})
            result, text, terminal = self.ask(stream, 'تعداد و آخرین تیکت را بگو')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(len(self.calls), 2)
            self.assertIn('5', text)
            self.assertIn('SYNTH-005', text)
            self.assertIn('تیکت مصنوعی آخر', text)
            if terminal: self.assertEqual(terminal['status'], 'done')

    def test_scalar_total_and_count_latest_contract_are_preserved(self):
        for stream in (False, True):
            result, _, terminal = self.run_case(stream, TOTAL, 'تیکت‌ها را بشمار')
            self.assertEqual(result['meta']['status'], 'done')
            self.assertEqual(result['table']['rows'], [{'total_count': 5}])
            if terminal: self.assertEqual(terminal['status'], 'done')
            self.calls.clear()
            self.synthetic.generate.return_value = self.response(
                'SELECT TOP 1 TicketNumber FROM dbo.Incident ORDER BY CreatedOn DESC')
            result, _, terminal = self.ask(stream, 'تعداد و آخرین تیکت را بگو')
            self.assert_rejected(result, terminal)
            self.assertEqual(self.calls, [])


if __name__ == '__main__': unittest.main(verbosity=2)
