"""Offline reproducing test for Commit F: dependent questions and trend comparison without causality claims."""
import unittest

from app.services.conversation_flow import plan_turn


class TestDependentQueryAndTrend(unittest.TestCase):

    def test_why_increased_gives_descriptive_summary_without_absolute_causality(self):
        sql = {
            'entity': 'incident',
            'operation': 'count',
            'question': 'این ماه چند تیکت ثبت شده؟',
            'bound_customer': None,
            'refinable': True,
        }
        context = {
            'dialogue_v1': {
                'version': 1,
                'last_turn': {'turn': 1},
                'sql': sql
            }
        }
        plan = plan_turn('چرا زیاد شد؟', context, history=[], session_id='test-sess', version=2)

        self.assertEqual(plan.route, 'LOCAL')
        self.assertIn('خدمات', plan.answer)
        self.assertIn('علت قطعی', plan.answer)
        self.assertEqual(plan.reason, 'causal_analysis_descriptive_summary')


if __name__ == '__main__':
    unittest.main()
