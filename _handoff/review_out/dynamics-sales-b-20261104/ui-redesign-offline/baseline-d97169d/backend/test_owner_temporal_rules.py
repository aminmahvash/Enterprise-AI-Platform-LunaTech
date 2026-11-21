"""Unit tests for Approved Temporal Rules:
1. Database datetime fields are UTC and must be converted to Asia/Tehran for display in Solar Hijri (Shamsi).
2. DateOnly fields are NOT timezone-converted.
3. Intervals ('today', 'yesterday', 'this_week', 'last_week', 'this_month', 'last_month', 'this_year', 'recent_days')
   are calculated on Asia/Tehran wall-clock and converted to UTC for SQL queries.
4. Half-open boundaries: CreatedOn >= start AND CreatedOn < end.
"""
import unittest
from datetime import datetime, date, timezone, timedelta
from zoneinfo import ZoneInfo

from app.sql_agent.temporal_contract import (
    format_temporal_display,
    temporary_incident_bounds,
    calculate_temporal_bounds,
)
from app.sql_agent.formatter import _format_value, _format_date_string


class TestTemporalRules(unittest.TestCase):
    def test_datetime_utc_converted_to_tehran_shamsi_display(self):
        # 08:30 UTC -> 12:00 Asia/Tehran (+03:30) on 2026-11-05 (1405/08/14)
        dt_utc = datetime(2026, 11, 5, 8, 30, tzinfo=timezone.utc)
        formatted = format_temporal_display(dt_utc)
        self.assertEqual(formatted, "1405/08/14 12:00")

        # Naive datetime from DB is assumed UTC
        dt_naive = datetime(2026, 11, 5, 8, 30)
        formatted_naive = format_temporal_display(dt_naive)
        self.assertEqual(formatted_naive, "1405/08/14 12:00")

        # ISO string with UTC indicator or time component
        iso_str = "2026-11-05T08:30:00Z"
        formatted_str = format_temporal_display(iso_str)
        self.assertEqual(formatted_str, "1405/08/14 12:00")

        # Test via formatter._format_value
        val_formatted = _format_value(dt_naive)
        self.assertEqual(val_formatted, "1405/08/14 12:00")

    def test_date_only_fields_not_converted_timezone(self):
        # DateOnly as python date object: 2026-11-05 -> 1405/08/14 (no timezone shift)
        d = date(2026, 11, 5)
        formatted = format_temporal_display(d, is_date_only=True)
        self.assertEqual(formatted, "1405/08/14")

        # DateOnly without flag (date instance)
        formatted_auto = format_temporal_display(d)
        self.assertEqual(formatted_auto, "1405/08/14")

        # DateOnly string "YYYY-MM-DD"
        d_str = "2026-11-05"
        formatted_str = format_temporal_display(d_str, is_date_only=True)
        self.assertEqual(formatted_str, "1405/08/14")

    def test_today_and_yesterday_bounds_tehran_utc(self):
        # When UTC is 2026-11-04 21:00, Tehran (+03:30) is 2026-11-05 00:30
        now_utc = datetime(2026, 11, 4, 21, 0, tzinfo=timezone.utc)
        lo, hi = temporary_incident_bounds("today", now=now_utc)
        # Tehran midnight is 2026-11-05 00:00 -> UTC 2026-11-04 20:30
        # End is 'now' -> UTC 2026-11-04 21:00
        self.assertEqual(lo, datetime(2026, 11, 4, 20, 30))
        self.assertEqual(hi, datetime(2026, 11, 4, 21, 0))

        # Yesterday on Tehran time: 2026-11-04 00:00 to 2026-11-05 00:00 Tehran
        # In UTC: 2026-11-03 20:30 to 2026-11-04 20:30
        y_lo, y_hi = temporary_incident_bounds("yesterday", now=now_utc)
        self.assertEqual(y_lo, datetime(2026, 11, 3, 20, 30))
        self.assertEqual(y_hi, datetime(2026, 11, 4, 20, 30))

    def test_this_week_and_saturday_boundary(self):
        # Saturday test case from spec:
        # Friday 2026-11-06T22:00:00Z -> Tehran Saturday 2026-11-07 01:30:00
        # This is inside the new week starting Saturday Tehran 00:00 (UTC 2026-11-06 20:30:00)
        now_sat = datetime(2026, 11, 6, 22, 0, tzinfo=timezone.utc)
        b_sat = calculate_temporal_bounds("this_week", now=now_sat)
        self.assertEqual(b_sat.start_utc, datetime(2026, 11, 6, 20, 30))
        self.assertEqual(b_sat.end_utc, datetime(2026, 11, 6, 22, 0))
        # 2026-11-06T22:00:00Z is inside (>= start_utc)
        self.assertTrue(datetime(2026, 11, 6, 22, 0) >= b_sat.start_utc)
        # 2026-11-06T20:00:00Z is outside (< start_utc)
        self.assertFalse(datetime(2026, 11, 6, 20, 0) >= b_sat.start_utc)

        # Before Saturday midnight in Tehran:
        # 2026-11-06 11:30 Tehran time (2026-11-06 08:00 UTC)
        # Week started Saturday 2026-10-31 00:00 Tehran -> UTC 2026-10-30 20:30
        now_midweek = datetime(2026, 11, 6, 8, 0, tzinfo=timezone.utc)
        b_mid = calculate_temporal_bounds("this_week", now=now_midweek)
        self.assertEqual(b_mid.start_utc, datetime(2026, 10, 30, 20, 30))
        self.assertEqual(b_mid.end_utc, datetime(2026, 11, 6, 8, 0))

        # last_week: Saturday 2026-10-24 00:00 Tehran to Saturday 2026-10-31 00:00 Tehran
        # UTC: 2026-10-23 20:30 to 2026-10-30 20:30
        b_lw = calculate_temporal_bounds("last_week", now=now_midweek)
        self.assertEqual(b_lw.start_utc, datetime(2026, 10, 23, 20, 30))
        self.assertEqual(b_lw.end_utc, datetime(2026, 10, 30, 20, 30))

    def test_this_month_and_shamsi_calendar(self):
        # On 2026-11-06 08:00 UTC (2026-11-06 11:30 Tehran time)
        # In Shamsi: 15 Aban 1405. 1st of Aban was 2026-10-23 00:00 Tehran -> UTC 2026-10-22 20:30
        now = datetime(2026, 11, 6, 8, 0, tzinfo=timezone.utc)
        b_m = calculate_temporal_bounds("this_month", now=now)
        self.assertEqual(b_m.start_utc, datetime(2026, 10, 22, 20, 30))
        self.assertEqual(b_m.end_utc, datetime(2026, 11, 6, 8, 0))

        # last_month: 1st of Mehr to 1st of Aban 1405
        # 1st of Mehr was 2026-09-23 00:00 Tehran -> UTC 2026-09-22 20:30
        b_lm = calculate_temporal_bounds("last_month", now=now)
        self.assertEqual(b_lm.start_utc, datetime(2026, 9, 22, 20, 30))
        self.assertEqual(b_lm.end_utc, datetime(2026, 10, 22, 20, 30))

    def test_this_year_nowruz_roll(self):
        # 1405 started on 2026-03-21 00:00 Tehran -> UTC 2026-03-20 20:30
        now = datetime(2026, 11, 6, 8, 0, tzinfo=timezone.utc)
        b_y = calculate_temporal_bounds("this_year", now=now)
        self.assertEqual(b_y.start_utc, datetime(2026, 3, 20, 20, 30))
        self.assertEqual(b_y.end_utc, datetime(2026, 11, 6, 8, 0))

    def test_recent_days(self):
        # 7 recent days up to now
        now = datetime(2026, 11, 6, 8, 0, tzinfo=timezone.utc)
        b_7 = calculate_temporal_bounds("recent_days", now=now, n_days=7)
        # Tehran 2026-11-06 - 6 days = 2026-10-31 00:00 Tehran -> UTC 2026-10-30 20:30
        self.assertEqual(b_7.start_utc, datetime(2026, 10, 30, 20, 30))
        self.assertEqual(b_7.end_utc, datetime(2026, 11, 6, 8, 0))


    def test_this_week_aliases_and_typo(self):
        now = datetime(2026, 11, 6, 8, 0, tzinfo=timezone.utc)
        b_std = calculate_temporal_bounds("this_week", now=now)
        for alias in ("این هفته", "این هقته", "هفته جاری", "هفته کنونی"):
            b_alias = calculate_temporal_bounds(alias, now=now)
            self.assertEqual(b_alias.start_utc, b_std.start_utc, f"Mismatch for alias {alias}")
            self.assertEqual(b_alias.end_utc, b_std.end_utc, f"Mismatch for alias {alias}")

    def test_router_this_week_phrasing_and_typo(self):
        from app.services.question_router import _RELATIVE_DATE_RE
        phrasings = [
            ("این هفته چند تیکت اومده؟", "this_week"),
            ("این هقته چند تیکت ثبت شده؟", "this_week"),
            ("هفته جاری چند تیکت داشتیم؟", "this_week"),
            ("هفته کنونی تیکت‌ها چقدر است؟", "this_week"),
        ]
        for query, expected_group in phrasings:
            m = _RELATIVE_DATE_RE.search(query)
            self.assertIsNotNone(m, f"Regex should match: {query}")
            self.assertEqual(m.lastgroup, expected_group, f"Group should be {expected_group} for {query}")


if __name__ == "__main__":
    unittest.main()
