"""Approved status morphology, no new status mapping or source permission."""
import unittest
from dataclasses import replace
import test_sql_agent_finding_a as support
from app.sql_agent import catalog
from app.sql_agent.semantic_request import parse_request


class StatusParticiple(support.OfflineFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.executor.execute.side_effect = self.execute_fixture

    def test_approved_status_participle_preserves_list_count_and_filter_in_both_transports(self):
        for count in (False, True):
            question = 'تعداد فرصتهای برنده شده' if count else 'فهرست فرصتهای برنده شده'
            query = ('SELECT COUNT(*) AS n FROM dbo.OpportunityBase WHERE StatusCode=3' if count else
                     'SELECT TOP 200 OpportunityId,Name,StatusCode FROM dbo.OpportunityBase WHERE StatusCode=3 ORDER BY OpportunityId')
            for stream in (False, True):
                with self.subTest(count=count, stream=stream):
                    self.reset_spies([query])
                    result, answer, events = self.visible(question, stream)
                    self.assertEqual(result['meta']['status'], 'done')
                    self.assertEqual(result['meta']['answer_type'], 'count' if count else 'list')
                    self.assertEqual(self.executor.execute.call_count, 1)
                    self.assertIn('StatusCode', self.executor.execute.call_args.args[0])
                    if count: self.assertEqual(next(iter(result['table']['rows'][0].values())), 1)
                    else:
                        self.assertEqual(len(result['table']['rows']), 1)
                        self.assertEqual(result['table']['rows'][0]['StatusCode'], 3)
                    if events: self.assertEqual(events[-1]['status'], 'done')

    def test_required_status_cannot_be_dropped_by_the_model(self):
        self.reset_spies(['SELECT TOP 200 OpportunityId,Name FROM dbo.OpportunityBase ORDER BY OpportunityId'])
        result, _, _ = self.visible('فهرست فرصتهای برنده شده', False)
        self.assertEqual(result['meta']['status'], 'validation_rejected')
        self.executor.execute.assert_not_called()

    def test_unknown_name_or_negation_is_not_removed_as_participle_noise(self):
        for question in ('فهرست فرصتهای برنده شده نمونه', 'فهرست فرصتهای برنده نشده'):
            self.reset_spies()
            result, _, _ = self.visible(question, False)
            self.assertIn(result['meta']['status'], ('clarify', 'unsupported'))
            self.provider.generate.assert_not_called()
            self.executor.execute.assert_not_called()

    def test_status_words_inside_an_explicit_name_remain_only_name_literals(self):
        snapshot = catalog.get_active_sources()
        question = 'فهرست فرصتها با نام «برنده شده»'
        request = parse_request(question, snapshot)
        self.assertFalse(request.issue)
        self.assertEqual([(p.column, p.operator, p.values) for p in request.predicates], [('Name', 'eq', ('برنده شده',))])
        self.reset_spies(["SELECT TOP 200 OpportunityId,Name FROM dbo.OpportunityBase WHERE Name=N'برنده شده' ORDER BY OpportunityId"])
        result, _, _ = self.visible(question, False)
        # Baseline's separate legacy question/status guard rejects this name
        # even though parse_request correctly preserves it. Changing that
        # validator is forbidden in this mission; keep the observed safe stop.
        self.assertEqual(result['meta']['status'], 'validation_rejected')
        self.executor.execute.assert_not_called()

    def test_unverified_metadata_does_not_acquire_a_mapping_from_the_suffix(self):
        snapshot = catalog.get_active_sources()
        sources = dict(snapshot.sources)
        spec = dict(sources['opportunity'])
        options = dict(spec['option_values'])
        options['StatusCode'] = dict(options['StatusCode'], status='unconfirmed')
        spec['option_values'] = options
        sources['opportunity'] = spec
        fixture = replace(snapshot, sources=catalog._freeze(sources))
        request = parse_request('فهرست فرصتهای برنده شده', fixture)
        self.assertEqual(request.issue, 'status_unverified')
        self.provider.generate.assert_not_called()
        self.executor.execute.assert_not_called()


if __name__ == '__main__': unittest.main()
