"""Cosmetic overlays cannot grant a related source to the understanding model."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.text2sql.catalog import Installation
from app.text2sql.schema_projection import compile_installation
from app.text2sql.understood_engine import UnderstoodEngine


class OverlayJoinScopeTest(TestCase):
    def test_unsupported_and_invalid_understanding_have_one_generic_number_free_message(self):
        engine = object.__new__(UnderstoodEngine)
        engine.installation = self.catalog()[0]
        expected = 'این نوع پرسش هنوز با داده‌های فعلی پشتیبانی نمی‌شود و در فاز بعد اضافه می‌شود.'
        for code in ('unsupported_concept', 'understanding_invalid'):
            reply = engine._reply({'request_id': 'fixture'}, code, 'fixture', answer='private technical answer 42', scope_label='scope 7')
            self.assertEqual(reply['answer'], expected)
            self.assertFalse(any(char.isdecimal() for char in reply['answer']))
            self.assertNotIn('scope_label', reply)

    def catalog(self):
        columns = {"IncidentId": {"type": "uniqueidentifier", "meaning": "شناسه"},
                   "CustomerId": {"type": "uniqueidentifier", "meaning": "مشتری"},
                   "CustomerIdType": {"type": "int", "meaning": "نوع مشتری"}}
        base = Installation("fixture", "fixture", "fixture", {
            "incident": dict(schema="dbo", table="Incident", key="IncidentId", meaning="تیکت‌ها", columns=columns),
            "account": dict(schema="dbo", table="Account", key="AccountId", meaning="شرکت‌ها", columns={
                "AccountId": {"type": "uniqueidentifier", "meaning": "شناسه"}})}, (
            dict(name="customer", **{"from": "incident", "to": "account"}, from_column="CustomerId",
                 to_column="AccountId", pilot_enabled=True, evidence="reviewed base lookup",
                 polymorphic={"from_type_column": "CustomerIdType", "to_type_value": 1}),), {})
        snapshot = SimpleNamespace(sources={"incident": dict(schema="dbo", physical_name="Incident",
                                    id_column="IncidentId", columns=list(columns))})
        overlay = {"[dbo].[Incident]": dict(structure=dict(schema="dbo", table="Incident", columns=columns),
                    proposal=dict(table_title="تیکت‌ها", columns={}, guidance="Owner-reviewed vocabulary only."))}
        return base, snapshot, overlay

    def test_overlay_does_not_change_edges_or_single_source_related_sources(self):
        base, snapshot, overlay = self.catalog()
        plain = compile_installation(base, snapshot, {})
        edited = compile_installation(base, snapshot, overlay)
        self.assertEqual(plain.relationships, edited.relationships)
        results, advertised = [], []
        for installation in (plain, edited):
            def generate(payload, stage, rid):
                self.assertEqual(stage, "understand")
                edges = payload.get("approved_schema_panel_edges", [])
                advertised.append(edges)
                related = ["account"] if any(edge["to"] == "account" for edge in edges) else []
                plan = dict(kind="data", corrected="پنج مشتری برتر از نظر تیکت", action="none", ordinal=None,
                    choice_role="unknown", keep_filters=False, answer="", requests=[dict(
                        question="پنج مشتری برتر از نظر تیکت", source="incident", related_sources=related,
                        operation="aggregate", intent="free_sql", names=[], state="", period="", date_field="created",
                        limit=5, order="desc", metric="count", group="customer")])
                return SimpleNamespace(content=json.dumps(plan), usage={}, provider="local", model="fixture")
            with TemporaryDirectory() as directory:
                engine = UnderstoodEngine(base, SimpleNamespace(generate=generate), Mock(live=False), Mock(),
                                          Path(directory) / "audit.jsonl", authorization_check=lambda p: True)
                engine.schema_manager = SimpleNamespace(installation_for=lambda *_: installation,
                    hints=lambda selected: {key: dict(guidance=spec.get("panel_guidance", ""))
                        for key, spec in selected.sources.items() if spec.get("panel_columns")})
                engine._dispatch = Mock(side_effect=lambda model, principal, plan, question, session, trace, current:
                                        engine._reply(trace, "done", trace["session_id"]))
                principal = SimpleNamespace(organization_id="fixture", user_id="fixture", auth_source="synthetic_identity")
                reply = engine.turn(principal, "پنج مشتری برتر از نظر تیکت", None, None)
                self.assertEqual(reply["code"], "done")
                results.append(engine._dispatch.call_args.args[2].requests[0].related_sources)
        self.assertEqual(advertised[0], advertised[1])
        self.assertEqual(results, [[], []])

    def test_sql_guidance_is_limited_to_selected_sources(self):
        engine = object.__new__(UnderstoodEngine)
        engine.installation = self.catalog()[0]
        engine.schema_manager = SimpleNamespace(hints=lambda selected: {
            "incident": {"guidance": "selected"}, "account": {"guidance": "unselected"}})
        trace = {"request_id": "fixture"}
        with patch("app.sql_agent.trace.event"):
            hints = engine._schema_hints(trace, "understood_sql", ("incident",))
        self.assertEqual(set(hints), {"incident"})
        self.assertEqual([row["source"] for row in trace["schema_guidance"]], ["incident"])
