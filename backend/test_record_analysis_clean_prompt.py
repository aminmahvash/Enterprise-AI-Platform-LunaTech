"""Offline reproducing test for Commit D: static text removal from record analysis prompt."""
import unittest

from app.sql_agent.record_analysis import SYSTEM, clean_text


class TestRecordAnalysisCleanPrompt(unittest.TestCase):

    def test_ssrs_and_word_template_removed_from_system_prompt(self):
        self.assertNotIn('SSRS', SYSTEM)
        self.assertNotIn('Word Template', SYSTEM)
        self.assertNotIn('جهت صفحه', SYSTEM)

    def test_clean_text_preserves_persian_and_redacts_secrets(self):
        sample = 'سلام این یک تیکت است. API key: AIzaSyD39samplekey123456789'
        cleaned = clean_text(sample)
        self.assertIn('سلام این یک تیکت است.', cleaned)
        self.assertNotIn('AIzaSyD39samplekey123456789', cleaned)
        self.assertIn('[REDACTED]', cleaned)


if __name__ == '__main__':
    unittest.main()
