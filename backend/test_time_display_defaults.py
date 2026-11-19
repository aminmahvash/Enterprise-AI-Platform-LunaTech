from unittest import TestCase

from app.text2sql.catalog import Installation
from app.text2sql.source_display import display_metadata
from app.text2sql.active_answers import active_titles
from app.text2sql.time_defaults import creation_time_projection


class TimeDisplayDefaultsTest(TestCase):
    def test_creation_time_is_approved_without_modifying_stored_catalog(self):
        spec = {"table": "Fixture", "columns": {"CreatedOn": {"type": "datetime", "timezone": "unconfirmed"}}}
        base = Installation("fixture", "fixture", "fixture", {"fixture": spec}, (), {})
        changed = creation_time_projection(base)
        self.assertEqual(changed.sources["fixture"]["columns"]["CreatedOn"]["timezone"], "UTC")
        self.assertEqual(spec["columns"]["CreatedOn"]["timezone"], "unconfirmed")

    def test_other_reviewed_date_is_not_silently_replaced(self):
        spec = {"table": "Fixture", "columns": {"CreatedOn": {"type": "datetime"},
                                               "ReviewedDate": {"type": "datetime", "timezone": "UTC"}}}
        base = Installation("fixture", "fixture", "fixture", {"fixture": spec}, (), {})
        self.assertNotIn("timezone", creation_time_projection(base).sources["fixture"]["columns"]["CreatedOn"])

    def test_missing_title_and_nonreportable_sources_never_expose_raw_name(self):
        base = Installation("fixture", "fixture", "fixture", {
            "raw": {"table": "RawTechnicalName", "meaning": "long private guidance"},
            "aux": {"table": "Aux", "panel_title": "کمکی", "reportable": False}}, (), {})
        self.assertEqual(active_titles(base), {})
        self.assertFalse(display_metadata({"table": "Any", "parent_required": True})["reportable"])

    def test_raw_panel_title_is_not_a_display_title(self):
        self.assertIsNone(display_metadata({"table": "RawTechnicalName", "panel_title": "RawTechnicalName"})["title"])
