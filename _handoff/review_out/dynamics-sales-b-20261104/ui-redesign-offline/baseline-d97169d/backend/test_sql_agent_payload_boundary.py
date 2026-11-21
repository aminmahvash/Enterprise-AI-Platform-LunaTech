"""Provider payload boundary; only synthetic rows/errors, no live I/O."""
import unittest
import test_sql_agent_finding_a as support
from app.sql_agent import catalog
from app.sql_agent.executor import ExecutionResult

SQL = 'SELECT COUNT(*) AS n FROM dbo.Contact'


class ProviderPayloadBoundary(support.OfflineFixture, unittest.TestCase):
    def test_conversation_rows_and_transcript_are_not_sent_to_any_provider(self):
        self.agent._settings.sql_agent_cloud_schema_approved = True  # Synthetic fixture only.
        for name in ('local', 'groq', 'custom'):
            with self.subTest(provider=name):
                self.reset_spies([SQL])
                self.provider.name = name
                result = self.agent.answer('تعداد اشخاص را بشمار', snapshot=catalog.get_active_sources(),
                    history=[{'role': 'user', 'content': 'SYNTHETIC_PRIOR_TRANSCRIPT'},
                             {'role': 'assistant', 'content': 'SYNTHETIC_CRM_ROW_SENTINEL'}])
                self.assertEqual(result['meta']['status'], 'done', result)
                self.assertEqual(self.provider.generate.call_count, 1)
                self.assertEqual(self.executor.execute.call_count, 1)
                payload = repr(self.provider.generate.call_args)
                self.assertNotIn('SYNTHETIC_CRM_ROW_SENTINEL', payload)
                self.assertNotIn('SYNTHETIC_PRIOR_TRANSCRIPT', payload)

    def test_raw_driver_error_is_never_a_repair_payload_for_any_provider(self):
        self.agent._settings.sql_agent_cloud_schema_approved = True  # Synthetic fixture only.
        for name in ('local', 'groq', 'custom'):
            with self.subTest(provider=name):
                self.reset_spies([SQL, SQL])
                self.provider.name = name
                self.executor.execute.side_effect = [
                    ExecutionResult(False, [], [], False, 'SYNTHETIC_DRIVER_ROW_SENTINEL', 1),
                    ExecutionResult(True, ['n'], [{'n': 1}], False, '', 1)]
                result = self.agent.answer('تعداد اشخاص را بشمار', snapshot=catalog.get_active_sources())
                self.assertEqual(result['meta']['status'], 'done', result)
                self.assertEqual(self.provider.generate.call_count, 2)
                self.assertEqual(self.executor.execute.call_count, 2)
                for call in self.provider.generate.call_args_list:
                    self.assertNotIn('SYNTHETIC_DRIVER_ROW_SENTINEL', repr(call))
                self.assertIn('EXECUTION_FAILED', self.provider.generate.call_args.args[0])


if __name__ == '__main__':unittest.main()
