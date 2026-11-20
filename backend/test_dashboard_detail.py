from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase

from app.sql_agent.temporal_contract import calculate_temporal_bounds
from app.text2sql.dashboard import (
    Dashboard, DashboardQueries, detail_day, detail_person_field, people_detail, recent_detail,
)
from app.text2sql.validation import InvalidQuery
from app.text2sql.reader import ReadError, Result
import test_owner_dashboard as fixtures
from test_owner_dashboard import NOW, install


class DashboardDetailTests(TestCase):
    def queries(self):
        installation = install("Fixture")
        spec = installation.sources["fixture"]
        spec["columns"]["AgentText"] = {"type": "nvarchar"}
        spec["panel_labels"] = {"AgentText": "کارشناس"}
        spec["system_users"] = ["سامانه"]
        return DashboardQueries(installation, "fixture")

    def test_reviewed_person_role_and_distinct_total_keep_filters(self):
        queries = self.queries()
        field = detail_person_field(queries.spec)
        self.assertEqual(field, "AgentText")
        day = calculate_temporal_bounds("today", now=NOW)
        query = queries.people_total(field, day)
        self.assertIn("DISTINCT [AgentText]", query.sql)
        self.assertIn(9, query.params)
        calls = []
        def execute(metric, query, limit=1):
            calls.append((metric, query.sql, limit))
            if metric == "detail_people":
                return [("سامانه", 20)] + [(f"نام {i}", 10-i) for i in range(10)]
            return [[17]]
        detail = people_detail(execute, queries, field, day)
        self.assertEqual([call[0] for call in calls], ["detail_people", "detail_people_total"])
        self.assertEqual(len(detail["people"]), 10)
        self.assertEqual(detail["people"][0], ["سامانه (کاربر سیستمی)", 20])
        self.assertEqual(detail["people_total"], 17)

    def test_last_day_uses_tehran_bounds_and_does_not_replace_nonempty_today(self):
        queries = self.queries()
        today = calculate_temporal_bounds("today", now=NOW)
        def latest(metric, query):
            self.assertEqual(metric, "last_record_time")
            self.assertIn(9, query.params)
            return [["2026-11-10T21:20:00"]]
        day, fallback = detail_day(latest, queries, 0, today)
        self.assertTrue(fallback)
        self.assertEqual(day.start_utc, datetime(2026, 11, 10, 20, 30))
        self.assertEqual(day.end_utc, datetime(2026, 11, 11, 20, 30))
        self.assertEqual(detail_day(None, queries, 1, today), (today, False))

    def test_disabled_detail_skips_reads_and_failures_do_not_remove_totals(self):
        queries = self.queries()
        engine = fixtures.DashboardTests().engine(queries.installation)
        base = engine.reader.execute
        measured = []
        def execute(query, *args, **kwargs):
            if "LastRecordTime" in query.sql:
                measured.append(query)
                raise ReadError("reader_error")
            return base(query, *args, **kwargs)
        engine.reader.execute = execute
        dashboard = Dashboard(engine, object(), lambda _: True, utcnow=lambda: NOW)
        self.assertNotIn("detail", dashboard.build()["cards"][0])
        self.assertFalse(measured)
        engine.features = SimpleNamespace(dashboard_detail=True)
        card = dashboard.build()["cards"][0]
        self.assertEqual(card["month"], 0)
        self.assertTrue(card["detail"]["error"])
        self.assertEqual(len(measured), 1)

    def test_recent_only_reads_reviewed_output_and_hides_unknown_codes(self):
        queries = self.queries()
        spec = queries.spec
        spec["columns"].update(Caption={"type": "nvarchar", "role": "title"},
                               Sensitive={"type": "nvarchar", "meaning": "اطلاعات تماس"})
        spec["panel_labels"]["Kind"] = "نوع"
        day = calculate_temporal_bounds("today", now=NOW)

        def execute(metric, query, limit=1):
            self.assertEqual(metric, "recent")
            self.assertEqual(limit, 10)
            self.assertIn("TOP 10", query.sql)
            self.assertIn("ORDER BY", query.sql)
            self.assertNotIn("[Sensitive]", query.sql)
            return [["2026-11-20T07:30:00.000", "سامانه", 77, "عنوان آزمایشی"]]

        detail = recent_detail(execute, queries, "AgentText", day)
        self.assertEqual(detail["columns"], ["ساعت تهران", "شخص", "عنوان"])
        self.assertEqual(detail["rows"], [["11:00", "سامانه (کاربر سیستمی)", "عنوان آزمایشی"]])
        with self.assertRaises(InvalidQuery):
            queries.recent(["Unapproved"], day, 10)

    def test_recent_uses_reviewed_category_labels_without_person_fields(self):
        queries = self.queries()
        day = calculate_temporal_bounds("today", now=NOW)
        detail = recent_detail(lambda *args: [["2026-11-20T07:30:00.000", 1]], queries, None, day)
        self.assertEqual(detail["columns"], ["ساعت تهران", "نوع یا وضعیت"])
        self.assertEqual(detail["rows"], [["11:00", "دستی"]])

    def test_clicked_today_uses_today_even_when_detail_uses_prior_day(self):
        queries = self.queries()
        engine = fixtures.DashboardTests().engine(queries.installation)
        engine.features = SimpleNamespace(dashboard_detail=True)
        base = engine.reader.execute
        def execute(query, *args, **kwargs):
            if "LastRecordTime" in query.sql:
                return Result([], [["2026-11-10T21:20:00"]])
            if "GROUP BY [AgentText]" in query.sql:
                return Result([], [["سامانه", 5]])
            if "TOP 10" in query.sql:
                return Result([], [])
            return base(query, *args, **kwargs)
        engine.reader.execute = execute
        card = Dashboard(engine, object(), lambda _: True, utcnow=lambda: NOW).build()["cards"][0]
        self.assertTrue(card["detail"]["previous"])
        self.assertEqual(card["detail"]["people"], [["سامانه (کاربر سیستمی)", 5]])
        self.assertEqual(card["period_people"]["today"], {"people": [], "people_total": 0})
        self.assertEqual(card["period_people"]["month"]["people"], [["سامانه (کاربر سیستمی)", 5]])
