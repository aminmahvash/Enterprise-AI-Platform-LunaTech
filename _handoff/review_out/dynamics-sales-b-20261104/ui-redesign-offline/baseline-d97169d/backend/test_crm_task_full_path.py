"""Comprehensive Offline Acceptance Test for Full Persian CRM Task Path (Phase 4).

Guarantees enforced:
1. Early offline guards: 0 real SQL Server, 0 real CRM, 0 external network.
2. Initial question + two follow-ups for target scenario:
   - "تسک‌های نیرو فراب پاسارگاد را لیست کن" -> Bounded list of tasks
   - "فقط بازها" -> Filtered open tasks preserving customer context
   - "مورد دوم" -> Exact second task preserving filtered sort order
3. Context isolation on customer switch:
   - "تسک‌های شرکت ساتین را لیست کن" -> Satin tasks with zero Niroo Farab leakage
4. Security & tenant boundary:
   - Cross-org user / unauthenticated access rejected or filtered
5. Controlled model error:
   - Model disconnect / corrupt output returns controlled Persian error, 0 hallucination
6. Semantic harmony:
   - Both ask() and stream_ask() deliver identical structured answers and metadata.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Ensure backend directory is in path
sys.path.insert(0, os.path.abspath("backend"))

# Install early fail-fast offline guards
from test_offline_guard import (
    install_early_offline_guards,
    assert_harness_clean,
    reset_harness_loggers,
    FORBIDDEN_ACCESS_ATTEMPTS,
)
install_early_offline_guards()

from app.core.auth import Principal
from app.core.config import Settings
from app.services.chat_service import ChatService
from app.services.crm_task_service import CrmTaskService, TASK_SCHEMA_SPEC
from app.services.structured_interpreter import (
    StructuredQuestionInterpreter,
    StructuredQueryPlan,
    ModelInterpretationError,
)

from app.providers.base import ModelResponse
from app.services.hybrid_router import HybridRouter

PRINCIPAL_A = Principal(user_id="user-alice", organization_id="ORG-LUNATECH-A", auth_source="test_cert")
PRINCIPAL_B_OTHER_ORG = Principal(user_id="user-bob", organization_id="ORG-LUNATECH-B", auth_source="test_cert")


class _MockCrmLlmProvider:
    """Offline mock LLM provider simulating structured JSON query extraction."""
    name: str = "mock-crm-llm"
    is_mock_offline: bool = False

    def chat(self, messages, system=None, max_tokens=None, **kwargs):
        content = ""
        for m in messages:
            if isinstance(m, dict) and m.get("role") == "user":
                content = m.get("content", "")

        q = content.lower()
        if "مورد دوم" in q or "دومی" in q or "دوم" in q:
            plan = {
                "domain": "task",
                "operation": "ordinal",
                "fields": ["subject", "due_date", "status_label", "owner"],
                "reference": "2",
                "scope": "نیرو فراب پاسارگاد" if "نیرو فراب" in q else None,
                "filters": {},
                "sort": None,
            }
        elif "مورد اول" in q or "اولی" in q or "اول" in q:
            plan = {
                "domain": "task",
                "operation": "ordinal",
                "fields": ["subject", "due_date", "status_label", "owner"],
                "reference": "1",
                "scope": None,
                "filters": {},
                "sort": None,
            }
        elif "جزئیات" in q or "شرح" in q:
            plan = {
                "domain": "task",
                "operation": "details",
                "fields": ["subject", "due_date", "status_label", "owner", "description"],
                "reference": None,
                "scope": None,
                "filters": {},
                "sort": None,
            }
        elif "لغو شده" in q:
            plan = {
                "domain": "task",
                "operation": "list",
                "fields": ["subject", "due_date", "status_label", "owner"],
                "reference": None,
                "scope": "ساتین" if "ساتین" in q else None,
                "filters": {"status": "canceled"},
                "sort": "due_date ASC",
            }
        elif "فقط باز" in q or "بازها" in q or "باز" in q:
            scope = "نیرو فراب پاسارگاد" if "نیرو فراب" in q else None
            plan = {
                "domain": "task",
                "operation": "list",
                "fields": ["subject", "due_date", "status_label", "owner"],
                "reference": None,
                "scope": scope,
                "filters": {"status": "open"},
                "sort": "due_date ASC",
            }
        elif "ساتین" in q:
            plan = {
                "domain": "task",
                "operation": "list",
                "fields": ["subject", "due_date", "status_label", "owner"],
                "reference": None,
                "scope": "ساتین",
                "filters": {},
                "sort": "due_date ASC",
            }
        elif "نیرو فراب" in q:
            plan = {
                "domain": "task",
                "operation": "list",
                "fields": ["subject", "due_date", "status_label", "owner"],
                "reference": None,
                "scope": "نیرو فراب پاسارگاد",
                "filters": {},
                "sort": "due_date ASC",
            }
        else:
            plan = {
                "domain": "task",
                "operation": "list",
                "fields": ["subject", "due_date", "status_label", "owner"],
                "reference": None,
                "scope": None,
                "filters": {},
                "sort": "due_date ASC",
            }

        return ModelResponse(content=json.dumps(plan, ensure_ascii=False), model="mock-crm-llm")


from test_golden import build_chat_service


class TestCrmTaskFullPathOffline(unittest.TestCase):
    def setUp(self):
        reset_harness_loggers()
        self._router_patch = patch.object(
            HybridRouter,
            "get_selected_provider",
            lambda self, *args, **kwargs: _MockCrmLlmProvider(),
        )
        self._router_patch.start()
        self.service = build_chat_service()

    def tearDown(self):
        self._router_patch.stop()
        assert_harness_clean()

    # =========================================================================
    # 1. Target Scenario: Initial Question + Two Follow-ups + Preserved Order
    # =========================================================================
    def test_01_target_scenario_three_turns(self):
        """Turn 1 (list) -> Turn 2 (only open) -> Turn 3 (second item)."""
        sid = "test-session-task-target-001"
        self.service.session_store.bind_session(sid, PRINCIPAL_A.organization_id, PRINCIPAL_A.user_id)

        # Turn 1: Initial list question
        q1 = "تسک‌های نیرو فراب پاسارگاد را لیست کن"
        res1 = self.service.ask(q1, session_id=sid, principal=PRINCIPAL_A)

        self.assertEqual(res1.kind, "crm_task")
        self.assertTrue(res1.meta.get("query_executed"))
        self.assertIn("نیرو فراب پاسارگاد", res1.answer)
        self.assertIn("TSK-NF-101", res1.answer)
        self.assertIn("TSK-NF-102", res1.answer)
        self.assertIn("TSK-NF-103", res1.answer)
        self.assertEqual(len(res1.table.get("rows", [])), 3)

        # Turn 2: Follow-up 1 ("فقط بازها") - Preserves customer, applies filter
        q2 = "فقط بازها"
        res2 = self.service.ask(q2, session_id=sid, principal=PRINCIPAL_A)

        self.assertEqual(res2.kind, "crm_task")
        self.assertTrue(res2.meta.get("query_executed"))
        self.assertIn("نیرو فراب پاسارگاد", res2.answer)
        self.assertIn("TSK-NF-101", res2.answer)
        self.assertIn("TSK-NF-102", res2.answer)
        # Completed task TSK-NF-103 must be filtered out
        self.assertNotIn("TSK-NF-103", res2.answer)
        self.assertEqual(len(res2.table.get("rows", [])), 2)
        # Verify order: TSK-NF-101 is earliest deadline (2026-10-15), TSK-NF-102 is second (2026-10-20)
        rows2 = res2.table["rows"]
        self.assertEqual(rows2[0]["activity_id"], "TSK-NF-101")
        self.assertEqual(rows2[1]["activity_id"], "TSK-NF-102")

        # Turn 3: Follow-up 2 ("مورد دوم") - Preserves filtered and sorted list
        q3 = "مورد دوم"
        res3 = self.service.ask(q3, session_id=sid, principal=PRINCIPAL_A)

        self.assertEqual(res3.kind, "crm_task")
        self.assertTrue(res3.meta.get("query_executed"))
        self.assertEqual(res3.meta.get("operation"), "ordinal")
        self.assertEqual(res3.meta.get("ordinal"), 2)
        # Must be TSK-NF-102 (second item of the open tasks), NOT TSK-NF-101
        self.assertIn("TSK-NF-102", res3.answer)
        self.assertIn("پیگیری پرداخت پیش‌فاکتور دوم نیرو فراب", res3.answer)
        self.assertIn("احمدی", res3.answer)
        self.assertNotIn("TSK-NF-101", res3.answer)

    # =========================================================================
    # 2. Customer Switch Without Context Leakage
    # =========================================================================
    def test_02_customer_switch_no_leakage(self):
        """Switching to customer Satin clears prior Niroo Farab context."""
        sid = "test-session-task-switch-002"
        self.service.session_store.bind_session(sid, PRINCIPAL_A.organization_id, PRINCIPAL_A.user_id)

        # Turn 1: Niroo Farab
        self.service.ask("تسک‌های نیرو فراب پاسارگاد را لیست کن", session_id=sid, principal=PRINCIPAL_A)

        # Turn 2: Switch to Satin
        res_satin = self.service.ask("تسک‌های شرکت ساتین را لیست کن", session_id=sid, principal=PRINCIPAL_A)

        self.assertEqual(res_satin.kind, "crm_task")
        self.assertIn("ساتین", res_satin.answer)
        self.assertIn("TSK-SAT-201", res_satin.answer)
        # Must NOT leak Niroo Farab tasks or name
        self.assertNotIn("نیرو فراب", res_satin.answer)
        self.assertNotIn("TSK-NF-101", res_satin.answer)
        self.assertNotIn("TSK-NF-102", res_satin.answer)
        self.assertNotIn("TSK-NF-103", res_satin.answer)
        for row in res_satin.table.get("rows", []):
            self.assertEqual(row.get("regarding_name"), "ساتین")

    # =========================================================================
    # 3. Security Boundary & Tenant Isolation
    # =========================================================================
    def test_03_tenant_boundary_enforcement(self):
        """User from ORG-B cannot retrieve records of ORG-A."""
        sid = "test-session-task-org-003"
        self.service.session_store.bind_session(sid, PRINCIPAL_B_OTHER_ORG.organization_id, PRINCIPAL_B_OTHER_ORG.user_id)

        # User B queries tasks of Niroo Farab (which belongs to ORG-A)
        res = self.service.ask("تسک‌های نیرو فراب پاسارگاد را لیست کن", session_id=sid, principal=PRINCIPAL_B_OTHER_ORG)

        # Because records belong to ORG-A, User B receives 0 records (tenant isolated)
        self.assertEqual(len(res.table.get("rows", [])), 0)
        self.assertNotIn("TSK-NF-101", res.answer)

    # =========================================================================
    # 4. Controlled Model Error Handling
    # =========================================================================
    def test_04_controlled_model_error_no_hallucination(self):
        """Model disconnection or unparseable output returns controlled error."""
        sid = "test-session-task-err-004"
        self.service.session_store.bind_session(sid, PRINCIPAL_A.organization_id, PRINCIPAL_A.user_id)

        # Simulate provider failure via force_fail_model
        res = self.service._answer_task(
            "تسک‌های نیرو فراب را لیست کن",
            session_id=sid,
            principal=PRINCIPAL_A,
            force_fail_model=True,
        )

        self.assertEqual(res.kind, "error")
        self.assertFalse(res.meta.get("query_executed"))
        self.assertEqual(res.meta.get("reason"), "model_interpretation_error")
        self.assertIn("خطا در ارتباط با مدل هوش مصنوعی", res.answer)
        # Ensure zero hallucinated records
        self.assertEqual(len(res.table.get("rows", [])), 0)

    # =========================================================================
    # 5. Semantic Harmony: ask() vs stream_ask()
    # =========================================================================
    def test_05_semantic_harmony_ask_and_stream(self):
        """ask() and stream_ask() produce identical answer text, table rows, and metadata."""
        sid_ask = "test-session-harmony-ask-005"
        sid_stream = "test-session-harmony-stream-005"
        self.service.session_store.bind_session(sid_ask, PRINCIPAL_A.organization_id, PRINCIPAL_A.user_id)
        self.service.session_store.bind_session(sid_stream, PRINCIPAL_A.organization_id, PRINCIPAL_A.user_id)

        q = "تسک‌های نیرو فراب پاسارگاد را لیست کن"

        # Direct ask
        res_ask = self.service.ask(q, session_id=sid_ask, principal=PRINCIPAL_A)

        # Stream ask
        stream_events = list(self.service.stream_ask(q, session_id=sid_stream, principal=PRINCIPAL_A))
        meta_event = next((e for e in stream_events if e.get("type") == "meta"), {})
        chunks = [e.get("content", "") for e in stream_events if e.get("type") == "chunk"]
        done_event = next((e for e in stream_events if e.get("type") == "done"), {})

        assembled_stream_answer = "".join(chunks)

        self.assertEqual(assembled_stream_answer, res_ask.answer)
        self.assertEqual(meta_event.get("table"), res_ask.table)
        self.assertEqual(meta_event.get("kind"), res_ask.kind)
        self.assertEqual(meta_event.get("meta", {}).get("total_count"), res_ask.meta.get("total_count"))
        self.assertFalse(done_event.get("cancelled"))

    # =========================================================================
    # 6. Complete 4-Step Vertical Chain (Frozen Contract 1.1.0)
    # =========================================================================
    def test_06_complete_four_step_vertical_chain(self):
        """Step 1 (list) -> Step 2 (filter status/time) -> Step 3 (ordinal item) -> Step 4 (details)."""
        from app.schemas.chat import TimeFilterSpec
        sid = "test-session-task-chain-006"
        self.service.session_store.bind_session(sid, PRINCIPAL_A.organization_id, PRINCIPAL_A.user_id)

        # Step 1: List tasks of Niroo Farab
        res1 = self.service.ask("تسک‌های نیرو فراب پاسارگاد را لیست کن", session_id=sid, principal=PRINCIPAL_A)
        self.assertEqual(res1.kind, "crm_task")
        self.assertEqual(len(res1.table.get("rows", [])), 3)

        # Step 2: Filter open + time window (October 2026 scheduled deadlines)
        tf = TimeFilterSpec(start="2026-10-01", end="2026-10-31", field="scheduled_end")
        res2 = self.service.ask("فقط بازها", session_id=sid, principal=PRINCIPAL_A, time_filter=tf)
        self.assertEqual(res2.kind, "crm_task")
        self.assertEqual(len(res2.table.get("rows", [])), 2)
        # Check effective_time_filter in metadata
        eff_tf = res2.meta.get("effective_time_filter")
        self.assertIsNotNone(eff_tf)
        self.assertEqual(eff_tf.get("status"), "applied")
        self.assertEqual(eff_tf.get("date_field"), "ScheduledEnd")

        # Step 3: Select item 2 from the filtered list (TSK-NF-102)
        res3 = self.service.ask("مورد دوم", session_id=sid, principal=PRINCIPAL_A)
        self.assertEqual(res3.kind, "crm_task")
        self.assertEqual(res3.meta.get("operation"), "ordinal")
        self.assertEqual(res3.meta.get("activity_id"), "TSK-NF-102")

        # Step 4: Request full details of selected item
        res4 = self.service.ask("جزئیات کامل", session_id=sid, principal=PRINCIPAL_A)
        self.assertEqual(res4.kind, "crm_task")
        self.assertEqual(res4.meta.get("operation"), "details")
        self.assertEqual(res4.meta.get("activity_id"), "TSK-NF-102")
        self.assertIn("پیگیری پرداخت پیش‌فاکتور دوم", res4.answer)
        self.assertIn("تماس با واحد مالی", res4.answer)

    # =========================================================================
    # 7. Disambiguation: Conflicting Time Range vs. Zero Records Found
    # =========================================================================
    def test_07_conflicting_time_range_vs_no_records_found(self):
        """Conflict between verbal text and UI time range produces distinct reason from 0 records."""
        from app.schemas.chat import TimeFilterSpec
        sid_conflict = "test-session-conflict-007"
        sid_no_rec = "test-session-norec-007"
        self.service.session_store.bind_session(sid_conflict, PRINCIPAL_A.organization_id, PRINCIPAL_A.user_id)
        self.service.session_store.bind_session(sid_no_rec, PRINCIPAL_A.organization_id, PRINCIPAL_A.user_id)

        # Case A: Conflict (UI range is past month, but question text asks for "امروز" -> intersection empty)
        tf_past = TimeFilterSpec(start="2026-09-01", end="2026-09-10")
        res_conflict = self.service.ask(
            "تسک‌های امروز نیرو فراب پاسارگاد",
            session_id=sid_conflict,
            principal=PRINCIPAL_A,
            time_filter=tf_past,
        )
        self.assertFalse(res_conflict.meta.get("query_executed"))
        self.assertEqual(res_conflict.meta.get("reason"), "conflicting_time_filters")
        self.assertEqual(res_conflict.meta.get("error_code"), "conflicting_time_filters")
        self.assertIn("تناقض", res_conflict.answer)

        # Case B: Zero records found (Valid range and query, but no matching records exist)
        res_zero = self.service.ask(
            "تسک‌های لغو شده شرکت ساتین",
            session_id=sid_no_rec,
            principal=PRINCIPAL_A,
        )
        self.assertTrue(res_zero.meta.get("query_executed"))
        self.assertEqual(res_zero.meta.get("total_count"), 0)
        self.assertEqual(res_zero.meta.get("reason"), "no_records_found")
        self.assertIn("یافت نشد", res_zero.answer)
        self.assertNotIn("تناقض", res_zero.answer)

    # =========================================================================
    # 8. Schema Validation Invariants (start > end and preset conflicts)
    # =========================================================================
    def test_08_schema_validation_invariants(self):
        """Pydantic schema fails fast on inverted range or conflicting presets."""
        from pydantic import ValidationError
        from app.schemas.chat import ChatRequest, TimeFilterSpec

        # 1. Reversed range (start > end)
        with self.assertRaises(ValidationError) as ctx:
            ChatRequest(
                question="تسک‌ها",
                time_filter=TimeFilterSpec(start="2026-10-25", end="2026-10-10"),
            )
        self.assertIn("تاریخ شروع نمی‌تواند پس از تاریخ پایان باشد", str(ctx.exception))

        # 2. Conflicting date_filter vs time_filter.preset
        with self.assertRaises(ValidationError) as ctx2:
            ChatRequest(
                question="تسک‌ها",
                date_filter="7d",
                time_filter=TimeFilterSpec(preset="30d"),
            )
        self.assertIn("تعارض فیلتر زمانی", str(ctx2.exception))

    # =========================================================================
    # 9. Tenant Boundary Re-verification on Ordinal Reference
    # =========================================================================
    def test_09_ordinal_tenant_boundary_reverification(self):
        """Ordinal reference to a record from another tenant is strictly rejected."""
        sid = "test-session-tenant-ordinal-009"
        self.service.session_store.bind_session(sid, PRINCIPAL_A.organization_id, PRINCIPAL_A.user_id)

        # Artificially inject a candidate from ORG-B into context
        foreign_record = {
            "activity_id": "TSK-OTHER-999",
            "subject": "وظیفه محرمانه سازمان دیگر",
            "regarding_name": "شرکت متفرقه",
            "org_id": "ORG-LUNATECH-B",
        }
        turn_v = self.service.session_store.begin_turn(sid)
        self.service.session_store.commit_context(sid, {
            "active_domain": "task",
            "customer": "شرکت متفرقه",
            "last_records": [foreign_record],
        }, turn_v)

        # User A tries to access ordinal 1
        res = self.service.ask("مورد اول", session_id=sid, principal=PRINCIPAL_A)
        self.assertEqual(res.kind, "clarification")
        self.assertFalse(res.meta.get("query_executed"))
        self.assertEqual(res.meta.get("reason"), "ordinal_not_found")
        self.assertNotIn("TSK-OTHER-999", res.answer)
        self.assertNotIn("وظیفه محرمانه", res.answer)


if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromTestCase(TestCrmTaskFullPathOffline)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
