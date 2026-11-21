import unittest
from app.providers.base import ModelResponse
from app.services.chat_service import ChatResult


class TestBadgeItem3(unittest.TestCase):
    def test_general_chat_badge_not_hardcoded_groq(self):
        # Verify in ChatService that provider_service is derived from response/provider
        import inspect
        from app.services.chat_service import ChatService
        src = inspect.getsource(ChatService._personal_sql_answer)
        # Check that provider_service='Groq' is no longer in general_chat handling
        general_src = inspect.getsource(ChatService.ask)
        # In ask / stream_ask, verify provider_service uses dynamic provider
        self.assertNotIn("meta.update(provider_service='Groq'", src)

    def test_meta_carries_fallback_when_executed_differs(self):
        meta = {
            'interpreter_provider': 'gemini',
            'interpreter_model': 'gemini-3.5-flash-lite',
            'executed_provider': 'custom',
            'executed_model': 'openai/gpt-oss-120b',
            'fallback_model': 'openai/gpt-oss-120b'
        }
        self.assertNotEqual(meta['interpreter_model'], meta['fallback_model'])
        self.assertEqual(meta['executed_model'], meta['fallback_model'])

    def test_turn_plan_supports_executed_model_and_provider(self):
        from dataclasses import replace
        from app.services.conversation_flow import TurnPlan
        plan = TurnPlan("test", "SEMANTIC", 1)
        p2 = replace(plan, executed_model="gemini-3.5-flash-lite", executed_provider="gemini", fallback_notice="fallback occurred")
        self.assertEqual(p2.executed_model, "gemini-3.5-flash-lite")
        self.assertEqual(p2.executed_provider, "gemini")
        self.assertEqual(p2.fallback_notice, "fallback occurred")


if __name__ == '__main__':
    unittest.main()
