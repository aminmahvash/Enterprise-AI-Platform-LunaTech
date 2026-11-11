from unittest import TestCase
from pathlib import Path
from unittest.mock import Mock

from pydantic import ValidationError

from app.core.config import Settings
from app.text2sql.understanding import NameHint, Understanding, corrected_name, safe_text
from app.text2sql.catalog import load_installation
from app.text2sql.entity_names import Identity
from app.text2sql.reader import Result
from app.text2sql.service import Session
from app.text2sql.understood_engine import UnderstoodEngine
from app.text2sql.understood_sql import Filter, compile_scope, next_page, replay_scope
from app.text2sql.validation import InvalidQuery


def plan(**fields):
    return dict(kind="followup", corrected="ردیف چهارم را نشان بده", requests=[], action="record",
                ordinal=4, choice_role="unknown", keep_filters=True, answer="", **fields)


class OwnerUnderstandingTest(TestCase):
    def test_schema_rejects_unknown_fields_and_coerced_ordinal(self):
        self.assertEqual(Understanding.model_validate(plan()).ordinal, 4)
        for proposed in (plan(sql="SELECT"), {**plan(), "ordinal": "4"}):
            with self.assertRaises(ValidationError):
                Understanding.model_validate(proposed)

    def test_name_correction_requires_literal_in_user_message(self):
        hint = NameHint(literal="نیمو", corrected="نیما", role="unknown")
        self.assertEqual(corrected_name(hint, "تیکت‌های نیمو"), "نیما")
        self.assertIsNone(corrected_name(hint, "تیکت‌های باز را نشان بده"))
        distant = NameHint(literal="نیمو", corrected="حسینی", role="owner")
        self.assertIsNone(corrected_name(distant, "تیکت‌های نیمو"))

    def test_private_values_are_removed_before_transport(self):
        text = safe_text("شماره 09121234567 و password=example-password")
        self.assertNotIn("09121234567", text)
        self.assertNotIn("example-password", text)
        self.assertFalse(Settings(_env_file=None).offline_rules_enabled)


class ModelFirstSqlTest(TestCase):
    def setUp(self):
        self.installation = load_installation(Path(__file__).parent /
            "app/text2sql/installations/lunatech-review.json", environment="live")
        self.source = self.installation.sources["incident"]
        self.identity = Identity("customer", "account", "00000000-0000-0000-0000-000000000001", "نمونه", 1)
        self.filters = (Filter("CustomerId", "customer_id", "=", self.identity.id, "مشتری"),
                        Filter("StateCode", "state", "=", 0, "باز"))

    def test_read_requires_both_parameters_as_outer_where_conjuncts(self):
        valid = ("SELECT TOP 10 TicketNumber FROM dbo.Incident "
                 "WHERE CustomerId = @customer_id AND StateCode = @state")
        params = {item.name: item.value for item in self.filters}
        for sql in (valid.replace(" AND ", " OR "), valid.replace("WHERE CustomerId = @customer_id AND ", "WHERE ")):
            with self.assertRaises(InvalidQuery):
                compile_scope(sql, params, self.installation, "incident", "list", self.filters, 10, "default")
        query = compile_scope(valid, params, self.installation, "incident", "list", self.filters, 10, "default")
        self.assertEqual(query.params, (self.identity.id, 0))
        self.assertIn("ORDER BY", query.sql)

    def test_replay_count_and_page_keep_filter_values_and_use_bound_offset(self):
        sql = ("SELECT COUNT_BIG(*) AS TotalCount FROM dbo.Incident "
               "WHERE CustomerId = @customer_id AND StateCode = @state")
        query = compile_scope(sql, {item.name: item.value for item in self.filters}, self.installation,
                              "incident", "count", self.filters, 50, "default")
        listing = replay_scope(query, self.installation, "incident", "list", self.filters, (), 50)
        self.assertIn("TOP 50", listing.sql)
        page = next_page(listing, self.source, 50, 51)
        self.assertIn("OFFSET ? ROWS FETCH NEXT ? ROWS ONLY", page.sql)
        self.assertEqual(page.params, (self.identity.id, 0, 50, 51))

    def test_selected_row_is_looked_up_in_session_after_a_new_model_interprets(self):
        engine = object.__new__(UnderstoodEngine)
        engine.installation, engine.list_limit, engine.labels = self.installation, 50, None
        engine._permit, engine.reader = Mock(), Mock()
        session = Session(("o", "u", "owner"), 0)
        engine._open_turn = Mock(return_value=("gemini", session))
        request = dict(question="فهرست تیکت‌های باز", source="incident", operation="list",
                       intent="INCIDENT_OPEN_LIST_SQL", names=[], state="باز", period="", date_field="created",
                       limit=None, order="default", metric="none", group="none")
        engine._model = Mock(side_effect=[
            {**plan(), "kind": "data", "action": "none", "ordinal": None, "keep_filters": False, "requests": [request]},
            plan(),
        ])
        columns = ["TicketNumber", "CustomerId", "CustomerIdType", "OwnerIdName", "StateCode", "CreatedOn"]
        engine.reader.execute.return_value = Result(columns, [[f"T-{n}", None, None, "مالک نمونه", 0, None]
                                                               for n in range(1, 5)])
        trace = dict(request_id="first", session_id="shared", sql_attempts=[])
        engine._turn(None, "فهرست تیکت‌های باز", "shared", None, trace, ("gemini", "gemini"))
        engine._open_turn.return_value = ("deepseek", session)
        trace = dict(request_id="second", session_id="shared", sql_attempts=[])
        reply = engine._turn(None, "چهارمی چیه؟", "shared", None, trace, ("custom", "deepseek"))
        self.assertEqual(engine._model.call_args.args[0], "deepseek")
        self.assertEqual(reply["table"]["rows"][0][0], "T-4")
        self.assertEqual(engine.reader.execute.call_count, 1)
