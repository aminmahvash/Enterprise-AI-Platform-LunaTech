import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from app.providers.base import ModelServiceError
from app.text2sql.ambiguity_step import AMBIGUITY_SCHEMA, compact_sources, validate_decision, AmbiguityChoice, Interpretation
from app.text2sql.understood_engine import UnderstoodEngine
from app.text2sql.runtime_flags import effective_flags
from app.text2sql.service import StopTurn


class AmbiguityStepTest(TestCase):
    def setUp(self):
        self.installation = SimpleNamespace(sources={key: {
            "table": key, "panel_title": title, "meaning": "متن بلند نباید در دکمه بیاید",
            "columns": {"Key": {"type": "int"}}, "codes": {},
        } for key, title in (("one", "منبع یک"), ("two", "منبع دو"))})
        self.value = {"action": "clarify", "question_fa": "کدام منبع؟", "labels": ["مدل یک", "مدل دو"],
                      "sources": ["one", "two"], "interpretations": ["شمارش ثبت‌های منبع یک", "شمارش ثبت‌های منبع دو"]}

    def test_provider_grammar_has_only_flat_string_arrays(self):
        raw = json.dumps(AMBIGUITY_SCHEMA)
        for forbidden in ("anyOf", "oneOf", "$defs", "maxItems", "maxLength", "additionalProperties", "default"):
            self.assertNotIn(forbidden, raw)

    def test_parallel_arrays_and_active_sources_are_validated(self):
        catalog = compact_sources(self.installation)
        self.assertEqual(len(validate_decision(self.value, catalog, {})), 2)
        broken = {**self.value, "labels": ["تنها"]}
        with self.assertRaises(ValueError):
            validate_decision(broken, catalog, {})
        trace = {}
        invalid = {**self.value, "sources": ["one", "absent"]}
        self.assertEqual(validate_decision(invalid, catalog, trace), ())
        self.assertEqual(trace["ambiguity_rejected"][0]["index"], 1)

    def engine(self):
        engine = object.__new__(UnderstoodEngine)
        engine.installation = self.installation
        engine._reply = Mock(side_effect=lambda trace, code, session_id, **kw: {"code": code, **kw})
        return engine

    def test_buttons_use_short_metadata_titles_and_all_is_server_added(self):
        engine = self.engine()
        model = SimpleNamespace(generate=Mock(return_value=SimpleNamespace(content=json.dumps(self.value))))
        session = SimpleNamespace(understood_choices={})
        trace = {"request_id": "fixture", "session_id": "fixture", "model_calls": 0, "steps": []}
        reply = engine._ambiguity(model, "متن آزمایشی", session, trace)
        self.assertEqual([x["label"] for x in reply["choices"]], ["منبع یک", "منبع دو", "همه"])
        self.assertEqual(len(session.understood_choices), 3)
        self.assertEqual(model.generate.call_args.args[1], "ambiguity")

    def test_json_or_provider_error_continues_normal_planning(self):
        engine = self.engine()
        for failure in (ModelServiceError("fixture", "unavailable", 503), ValueError("bad json")):
            model = SimpleNamespace(generate=Mock(side_effect=failure))
            trace = {"request_id": "fixture", "session_id": "fixture", "model_calls": 0, "steps": []}
            self.assertIsNone(engine._ambiguity(model, "متن آزمایشی", SimpleNamespace(), trace))
            self.assertEqual(trace["model_calls"], 1)

    def test_locked_source_rejects_model_switch_before_any_read(self):
        engine = self.engine()
        engine._catalog_summary = Mock(return_value={"one": {}})
        engine._schema_hints = Mock(return_value={})
        engine._model = Mock(return_value=dict(kind="data", corrected="شمارش", action="none", ordinal=None,
            choice_role="unknown", keep_filters=False, answer="", requests=[dict(question="شمارش", source="two",
                related_sources=[], operation="count", intent="free_sql", names=[], state="", period="",
                date_field="created", limit=None, order="default", metric="count", group="none")]))
        engine._data = Mock()
        choice = AmbiguityChoice("متن آزمایشی", (Interpretation("one", "شمارش"),))
        session = SimpleNamespace(understood_choices={}, understood_company=None)
        with self.assertRaises(StopTurn) as error:
            engine._interpret_choice(None, None, choice, session, {"session_id": "fixture"}, None)
        self.assertEqual(error.exception.code, "understanding_invalid")
        engine._data.assert_not_called()

    def test_status_contains_booleans_and_never_secrets(self):
        flags = effective_flags(SimpleNamespace(clarify_buttons=True, api_key="fixture-private", another=False))
        self.assertTrue(flags["CLARIFY_BUTTONS"])
        self.assertNotIn("API_KEY", flags)
