from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from app.sql_agent.unified_chat import analytics_request, basic_ticket_request, prepared_intent_gap
from app.text2sql.bound_engine import BoundEngine
from app.text2sql.catalog import load_installation
from app.text2sql.engine import compile_engine
from app.text2sql.reader import Result
from app.text2sql.validation import InvalidQuery


class UnifiedModelRouting(TestCase):
    def setUp(self):
        self.engine = object.__new__(BoundEngine)
        self.engine.installation = load_installation(
            Path(__file__).parent / "app/text2sql/installations/lunatech-review.json", environment="live")
        self.engine.list_limit, self.engine.labels = 50, None
        self.engine._model = Mock()
        self.engine._permit = Mock()
        self.engine.reader = Mock()
        self.snapshot = SimpleNamespace(sources=self.engine.installation.sources, owner_decisions={})

    def test_basic_open_count_and_list_have_same_bind_and_no_model(self):
        self.engine.reader.execute.side_effect = [
            Result(["TotalCount"], [[12]]), Result(["TicketNumber"], [["A"]]), Result(["TotalCount"], [[12]])]
        session = SimpleNamespace(previous_result=None)
        trace = {"request_id": "test", "session_id": "test", "sql_attempts": []}
        for question in ("تعداد تیکت‌های باز", "لیست تیکت‌های باز"):
            response = self.engine._basic_ticket(basic_ticket_request(question), None, session, trace)
            self.assertEqual(response["execution_path"], "prepared")
            self.assertIn("12", response["answer"])
        self.engine._model.assert_not_called()
        self.assertEqual([call.args[0].params for call in self.engine.reader.execute.call_args_list], [(0,)] * 3)

    def test_unmatched_analytics_go_to_model_and_preserve_compound_metric(self):
        for question in ("میانگین مبلغ فاکتور هر مشتری", "هر کارشناس چند تیکت باز و چند تیکت بسته دارد؟",
                         "در آبان ۱۴۰۵ هر کارشناس چند تیکت ثبت کرده؟"):
            self.assertIsNone(basic_ticket_request(question))
            self.assertIsNone(analytics_request(question, 50))
            self.assertTrue(prepared_intent_gap(question, self.snapshot))
            self.assertEqual(self.engine._question_parts(question), (question,))

    def test_conditional_counts_check_binds_and_projection_before_dispatch(self):
        question = "هر کارشناس چند تیکت باز و چند تیکت بسته دارد؟"
        sql = ("SELECT OwnerId, COUNT_BIG(CASE WHEN StateCode = @open THEN @unit END) AS OpenCount, "
               "COUNT_BIG(CASE WHEN StateCode = @closed THEN @unit END) AS ClosedCount "
               "FROM dbo.Incident WHERE OwnerId IS NOT NULL GROUP BY OwnerId")
        plan = {"sources": ["incident"], "kind": "aggregate"}
        for values, expected in (({"open": 0, "closed": 1, "unit": 1}, True),
                                 ({"open": 1, "closed": 0, "unit": 1}, False)):
            query = compile_engine(sql, values, self.engine.installation, ("incident",), None, "query")
            if expected:
                self.engine._verify_intent(question, query, plan)
            else:
                with self.assertRaises(InvalidQuery):
                    self.engine._verify_intent(question, query, plan)

    def test_dated_owner_count_keeps_bounds_and_is_not_a_named_company_count(self):
        question = "در آبان ۱۴۰۵ هر کارشناس چند تیکت ثبت کرده؟"
        self.engine.installation.sources["incident"]["columns"]["CreatedOn"]["timezone"] = "UTC"
        bounds, _ = self.engine._date_fields(question)
        sql = ("SELECT OwnerId, COUNT_BIG(*) AS TicketCount FROM dbo.Incident "
               "WHERE CreatedOn >= @start AND CreatedOn < @end GROUP BY OwnerId")
        query = compile_engine(sql, dict(zip(("start", "end"), bounds)),
                               self.engine.installation, ("incident",), None, "query")
        self.engine._verify_intent(question, query, {"sources": ["incident"], "kind": "aggregate", "bounds": bounds})

    def test_invoice_average_keeps_both_customer_types_and_currency(self):
        spec = self.engine.installation.sources["invoice"]
        spec["codes"] = {"CustomerIdType": {"1": "شرکت", "2": "مخاطب"}}
        sql = ("SELECT AVG(TotalAmount) AS AverageAmount, CustomerId, CustomerIdType, TransactionCurrencyId "
               "FROM dbo.InvoiceBase WHERE CustomerId IS NOT NULL AND CustomerIdType IN (@first, @second) "
               "GROUP BY CustomerId, CustomerIdType, TransactionCurrencyId")
        plan = {"sources": ["invoice"], "kind": "aggregate"}
        for second in (2, 1):
            query = compile_engine(sql, {"first": 1, "second": second}, self.engine.installation,
                                   ("invoice",), None, "query")
            if second == 2:
                self.engine._verify_intent("میانگین مبلغ فاکتور هر مشتری", query, plan)
            else:
                with self.assertRaises(InvalidQuery):
                    self.engine._verify_intent("میانگین مبلغ فاکتور هر مشتری", query, plan)
