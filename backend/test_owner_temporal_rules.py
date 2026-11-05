"""Unit tests for Stage 2 Step 3 Temporal Rules:
1. Database datetime fields are UTC and must be converted to Asia/Tehran for display.
2. DateOnly fields are NOT converted.
3. 'امروز', 'این ماه', 'امسال' are calculated on Asia/Tehran wall-clock.
"""
import unittest
from datetime import datetime, date, timezone, timedelta
from zoneinfo import ZoneInfo

from app.sql_agent.temporal_contract import (
    format_temporal_display,
    temporary_incident_bounds,
)
from app.sql_agent.formatter import _format_value, _format_date_string


class TestTemporalRules(unittest.TestCase):
    def test_datetime_utc_converted_to_tehran_display(self):
        # 08:30 UTC -> 12:00 Asia/Tehran (+03:30)
        dt_utc = datetime(2026, 11, 5, 8, 30, tzinfo=timezone.utc)
        formatted = format_temporal_display(dt_utc)
        self.assertEqual(formatted, "2026-11-05 12:00")

        # Naive datetime from DB is assumed UTC
        dt_naive = datetime(2026, 11, 5, 8, 30)
        formatted_naive = format_temporal_display(dt_naive)
        self.assertEqual(formatted_naive, "2026-11-05 12:00")

        # ISO string with UTC indicator or time component
        iso_str = "2026-11-05T08:30:00Z"
        formatted_str = format_temporal_display(iso_str)
        self.assertEqual(formatted_str, "2026-11-05 12:00")

        # Test via formatter._format_value
        val_formatted = _format_value(dt_naive)
        self.assertEqual(val_formatted, "2026-11-05 12:00")

    def test_date_only_fields_not_converted(self):
        # DateOnly as python date object
        d = date(2026, 11, 5)
        formatted = format_temporal_display(d, is_date_only=True)
        self.assertEqual(formatted, "2026-11-05")

        # DateOnly without flag (date instance)
        formatted_auto = format_temporal_display(d)
        self.assertEqual(formatted_auto, "2026-11-05")

        # DateOnly string "YYYY-MM-DD"
        d_str = "2026-11-05"
        formatted_str = format_temporal_display(d_str, is_date_only=True)
        self.assertEqual(formatted_str, "2026-11-05")

        # Formatter _format_value on date object
        val_formatted = _format_value(d)
        self.assertEqual(val_formatted, "2026-11-05")

        # Formatter _format_date_string on date-only string
        str_formatted = _format_date_string("2026-11-05")
        self.assertEqual(str_formatted, "2026-11-05")

    def test_today_bounds_based_on_tehran_wall_clock(self):
        # When UTC is 2026-11-04 21:00, Tehran (+03:30) is 2026-11-05 00:30 (already tomorrow in Tehran)
        now_utc = datetime(2026, 11, 4, 21, 0, tzinfo=timezone.utc)
        lo, hi = temporary_incident_bounds("today", now=now_utc)
        self.assertEqual(lo, datetime(2026, 11, 5, 0, 0))
        self.assertEqual(hi, datetime(2026, 11, 6, 0, 0))

        # Yesterday on Tehran time
        y_lo, y_hi = temporary_incident_bounds("yesterday", now=now_utc)
        self.assertEqual(y_lo, datetime(2026, 11, 4, 0, 0))
        self.assertEqual(y_hi, datetime(2026, 11, 5, 0, 0))

    def test_this_month_bounds_based_on_tehran_wall_clock(self):
        # On 2026-11-04 22:00 UTC (2026-11-05 01:30 Tehran time)
        now = datetime(2026, 11, 4, 22, 0, tzinfo=timezone.utc)
        lo, hi = temporary_incident_bounds("this_month", now=now)
        self.assertEqual(lo, datetime(2026, 11, 1, 0, 0))
        self.assertEqual(hi, datetime(2026, 12, 1, 0, 0))

        # Alias 'month'
        m_lo, m_hi = temporary_incident_bounds("month", now=now)
        self.assertEqual((m_lo, m_hi), (lo, hi))

        # End of year month roll (December -> January)
        dec_now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
        d_lo, d_hi = temporary_incident_bounds("this_month", now=dec_now)
        self.assertEqual(d_lo, datetime(2026, 12, 1, 0, 0))
        self.assertEqual(d_hi, datetime(2027, 1, 1, 0, 0))

    def test_this_year_bounds_based_on_tehran_wall_clock(self):
        # On 2026-12-31 21:00 UTC (2027-01-01 00:30 Tehran time - new year in Tehran!)
        now_tehran_new_year = datetime(2026, 12, 31, 21, 0, tzinfo=timezone.utc)
        lo, hi = temporary_incident_bounds("this_year", now=now_tehran_new_year)
        self.assertEqual(lo, datetime(2027, 1, 1, 0, 0))
        self.assertEqual(hi, datetime(2028, 1, 1, 0, 0))

        # Mid-year
        mid_now = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)
        m_lo, m_hi = temporary_incident_bounds("this_year", now=mid_now)
        self.assertEqual(m_lo, datetime(2026, 1, 1, 0, 0))
        self.assertEqual(m_hi, datetime(2027, 1, 1, 0, 0))


if __name__ == "__main__":
    unittest.main()
