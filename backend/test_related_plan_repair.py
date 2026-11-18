"""An unnecessary related-source proposal gets one bounded model correction."""
from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from app.text2sql.service import StopTurn
from app.text2sql.understanding import Understanding
from app.text2sql.understood_engine import UnderstoodEngine
from app.text2sql.validation import InvalidQuery, compile_query
import test_overlay_join_scope as overlay_fixture


class RelatedPlanRepairTest(TestCase):
    def setUp(self):
        self.engine = object.__new__(UnderstoodEngine)
        self.engine.installation = overlay_fixture.OverlayJoinScopeTest().catalog()[0]
        self.engine._model = Mock()
        self.question = "رتبه مشتری‌ها بر اساس تعداد درخواست‌ها"
        self.payload = {"question": self.question, "state": {}, "catalog": ["incident", "account"]}

    def plan(self, related):
        return Understanding.model_validate(dict(
            kind="data", corrected=self.question, requests=[dict(
                question=self.question, source="incident", related_sources=related,
                operation="aggregate", intent="free_sql", names=[], state="", period="",
                date_field="created", limit=5, order="desc", metric="count", group="customer")],
            action="none", ordinal=None, choice_role="unknown", keep_filters=False, answer=""))

    def test_same_model_corrects_unused_source_without_changing_question_or_scope(self):
        proposed = self.plan(["account"])
        self.engine._model.return_value = self.plan([]).model_dump()
        trace = {}
        selected = object()
        result = self.engine._repair_related_plan(selected, self.payload, proposed, self.question, trace)
        self.assertEqual(result.requests[0].related_sources, [])
        self.assertEqual(proposed.requests[0].related_sources, ["account"])
        self.engine._model.assert_called_once()
        model, supplied, stage, _ = self.engine._model.call_args.args
        self.assertIs(model, selected)
        self.assertEqual(stage, "understand")
        self.assertEqual(supplied["question"], self.question)
        self.assertEqual(supplied["state"], self.payload["state"])
        self.assertEqual(supplied["related_source_feedback"]["reason_code"], "unapproved_related_source")
        self.assertNotIn("related_source_feedback", self.payload)
        self.assertEqual(trace["related_plan_repair"][0]["related_sources"], ["account"])

    def test_repeated_invalid_plan_still_stops_before_sql(self):
        invalid = self.plan(["account"])
        self.engine._model.return_value = invalid.model_dump()
        corrected = self.engine._repair_related_plan(None, self.payload, invalid, self.question, {})
        self.engine._permit = Mock()
        self.engine._generate = Mock()
        session = SimpleNamespace(understood_company=None)
        with self.assertRaises(StopTurn) as stopped:
            self.engine._data(None, None, corrected, corrected.requests[0], self.question, session, {}, None, chosen=None)
        self.assertEqual(stopped.exception.code, "reference_scope_unavailable")
        self.engine._model.assert_called_once()
        self.engine._generate.assert_not_called()

    def test_approved_join_or_single_source_does_not_trigger_repair(self):
        base = self.engine.installation
        self.engine.installation = replace(base, relationships=tuple(
            {**edge, "model_query_enabled": True} for edge in base.relationships))
        for related in ([], ["account"]):
            plan = self.plan(related)
            self.assertIs(self.engine._repair_related_plan(None, self.payload, plan, self.question, {}), plan)
        self.engine._model.assert_not_called()

    def test_removing_related_source_does_not_admit_a_join_in_sql(self):
        with self.assertRaises(InvalidQuery):
            compile_query("SELECT TOP 5 a.AccountId FROM dbo.Incident i JOIN dbo.Account a "
                          "ON i.CustomerId=a.AccountId", {}, self.engine.installation, ("incident",))
