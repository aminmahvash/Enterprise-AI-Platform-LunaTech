"""A model may select an opaque catalog option, never supply an executable intent."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from app.text2sql.catalog import load_installation
from app.text2sql.human_options import HumanPending, build_options
from app.text2sql.service import Session, StopTurn
from app.text2sql.understanding import Understanding
from app.text2sql.understood_engine import SOURCE_LABELS, UnderstoodEngine


class FlatClarificationTest(TestCase):
    def setUp(self):
        self.catalog = load_installation(Path(__file__).parent / "app/text2sql/installations/lunatech-review.json",
                                         environment="live")
        self.catalog.sources["incident"]["columns"]["CreatedOn"]["timezone"] = "UTC"
        self.options = build_options(self.catalog, SOURCE_LABELS, 50)
        self.engine = object.__new__(UnderstoodEngine)
        self.engine.installation = self.catalog
        self.session = Session(("org", "owner"), 0)
        self.trace = {"request_id": "test", "session_id": "test"}

    def plan(self, values):
        return Understanding.model_validate(dict(kind="clarify", corrected="اون چندتا بود؟", requests=[],
            action="none", ordinal=None, choice_role="unknown", keep_filters=False, answer="",
            clarify_question="کدام آمار را می‌خواهید؟", clarify_options=values))

    def test_registry_contains_only_active_keys_and_confirmed_time_bases(self):
        for option in self.options.values():
            request = option.request
            self.assertIn(request.source, self.catalog.sources)
            if request.period:
                self.assertEqual(self.catalog.sources[request.source]["columns"]["CreatedOn"]["timezone"], "UTC")
        self.assertTrue(any(o.request.period == "امروز" for o in self.options.values()))
        self.assertFalse(any(o.request.source == "activitypointer" for o in self.options.values()))

    def test_invalid_identifier_or_label_cannot_supply_an_intent(self):
        token, option = next(iter(self.options.items()))
        values = [dict(option_id=token, label=option.label), dict(option_id="untrusted", label="جدول تازه")]
        with self.assertRaises(StopTurn):
            self.engine._offer_human(None, None, self.plan(values), "اون چندتا بود؟",
                                      self.session, self.trace, None, self.options)

    def test_choice_binds_the_server_request_without_understanding_again(self):
        picked = list(self.options.items())[:2]
        plan = self.plan([dict(option_id=key, label=option.label) for key, option in picked])
        reply = self.engine._offer_human(None, None, plan, "اون چندتا بود؟",
                                        self.session, self.trace, None, self.options)
        self.assertEqual(len(reply["choices"]), 2)
        self.assertEqual(reply["clarification_free_id"], self.session.human_pending.free_id)
        key, option = picked[0]
        self.engine._dispatch = Mock(return_value={"code": "done"})
        self.engine._use_choice(None, None, self.session.understood_choices[key], self.session, self.trace, None)
        passed = self.engine._dispatch.call_args.args[2]
        self.assertEqual(passed.requests, [option.request])
        self.assertFalse(passed.clarify_options)

    def test_two_questions_then_an_explicit_assumption(self):
        picked = list(self.options.items())[:2]
        plan = self.plan([dict(option_id=key, label=option.label) for key, option in picked])
        self.session.human_depth = 2
        self.engine._use_choice = Mock(return_value={"code": "done"})
        reply = self.engine._offer_human(None, None, plan, "اون چندتا بود؟",
                                        self.session, self.trace, None, self.options)
        self.assertIn(picked[0][1].label, reply["assumption"])
        self.engine._use_choice.assert_called_once()

    def test_free_text_is_the_latest_question_with_the_original_kept_as_context(self):
        self.session.human_pending = HumanPending("تیکت‌های اخیر را بده", "free", ("first", "second"))
        self.engine.list_limit = 50
        self.engine._open_turn = Mock(return_value=(None, self.session))
        self.engine._model = Mock(return_value=dict(kind="general", corrected="تعداد تیکت‌های باز",
            requests=[], action="none", ordinal=None, choice_role="unknown", keep_filters=False, answer="متن"))
        self.engine._dispatch = Mock(return_value={"code": "done", "answer": "", "execution_path": "understand"})
        text = "منظورم تعداد تیکت‌های باز در کل دوره است."
        self.engine._turn(None, text, "session", "free", self.trace, None)
        payload = self.engine._model.call_args.args[1]
        self.assertEqual(payload["question"], text)
        self.assertEqual(payload["original_question"], "تیکت‌های اخیر را بده")
