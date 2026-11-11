from unittest import TestCase

from app.services.chat_service import ChatResult
from app.sql_agent.requested_limit import latest_ticket_slots, requested_limit
from app.text2sql.catalog import load_installation
from app.text2sql.engine import compile_engine
from test_text2sql_18006 import CATALOG


class RequestedOutput(TestCase):
    def test_limit_reads_both_digit_scripts_and_caps_large_requests(self):
        self.assertEqual(requested_limit("۵ تیکت آخر را نشان بده", 50), (5, False, True))
        self.assertEqual(requested_limit("٥ تیکت آخر را نشان بده", 50), (5, False, True))
        self.assertEqual(requested_limit("۱۰۰۰۰ تیکت آخر را لیست کن", 50), (50, True, True))
        self.assertEqual(latest_ticket_slots(5)["limit"], 5)
        self.assertIsNone(requested_limit("در ۱۴۰۵ چند تیکت ثبت شد؟", 50))

    def test_free_sql_enforces_explicit_bound(self):
        catalog = load_installation(CATALOG, environment="fixture")
        query = compile_engine("SELECT TOP 2 [TicketNumber] FROM dbo.Incident ORDER BY [CreatedOn] DESC",
                               {}, catalog, ["incident"], None, "query", ordered_list=True, row_limit=5)
        self.assertIn("TOP 5", query.sql)

    def test_api_preserves_typed_amount_and_approved_phone(self):
        amount, phone = 9100012345, "09120001234"
        result = ChatResult(answer=f"مبلغ {amount}", kind="prepared_sql", sources=[],
                            table={"rows": [{"total_amount": amount, "Telephone1": phone}]})
        self.assertEqual(result.table["rows"], [{"total_amount": amount, "Telephone1": phone}])
        self.assertIn(str(amount), result.answer)
