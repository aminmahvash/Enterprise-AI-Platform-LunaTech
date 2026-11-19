from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.text2sql.catalog import Installation
from app.text2sql.overview import count_variant, group_query, report_sources
from app.text2sql.pending_source import PendingSource
from app.text2sql.understood_engine import UnderstoodEngine
from app.text2sql.validation import Query


def source(table, title, included=False):
    return {"schema": "dbo", "table": table, "key": "EntryId", "panel_title": title,
            "overview_include": included, "columns": {
                "EntryId": {"type": "int", "meaning": "شناسه"},
                "RecordedCode": {"type": "int", "meaning": "نوع"},
                "CreatedOn": {"type": "datetime", "meaning": "زمان", "timezone": "UTC"}},
            "codes": {"RecordedCode": {"7": "نوع تأییدشده"}}}


class FollowupOverviewTest(TestCase):
    def test_typed_selection_keeps_the_original_period_and_active_source(self):
        installation = SimpleNamespace(sources={"one": source("One", "کارهای یکتا"), "two": source("Two", "بخش دوم")})
        pending = PendingSource("متن اصلی", ("lower", "upper"), {"one": "کارهای یکتا", "old": "قدیمی"}, 100)
        with patch("app.text2sql.pending_source.monotonic", return_value=101):
            trace = {}
            choice = pending.choose(" كارهای‌يكتا ", installation, trace)
            self.assertEqual((choice.question, choice.bounds), ("متن اصلی", ("lower", "upper")))
            self.assertEqual([part.source for part in choice.interpretations], ["one"])
            self.assertEqual(trace["pending_source_consumed"]["sources"], ["one"])
            self.assertIsNone(pending.choose("قدیمی", installation, {}))
            self.assertTrue(pending.needs_one_source(" همه ", installation))
            self.assertIsNone(pending.choose("همه", installation, {}))
        with patch("app.text2sql.pending_source.monotonic", return_value=701):
            self.assertFalse(pending.needs_one_source("همه", installation))
            self.assertIsNone(pending.choose("همه", installation, {}))

    def test_all_reprompts_without_running_queries_or_consuming_pending(self):
        installation = SimpleNamespace(sources={"one": source("One", "کارهای یکتا")})
        pending = PendingSource("متن اصلی", ("lower", "upper"), {"one": "کارهای یکتا"}, 100)
        session = SimpleNamespace(pending_source=pending)
        used = Mock()
        engine = SimpleNamespace(
            installation=installation, features=SimpleNamespace(pending_source_followup=True),
            _open_turn=lambda *_: ("model", session), _interpret_choice=used,
            _reply=lambda trace, code, sid, **kwargs: {"code": code, **kwargs},
        )
        trace = {"session_id": "session"}
        with patch("app.text2sql.pending_source.monotonic", return_value=101):
            reply = UnderstoodEngine._turn(engine, None, "همه", "session", None, trace, None)
            self.assertIn("یکی از منابع فعال", reply["answer"])
            self.assertIs(session.pending_source, pending)
            self.assertEqual(trace["pending_source_retained"], "single_source_required")
            used.assert_not_called()

            UnderstoodEngine._turn(engine, None, "کارهای یکتا", "session", None, trace, None)
            self.assertIsNone(session.pending_source)
            used.assert_called_once()
            choice = used.call_args.args[2]
            self.assertEqual(choice.bounds, pending.bounds)
            self.assertEqual([part.source for part in choice.interpretations], ["one"])

    def test_overview_memory_overlay_orders_sources_and_explicit_source_wins(self):
        base = Installation("fixture", "fixture", "fixture", {
            "last": source("Zeta", "آخر"), "first": source("Alpha", "اول"), "other": source("Other", "سوم")}, (), {})
        self.assertEqual(report_sources(base, ""), ())
        base.sources["last"]["overview_include"] = True
        base.sources["first"]["overview_include"] = True
        self.assertEqual(report_sources(base, ""), ("first", "last"))
        self.assertEqual(report_sources(base, "other"), ("other",))
        self.assertEqual(report_sources(base, "missing"), ())

    def test_overview_groups_reuse_guarded_count_scope_without_joins(self):
        spec = source("Fixture", "آزمایش")
        base = Installation("fixture", "fixture", "fixture", {"fixture": spec}, (), {})
        count = Query("SELECT COUNT_BIG(EntryId) AS TotalCount FROM dbo.Fixture "
                      "WHERE CreatedOn >= ? AND CreatedOn < ? AND RecordedCode NOT IN (?)",
                      ("2026-11-01", "2026-11-02", 7), ("a", "b", "c"))
        grouped = group_query(count, base, "fixture", "RecordedCode", ())
        self.assertIn("TOP 5", grouped.sql)
        self.assertIn("GROUP BY", grouped.sql)
        self.assertEqual(grouped.params, count.params)
        self.assertNotIn("JOIN", grouped.sql)
        excluded = count_variant(count, base, "fixture", (), count_option_exclusions=True)
        self.assertEqual(excluded.params, count.params)
        self.assertIn("IN", excluded.sql)
        self.assertNotIn("NOT", excluded.sql)
