from unittest import TestCase
from pathlib import Path
from unittest.mock import Mock

from pydantic import ValidationError

from app.core.config import Settings
from app.text2sql.understanding import DataRequest, InheritScope, NameHint, SqlProposal, Understanding, corrected_name, safe_text
from app.text2sql.catalog import load_installation
from app.text2sql.entity_names import Identity, NamedRequest, candidates
from app.text2sql.reader import Result
from app.text2sql.service import Session
from app.text2sql.understood_engine import UnderstoodEngine, contextual_company, drop_echoed_identity, validate_understanding, verified_parameters
from app.text2sql.understood_sql import Filter, RecordPredicate, RecordScope, capture_scope, compile_scope, record_query, verified_filters
from app.text2sql.validation import InvalidQuery


def plan(**fields):
    return dict(kind="followup", corrected="ردیف چهارم را نشان بده", requests=[], action="record",
                ordinal=4, choice_role="unknown", keep_filters=True, answer="",
                refinement={"names": [], "state": "", "period": "", "date_field": "created", "limit": None}, **fields)


class OwnerUnderstandingTest(TestCase):
    def test_reference_clears_partial_name_echo_and_preserves_a_new_literal(self):
        past = Identity("customer", "account", "00000000-0000-0000-0000-000000000001", "بهین کالا", 1)
        scope = InheritScope(decision="inherit", target="company", reference="این شرکت", reason="ارجاع")
        q = "تیکت‌های باز این شرکت چندتاست؟"
        request = DataRequest(question=q, source="incident", operation="count", intent="INCIDENT_CUSTOMER_COUNT_SQL",
            names=[NameHint(literal="شرکت", corrected=past.name, role="customer")],
            entity_text="شرکت", state="باز", period="", date_field="created", limit=None, order="default",
            metric="none", group="none")
        cleaned = drop_echoed_identity(request, q, past, scope)
        self.assertEqual(contextual_company(cleaned, q, past, inherit=scope), past)
        next_name = NameHint(literal="پویش‌افزار", corrected="پویش افزار", role="customer")
        renamed = drop_echoed_identity(request.model_copy(update={"names": [next_name], "entity_text": past.name}),
                                      "پویش افزار چند تیکت باز دارد؟", past, None)
        self.assertEqual(renamed.names, [next_name])
        self.assertFalse(renamed.entity_text)

    def test_schema_rejects_unknown_fields_and_coerced_ordinal(self):
        self.assertEqual(Understanding.model_validate(plan()).ordinal, 4)
        for proposed in (plan(sql="SELECT"), {**plan(), "ordinal": "4"}):
            with self.assertRaises(ValidationError):
                Understanding.model_validate(proposed)

    def test_invalid_unicode_in_display_wording_does_not_invalidate_plan(self):
        proposed = {**plan(), "corrected": "\ud800"}
        question = plan()["corrected"]
        self.assertEqual(validate_understanding(proposed, question).corrected, question)
        with self.assertRaises(ValidationError):
            validate_understanding({**proposed, "ordinal": "4"}, question)

    def test_grounded_jalali_range_without_year_uses_current_solar_year(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        period = "بین ۱ تا ۱۸ مهر"
        request = SimpleNamespace(state="", period=period, date_field="created", source="incident",
                                  jalali_days=SimpleNamespace(first=1, last=18, month=7, year=None))
        spec = {"columns": {"CreatedOn": {"timezone": "UTC"}}}
        with patch("app.text2sql.understood_sql.current_jalali_year", return_value=1405):
            filters = verified_filters(request, spec, period, ())
            self.assertEqual([item.value for item in filters],
                             ["2026-09-22T20:30:00", "2026-10-10T20:30:00"])
            request.jalali_days.month = 8
            from app.text2sql.service import StopTurn
            with self.assertRaisesRegex(StopTurn, "date_basis"):
                verified_filters(request, spec, period, ())

    def test_contextual_identity_requires_explicit_grounded_scope(self):
        from types import SimpleNamespace
        account = SimpleNamespace(name="Synthetic Company")
        global_question = "تیکت‌های باز چند تاست؟"
        contextual_question = "تیکت‌های باز این شرکت چند تاست؟"
        request = SimpleNamespace(company_context=True, entity_text="", names=[])
        inherit = InheritScope(decision="inherit", target="company", reference="این شرکت",
                               reason="ارجاع به شرکت انتخاب‌شده")
        self.assertIsNone(contextual_company(request, global_question, account))
        self.assertIsNone(contextual_company(request, global_question, account, inherit=inherit))
        self.assertIs(contextual_company(request, contextual_question, account, inherit=inherit), account)
        request.names = [SimpleNamespace(literal="Synthetic Company")]
        self.assertIsNone(contextual_company(request, contextual_question, account, inherit=inherit))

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

    def test_sql_proposal_accepts_empty_binds_for_server_parameters(self):
        value = {"sql": "SELECT TicketNumber FROM dbo.Incident WHERE OwnerId = @owner_id",
                 "binds": [], "answer_kind": "list"}
        self.assertEqual(SqlProposal.model_validate(value).binds, [])
        with self.assertRaises(ValidationError):
            SqlProposal.model_validate({**value, "binds": ["@owner_id"]})

    def test_provider_echo_cannot_override_server_verified_boundaries(self):
        response = SqlProposal.model_validate({"sql": None, "answer_kind": "list", "binds": [
            {"name": "period_start", "value": "invented-date"}, {"name": "state_id", "value": 99}]})
        supplied = {"period_start": "verified-date", "state_id": 0}
        self.assertEqual(verified_parameters(response, supplied, "تیکت‌های باز"), supplied)

    def test_ordinal_requires_no_refinement_but_list_does(self):
        ordinary = {key: value for key, value in plan().items() if key != "refinement"}
        self.assertEqual(Understanding.model_validate(ordinary).ordinal, 4)
        with self.assertRaises(ValidationError):
            Understanding.model_validate({**ordinary, "action": "list", "ordinal": None})


class ModelFirstSqlTest(TestCase):
    def setUp(self):
        self.installation = load_installation(Path(__file__).parent /
            "app/text2sql/installations/lunatech-review.json", environment="live")
        self.source = self.installation.sources["incident"]
        self.identity = Identity("customer", "account", "00000000-0000-0000-0000-000000000001", "نمونه", 1)
        self.filters = (Filter("CustomerId", "customer_id", "=", self.identity.id, "مشتری"),
                        Filter("StateCode", "state", "=", 0, "باز"))

    def test_clarification_filters_unknown_columns_and_caps_the_chain(self):
        engine = object.__new__(UnderstoodEngine)
        engine.installation = self.installation
        engine._use_choice = Mock(return_value={"code": "done"})
        body = dict(question="تعداد تیکت باز", source="incident", operation="count", intent="INCIDENT_OPEN_COUNT_SQL",
                    names=[], state="باز", period="", date_field="created", limit=None,
                    order="default", metric="none", group="none")
        model = Understanding.model_validate({**plan(), "kind": "clarify", "ordinal": None, "keep_filters": False,
            "action": "none", "requests": [], "clarification": dict(question="کدام آمار را می‌خواهید؟", reason="reference",
                options=[
                    dict(label="تیکت‌های باز", fields={"incident": ["StateCode"]}, intent=body),
                    dict(label="ستون نامعتبر", fields={"incident": ["UnknownField"]}, intent=body),
                    dict(label="تیکت‌های امروز", fields={"incident": ["CreatedOn"]},
                         intent={**body, "state": "", "period": "امروز"}),
                ])})
        session, trace = Session(("org", "owner"), 0), {"request_id": "fixture", "session_id": "fixture"}
        # The source's UTC declaration is a prerequisite for offering a time period.
        self.source["columns"]["CreatedOn"] = {**self.source["columns"]["CreatedOn"], "timezone": "UTC"}
        reply = engine._clarification_options(None, None, model, "اون چندتا بود؟", session, trace, None)
        self.assertEqual([option["label"] for option in reply["choices"]], ["تیکت‌های باز", "تیکت‌های امروز"])
        self.assertEqual(reply["clarification_free_id"], session.understood_clarification.free_id)
        engine._use_choice.assert_not_called()
        session.clarification_count = 2
        decided = engine._clarification_options(None, None, model, "اون چندتا بود؟", session, trace, None)
        self.assertEqual(decided["assumption"], "فرض پاسخ: تیکت‌های باز")
        engine._use_choice.assert_called_once()

    def test_status_membership_requires_the_complete_approved_set(self):
        filters = (Filter("StateCode", "target_state", "IN", (0, 1), "وضعیت‌های منتخب"),)
        statement = "SELECT TOP (9) TicketNumber FROM dbo.Incident WHERE StateCode IN (@first, @second)"
        query = compile_scope(statement, {"first": 1, "second": 0}, self.installation,
                              "incident", "list", filters, 9, "newest")
        self.assertEqual(query.params, (1, 0))
        with self.assertRaises(InvalidQuery):
            compile_scope(statement, {"first": 1, "second": 2}, self.installation,
                          "incident", "list", filters, 9, "newest")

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

    def test_structured_count_and_page_keep_filter_values_and_use_bound_offset(self):
        sql = ("SELECT COUNT_BIG(*) AS TotalCount FROM dbo.Incident "
               "WHERE CustomerId = @customer_id AND StateCode = @state")
        query = compile_scope(sql, {item.name: item.value for item in self.filters}, self.installation,
                              "incident", "count", self.filters, 50, "default")
        scope = capture_scope(query, self.source, "incident", "count")
        self.assertEqual(scope, RecordScope("incident", (
            RecordPredicate("CustomerId", "=", (self.identity.id,)), RecordPredicate("StateCode", "=", (0,))), ()))
        listing = record_query(scope, self.installation, "list", self.filters, 50)
        self.assertIn("TOP 50", listing.sql)
        scope = capture_scope(listing, self.source, "incident", "list")
        self.assertEqual([item.column for item in scope.order], ["CreatedOn", "IncidentId"])
        page = record_query(scope, self.installation, "list", self.filters, 51, offset=50)
        self.assertIn("OFFSET ? ROWS FETCH NEXT ? ROWS ONLY", page.sql)
        self.assertEqual(page.params, (self.identity.id, 0, 50, 51))

    def test_scalar_count_alias_and_bound_top_survive_guarded_compilation(self):
        count = compile_scope("SELECT COUNT_BIG(*) FROM dbo.Account", {}, self.installation,
                              "account", "count", (), 50, "default")
        self.assertIn("COUNT_BIG([Account].[AccountId])", count.sql)
        self.assertIn("AS TotalCount", count.sql)
        sql = ("SELECT TOP (@limit) OwnerId, COUNT_BIG(*) AS TicketCount "
               "FROM dbo.Incident WHERE StateCode = @status GROUP BY OwnerId")
        groups = compile_scope(sql, {"limit": 10, "status": 0}, self.installation,
                               "incident", "aggregate", (), 10, "default")
        self.assertIn("TOP 10", groups.sql)
        self.assertEqual(groups.params, (0,))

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
        engine.reader.execute.side_effect = [
            Result(columns, [[f"T-{n}", None, None, "مالک نمونه", 0, None] for n in range(1, 5)]),
            Result(["IncidentId", "Title", "Description", "StateCode", "OwnerIdName"],
                   [[self.identity.id, "Synthetic title", "Synthetic description", 0, "Synthetic owner"]]),
        ]
        trace = dict(request_id="first", session_id="shared", sql_attempts=[])
        engine._turn(None, "فهرست تیکت‌های باز", "shared", None, trace, ("gemini", "gemini"))
        engine._open_turn.return_value = ("deepseek", session)
        trace = dict(request_id="second", session_id="shared", sql_attempts=[])
        reply = engine._turn(None, "چهارمی چیه؟", "shared", None, trace, ("custom", "deepseek"))
        self.assertEqual(engine._model.call_args.args[0], "deepseek")
        self.assertEqual(reply["table"]["rows"][0][0], "T-4")
        self.assertEqual(reply["record_detail"]["Description"], "Synthetic description")
        self.assertEqual(engine.reader.execute.call_count, 2)
        self.assertEqual(engine.reader.execute.call_args.args[0].params, ("T-4",))

    def test_single_row_followup_can_offer_advice_without_an_ordinal(self):
        engine = object.__new__(UnderstoodEngine)
        engine.installation = self.installation
        session = Session(("o", "u", "owner"), 0)
        request = dict(question="فهرست تیکت‌های باز", source="incident", operation="list",
                       intent="INCIDENT_OPEN_LIST_SQL", names=[], state="باز", period="", date_field="created",
                       limit=None, order="default", metric="none", group="none")
        typed = Understanding.model_validate({**plan(), "kind": "data", "requests": [request]}).requests[0]
        from app.text2sql.understood_engine import TurnResult
        prior = TurnResult(typed, None, (), (), {"columns": ["شماره تیکت"], "rows": [["SYNTHETIC"]]}, 50)
        session.understood_result = prior
        engine._ticket_detail = Mock(return_value={"Title": "عنوان نمونه", "Description": "شرح نمونه"})
        engine._model = Mock(return_value={"answer": "تنظیمات را بررسی کنید.", "draft": "پیگیری می‌کنیم."})
        follow = Understanding.model_validate({**plan(), "action": "advice", "ordinal": None})
        trace = {"request_id": "fixture", "session_id": "fixture", "sql_attempts": []}
        reply = engine._record_help(None, None, follow, "چیکارش بکنیم؟", session, trace, None)
        self.assertEqual(session.understood_result.selected, 0)
        self.assertEqual(reply["record_detail"]["Title"], "عنوان نمونه")
        self.assertIn("پاسخ پیشنهادی", reply["answer"])
        from dataclasses import replace
        session.understood_result = replace(prior, display={"columns": ["شماره تیکت"], "rows": [["A"], ["B"]]})
        reply = engine._record_help(None, None, follow, "چیکارش بکنیم؟", session, trace, None)
        self.assertEqual(reply["code"], "entity_choose")
        self.assertEqual([option["label"] for option in reply["choices"]], ["ردیف 1", "ردیف 2"])
        self.assertEqual(engine._ticket_detail.call_count, 1)

    def test_fuzzy_names_search_only_after_exact_lookup_misses(self):
        execute = Mock(side_effect=[Result([], []), Result([], [["account", self.identity.id, "آزمایشی"]])])
        found, incomplete = candidates(NamedRequest("آزمایشپ", "incident", "list"),
            self.installation, {"account": 1, "contact": 2}, execute, exact_first=True, fuzzy=True)
        self.assertFalse(incomplete)
        self.assertEqual([item.name for item in found], ["آزمایشی"])
        for call in execute.call_args_list:
            self.assertNotIn("آزمایشپ", call.args[0].sql)

    def test_typed_limit_and_closed_state_apply_to_prior_company_scope(self):
        engine = object.__new__(UnderstoodEngine)
        engine.installation, engine.list_limit, engine.labels = self.installation, 50, None
        engine._permit, engine.reader = Mock(), Mock()
        session = Session(("o", "u", "owner"), 0)
        request = dict(question="تعداد تیکت‌های نمونه", source="incident", operation="count",
                       intent="INCIDENT_CUSTOMER_COUNT_SQL", names=[], state="", period="", date_field="created",
                       limit=None, order="default", metric="none", group="none")
        baseline = Understanding.model_validate({**plan(), "kind": "data", "action": "none",
                                                  "keep_filters": False, "requests": [request]})
        company_filters = (Filter("CustomerId", "subject_id", "=", self.identity.id, "مشتری"),
                           Filter("CustomerIdType", "subject_type", "=", self.identity.customer_type, "نوع مشتری"))
        compiled = compile_scope("SELECT COUNT_BIG(*) AS TotalCount FROM dbo.Incident "
            "WHERE CustomerId = @subject_id AND CustomerIdType = @subject_type",
            {item.name: item.value for item in company_filters},
            self.installation, "incident", "count", company_filters, 50, "default")
        trace = dict(request_id="test", session_id="shared", sql_attempts=[], execution_path="followup")
        engine._finish(baseline.requests[0], compiled, Result(["TotalCount"], [[37]]), company_filters,
                       (self.identity,), 50, None, session, trace, None)
        list_plan = Understanding.model_validate({**plan(), "action": "list", "ordinal": None,
            "inherit_scope": {"decision": "inherit", "target": "previous_result", "reference": "تاش",
                              "reason": "پیگیری نتیجهٔ قبلی"},
            "refinement": {**plan()["refinement"], "limit": 10}})
        engine.reader.execute.return_value = Result(["TicketNumber"], [["T-1"]])
        engine._follow(None, None, list_plan, "۱۰ تاش رو لیست کن", session, trace, None, None)
        self.assertIn("TOP 10", engine.reader.execute.call_args.args[0].sql)
        count_plan = Understanding.model_validate({**plan(), "action": "count", "ordinal": None,
            "inherit_scope": {"decision": "inherit", "target": "previous_result", "reference": "بسته‌هاش",
                              "reason": "پیگیری نتیجهٔ قبلی"},
            "refinement": {**plan()["refinement"], "state": "بسته"}})
        engine.reader.execute.return_value = Result(["TotalCount"], [[3]])
        engine._follow(None, None, count_plan, "بسته‌هاش چندتاست؟", session, trace, None, None)
        query = engine.reader.execute.call_args.args[0]
        self.assertIn("StateCode", query.sql)
        self.assertEqual(query.params, (self.identity.id, self.identity.customer_type, 1))

        reply = engine._remove_option({}, baseline, baseline.requests[0].question, session)
        choice = session.understood_choices[reply["scope_remove"]["id"]]
        engine._use_choice(None, None, choice, session, trace, None)
        query = engine.reader.execute.call_args.args[0]
        self.assertIn("StateCode", query.sql)
        self.assertNotIn("CustomerId", query.sql)
        self.assertEqual(query.params, (1,))
