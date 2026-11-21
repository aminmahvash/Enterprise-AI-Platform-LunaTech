"""Finding D: date basis follows validated SQL sources even without an entity."""
import json
import unittest
from dataclasses import replace
from datetime import date
from unittest.mock import patch
import test_sql_agent_finding_a as support
from app.sql_agent import catalog
from app.sql_agent.executor import ExecutionResult
from app.sql_agent.semantic_request import parse_request
from app.providers.base import ModelResponse
from app.services import timefilter

START, END = '2026-01-01', '2026-02-01'
ACCOUNT = "SELECT TOP 2 Name FROM dbo.Account WHERE CreatedOn >= '2026-01-01' AND CreatedOn < '2026-02-01' ORDER BY AccountId"
CONTACT = ACCOUNT.replace('Name', 'FullName').replace('Account', 'Contact')


class TemporalSourceFinding(support.OfflineFixture, unittest.TestCase):
    def snapshot(self, *, utc=False, column='CreatedOn', omit_column=False):
        original = catalog.get_active_sources()
        sources = {k: dict(v) for k, v in original.sources.items()}
        sources['account']['crm_semantics'] = dict(sources['account']['crm_semantics'], timezone='UTC' if utc else 'unconfirmed')
        sources['account']['semantic'] = dict(sources['account']['semantic'], created_column=column)
        if omit_column:sources['account']['columns'] = [c for c in sources['account']['columns'] if c != 'CreatedOn']
        return replace(original, sources=sources)

    def test_empty_entity_does_not_bypass_unconfirmed_or_missing_basis(self):
        for options in ({}, {'utc': True, 'column': 'ModifiedOn'}, {'utc': True, 'omit_column': True}):
            with self.subTest(options=options):
                self.reset_spies([ACCOUNT])
                snapshot = self.snapshot(**options)
                self.assertEqual(parse_request('پرسش بازه‌دار', snapshot).entity, '')
                result = self.agent.answer('پرسش بازه‌دار', snapshot=snapshot, start_date=START, end_date=END)
                self.assertEqual(result['meta']['status'], 'validation_rejected', result)
                self.assertFalse(result['meta']['query_executed'])
                self.assertEqual(self.provider.generate.call_count, 1)
                self.executor.execute.assert_not_called()

    def test_all_batch_sources_are_checked_before_any_execution(self):
        self.reset_spies()
        self.provider.generate.side_effect = lambda *a, **k: ModelResponse(json.dumps(dict(
            intent='DATA', answer_type='list', sql=[ACCOUNT, CONTACT], clarify=None)), provider='local', model='fixture-model')
        result = self.agent.answer('پرسش بازه‌دار', snapshot=self.snapshot(utc=True), start_date=START, end_date=END)
        self.assertEqual(result['meta']['status'], 'validation_rejected', result)
        self.assertFalse(result['meta']['query_executed'])
        self.assertEqual(self.provider.generate.call_count, 1)
        self.executor.execute.assert_not_called()

    def test_repair_cannot_switch_to_a_source_without_approved_time_basis(self):
        self.reset_spies([ACCOUNT, CONTACT])
        self.executor.execute.side_effect = [ExecutionResult(False, [], [], False, 'synthetic_failure', 1),
            ExecutionResult(True, ['FullName'], [{'FullName': 'مخاطب نمونه'}], False, '', 1)]
        with patch.object(self.agent, '_call_generate', wraps=self.agent._call_generate) as gen, patch.object(
                self.agent, '_call_repair', wraps=self.agent._call_repair) as repair:
            result = self.agent.answer('پرسش بازه‌دار', snapshot=self.snapshot(utc=True), start_date=START, end_date=END)
        self.assertEqual(result['meta']['status'], 'validation_rejected', result)
        self.assertTrue(result['meta']['query_executed'])
        self.assertEqual(self.provider.generate.call_count, 2)
        self.assertEqual(self.executor.execute.call_count, 1)
        self.assertIs(gen.call_args.kwargs['snapshot'], repair.call_args.kwargs['snapshot'])
        self.assertIs(gen.call_args.kwargs['semantic_request'], repair.call_args.kwargs['semantic_request'])

    def test_empty_entity_with_approved_fixture_keeps_bound_parameters(self):
        self.reset_spies([ACCOUNT])
        result = self.agent.answer('پرسش بازه‌دار', snapshot=self.snapshot(utc=True), start_date=START, end_date=END)
        self.assertEqual(result['meta']['status'], 'done', result)
        self.assertEqual(self.provider.generate.call_count, 1)
        self.assertEqual(self.executor.execute.call_count, 1)
        self.assertEqual(self.executor.execute.call_args.args[1], [START, END])

    def test_normal_sse_and_history_stop_unconfirmed_dates_consistently(self):
        answers = []
        for stream in (False, True):
            self.reset_spies([ACCOUNT])
            with patch.object(timefilter, 'tehran_today', return_value=date(2026, 10, 27)):
                result, answer, events = self.visible('فهرست مشتریان دیروز', stream)
            self.assertEqual(result['meta']['reason'], 'date_configuration_unverified')
            self.assertEqual(result['meta']['status'], 'clarify')
            self.assertFalse(result['meta']['query_executed'])
            self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()
            history = self.service._sessions.get(result['session_id'])
            self.assertEqual([item['role'] for item in history], ['user', 'assistant'])
            self.assertEqual(history[0]['content'], 'فهرست مشتریان دیروز')
            self.assertEqual(history[1]['content'], answer)
            self.assertEqual(history[1]['meta']['status'], 'clarify')
            if events:self.assertEqual(events[-1]['status'], 'clarify')
            answers.append(answer)
        self.assertEqual(answers[0], answers[1])


if __name__ == '__main__':unittest.main()
