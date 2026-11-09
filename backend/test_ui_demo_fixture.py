"""Check the TEST preview against the real chat response envelope."""
import json
from pathlib import Path
import unittest

from app.schemas.chat import ChatResponse


class UiDemoFixtureTests(unittest.TestCase):
    def test_preview_responses_match_chat_schema(self):
        path = Path(__file__).resolve().parents[1] / "frontend/tests/fixtures/demo-chat.json"
        responses = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(responses), {"list", "record", "clarification", "error"})
        for name, raw in responses.items():
            with self.subTest(case=name):
                self.assertEqual(set(raw), set(ChatResponse.model_fields))
                response = ChatResponse.model_validate(raw, strict=True)
                self.assertEqual(response.model_dump(), raw)
                self.assertIn("TEST", response.answer)
        record = ChatResponse.model_validate(responses["record"])
        self.assertEqual(record.meta["row_count"], len(record.table["rows"]))
        self.assertEqual(record.meta["row_count"], 1)
        self.assertEqual(len(record.sources), 2)
        self.assertRegex(record.meta["trace_id"], r"^[0-9a-f]{12}$")
        for heading in ("واقعیت ثبت‌شده", "برداشت مشروط", "راهنمای حل مشکل / پیشنهاد"):
            self.assertIn("### " + heading, record.answer)
        self.assertTrue(record.meta["related_tables"][0]["rows"][0]["Subject"].startswith("TEST · "))


if __name__ == "__main__":
    unittest.main()
