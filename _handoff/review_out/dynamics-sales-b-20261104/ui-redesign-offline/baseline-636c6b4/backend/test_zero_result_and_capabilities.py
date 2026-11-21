"""Offline reproducing test for Commit E: zero-result clear sentence, capped list, and grounded capabilities."""
import unittest
from types import SimpleNamespace

from app.services.chat_service import _format_capabilities_answer
from app.sql_agent.sales_documents import envelope


class TestZeroResultAndCapabilities(unittest.TestCase):

    def test_capabilities_no_overclaims(self):
        text = _format_capabilities_answer()
        # Overclaims that must not exist
        self.assertNotIn("پرونده ۳۶۰ درجه", text)
        self.assertNotIn("پایگاه دانش", text)
        self.assertNotIn("وظایف پرسنل", text)
        self.assertNotIn("اسناد سازمانی", text)

        # Truthful pilot boundaries
        self.assertIn("فقط‌خواندنی", text)
        self.assertIn("Incident", text)
        self.assertIn("Opportunity", text)
        self.assertIn("Lead", text)
        self.assertIn("Account", text)

    def test_envelope_empty_rows_yields_no_table(self):
        service = SimpleNamespace(
            _snapshot=SimpleNamespace(
                sources={'incident': {'physical_name': 'Incident', 'columns': ['IncidentId', 'Title'], 'option_values': {}}}
            ),
            _request_id='test-rid'
        )
        res = envelope(service, 'incident', [], ['IncidentId', 'Title'], {}, 'پاسخی یافت نشد.', result_id='abc')
        self.assertIsNone(res['table'])
        self.assertIsNone(res['meta']['result_id'])


if __name__ == '__main__':
    unittest.main()
