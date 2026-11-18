"""Version summaries describe stored tables independently of column change notes."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from app.text2sql.schema_manager import SchemaManager


class SchemaVersionHistoryTest(TestCase):
    def test_column_edits_are_not_reported_as_added_tables(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            base = {"version": 0, "overlays": {}, "text2sql_guard": {"sources": {
                "incident": {"schema": "dbo", "table": "Incident"}}}}
            edited = {**base, "version": 1, "overlays": {"[dbo].[Incident]": {}},
                      "change": {"added": ["Title"], "removed": [], "utc": "2026-11-18T08:00:00Z"}}
            for document in (base, edited):
                (folder / f"schema_v{document['version']}.json").write_text(json.dumps(document), encoding="utf-8")
            original = {path.name: path.read_bytes() for path in folder.iterdir()}
            manager = SchemaManager(folder, None, None)
            history = manager.state()["history"]
            self.assertEqual(history[0]["source_count"], 1)
            self.assertEqual(history[0]["added_sources"], [])
            self.assertEqual(history[0]["removed_sources"], [])
            self.assertEqual(original, {path.name: path.read_bytes() for path in folder.iterdir()})

    def test_table_addition_and_removal_follow_preceding_stored_version(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            guard = {"sources": {"incident": {"schema": "dbo", "table": "Incident"}}}
            for version, overlays in ((0, {}), (1, {"[dbo].[SystemUser]": {}}), (3, {})):
                document = {"version": version, "text2sql_guard": guard, "overlays": overlays}
                (folder / f"schema_v{version}.json").write_text(json.dumps(document), encoding="utf-8")
            history = SchemaManager(folder, None, None).state()["history"]
            self.assertEqual(history[0]["previous_version"], 1)
            self.assertEqual(history[0]["removed_sources"], ["[dbo].[SystemUser]"])
            self.assertEqual(history[1]["source_count"], 2)
            self.assertEqual(history[1]["added_sources"], ["[dbo].[SystemUser]"])
            self.assertNotIn("utc", history[2])
