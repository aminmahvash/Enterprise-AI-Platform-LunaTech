from contextvars import ContextVar
from datetime import datetime, timezone
from threading import Lock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from app.text2sql.catalog import Installation
from app.text2sql.dashboard import Dashboard, DashboardQueries, buckets, option_label
from app.text2sql.reader import ReadError, Result
from app.text2sql.understood_sql import CREATED_FIELD
from app.text2sql.validation import InvalidQuery


NOW = datetime(2026, 11, 20, 10, 30, tzinfo=timezone.utc)


def install(*names):
    return Installation("fixture", "CRM", "fixture", {
        name.casefold(): {"schema": "dbo", "table": name, "key": "EntryKey",
                          "display_title": "عنوان " + name, "default_filters": [{"column": "Kind", "values": [9]}],
                          "codes": {"Kind": {"9": "خودکار", "1": "دستی"}},
                          "columns": {"EntryKey": {"type": "int"}, CREATED_FIELD: {"type": "datetime", "timezone": "UTC"},
                                      "Kind": {"type": "int"}}}
        for name in names
    }, (), {})


class DashboardTests(TestCase):
    def test_templates_use_reviewed_metadata_and_parameter_binds(self):
        query = DashboardQueries(install("Records"), "records").counts(list(buckets(NOW, 10)))
        self.assertIn("[Records]", query.sql)
        self.assertIn("THEN [EntryKey]", query.sql)
        self.assertIn("IN (?)", query.sql)
        self.assertIn(9, query.params)
        self.assertEqual(sum("2026" in str(value) for value in query.params), 22)

    def test_unapproved_group_cannot_compile(self):
        with self.assertRaises(InvalidQuery) as error:
            DashboardQueries(install("Records"), "records").grouped("Outside", (NOW, NOW), limit=5)
        self.assertEqual(error.exception.code, "dashboard_column")

    def test_tehran_boundaries(self):
        day = next(buckets(datetime(2026, 11, 20, 21, tzinfo=timezone.utc), 1))
        self.assertEqual(day[1], datetime(2026, 11, 20, 20, 30))
        self.assertEqual(day[0], "1405/08/30")

    def engine(self, metadata):
        def execute(query, _, **kwargs):
            if "[Broken]" in query.sql:
                raise ReadError("reader_error")
            if "GROUP BY" in query.sql:
                return Result(["dimension", "TotalCount"], [], False)
            width = query.sql.count(" AS [Count")
            return Result([], [[0] * width], False)
        return SimpleNamespace(installation=metadata, _permit=Mock(), reader=SimpleNamespace(execute=execute),
                               _turn_installation=ContextVar("installation_test", default=None))

    def test_card_error_is_isolated(self):
        dashboard = Dashboard(self.engine(install("Broken", "Healthy")), object(), lambda _: True, utcnow=lambda: NOW)
        broken, healthy = dashboard.build()["cards"]
        self.assertTrue(broken["error"])
        self.assertEqual(healthy["month"], 0)
        self.assertEqual(len(healthy["daily"]), 30)

    def test_new_active_version_enters_cache_without_code_or_file_change(self):
        engine = self.engine(install("Initial"))
        version = [0]
        manager = SimpleNamespace(version=lambda: version[0], lock=Lock(),
                                  installation_for=lambda current, _: install("Initial", "New") if version[0] else current)
        engine.schema_manager = manager
        dashboard = Dashboard(engine, object(), lambda _: True, utcnow=lambda: NOW)
        dashboard.cached = dashboard.build()
        self.assertEqual(len(dashboard.status()["cards"]), 1)
        version[0] = 1
        self.assertEqual(dashboard.status()["cards"], [])
        dashboard.cached = dashboard.build()
        self.assertEqual(dashboard.status()["version"], 1)
        self.assertEqual(len(dashboard.status()["cards"]), 2)

    def test_active_projection_shares_the_chat_creation_time_rule(self):
        installation = install("Fixture")
        installation.sources["fixture"]["columns"][CREATED_FIELD]["timezone"] = "unconfirmed"
        engine = self.engine(installation)
        engine.features = SimpleNamespace(default_time_createdon=True)
        dashboard = Dashboard(engine, object(), lambda _: True, utcnow=lambda: NOW)
        self.assertEqual(dashboard.build()["cards"][0]["month"], 0)

    def test_reader_boolean_map_uses_the_reviewed_labels(self):
        labels = {"0": "فعال", "1": "غیرفعال"}
        self.assertEqual(option_label(labels, False), "فعال")
        self.assertEqual(option_label(labels, True), "غیرفعال")
        self.assertEqual(option_label(labels, None), "نامشخص")
