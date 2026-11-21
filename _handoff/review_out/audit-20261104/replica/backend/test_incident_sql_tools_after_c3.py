"""Run unchanged expectations after C3 independently; the original C3 stays red.

Reuse the existing fixture, not a repaired customer fixture. The bootstrap
guards secrets, DB/network and unrelated imports before production imports.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_sql_agent_chat_contract as isolation
import unittest
from types import SimpleNamespace
from test_incident_sql_tools import FakeClient
from app.services.incident_sql import (
    IncidentSqlService, format_date_count_answer,
)


class AfterC3Contract(unittest.TestCase):
    def setUp(self):
        settings = SimpleNamespace(sql_default_database='LunaGroup_MSCRM',
            sql_database='', sql_default_table='incident', sql_query_timeout=30)
        self.client = FakeClient()
        self.service = IncidentSqlService(settings=settings, client=self.client)

    def test_original_daily_count_expectations(self):
        daily_count, day, _meta = self.service.count_by_date('2026-08-11')
        sql, params, *_ = self.client.calls[-1]
        self.assertTrue(daily_count == 9 and str(day) == '2026-08-11')
        self.assertTrue('[CreatedOn] >= ? AND [CreatedOn] < ?' in sql
                        and params == ['2026-08-11', '2026-08-12'])
        self.assertIn('2026-08-11', format_date_count_answer(day, daily_count))

    def test_original_date_range_expectations(self):
        count, start, end, _meta = self.service.get_incident_count_by_date_range('2026-08-29', '2026-09-03')
        sql, params, *_ = self.client.calls[-1]
        self.assertTrue(count == 9 and str(start) == '2026-08-29' and str(end) == '2026-09-03')
        self.assertIn('[CreatedOn] >= ? AND [CreatedOn] < ?', sql)
        self.assertEqual(params, ['2026-08-29', '2026-09-03'])
        self.assertNotIn('2026-08-29', sql)
        self.assertNotIn('2026-09-03', sql)

    def test_original_name_extraction_expectations(self):
        self.assertEqual(self.service.extract_owner_name('حسین نظری مالک چند تیکت است؟'), 'حسین نظری')
        self.assertEqual(self.service.extract_owner_name('آقای نظری مالک چند تیکت دارد؟'), 'نظری')
        self.assertEqual(self.service.extract_owner_name('آقای نظری چند تیکت دارد؟'), 'نظری')
        self.assertEqual(self.service.extract_customer_name('تیکت‌های مشتری تشک پارسینا را لیست کن'), 'تشک پارسینا')

    def test_original_chat_helper_presence_expectation(self):
        self.assertTrue(hasattr(isolation.ChatService, '_maybe_answer_incident_sql'))


if __name__ == '__main__': unittest.main(verbosity=2)
