from types import SimpleNamespace
from unittest import TestCase

from app.sql_agent.concept_scope import missing_reference
from app.sql_agent.unified_chat import compound_metrics, invoice_total_slots, lead_new_state, prepared_intent_gap
from app.text2sql.catalog import load_installation
from app.text2sql.engine import Engine, compile_engine
from test_text2sql_18006 import CATALOG


class Routing(TestCase):
    def setUp(self):
        self.catalog = load_installation(CATALOG.with_name("lunatech-review.json"), environment="live")
        self.engine = object.__new__(Engine)
        self.engine.installation = self.catalog
        self.engine.entity_codes = {"1": "account", "2": "contact"}
        self.snapshot = SimpleNamespace(sources=self.catalog.sources, owner_decisions={"sales_read_v1": True})

    def test_group_and_compound_bypass_only_nearby_prepared_templates(self):
        self.assertTrue(prepared_intent_gap("۵ مشتری برتر بر اساس مجموع فاکتور", self.snapshot))
        self.assertTrue(prepared_intent_gap("مشتریانی که فاکتور دارند ولی هیچ تیکتی ندارند", self.snapshot))
        self.assertFalse(prepared_intent_gap("مشتریانی که امسال فاکتور دارند ولی هیچ تیکتی ندارند", self.snapshot))
        self.assertFalse(prepared_intent_gap("تعداد تیکت باز", self.snapshot))
        parts = compound_metrics("نام نمونه چند تیکت، چند فرصت و چند سرنخ دارد؟")
        self.assertEqual([(x[1], x[2]) for x in parts], [("incident", "count"), ("opportunity", "count"), ("lead", "count")])
        plans = self.engine._compound_plan(parts)["parts"]
        self.assertEqual(plans[0][2]["company_name"], "نام نمونه")

    def test_invoice_rank_has_typed_customer_and_currency_groups(self):
        plan = self.engine._analytics_plan("invoice_rank", None, 5)
        query = compile_engine(plan["sql"], plan["params"], self.catalog, plan["sources"], None, "query", row_limit=5)
        self.assertIn("TOP 5", query.sql)
        self.assertIn("SUM([TotalAmount])", query.sql)
        self.assertIn("GROUP BY [CustomerId], [CustomerIdType], [TransactionCurrencyId]", query.sql)

    def test_state_requires_statecode_even_when_statuscode_is_available(self):
        sources = {"opportunity": {"columns": ["StatusCode"]}, "lead": {"columns": ["StatusCode"]}}
        self.assertTrue(missing_reference("فرصت‌های برنده یک شرکت", sources, ()))
        self.assertTrue(missing_reference("سرنخ‌های جدید", sources, ()))
        lead = {"columns": ["StateCode"], "option_values": {"StateCode": {
            "status": "observed_metadata_unambiguous", "values": [{"value": 0, "label": "Open"}]}}}
        self.assertEqual(lead_new_state("سرنخ‌های جدید", SimpleNamespace(sources={"lead": lead})), (True, None))

    def test_exclusion_requires_both_approved_edges(self):
        plan = self.engine._analytics_plan("invoice_without_incident", None, 10)
        query = compile_engine(plan["sql"], plan["params"], self.catalog, plan["sources"], None, "query")
        self.assertIn("LEFT JOIN", query.sql)
        self.assertIn("i.[CustomerId] IS NULL", query.sql)

    def test_global_invoice_total_never_adopts_an_old_company(self):
        plan = invoice_total_slots("مجموع مبلغ همه‌ی فاکتورها چقدر است؟", self.snapshot, "شرکت قبلی")
        self.assertEqual((plan["entity"], plan["operation"], plan["name"]), ("invoice", "sum", ""))
