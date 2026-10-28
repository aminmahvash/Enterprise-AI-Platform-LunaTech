"""Prompt scope is an optimization; authorization uses the original snapshot."""
import unittest
from unittest.mock import patch
import test_sql_agent_finding_a as support
from app.sql_agent import catalog, prompts
from app.sql_agent.executor import ExecutionResult
from app.sql_agent.semantic_request import SemanticRequest


class PromptScope(support.OfflineFixture, unittest.TestCase):
    def test_single_entity_generation_omits_unrelated_schema(self):
        self.reset_spies(['SELECT COUNT(*) AS n FROM dbo.Contact'])
        snapshot = catalog.get_active_sources()
        result = self.agent.answer('تعداد اشخاص را بشمار', snapshot=snapshot)
        self.assertEqual(result['meta']['status'], 'done')
        self.assertEqual(self.provider.generate.call_count, 1)
        self.assertEqual(self.executor.execute.call_count, 1)
        system = self.provider.generate.call_args.kwargs['system']
        self.assertIn('SQL=dbo.Contact', system)
        self.assertNotIn('SQL=dbo.Account', system)

    def test_repair_keeps_original_snapshot_contract_and_same_prompt_scope(self):
        self.reset_spies(['SELECT COUNT(*) AS n FROM dbo.Contact'] * 2)
        snapshot = catalog.get_active_sources()
        self.executor.execute.side_effect = [ExecutionResult(False, [], [], False, 'SYNTHETIC_FAILURE', 1),
                                            ExecutionResult(True, ['n'], [{'n': 3}], False, '', 1)]
        with patch.object(prompts, 'build_system_prompt', wraps=prompts.build_system_prompt) as builder:
            result = self.agent.answer('تعداد اشخاص را بشمار', snapshot=snapshot,
                history=[{'role': 'assistant', 'content': 'SYNTHETIC_CRM_ROW_SENTINEL'}])
        self.assertEqual(result['meta']['status'], 'done')
        self.assertEqual(self.provider.generate.call_count, 2)
        self.assertEqual(self.executor.execute.call_count, 2)
        self.assertTrue(all(c.kwargs['snapshot'] is snapshot for c in builder.call_args_list))
        systems = [c.kwargs['system'] for c in self.provider.generate.call_args_list]
        self.assertEqual(systems[0], systems[1])
        for system in systems:
            self.assertIn('REQUEST_CONTRACT=', system)
            self.assertNotIn('SQL=dbo.Account', system)
            self.assertNotIn('SYNTHETIC_CRM_ROW_SENTINEL', system)

    def test_multiple_or_unrecognized_entities_keep_full_approved_context(self):
        snapshot = catalog.get_active_sources()
        for question, request in (
            ('نام اشخاص و مشتریان سازمانی', SemanticRequest(entity='contact', operation='list')),
            ('پرسش مبهم نمونه', SemanticRequest()),
            ('نام اشخاص', SemanticRequest(entity='contact', issue='scope_unverified')),
        ):
            keys = prompts.request_source_keys(question, request, snapshot)
            self.assertIsNone(keys)
            system = prompts.build_system_prompt('2026-10-28', '1405/08/06', 'ندارد', snapshot=snapshot, source_keys=keys)
            self.assertIn('SQL=dbo.Contact', system)
            self.assertIn('SQL=dbo.Account', system)

    def test_prompt_subset_never_changes_the_authorization_snapshot(self):
        from app.sql_agent.validator import validate_and_bound
        snapshot = catalog.get_active_sources()
        sources, relations = snapshot.sources, snapshot.relationships
        full = prompts.build_system_prompt('2026-10-28', '1405/08/06', 'ندارد', snapshot=snapshot)
        limited = prompts.build_system_prompt('2026-10-28', '1405/08/06', 'ندارد', snapshot=snapshot, source_keys=('contact',))
        self.assertLess(len(limited), len(full))
        self.assertIs(snapshot.sources, sources)
        self.assertIs(snapshot.relationships, relations)
        # Validation still receives the unchanged full grant/catalog.
        bounded = validate_and_bound('SELECT TOP 1 AccountId FROM dbo.Account ORDER BY AccountId', snapshot=snapshot)
        self.assertIn('Account', bounded)
        self.executor.execute.assert_not_called()

    def test_invalid_prompt_subset_fails_closed(self):
        snapshot = catalog.get_active_sources()
        with self.assertRaises(ValueError):
            prompts.build_system_prompt('2026-10-28', '1405/08/06', 'ندارد', snapshot=snapshot, source_keys=('not_allowed',))
        self.provider.generate.assert_not_called()
        self.executor.execute.assert_not_called()


if __name__ == '__main__': unittest.main()
