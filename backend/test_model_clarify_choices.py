from types import SimpleNamespace
from unittest import TestCase

from app.text2sql.clarify_choices import ClarifyOption, checked_sources
from app.text2sql.understood_engine import UnderstoodEngine
from app.text2sql.understanding import Understanding
from unittest.mock import Mock


class ModelClarifyChoicesTest(TestCase):
    def setUp(self):
        self.installation = SimpleNamespace(sources={"events": {
            "columns": {"Code": {"type": "int"}}, "codes": {"Code": {"7": "رویداد مجاز"}}}})

    def option(self, **updates):
        return ClarifyOption(label_fa="منبع", source="events", interpretation_fa="شمارش رویداد",
                             columns=["Code"], filters=[], **updates)

    def test_active_source_and_existing_codes_are_required(self):
        option = self.option()
        self.assertEqual(checked_sources(option, self.installation), ("events",))
        for update in ({"source": "absent"}, {"columns": ["Invented"]},
                       {"filters": [{"column": "Code", "code": "8"}]}):
            invalid = option.model_copy(update=update)
            if "filters" in update:
                invalid = ClarifyOption.model_validate({**option.model_dump(), **update})
            self.assertEqual(checked_sources(invalid, self.installation), ())

    def test_new_active_source_is_available_without_a_name_rule(self):
        option = self.option().model_copy(update={"source": "new"})
        self.assertFalse(checked_sources(option, self.installation))
        self.installation.sources["new"] = self.installation.sources["events"]
        self.assertEqual(checked_sources(option, self.installation), ("new",))

    def test_parent_only_source_cannot_be_offered(self):
        self.installation.sources["events"]["parent_required"] = True
        self.assertFalse(checked_sources(self.option(), self.installation))

    def test_only_one_valid_choice_executes_without_a_second_question(self):
        engine = object.__new__(UnderstoodEngine)
        engine.installation = self.installation
        engine.features = SimpleNamespace(clarify_buttons=True)
        engine._run_model_choice = Mock(return_value={"code": "done"})
        plan = Understanding.model_validate(dict(kind="clarify", corrected="گزارش", requests=[], action="none",
            ordinal=None, choice_role="unknown", keep_filters=False, answer="", clarify_question="کدام منبع؟",
            clarify_options=[self.option().model_dump(), self.option().model_copy(update={"source": "absent"}).model_dump()]))
        trace = {"session_id": "fixture"}
        result = engine._dispatch(None, None, plan, "گزارش", SimpleNamespace(), trace, None)
        self.assertEqual(result["code"], "done")
        engine._run_model_choice.assert_called_once()
        self.assertEqual(trace["clarify_rejected"][0]["reason_code"], "choice_outside_catalog")

    def test_flat_all_sources_option_rejects_any_inactive_member(self):
        all_option = self.option().model_copy(update={"source": "", "sources": ["events", "absent"], "columns": []})
        self.assertFalse(checked_sources(all_option, self.installation))
