from types import SimpleNamespace
from unittest import TestCase

from app.text2sql.active_answers import active_general_answer


class ActiveGeneralAnswersTest(TestCase):
    def test_inactive_source_never_appears(self):
        installation = SimpleNamespace(sources={"one": {"table": "One", "panel_title": "منبع روشن"}})
        answer = active_general_answer(installation)
        self.assertIn("منبع روشن", answer)
        self.assertNotIn("منبع خاموش", answer)

    def test_fresh_active_projection_is_used_and_parent_only_sources_are_omitted(self):
        installation = SimpleNamespace(sources={})
        self.assertNotIn("منبع تازه", active_general_answer(installation))
        installation.sources["new"] = {"table": "New", "panel_title": "منبع تازه"}
        installation.sources["child"] = {"table": "Child", "panel_title": "زیرمنبع", "parent_required": True}
        answer = active_general_answer(installation)
        self.assertIn("منبع تازه", answer)
        self.assertNotIn("زیرمنبع", answer)
