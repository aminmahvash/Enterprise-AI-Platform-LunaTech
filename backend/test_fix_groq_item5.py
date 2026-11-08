import unittest
from unittest.mock import patch, MagicMock
from app.providers.openai import OpenAIProvider
from app.core.config import Settings


class TestGroqItem5(unittest.TestCase):
    def setUp(self):
        self.settings = Settings()
        self.provider = OpenAIProvider(
            self.settings,
            model="openai/gpt-oss-120b",
            api_key="gsk-test",
            base_url="https://api.groq.com/openai/v1",
            provider_name="custom"
        )

    def test_gpt_oss_is_recognized_as_reasoning_model(self):
        self.assertTrue(self.provider._is_reasoning_model())

    def test_payload_sets_low_reasoning_effort_for_groq(self):
        payload = self.provider._payload([{"role": "user", "content": "hi"}], 100)
        self.assertEqual(payload.get("reasoning_effort"), "low")
        self.assertNotIn("max_tokens", payload)
        self.assertGreaterEqual(payload.get("max_completion_tokens", 0), 2048)

    def test_groq_payload_never_sets_minimal_effort(self):
        payload = self.provider._payload([{"role": "user", "content": "test"}], 500)
        self.assertNotEqual(payload.get("reasoning_effort"), "minimal")

    def test_completion_extracts_reasoning_and_content(self):
        mock_resp = {
            "choices": [{"message": {"role": "assistant", "content": "سلام", "reasoning": "thought"}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 50, "completion_tokens_details": {"reasoning_tokens": 30}}
        }
        with patch.object(self.provider, "_post_chat", return_value=mock_resp):
            res = self.provider.chat([{"role": "user", "content": "سلام"}])
            self.assertEqual(res.content, "سلام")
            self.assertEqual(res.usage.get("reasoning_tokens"), 30)


if __name__ == '__main__':
    unittest.main()
