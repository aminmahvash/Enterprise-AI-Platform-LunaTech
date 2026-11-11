from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from app.text2sql.bound_engine import BoundEngine
from app.text2sql.catalog import load_installation
from app.text2sql.entity_guard import prove_entity_filter
from app.text2sql.entity_names import Identity, NamedRequest
from app.text2sql.validation import InvalidQuery, Query


ACCOUNT = "00000000-0000-0000-0000-000000000001"


class EntityFilter(TestCase):
    def setUp(self):
        self.engine = object.__new__(BoundEngine)
        self.engine.installation = load_installation(Path(__file__).parent /
            "app/text2sql/installations/lunatech-review.json", environment="live")
        self.identity = Identity("customer", "account", ACCOUNT, "نمونه", 1)
        self.request = NamedRequest("نمونه", "incident", "list")
        self.base = "SELECT TOP 3 TicketNumber FROM dbo.Incident "
        self.bound = "WHERE CustomerId = @CompanyId AND CustomerIdType = @CustomerType"

    def test_requires_exact_outer_and_with_server_parameters(self):
        query = self.engine._bound_query(self.base + self.bound, {}, self.request, self.identity)
        self.assertEqual(query.params, (ACCOUNT, 1))
        for suffix, values in (
            ("ORDER BY CreatedOn DESC", {}),
            ("WHERE CustomerId = @other AND CustomerIdType = @CustomerType", {"other":"different"}),
            ("WHERE CustomerId = @other AND CustomerIdType = @CustomerType", {"other":ACCOUNT}),
            ("WHERE CustomerId = @CompanyId OR CustomerIdType = @CustomerType", {}),
            (self.bound, {"CompanyId":"injected"}),
            ("WHERE CustomerId = @CompanyId", {}),
        ):
            with self.subTest(suffix=suffix), self.assertRaises(InvalidQuery):
                self.engine._bound_query(self.base + suffix, values, self.request, self.identity)

    def test_placeholder_position_and_source_are_part_of_the_proof(self):
        src = {"schema": "dbo", "table": "Incident"}
        sql = ("SELECT TOP 3 TicketNumber FROM dbo.Incident "
               "WHERE StateCode = ? AND (CustomerId = ? AND CustomerIdType = ?)")
        prove_entity_filter(Query(sql, (0, ACCOUNT, 1), ()), src, self.identity)
        with self.assertRaises(InvalidQuery):
            prove_entity_filter(Query(sql, (ACCOUNT, 0, 1), ()), src, self.identity)
        with self.assertRaises(InvalidQuery):
            prove_entity_filter(Query(sql.replace("dbo.Incident","dbo.InvoiceBase"), (0, ACCOUNT, 1), ()), src, self.identity)

    def test_second_unfiltered_model_proposal_never_dispatches(self):
        self.engine.reader = Mock()
        self.engine._model = Mock(return_value=dict(tables=["incident"], sql=self.base.strip(),
                                                     params={}, answer_kind="list"))
        trace = {"request_id":"fixture", "sql_attempts":[]}
        with self.assertRaises(InvalidQuery):
            self.engine._entity_query(None, None, "تیکت‌های نمونه", self.request, self.identity, trace)
        self.assertEqual(self.engine._model.call_count, 2)
        self.assertEqual(self.engine._model.call_args.args[1]["previous_failure"]["reason"], "entity_filter")
        self.engine.reader.execute.assert_not_called()
