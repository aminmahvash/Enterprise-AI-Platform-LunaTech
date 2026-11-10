"""Offline contracts for the prepared-to-engine bridge."""
from types import SimpleNamespace
import unittest

from app.core.config import Settings
from app.sql_agent.unified_chat import can_dispatch, engine_response, invoice_total_slots, ordinary_table, prepared_intent_gap
from app.sql_agent.pending_company import consume


class UnifiedOwnerChat(unittest.TestCase):
    def setUp(self):
        self.snapshot = SimpleNamespace(
            owner_decisions={"sales_read_v1": True},
            sources={
                "incident": {"columns": ("OwnerId", "StateCode", "CustomerId", "CustomerIdType")},
                "invoice": {"columns": ("InvoiceId", "CustomerId", "CustomerIdType", "TotalAmount", "TransactionCurrencyId")},
                "account": {"columns": ("AccountId", "Name")},
            },
        )

    def test_flags_are_off_by_default(self):
        settings = Settings(_env_file=None, text2sql_enabled=False)
        self.assertFalse(settings.unified_chat_enabled)

    def test_structural_company_total_keeps_name_and_original_operation(self):
        variants = [
            ("جمع فاکتور های ثبت شده نمونه نو چند میشود؟", "نمونه نو"),
            ("جمع فاکتور های شرکت نمونه نو چنده؟", "شرکت نمونه نو"),
            ("جمع فاکتورهای این شرکت چنده؟", ""),
        ]
        for question, expected in variants:
            with self.subTest(question=question):
                slots = invoice_total_slots(question, self.snapshot)
                self.assertEqual(slots["operation"], "sum")
                self.assertEqual(slots["name"], expected)
        pending = {"turn": 1, "question": variants[-1][0], "options": []}
        resumed = consume(pending, 2, "شرکت نمونه نو")
        self.assertTrue(invoice_total_slots(resumed, self.snapshot)["name"].endswith("نمونه نو"))
        self.assertIsNone(invoice_total_slots("جمع مبلغ فاکتورهای باز نمونه نو", self.snapshot))

    def test_fallback_requires_exact_intent_refusal_and_no_read(self):
        gap = {"status": "unsupported", "reason": "unsupported_intent", "query_executed": False}
        self.assertTrue(can_dispatch(gap, "هر مالک چند تیکت باز دارد؟"))
        for reason in ("reference_scope_unavailable", "budget_exhausted", "phone_contract", "permission", "write_intent"):
            self.assertFalse(can_dispatch({**gap, "reason": reason}, "هر مالک چند تیکت باز دارد؟"))
        self.assertFalse(can_dispatch({**gap, "status": "done"}, "هر مالک چند تیکت باز دارد؟"))
        self.assertFalse(can_dispatch({**gap, "query_executed": True}, "هر مالک چند تیکت باز دارد؟"))
        self.assertFalse(can_dispatch(gap, "شماره تلفن هر مشتری را نشان بده"))
        self.assertFalse(can_dispatch(gap, "تیکت را حذف کن"))

    def test_only_approved_group_capabilities_can_be_admitted(self):
        self.assertTrue(prepared_intent_gap("هر مالک چند تیکت باز دارد؟", self.snapshot))
        self.assertTrue(prepared_intent_gap("۵ مشتری با بیشترین تیکت با اسم", self.snapshot))
        self.assertFalse(prepared_intent_gap("تیکت‌های باز را نشان بده", self.snapshot))
        self.snapshot.sources["incident"]["columns"] = ("StateCode",)
        self.assertFalse(prepared_intent_gap("هر مالک چند تیکت باز دارد؟", self.snapshot))

    def test_normal_envelope_prefers_verified_display_labels(self):
        reply = {"status": "done", "code": "done", "answer": "نتیجه",
                 "table": {"columns": ["OwnerId"], "rows": [["private-id"]]},
                 "display_table": {"columns": ["نام مالک"], "rows": [["نمونه"]]}}
        self.assertEqual(ordinary_table(reply), {"columns": ["نام مالک"], "rows": [{"نام مالک": "نمونه"}]})
        self.assertEqual(engine_response(reply), ("نتیجه", "done", []))
        ambiguity = {"status": "clarification", "code": "ambiguity", "answer": ""}
        self.assertTrue(engine_response(ambiguity)[2])


if __name__ == "__main__":
    unittest.main()
