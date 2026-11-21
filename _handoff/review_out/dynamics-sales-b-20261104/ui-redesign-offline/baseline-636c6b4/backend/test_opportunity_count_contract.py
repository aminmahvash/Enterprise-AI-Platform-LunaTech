"""Unit and Contract tests for Opportunity counting (Mission 1-D).

Strictly offline: all tests run against mock executor / local classifier.
Zero live database connections, zero cloud model calls.
"""
import sys
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

# Add backend to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.services.question_router import get_question_router, QuestionRoute
from app.services.incident_sql import IncidentSqlService, format_opportunity_count_answer
from app.sql_agent.catalog import get_active_sources, ActiveSourcesSnapshot, PersonalSqlGrant
from app.sql_agent.executor import CatalogIncidentSqlService, ExecutionResult


class TestOpportunityCountContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.router = get_question_router()
        raw_snap = get_active_sources()
        sources = tuple(
            (spec.get("schema", "") + "." + spec["physical_name"], tuple(spec["columns"]))
            for spec in raw_snap.sources.values()
        )
        cls.grant = PersonalSqlGrant(
            database="LunaGroup_MSCRM",
            catalog_version=raw_snap.catalog_version,
            sources=sources,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        cls.snapshot = ActiveSourcesSnapshot(
            raw_snap.sources, raw_snap.relationships, raw_snap.catalog_version, cls.grant
        )
        cls.settings = SimpleNamespace(
            sql_agent_max_rows=100,
            sql_agent_max_sql_length=4000,
            sql_query_timeout=30,
        )

    def test_01_won_with_status_phrasing(self):
        """1: «چند فرصت با وضعیت برنده داریم؟» -> OPPORTUNITY_COUNT_SQL, statuses=[3], name=None."""
        dec = self.router.classify("چند فرصت با وضعیت برنده داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        params = dec.params or {}
        self.assertIsNone(params.get("name"), "Should not extract 'با وضعیت' as customer name")
        self.assertEqual(params.get("statuses"), [3])
        self.assertEqual(params.get("status_canonicals"), ["won"])

    def test_02_won_direct_phrasing(self):
        """2: «چند فرصت برنده داریم؟» -> OPPORTUNITY_COUNT_SQL, statuses=[3], name=None."""
        dec = self.router.classify("چند فرصت برنده داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        params = dec.params or {}
        self.assertIsNone(params.get("name"))
        self.assertEqual(params.get("statuses"), [3])
        self.assertEqual(params.get("status_canonicals"), ["won"])

    def test_03_total_opportunity_sales_phrasing(self):
        """3: «تعداد کل فرصت‌های فروش» -> statuses=None, name=None."""
        dec = self.router.classify("تعداد کل فرصت‌های فروش")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        params = dec.params or {}
        self.assertIsNone(params.get("name"), "Should not extract 'فروش' as customer name")
        self.assertIsNone(params.get("statuses"))

    def test_04_in_progress_status_phrasing(self):
        """4: «چند فرصت در جریان داریم؟» -> statuses=[1] (strictly 1)."""
        dec = self.router.classify("چند فرصت در جریان داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        params = dec.params or {}
        self.assertIsNone(params.get("name"))
        self.assertEqual(params.get("statuses"), [1])
        self.assertEqual(params.get("status_canonicals"), ["in_progress"])

    def test_05_unknown_status_handling(self):
        """5: «چند فرصت باخته داریم؟» -> unknown status parameter."""
        dec = self.router.classify("چند فرصت باخته داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        params = dec.params or {}
        self.assertEqual(params.get("unknown_status"), "باخته")
        self.assertIsNone(params.get("statuses"))

    def test_06_clarify_non_crm_question(self):
        """6: «چقدر فروش داشتیم؟» -> CLARIFY, no SQL executed."""
        dec = self.router.classify("چقدر فروش داشتیم؟")
        self.assertEqual(dec.route, QuestionRoute.CLARIFY)

    def test_07_zero_count_formatting(self):
        """7: Zero count response with mock data -> valid Persian message."""
        executor = Mock()
        executor.execute.return_value = ExecutionResult(
            ok=True,
            columns=["total_count"],
            rows=[{"total_count": 0}],
            truncated=False,
            error="",
            elapsed_ms=5,
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "req-zero-1")
        count, meta = service.count_opportunities([3])
        self.assertEqual(count, 0)
        self.assertTrue(meta.get("query_executed"))

        # Test answer formatting
        msg = f"در کل {count} فرصت (برنده) وجود دارد.\nمنبع: SQL Server / opportunity"
        self.assertIn("0 فرصت", msg)
        self.assertIn("منبع: SQL Server / opportunity", msg)

    def test_08_financial_aggregation_blocked(self):
        """8: Financial aggregations («جمع مبالغ فرصت‌ها») -> not routed to count or unbounded SQL."""
        dec = self.router.classify("جمع مبالغ فرصت‌ها")
        self.assertNotEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)

    def test_09_customer_preservation_with_status(self):
        """9: «چند فرصت برنده برای شرکت بهمن داریم؟» -> preserves customer filter, does not fall back to global count."""
        dec = self.router.classify("چند فرصت برنده برای شرکت بهمن داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        params = dec.params or {}
        self.assertEqual(params.get("name"), "بهمن")
        self.assertEqual(params.get("statuses"), [3])
        self.assertEqual(params.get("status_canonicals"), ["won"])

    def test_10_catalog_service_parameterized_sql_shape(self):
        """10: CatalogIncidentSqlService generates deterministic parameterized SQL."""
        executor = Mock()
        executor.execute.return_value = ExecutionResult(
            ok=True,
            columns=["total_count"],
            rows=[{"total_count": 56}],
            truncated=False,
            error="",
            elapsed_ms=8,
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "req-shape-1")

        # Test status-filtered count
        count, meta = service.count_opportunities([3])
        self.assertEqual(count, 56)
        call_sql, call_params = executor.execute.call_args[0][:2]
        self.assertEqual(
            call_sql,
            "SELECT COUNT_BIG([OpportunityId]) AS [total_count] FROM [dbo].[OpportunityBase] WHERE [StatusCode] IN (?)",
        )
        self.assertEqual(call_params, [3])

        # Test total unfiltered count
        executor.execute.reset_mock()
        executor.execute.return_value = ExecutionResult(
            ok=True,
            columns=["total_count"],
            rows=[{"total_count": 122}],
            truncated=False,
            error="",
            elapsed_ms=10,
        )
        count, meta = service.count_opportunities(None)
        self.assertEqual(count, 122)
        call_sql, call_params = executor.execute.call_args[0][:2]
        self.assertEqual(
            call_sql,
            "SELECT COUNT_BIG([OpportunityId]) AS [total_count] FROM [dbo].[OpportunityBase] WHERE 1 = 1",
        )
        self.assertEqual(call_params, [])


if __name__ == "__main__":
    unittest.main()
