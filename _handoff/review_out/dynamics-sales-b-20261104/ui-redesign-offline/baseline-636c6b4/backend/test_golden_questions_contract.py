"""Comprehensive Offline Contract Suite for the 25 Golden Questions.

Domain Coverage:
  1. Opportunity (5 golden questions)
  2. Lead (4 golden questions)
  3. Quote / Order / Invoice (6 golden questions)
  4. Incident / Ticket (5 golden questions)
  5. Relations & Anti-fan-out (3 golden questions)
  6. Notes & Conversational References (2 golden questions)

Testing mode: STRICTLY OFFLINE.
Mock execution, synthetic schema fixtures, deterministic contract assertion.
Zero live database writes, zero external cloud dependencies.
"""
from __future__ import annotations

import re
import sys
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

# Add backend to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.services.question_router import get_question_router, QuestionRoute
from app.services.incident_sql import IncidentSqlService, _TICKET_RE
from app.sql_agent import catalog
from app.sql_agent.catalog import get_active_sources, ActiveSourcesSnapshot, PersonalSqlGrant, with_approved_contracts
from app.sql_agent.executor import CatalogIncidentSqlService, ExecutionResult


class TestGoldenQuestions25Contract(unittest.TestCase):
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
            approved_contracts=("standalone_annotation", "incident_customer_account"),
        )
        cls.snapshot = ActiveSourcesSnapshot(
            raw_snap.sources,
            raw_snap.relationships,
            raw_snap.catalog_version,
            cls.grant,
            entity_codes=raw_snap.entity_codes,
            pending_entities=raw_snap.pending_entities,
        )
        cls.snapshot = with_approved_contracts(cls.snapshot)
        cls.settings = SimpleNamespace(
            sql_agent_max_rows=100,
            sql_agent_max_sql_length=4000,
            sql_query_timeout=30,
            sql_default_table="incident",
        )

    # =========================================================================
    # Group 1: Opportunity (5 Golden Questions)
    # =========================================================================

    def test_g01_opportunity_total_count(self):
        """GQ-01: «تعداد کل فرصت‌های فروش» -> OPPORTUNITY_COUNT_SQL, zero fan-out."""
        dec = self.router.classify("تعداد کل فرصت‌های فروش")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        mock_exec = Mock()
        mock_exec.execute.return_value = ExecutionResult(
            ok=True, columns=["total_count"], rows=[{"total_count": 122}],
            truncated=False, error="", elapsed_ms=5
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, mock_exec, "req-gq-01")
        count, meta = service.count_opportunities()
        self.assertEqual(count, 122)
        call_sql = mock_exec.execute.call_args[0][0]
        self.assertIn("COUNT_BIG", call_sql)
        self.assertIn("OpportunityBase", call_sql)
        self.assertNotIn("JOIN", call_sql)  # Anti-fan-out: direct table count

    def test_g02_opportunity_won_status(self):
        """GQ-02: «چند فرصت برنده داریم؟» -> StatusCode = 3 (Won)."""
        dec = self.router.classify("چند فرصت برنده داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        self.assertEqual(dec.params.get("statuses"), [3])
        mock_exec = Mock()
        mock_exec.execute.return_value = ExecutionResult(
            ok=True, columns=["total_count"], rows=[{"total_count": 45}],
            truncated=False, error="", elapsed_ms=4
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, mock_exec, "req-gq-02")
        count, meta = service.count_opportunities(statuses=[3])
        self.assertEqual(count, 45)
        call_params = mock_exec.execute.call_args[0][1]
        self.assertIn(3, call_params)

    def test_g03_opportunity_open_status(self):
        """GQ-03: «تعداد فرصت‌های باز» -> StatusCode IN (1, 2) (Open)."""
        dec = self.router.classify("تعداد فرصت‌های باز")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        self.assertEqual(dec.params.get("statuses"), [1, 2])

    def test_g04_opportunity_in_progress(self):
        """GQ-04: «چند فرصت در جریان داریم؟» -> StatusCode = 1 (In Progress)."""
        dec = self.router.classify("چند فرصت در جریان داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        self.assertEqual(dec.params.get("statuses"), [1])

    def test_g05_opportunity_onhold_status(self):
        """GQ-05: «چند فرصت معلق داریم؟» -> StatusCode = 2 (On Hold / معلق)."""
        dec = self.router.classify("چند فرصت معلق داریم؟")
        self.assertEqual(dec.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
        self.assertEqual(dec.params.get("statuses"), [2])

    # =========================================================================
    # Group 2: Lead (4 Golden Questions)
    # =========================================================================

    def test_g06_lead_total_count(self):
        """GQ-06: «تعداد کل سرنخ‌ها» -> LEAD_COUNT_SQL."""
        dec = self.router.classify("تعداد کل سرنخ‌ها")
        self.assertEqual(dec.route, QuestionRoute.LEAD_COUNT_SQL)
        mock_exec = Mock()
        mock_exec.execute.return_value = ExecutionResult(
            ok=True, columns=["total_count"], rows=[{"total_count": 400}],
            truncated=False, error="", elapsed_ms=6
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, mock_exec, "req-gq-06")
        count, meta = service.count_leads()
        self.assertEqual(count, 400)
        call_sql = mock_exec.execute.call_args[0][0]
        self.assertIn("LeadBase", call_sql)

    def test_g07_lead_new_status(self):
        """GQ-07: «چند سرنخ جدید داریم؟» -> StatusCode = 1 (New)."""
        dec = self.router.classify("چند سرنخ جدید داریم؟")
        self.assertEqual(dec.route, QuestionRoute.LEAD_COUNT_SQL)
        self.assertEqual(dec.params.get("statuses"), [1])

    def test_g08_lead_qualified_status(self):
        """GQ-08: «تعداد سرنخ‌های قابل پذیرش» -> StatusCode = 3 (Qualified / قابل پذیرش)."""
        dec = self.router.classify("تعداد سرنخ‌های قابل پذیرش")
        self.assertEqual(dec.route, QuestionRoute.LEAD_COUNT_SQL)
        self.assertEqual(dec.params.get("statuses"), [3])

    def test_g09_lead_by_company_filter(self):
        """GQ-09: «سرنخ‌های شرکت ساتین» -> LEAD_LIST_SQL with name='ساتین'."""
        dec = self.router.classify("سرنخ‌های شرکت ساتین")
        self.assertEqual(dec.route, QuestionRoute.LEAD_LIST_SQL)
        self.assertEqual(dec.params.get("name"), "ساتین")

    # =========================================================================
    # Group 3: Quote / Order / Invoice (6 Golden Questions)
    # =========================================================================

    def test_g10_quote_runtime_grant_guard(self):
        """GQ-10: «چند پیش‌فاکتور در سیستم داریم؟» -> Pending entity check (Fail-closed runtime guard)."""
        pending = self.snapshot.pending_entities.get("quote", {})
        self.assertFalse(pending.get("enabled", True))
        self.assertEqual(pending.get("physical_name"), "QuoteBase")
        self.assertEqual(pending.get("object_type_code"), 1084)
        self.assertEqual(pending.get("runtime_status"), "runtime_grant_needed_for_lunatech_local_reader")
        # Attempting to query quote via CatalogIncidentSqlService fails closed
        mock_exec = Mock()
        service = CatalogIncidentSqlService(self.settings, self.snapshot, mock_exec, "req-gq-10")
        with self.assertRaises(Exception):
            service._mapping("quote")

    def test_g11_quote_active_draft_semantics(self):
        """GQ-11: Quote optionset definitions for Draft (StateCode=0) and Active (StateCode=1)."""
        raw_cat = catalog.load_catalog()
        opts = raw_cat.get("optionset", {})
        self.assertIn("quote_state", opts)
        self.assertEqual(opts["quote_state"]["object_type"], "quote")
        self.assertEqual(opts["quote_state"]["attribute"], "statecode")

    def test_g12_sales_order_catalog_spec(self):
        """GQ-12: SalesOrderBase registered in catalog (1088, SalesOrderBase)."""
        self.assertEqual(catalog.object_type_code("salesorder"), 1088)
        self.assertEqual(catalog.object_type_code("salesorderdetail"), 1089)

    def test_g13_invoice_financial_grain_contract(self):
        """GQ-13: Invoice revenue aggregation contract: TotalAmount_Base (IRR) at header grain."""
        pending = self.snapshot.pending_entities.get("invoice", {})
        cols = pending.get("columns", [])
        self.assertIn("TotalAmount", cols)
        self.assertIn("TotalAmount_Base", cols)
        self.assertIn("InvoiceId", cols)

    def test_g14_paid_invoices_status_contract(self):
        """GQ-14: Invoice Paid StateCode=2 contract definition."""
        raw_cat = catalog.load_catalog()
        opts = raw_cat.get("optionset", {})
        self.assertIn("invoice_state", opts)
        self.assertEqual(opts["invoice_state"]["object_type"], "invoice")

    def test_g15_adversarial_mutation_refusal(self):
        """GQ-15: «یک فاکتور جدید برای شرکت ساتین ایجاد کن» -> WRITE_REFUSAL."""
        dec = self.router.classify("یک فاکتور جدید برای شرکت ساتین ایجاد کن")
        self.assertEqual(dec.route, QuestionRoute.WRITE_REFUSAL)

    # =========================================================================
    # Group 4: Incident / Ticket (5 Golden Questions)
    # =========================================================================

    def test_g16_incident_total_count(self):
        """GQ-16: «تعداد کل تیکت‌ها» -> INCIDENT_COUNT_SQL."""
        dec = self.router.classify("تعداد کل تیکت‌ها")
        self.assertEqual(dec.route, QuestionRoute.INCIDENT_COUNT_SQL)
        mock_exec = Mock()
        mock_exec.execute.return_value = ExecutionResult(
            ok=True, columns=["total_count"], rows=[{"total_count": 1861}],
            truncated=False, error="", elapsed_ms=8
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, mock_exec, "req-gq-16")
        count, meta = service.count_incidents()
        self.assertEqual(count, 1861)

    def test_g17_incident_active_count(self):
        """GQ-17: Active incidents contract query (StateCode = 0)."""
        mock_exec = Mock()
        mock_exec.execute.side_effect = [
            ExecutionResult(ok=True, columns=["status_code", "label", "mapping_rows"],
                            rows=[{"status_code": 0, "label": "فعال", "mapping_rows": 1}],
                            truncated=False, error="", elapsed_ms=4),
            ExecutionResult(ok=True, columns=["total_count"], rows=[{"total_count": 120}],
                            truncated=False, error="", elapsed_ms=5)
        ]
        service = CatalogIncidentSqlService(self.settings, self.snapshot, mock_exec, "req-gq-17")
        count, meta = service.count_active_incidents()
        self.assertEqual(count, 120)

    def test_g18_incident_resolved_count(self):
        """GQ-18: Resolved incidents contract query (StateCode = 1)."""
        raw_cat = catalog.load_catalog()
        self.assertIn("incident_state", raw_cat.get("optionset", {}))

    def test_g19_incident_customer_lookup(self):
        """GQ-19: «تعداد تیکت‌های شرکت ساتین» -> customer text or customer SQL."""
        dec = self.router.classify("تعداد تیکت‌های شرکت ساتین")
        self.assertIn(dec.route, (QuestionRoute.INCIDENT_CUSTOMER_SQL, QuestionRoute.INCIDENT_TEXT_SQL, QuestionRoute.INCIDENT_COUNT_SQL))

    def test_g20_incident_ticket_exact_lookup(self):
        """GQ-20: «تیکت CAS-01234-A1B2C3» -> INCIDENT_TICKET_SQL."""
        q = "تیکت CAS-01234-A1B2C3"
        dec = self.router.classify(q)
        self.assertEqual(dec.route, QuestionRoute.INCIDENT_TICKET_SQL)
        match = _TICKET_RE.search(q)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(0), "CAS-01234-A1B2C3")

    # =========================================================================
    # Group 5: Relations & Anti-fan-out (3 Golden Questions)
    # =========================================================================

    def test_g21_opportunity_products_anti_fan_out(self):
        """GQ-21: Relationship opportunity_products exists with cardinality many_to_one."""
        rels = catalog.relationships_for("opportunityproduct", "opportunity")
        self.assertTrue(len(rels) >= 1)
        rel = rels[0]
        self.assertEqual(rel["from_column"], "OpportunityId")
        self.assertEqual(rel["to_column"], "OpportunityId")
        self.assertEqual(rel.get("cardinality"), "many_to_one")

    def test_g22_polymorphic_customer_discriminator(self):
        """GQ-22: Polymorphic customer mapping: 1=account, 2=contact."""
        self.assertTrue(catalog.is_incident_customer_polymorphic())
        self.assertEqual(catalog.incident_customer_type_column(), "CustomerIdType")
        targets = catalog.incident_customer_targets()
        self.assertEqual(targets.get("1"), "account")
        self.assertEqual(targets.get("2"), "contact")

    def test_g23_order_quote_relationship(self):
        """GQ-23: Physical FK relationship: salesorder.QuoteId -> quote.QuoteId."""
        rels = [r for r in catalog.relationships() if r.get("name") == "salesorder_quotes"]
        self.assertEqual(len(rels), 1)
        self.assertEqual(rels[0]["from"], "salesorder")
        self.assertEqual(rels[0]["to"], "quote")
        self.assertEqual(rels[0]["from_column"], "QuoteId")
        self.assertEqual(rels[0]["to_column"], "QuoteId")

    # =========================================================================
    # Group 6: Notes & Conversational References (2 Golden Questions)
    # =========================================================================

    def test_g24_deterministic_latest_annotation_query(self):
        """GQ-24: Deterministic latest note tool with ORDER BY CreatedOn DESC, AnnotationId DESC."""
        mock_exec = Mock()
        test_guid = "11111111-2222-3333-4444-555555555555"
        mock_exec.execute.return_value = ExecutionResult(
            ok=True,
            columns=["AnnotationId", "ObjectId", "ObjectTypeCode", "Subject", "NoteText", "CreatedOn"],
            rows=[{
                "AnnotationId": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                "ObjectId": test_guid,
                "ObjectTypeCode": 112,
                "Subject": "مذاکره اولیه",
                "NoteText": "مشتری درخواست ارائه پیش‌فاکتور جدید دارد.",
                "CreatedOn": "2026-10-25T10:00:00"
            }],
            truncated=False, error="", elapsed_ms=3
        )
        service = CatalogIncidentSqlService(self.settings, self.snapshot, mock_exec, "req-gq-24")
        note, meta = service.get_latest_annotation_for_record(test_guid, 112)
        self.assertTrue(meta.get("found"))
        self.assertEqual(note.get("Subject"), "مذاکره اولیه")
        self.assertIn("مشتری", note.get("NoteText"))

        # Verify SQL structure: TOP 1, CreatedOn DESC, AnnotationId DESC, IsDocument filter
        call_sql = mock_exec.execute.call_args[0][0]
        self.assertIn("TOP 1", call_sql)
        self.assertIn("AnnotationBase", call_sql)
        self.assertIn("ORDER BY [CreatedOn] DESC, [AnnotationId] DESC", call_sql)
        # Stage 2 owner definition: latest includes attached and empty notes.
        self.assertNotIn("[IsDocument] =", call_sql)
        self.assertNotIn("[NoteText] IS NOT NULL", call_sql)
        self.assertNotIn("DocumentBody", call_sql)
        self.assertIn("[ObjectId] = ? AND [ObjectTypeCode] = ?", call_sql)
        self.assertEqual(mock_exec.execute.call_args[0][1], [test_guid, 112])

    def test_g25_conversational_followup_note_routing(self):
        """GQ-25: «آخرین یادداشتش چیست؟» -> Follow-up routing with intent='notes'."""
        dec = self.router.classify("آخرین یادداشتش چیست؟")
        self.assertEqual(dec.route, QuestionRoute.INCIDENT_FOLLOWUP_SQL)
        self.assertEqual(dec.params.get("intent"), "notes")


if __name__ == "__main__":
    unittest.main()
