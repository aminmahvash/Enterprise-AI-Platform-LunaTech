"""Comprehensive offline unit and contract tests for the Sales SQL Package.

Scope: Opportunity (Count, List, Detail) & Lead (Count, List, Detail).
Strictly offline: all tests run against mock executor / local classifier.
Zero live database connections, zero network or cloud model calls.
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
from app.services.incident_sql import IncidentSqlService
from app.sql_agent.catalog import get_active_sources, ActiveSourcesSnapshot, PersonalSqlGrant
from app.sql_agent.executor import CatalogIncidentSqlService, ExecutionResult


class TestSalesSqlPackageContract(unittest.TestCase):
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

    # =========================================================================
    # 1. Opportunity Counting Tests
    # =========================================================================

    def test_01_opportunity_total_count_routing(self):
        """1: «تعداد کل فرصت‌های فروش» -> OPPORTUNITY_COUNT_SQL, statuses=None, name=None."""
        dec = self.router.classify("تعداد کل فرصت‌های فروش")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        params = dec.params or {}
        self.assertIsNone(params.get("name"), "Should not extract 'فروش' as customer name")
        self.assertIsNone(params.get("statuses"))

    def test_02_opportunity_in_progress_strict_status_1(self):
        """2: «چند فرصت در جریان داریم؟» -> OPPORTUNITY_COUNT_SQL, statuses=[1] (strictly 1)."""
        dec = self.router.classify("چند فرصت در جریان داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        params = dec.params or {}
        self.assertEqual(params.get("statuses"), [1], "«در جریان» must map strictly to [1]")
        self.assertEqual(params.get("status_canonicals"), ["in_progress"])

    def test_03_opportunity_won_status_3(self):
        """3: «چند فرصت با وضعیت برنده داریم؟» -> OPPORTUNITY_COUNT_SQL, statuses=[3]."""
        dec = self.router.classify("چند فرصت با وضعیت برنده داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        params = dec.params or {}
        self.assertEqual(params.get("statuses"), [3])
        self.assertEqual(params.get("status_canonicals"), ["won"])

    def test_04_opportunity_count_sql_shape(self):
        """4: CatalogIncidentSqlService uses COUNT_BIG([OpportunityId]) for total and filtered counts."""
        executor = Mock()
        executor.execute.return_value = ExecutionResult(
            ok=True, columns=["total_count"], rows=[{"total_count": 122}], truncated=False, error="", elapsed_ms=5
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "req-opp-count")

        # Unfiltered total
        count, meta = service.count_opportunities(None)
        self.assertEqual(count, 122)
        call_sql = executor.execute.call_args[0][0]
        self.assertIn("COUNT_BIG([OpportunityId])", call_sql)
        self.assertIn("FROM [dbo].[OpportunityBase] WHERE 1 = 1", call_sql)

        # Filtered by status 1 (in-progress)
        executor.execute.reset_mock()
        executor.execute.return_value = ExecutionResult(
            ok=True, columns=["total_count"], rows=[{"total_count": 35}], truncated=False, error="", elapsed_ms=4
        )
        count, meta = service.count_opportunities([1])
        self.assertEqual(count, 35)
        call_sql, call_params = executor.execute.call_args[0][:2]
        self.assertIn("COUNT_BIG([OpportunityId])", call_sql)
        self.assertIn("WHERE [StatusCode] IN (?)", call_sql)
        self.assertEqual(call_params, [1])

    def test_05_opportunity_count_preserves_customer(self):
        """5: Customer filter is preserved and not collapsed to global count."""
        dec = self.router.classify("چند فرصت برنده برای شرکت بهمن داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        params = dec.params or {}
        self.assertEqual(params.get("name"), "بهمن")
        self.assertEqual(params.get("statuses"), [3])

    def test_06_opportunity_financial_aggregation_blocked(self):
        """6: Financial aggregates («جمع مبالغ فرصت‌ها») are blocked from count route."""
        dec = self.router.classify("جمع مبالغ فرصت‌ها")
        self.assertNotEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        # If routed to list clarification, operation must be unspecified (never directly executes sum)
        if dec.route == QuestionRoute.OPPORTUNITY_LIST_SQL:
            self.assertEqual((dec.params or {}).get("operation"), "unspecified")

    # =========================================================================
    # 2. Opportunity List & Detail Tests
    # =========================================================================

    def test_07_opportunity_latest_list_routing(self):
        """7: «آخرین فرصت‌ها» -> OPPORTUNITY_LIST_SQL, operation=latest_list, count_reason=ok."""
        dec = self.router.classify("آخرین فرصت‌ها")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_LIST_SQL)
        params = dec.params or {}
        self.assertEqual(params.get("operation"), "latest_list")
        self.assertEqual(params.get("count_reason"), "ok")

    def test_08_opportunity_won_list_routing(self):
        """8: «فهرست فرصت‌های برنده» -> OPPORTUNITY_LIST_SQL, statuses=[3]."""
        dec = self.router.classify("فهرست فرصت‌های برنده")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_LIST_SQL)
        params = dec.params or {}
        self.assertEqual(params.get("statuses"), [3])
        self.assertEqual(params.get("status_canonicals"), ["won"])

    def test_09_opportunity_in_progress_latest_routing(self):
        """9: «آخرین فرصت‌های در جریان» -> OPPORTUNITY_LIST_SQL, statuses=[1], count_reason=ok."""
        dec = self.router.classify("آخرین فرصت‌های در جریان")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_LIST_SQL)
        params = dec.params or {}
        self.assertEqual(params.get("statuses"), [1])
        self.assertEqual(params.get("status_canonicals"), ["in_progress"])
        self.assertEqual(params.get("count_reason"), "ok")

    def test_10_opportunity_list_sql_caps_and_ordering(self):
        """10: list_opportunities caps limit <= 20 and uses deterministic ORDER BY CreatedOn DESC, OpportunityId DESC."""
        executor = Mock()
        executor.execute.return_value = ExecutionResult(
            ok=True, columns=["opportunity_id", "name", "created_on"], rows=[], truncated=False, error="", elapsed_ms=6
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "req-opp-list")

        # Request with limit 100 -> must cap at 20
        rows, meta = service.list_opportunities(statuses=[1], limit=100)
        call_sql = executor.execute.call_args[0][0]
        self.assertIn("SELECT TOP 20", call_sql)
        self.assertIn("ORDER BY [CreatedOn] DESC, [OpportunityId] DESC", call_sql)

    def test_11_opportunity_detail_by_guid(self):
        """11: get_opportunity_by_id validates GUID format; rejects invalid GUIDs without SQL."""
        executor = Mock()
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "req-opp-detail")

        # Invalid GUID -> rejected fail-closed, NO SQL query executed
        row, meta = service.get_opportunity_by_id("invalid-not-a-guid")
        self.assertIsNone(row)
        self.assertFalse(meta.get("query_executed"))
        self.assertEqual(meta.get("reason"), "invalid_record_id")
        executor.execute.assert_not_called()

        # Valid GUID -> executes parameterized query
        valid_guid = "00000000-0000-0000-0000-000000000001"
        executor.execute.return_value = ExecutionResult(
            ok=True,
            columns=["opportunity_id", "name", "status_code"],
            rows=[{"opportunity_id": valid_guid, "name": "فرصت تستی", "status_code": 1}],
            truncated=False,
            error="",
            elapsed_ms=4,
        )
        row, meta = service.get_opportunity_by_id(valid_guid)
        self.assertIsNotNone(row)
        self.assertEqual(row["opportunity_id"], valid_guid)
        call_sql, call_params = executor.execute.call_args[0][:2]
        self.assertIn("WHERE [OpportunityId] = ?", call_sql)
        self.assertEqual(call_params, [valid_guid])

    # =========================================================================
    # 3. Lead (سرنخ) Tests
    # =========================================================================

    def test_12_lead_total_count_routing_and_sql(self):
        """12: «تعداد کل سرنخ‌ها» -> LEAD_COUNT_SQL, uses COUNT_BIG([LeadId])."""
        dec = self.router.classify("تعداد کل سرنخ‌ها")
        self.assertEqual(dec.route, QuestionRoute.LEAD_COUNT_SQL)
        params = dec.params or {}
        self.assertIsNone(params.get("statuses"))
        self.assertIsNone(params.get("state_code"))
        self.assertIsNone(params.get("has_qualifying_opportunity"))

        executor = Mock()
        executor.execute.return_value = ExecutionResult(
            ok=True, columns=["total_count"], rows=[{"total_count": 400}], truncated=False, error="", elapsed_ms=5
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "req-lead-total")
        count, meta = service.count_leads()
        self.assertEqual(count, 400)
        call_sql = executor.execute.call_args[0][0]
        self.assertIn("COUNT_BIG([LeadId])", call_sql)
        self.assertIn("FROM [dbo].[LeadBase] WHERE 1 = 1", call_sql)

    def test_13_lead_open_state_code_0(self):
        """13: «چند سرنخ باز داریم؟» -> LEAD_COUNT_SQL with state_code=0 (StateCode=0 is 'باز')."""
        dec = self.router.classify("چند سرنخ باز داریم؟")
        self.assertEqual(dec.route, QuestionRoute.LEAD_COUNT_SQL)
        params = dec.params or {}
        self.assertEqual(params.get("state_code"), 0)

        executor = Mock()
        executor.execute.return_value = ExecutionResult(
            ok=True, columns=["total_count"], rows=[{"total_count": 102}], truncated=False, error="", elapsed_ms=4
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "req-lead-open")
        count, meta = service.count_leads(state_code=0)
        self.assertEqual(count, 102)
        call_sql, call_params = executor.execute.call_args[0][:2]
        self.assertIn("COUNT_BIG([LeadId])", call_sql)
        self.assertIn("[StateCode] = ?", call_sql)
        self.assertEqual(call_params, [0])

    def test_14_lead_with_qualifying_opportunity(self):
        """14: «چند سرنخ دارای فرصت داریم؟» -> QualifyingOpportunityId IS NOT NULL without unverified join."""
        dec = self.router.classify("چند سرنخ دارای فرصت داریم؟")
        self.assertEqual(dec.route, QuestionRoute.LEAD_COUNT_SQL)
        params = dec.params or {}
        self.assertTrue(params.get("has_qualifying_opportunity"))

        executor = Mock()
        executor.execute.return_value = ExecutionResult(
            ok=True, columns=["total_count"], rows=[{"total_count": 69}], truncated=False, error="", elapsed_ms=4
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "req-lead-opp")
        count, meta = service.count_leads(has_qualifying_opportunity=True)
        self.assertEqual(count, 69)
        call_sql = executor.execute.call_args[0][0]
        self.assertIn("COUNT_BIG([LeadId])", call_sql)
        self.assertTrue("[QualifyingOpportunityId] IS NOT NULL" in call_sql or "NOT [QualifyingOpportunityId] IS NULL" in call_sql)

    def test_15_lead_list_routing_caps_and_ordering(self):
        """15: «آخرین سرنخ‌ها» routes to LEAD_LIST_SQL; list_leads caps limit <= 20 and sorts deterministically."""
        dec = self.router.classify("آخرین سرنخ‌ها")
        self.assertEqual(dec.route, QuestionRoute.LEAD_LIST_SQL)

        executor = Mock()
        executor.execute.return_value = ExecutionResult(
            ok=True, columns=["lead_id", "company_name", "created_on"], rows=[], truncated=False, error="", elapsed_ms=4
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "req-lead-list")
        rows, meta = service.list_leads(limit=50)
        call_sql = executor.execute.call_args[0][0]
        self.assertIn("SELECT TOP 20", call_sql)
        self.assertIn("ORDER BY [CreatedOn] DESC, [LeadId] DESC", call_sql)

    def test_16_lead_open_list_routing(self):
        """16: «سرنخ‌های باز» -> LEAD_LIST_SQL with state_code=0."""
        dec = self.router.classify("سرنخ‌های باز")
        self.assertEqual(dec.route, QuestionRoute.LEAD_LIST_SQL)
        params = dec.params or {}
        self.assertEqual(params.get("state_code"), 0)

    def test_17_lead_detail_by_guid(self):
        """17: get_lead_by_id validates GUID format; rejects invalid GUIDs without SQL."""
        executor = Mock()
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "req-lead-detail")

        # Invalid GUID -> rejected fail-closed, NO SQL query executed
        row, meta = service.get_lead_by_id("not-a-valid-guid")
        self.assertIsNone(row)
        self.assertFalse(meta.get("query_executed"))
        self.assertEqual(meta.get("reason"), "invalid_record_id")
        executor.execute.assert_not_called()

        # Valid GUID -> executes parameterized query
        valid_guid = "00000000-0000-0000-0000-000000000002"
        executor.execute.return_value = ExecutionResult(
            ok=True,
            columns=["lead_id", "company_name", "status_code"],
            rows=[{"lead_id": valid_guid, "company_name": "شرکت تستی", "status_code": 1}],
            truncated=False,
            error="",
            elapsed_ms=4,
        )
        row, meta = service.get_lead_by_id(valid_guid)
        self.assertIsNotNone(row)
        self.assertEqual(row["lead_id"], valid_guid)
        call_sql, call_params = executor.execute.call_args[0][:2]
        self.assertIn("WHERE [LeadId] = ?", call_sql)
        self.assertEqual(call_params, [valid_guid])


if __name__ == "__main__":
    unittest.main()
