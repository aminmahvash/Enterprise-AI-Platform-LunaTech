from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.text2sql.engine import question_bounds
from app.text2sql.service import StopTurn
from app.text2sql.understood_engine import UnderstoodEngine
from app.text2sql.understanding import Understanding


class SourceChipTests(TestCase):
    def setUp(self):
        self.engine = object.__new__(UnderstoodEngine)
        self.engine.installation = SimpleNamespace(sources={
            "one": {"table": "RecordOne", "panel_title": "ثبت‌های اول"},
            "two": {"table": "RecordTwo", "panel_title": "ثبت‌های دوم"},
            "helper": {"table": "Helper", "panel_title": "کمکی", "reportable": False},
            "untitled": {"table": "Untitled"},
        })
        self.engine.features = SimpleNamespace(general_answer_active_only=True, source_chips=True)
        self.engine._reply = Mock(side_effect=lambda trace, code, session_id, **kw: {"code": code, **kw})
        self.engine._data = Mock(return_value={"code": "done", "answer": "نتیجه"})
        self.session = SimpleNamespace(understood_choices={}, understood_rows={}, understood_result=None)
        self.trace = {"request_id": "fixture", "session_id": "fixture"}
        self.question = "این ماه چه چیزهایی ثبت شده؟"
        self.plan = {"kind": "general", "corrected": "", "action": "none", "ordinal": None,
                     "choice_role": "unknown", "keep_filters": False, "answer": "راهنمای عمومی", "requests": []}
        self.request = {"question": self.question, "source": "one", "related_sources": [],
                        "operation": "count", "intent": "free_sql", "names": [], "state": "", "period": "",
                        "date_field": "created", "limit": None, "order": "default", "metric": "count", "group": "none"}

    def dispatch(self, plan):
        return self.engine._dispatch(None, None, Understanding.model_validate(plan), self.question,
                                     self.session, self.trace, None)

    def test_existing_general_answer_only_offers_titled_active_reportable_sources(self):
        reply = self.dispatch(self.plan)
        self.assertEqual(reply["choice_kind"], "report_source")
        self.assertEqual([o["label"] for o in reply["choices"]], ["ثبت‌های اول", "ثبت‌های دوم"])
        self.engine.features.source_chips = False
        self.assertNotIn("choices", self.dispatch(self.plan))

    def test_specific_count_does_not_offer_report_source_choices(self):
        reply = self.dispatch({**self.plan, "kind": "data", "answer": "", "requests": [self.request]})
        self.assertNotIn("choices", reply)
        self.engine._data.assert_called_once()
        self.assertFalse(self.session.understood_choices)

    def test_choice_reuses_earlier_interval_and_rejects_an_inactive_source(self):
        token = self.dispatch(self.plan)["choices"][0]["id"]
        saved = self.session.understood_choices[token]
        bounds = question_bounds(self.question)
        self.assertEqual(saved.bounds, bounds)
        self.engine._catalog_summary = Mock(return_value={"one": {}})
        self.engine._schema_hints = Mock(return_value={})
        self.engine._model = Mock(return_value={**self.plan, "kind": "data", "answer": "", "requests": [self.request]})
        with patch("app.text2sql.engine.question_bounds", side_effect=AssertionError("must use captured bounds")):
            self.engine._interpret_choice(None, None, saved, self.session, self.trace, None)
        self.assertEqual(self.engine._data.call_args.kwargs["locked_bounds"], bounds)
        self.assertTrue(self.engine._data.call_args.kwargs["report_source_selection"])
        self.assertIn(self.question, self.engine._data.call_args.args[4])
        self.engine.installation.sources.pop("one")
        with self.assertRaises(StopTurn):
            self.engine._interpret_choice(None, None, saved, self.session, self.trace, None)
        self.engine._data.assert_called_once()
