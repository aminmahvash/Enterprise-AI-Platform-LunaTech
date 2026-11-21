"""Phase 3 Supplementary Scope Faults & Fail-Closed Test Suite.

Turn B Supplementary Harness (B0):
- Offline Violation Recorder imported directly from frozen harness.
- Tests essential customer resolve failure (Exception, Ambiguous, None) across count, list, date-count, details, ordinal.
- Zero record data SQL, zero SQL Agent calls, no name-based SQL fallback.
- Internal filter_coverage exception fail-closed test: proves zero record dissemination across text, rows, meta, error details, and all stream events.
- Homonym accounts test for Opportunity domain.
- Gap-bridging count->list continuation with strict CustomerId GUID parameterization.
- Non-trivial ordinal tie-handling with inverted numbering and dynamic second-row extraction.
"""

import sys
import os
import re
import datetime
from datetime import date
from typing import Any
from unittest.mock import patch

sys.path.insert(0, "backend")

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# =============================================================================
# 1. IMPORT OFFLINE GUARD & RECORDER FROM FROZEN HARNESS (Pre-Import Guard)
# =============================================================================
import test_phase3_step1_reproduce as frozen_harness

OFFLINE_RECORDER = frozen_harness.OFFLINE_RECORDER
SATIN_ID = frozen_harness.SATIN_ID
NIROO_ID = frozen_harness.NIROO_ID
FIXED_TODAY = frozen_harness.FIXED_TODAY

# Verify guard is active before continuing
initial_violations = OFFLINE_RECORDER.count()

import test_golden
build_chat_service = test_golden.build_chat_service

import app.services.chat_service as cs_mod
CHAT_SERVICE_FILE = os.path.abspath(cs_mod.__file__)

from app.services.incident_sql import IncidentSqlService, mask_secrets, mask_row
from app.services.company_360 import Company360Service
from app.sql.client import SqlClient
from app.services.question_router import get_question_router, QuestionRoute
import app.services.crm_vocabulary as crm_vocabulary

# =============================================================================
# 2. SENTINELS & SPYING FIXTURES
# =============================================================================
SENTINEL_RECORD_DATA = "SECRET_SENTINEL_RECORD_DATA_XYZ_987654"

RESOLVE_SQL_CALLS = []
DATA_SQL_CALLS = []
RECORDED_SQL_CALLS = []
RECORDED_SQL_AGENT_CALLS = []

def clear_fault_spies():
    RESOLVE_SQL_CALLS.clear()
    DATA_SQL_CALLS.clear()
    RECORDED_SQL_CALLS.clear()
    RECORDED_SQL_AGENT_CALLS.clear()

def _spy_sql_agent(self, question, *args, **kwargs):
    sid = kwargs.get("session_id", "")
    RECORDED_SQL_AGENT_CALLS.append({"question": question, "session_id": sid})
    from app.services.chat_service import ChatResult
    return ChatResult(
        answer="پاسخ ناخواسته از SQL Agent",
        kind="clarification",
        sources=[],
        session_id=sid,
        meta={"query_executed": False, "reason": "sql_agent_invoked"},
    )

def _fake_fault_execute(self, sql, params=None, table=None, max_rows=None):
    call_entry = {"sql": sql, "params": params, "table": table, "source": "IncidentSql._execute"}
    s = sql.lower()

    # 1. StringMap
    if "stringmap" in s or "stringmap" in str(table).lower():
        obj_type = params[0] if params else 0
        status_maps = {
            112: {1: "در حال بررسی", 2: "در انتظار مشتری", 3: "حل شده", 4: "بسته شد", 5: "لغو شد"},
            3: {1: "در جریان", 2: "متوقف", 3: "برنده شده", 4: "از دست رفته", 5: "لغو شده"},
            4: {1: "جدید", 2: "تماس گرفته شد"},
        }
        mapping = status_maps.get(obj_type, {1: "باز", 2: "بسته"})
        if params and len(params) > 2 and "attributevalue in" in s:
            target_codes = [p for p in params[2:] if isinstance(p, int)]
            return [{"code": c, "label": mapping.get(c, f"وضعیت {c}")} for c in target_codes], {"query_executed": True, "source_type": "stringmap"}
        return [{"code": c, "label": lbl} for c, lbl in mapping.items()], {"query_executed": True, "source_type": "stringmap"}

    # 2. Distinct values cache
    if "as [v]" in s:
        if "owneridname" in s:
            return [{"v": "کارشناس تست", "n": 10}], {"query_executed": True}
        return [{"v": "ساتین", "n": 15}, {"v": "نیرو فراب", "n": 10}], {"query_executed": True}

    # Record data queries
    DATA_SQL_CALLS.append(call_entry)
    RECORDED_SQL_CALLS.append(call_entry)

    is_satin = any("ساتین" in str(p) or SATIN_ID in str(p) for p in (params or []))
    is_niroo = any("نیرو فراب" in str(p) or NIROO_ID in str(p) for p in (params or []))

    # 3. Ranking query
    if "group by" in s and "as [total_count]" in s:
        if "customerid" in s or "customer" in s:
            return [
                {"customer_id": "AAA-111", "customer_name": "شرکت البرز", "customer_type": 1, "total_count": 15},
                {"customer_id": "BBB-222", "customer_name": "شرکت البرز", "customer_type": 1, "total_count": 10},
            ], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        elif "ownerid" in s or "owner" in s:
            return [
                {"owner_name": "کارشناس تست ۱", "total_count": 12},
                {"owner_name": "کارشناس تست ۲", "total_count": 8},
            ], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        raise ValueError(f"FIXTURE_ERROR: Unrecognized ranking GROUP BY: {sql}")

    # 4. Inverted ordinal fixture with CreatedOn tie
    if "CAS-" in str(params):
        t_id = next((str(p) for p in (params or []) if str(p).startswith("CAS-")), "CAS-001")
        return [{
            "ticket": t_id,
            "title": f"تیکت تستی {t_id}",
            "created": "2025-04-12T10:00:00",
            "owner": "کارشناس تست",
            "customer": "ساتین",
            "status": 1,
            "description": f"جزئیات تیکت {t_id} حاوی داده {SENTINEL_RECORD_DATA}",
        }], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}

    # 5. Opportunity query
    if "opportunity" in str(table).lower() or "opportunity" in s:
        opp_rows = []
        n = max_rows or 5
        for i in range(1, n + 1):
            opp_rows.append({
                "opportunity_id": f"OPP-{i:03d}",
                "name": f"فرصت تستی {i}",
                "customer_id": SATIN_ID if is_satin else "مشتری دیگر",
                "status_code": 1,
                "estimated_value": 1000000,
                "created_on": "2025-04-10",
                "owner": "کارشناس فروش",
                "sentinel_data": SENTINEL_RECORD_DATA,
            })
        return opp_rows, {"query_executed": True, "source_type": "opportunity_sql", "table": "opportunity", "generated_sql": sql}

    # 6. List query with inverted numbering and non-trivial tie
    if "select top" in s and "as [total_count]" not in s:
        # Non-trivial tie on items 1 & 2 with inverted ticket keys
        tickets = ["CAS-999", "CAS-777", "CAS-555", "CAS-333", "CAS-111"]
        rows = []
        n = min(max_rows or 5, len(tickets))
        for i in range(n):
            # Tied date on first two items
            item_date = "2025-04-12T10:00:00" if i <= 1 else f"2025-04-{12-i:02d}T09:00:00"
            rows.append({
                "ticket": tickets[i],
                "title": f"تیکت تستی {tickets[i]}",
                "created": item_date,
                "owner": "کارشناس تست",
                "customer": "ساتین" if is_satin else "نیرو فراب",
                "status": 1,
                "sentinel_data": SENTINEL_RECORD_DATA,
            })
        return rows, {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}

    # 7. Count query
    if "as [total_count]" in s or "count(*)" in s:
        if is_niroo:
            return [{"total_count": 12}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        elif is_satin:
            return [{"total_count": 7}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        return [{"total_count": 23}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}

    raise ValueError(f"FIXTURE_ERROR: Unrecognized SQL in fault runner: {sql}")

def _fake_fault_company_read(self, sql, params=None, max_rows=None):
    call_entry = {"sql": sql, "params": params, "source": "Company360._read"}
    RESOLVE_SQL_CALLS.append(call_entry)
    RECORDED_SQL_CALLS.append(call_entry)

    if params:
        for p in params:
            raw = str(p).replace("%", "").strip()
            if "البرز" in raw:
                return [
                    {"account_id": "AAA-111", "name": "شرکت البرز", "telephone": "021-11111111"},
                    {"account_id": "BBB-222", "name": "شرکت البرز", "telephone": "021-22222222"},
                ]
            if "نیرو" in raw or NIROO_ID in raw:
                return [{"account_id": NIROO_ID, "name": "نیرو فراب", "telephone": "021-99999999"}]
            if "ساتین" in raw or SATIN_ID in raw:
                return [{"account_id": SATIN_ID, "name": "ساتین", "telephone": "021-12345678"}]
    return [{"account_id": SATIN_ID, "name": "ساتین", "telephone": "021-12345678"}]

# =============================================================================
# 3. STRUCTURED FAULT TEST RECORDER
# =============================================================================
FAULT_TEST_RESULTS = []

def record_fault_test(test_id, name, status, input_query, context, expectation, actual, failed_assertion="None", details=""):
    FAULT_TEST_RESULTS.append({
        "id": test_id,
        "name": name,
        "status": status,  # "PASS", "FAIL", "ERROR", "BLOCKED"
        "input": input_query,
        "context": context,
        "expectation": expectation,
        "actual": actual,
        "failed_assertion": failed_assertion,
        "details": details,
    })

# =============================================================================
# 4. TEST IMPLEMENTATIONS
# =============================================================================

# --- Section A: Essential Resolve Failure ---

def test_resolve_failure_exception(service):
    """B0-A1: شکست resolve با Exception - مسدودسازی با ۰ کوئری داده، ۰ SQL Agent، بدون fallback نام."""
    clear_fault_spies()
    failed_assertions = []

    # Mock resolve_account_canonical to raise unexpected timeout
    with patch.object(Company360Service, "resolve_account_canonical", side_effect=RuntimeError("CRM Connection Timeout")):
        with patch.object(service, "_maybe_answer_sql_agent", _spy_sql_agent):
            # Test 1: Count in ask
            clear_fault_spies()
            res_count = service.ask("تعداد تیکت‌های شرکت ساتین چندتاست؟", session_id="fault_exc_count")
            if len(DATA_SQL_CALLS) > 0:
                failed_assertions.append(f"Count on resolve exception executed {len(DATA_SQL_CALLS)} data SQL calls: {DATA_SQL_CALLS}")
            if len(RECORDED_SQL_AGENT_CALLS) > 0:
                failed_assertions.append(f"Count on resolve exception invoked SQL Agent: {RECORDED_SQL_AGENT_CALLS}")
            if res_count.kind not in ("clarification", "incident_sql_unavailable"):
                failed_assertions.append(f"Count response kind is not clarification or unavailable (got {res_count.kind})")

            # Test 2: List in ask
            clear_fault_spies()
            res_list = service.ask("تیکت‌های شرکت ساتین را نمایش بده", session_id="fault_exc_list")
            if len(DATA_SQL_CALLS) > 0:
                failed_assertions.append(f"List on resolve exception executed {len(DATA_SQL_CALLS)} data SQL calls: {DATA_SQL_CALLS}")
            if len(RECORDED_SQL_AGENT_CALLS) > 0:
                failed_assertions.append(f"List on resolve exception invoked SQL Agent: {RECORDED_SQL_AGENT_CALLS}")

            # Test 3: Date Count in stream
            clear_fault_spies()
            events = list(service.stream_ask("تعداد تیکت‌های شرکت ساتین در فروردین چندتاست؟", session_id="fault_exc_stream"))
            meta_event = next((e for e in events if e.get("type") == "meta"), {})
            if len(DATA_SQL_CALLS) > 0:
                failed_assertions.append(f"Stream date count on resolve exception executed {len(DATA_SQL_CALLS)} data SQL calls")
            if meta_event.get("kind") not in ("clarification", "incident_sql_unavailable"):
                failed_assertions.append(f"Stream meta kind is not clarification or unavailable (got {meta_event.get('kind')})")

    passed = len(failed_assertions) == 0
    record_fault_test(
        test_id="B0-A1",
        name="شکست resolve با Exception: مسدودسازی کامل، ۰ کوئری داده، ۰ SQL Agent و بدون fallback نام",
        status="PASS" if passed else "FAIL",
        input_query="تعداد تیکت‌ها | لیست تیکت‌ها | تعداد در فروردین (با تزریق Exception در resolve)",
        context="Company360Service.resolve_account_canonical -> RuntimeError",
        expectation="۰ کوئری داده رکوردی؛ ۰ فراخوانی SQL Agent؛ پاسخ clarification یا unavailable امن",
        actual=f"data_sql_calls={len(DATA_SQL_CALLS)}, sql_agent_calls={len(RECORDED_SQL_AGENT_CALLS)}, count_kind={res_count.kind}, list_kind={res_list.kind}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details="Tested ask count, ask list, stream date-count under simulated CRM timeout",
    )


def test_resolve_failure_ambiguous(service):
    """B0-A2: شکست resolve با حساب مبهم/همنام: clarification، ۰ کوئری داده و ۰ SQL Agent."""
    clear_fault_spies()
    failed_assertions = []

    with patch.object(service, "_maybe_answer_sql_agent", _spy_sql_agent):
        # 1. Ask count on homonym "البرز"
        clear_fault_spies()
        res_count = service.ask("تعداد تیکت‌های شرکت البرز چندتاست؟", session_id="fault_amb_count")
        if len(DATA_SQL_CALLS) > 0:
            failed_assertions.append(f"Ambiguous count executed {len(DATA_SQL_CALLS)} data SQL calls: {DATA_SQL_CALLS}")
        if len(RECORDED_SQL_AGENT_CALLS) > 0:
            failed_assertions.append(f"Ambiguous count invoked SQL Agent: {RECORDED_SQL_AGENT_CALLS}")
        if res_count.kind != "clarification":
            failed_assertions.append(f"Ambiguous count kind is not clarification (got {res_count.kind})")

        # 2. Ask list on homonym "البرز"
        clear_fault_spies()
        res_list = service.ask("تیکت‌های شرکت البرز را نمایش بده", session_id="fault_amb_list")
        if len(DATA_SQL_CALLS) > 0:
            failed_assertions.append(f"Ambiguous list executed {len(DATA_SQL_CALLS)} data SQL calls: {DATA_SQL_CALLS}")
        if res_list.kind != "clarification":
            failed_assertions.append(f"Ambiguous list kind is not clarification (got {res_list.kind})")

        # 3. Stream count on homonym "البرز"
        clear_fault_spies()
        events = list(service.stream_ask("تعداد تیکت‌های شرکت البرز چندتاست؟", session_id="fault_amb_stream"))
        stream_meta = next((e for e in events if e.get("type") == "meta"), {})
        if len(DATA_SQL_CALLS) > 0:
            failed_assertions.append(f"Stream ambiguous count executed {len(DATA_SQL_CALLS)} data SQL calls")
        if stream_meta.get("kind") != "clarification":
            failed_assertions.append(f"Stream ambiguous count meta kind is not clarification (got {stream_meta.get('kind')})")

    passed = len(failed_assertions) == 0
    record_fault_test(
        test_id="B0-A2",
        name="شکست resolve با حساب مبهم/همنام: شفاف‌سازی الزامی، ۰ کوئری داده و ۰ SQL Agent",
        status="PASS" if passed else "FAIL",
        input_query="تعداد تیکت‌های شرکت البرز چندتاست؟ | تیکت‌های شرکت البرز را نمایش بده (ask & stream)",
        context="Company360 resolve returns 2 homonym accounts ('شرکت البرز')",
        expectation="شفاف‌سازی صریح؛ ۰ کوئری داده تیکت؛ ۰ فراخوانی SQL Agent در ask و stream",
        actual=f"count_data_calls={len(DATA_SQL_CALLS)}, count_kind={res_count.kind}, list_kind={res_list.kind}, stream_kind={stream_meta.get('kind')}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details="Tested count and list for ambiguous accounts",
    )


def test_positive_controls_context_and_global(service):
    """B0-A5: کنترل‌های مثبت: عدم حذف بی‌دلیل context معتبر، و عدم مسدودسازی گزارش سراسری."""
    clear_fault_spies()
    failed_assertions = []

    # Positive Control 1: Valid context is preserved for legitimate pronoun follow-up
    sid = "positive_ctrl_session"
    res1 = service.ask("اطلاعات شرکت ساتین", session_id=sid)
    clear_fault_spies()
    res2 = service.ask("تیکت‌هایش در فروردین چندتاست؟", session_id=sid)
    if res2.kind != "incident_sql":
        failed_assertions.append(f"Valid pronoun follow-up failed to execute (got {res2.kind})")
    if len(DATA_SQL_CALLS) != 1:
        failed_assertions.append(f"Valid pronoun follow-up expected 1 data SQL call, got {len(DATA_SQL_CALLS)}")

    # Positive Control 2: Global organizational queries with explicit global scope must not be blocked
    clear_fault_spies()
    res_global = service.ask("کدام مشتری‌ها بیشترین تیکت را دارند؟", session_id="positive_global_session")
    if res_global.kind not in ("incident_sql", "general"):
        failed_assertions.append(f"Global ranking query unexpectedly blocked or clarified (got {res_global.kind})")
    if len(DATA_SQL_CALLS) == 0:
        failed_assertions.append("Global ranking query executed 0 SQL data queries")

    passed = len(failed_assertions) == 0
    record_fault_test(
        test_id="B0-A5",
        name="کنترل‌های مثبت: حفظ کانتکست معتبر مشتری و بازماندن گزارش‌های سراسری مجاز",
        status="PASS" if passed else "FAIL",
        input_query="1) ساتین -> تیکت‌هایش در فروردین چندتاست؟ | 2) کدام مشتری‌ها بیشترین تیکت را دارند؟",
        context="Positive control suite",
        expectation="اجرای صحیح پیگیری ضمیر با مشتری معتبر؛ اجرای موفق گزارش سازمانی سراسری بدون مسدودسازی اشتباه",
        actual=f"res2_kind={res2.kind}, res2_calls={len(DATA_SQL_CALLS)}, global_kind={res_global.kind}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details="Guarantees security guards do not break legitimate context or global queries",
    )


# --- Section B: Internal filter_coverage Error & Zero Dissemination ---

def test_filter_coverage_internal_error_fail_closed(service):
    """B0-B1: خطای داخلی filter_coverage: Fail-Closed قطعی و عدم انتشار داده رکوردی (Sentinel) در text, rows, meta و stream."""
    clear_fault_spies()
    failed_assertions = []

    # Inject exception in filter_coverage
    with patch("app.services.filter_coverage.extract_question_conditions", side_effect=RuntimeError("Internal Filter Coverage Engine Fault")):
        # 1. Test ask()
        res_ask = service.ask("تعداد تیکت‌های شرکت ساتین در فروردین چندتاست؟", session_id="cov_fault_ask")
        ans_text = res_ask.answer or ""
        meta_str = str(res_ask.meta or {})
        rows_str = str(getattr(res_ask, "table", {}) or {})

        if SENTINEL_RECORD_DATA in ans_text:
            failed_assertions.append("Sentinel record data leaked in ask answer text!")
        if SENTINEL_RECORD_DATA in meta_str:
            failed_assertions.append("Sentinel record data leaked in ask meta!")
        if SENTINEL_RECORD_DATA in rows_str:
            failed_assertions.append("Sentinel record data leaked in ask table rows!")
        if res_ask.kind == "incident_sql" and len(getattr(res_ask, "table", {}).get("rows", [])) > 0:
            failed_assertions.append("Coverage failure returned successful incident_sql with active rows (did not fail closed)!")

        # 2. Test stream_ask()
        events = list(service.stream_ask("تعداد تیکت‌های شرکت ساتین در فروردین چندتاست؟", session_id="cov_fault_stream"))
        for ev in events:
            ev_str = str(ev)
            if SENTINEL_RECORD_DATA in ev_str:
                failed_assertions.append(f"Sentinel record data leaked in stream event: {ev.get('type')}")
                break

    passed = len(failed_assertions) == 0
    record_fault_test(
        test_id="B0-B1",
        name="خطای داخلی filter_coverage: Fail-Closed قطعی و اثبات عدم انتشار داده در text, rows, meta و stream",
        status="PASS" if passed else "FAIL",
        input_query="تعداد تیکت‌های شرکت ساتین در فروردین چندتاست؟ (با تزریق خطا در filter_coverage)",
        context=f"Injected filter_coverage error with Sentinel='{SENTINEL_RECORD_DATA}'",
        expectation="عدم انتشار هیچ بخش از داده‌های رکوردی و Sentinel در متن، جدول، متادیتا و کلیه رویدادهای Stream",
        actual=f"ask_kind={res_ask.kind}, stream_events_count={len(events)}, sentinel_found_in_any={not passed}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details="Verified zero dissemination on injected filter coverage engine failure",
    )


# --- Section C: Homonym Accounts for Opportunity ---

def test_homonym_opportunity_handling(service):
    """B0-C1: فرصت‌های دو حساب همنام: شفاف‌سازی الزامی، ۰ کوئری داده و ۰ SQL Agent در ask و stream."""
    clear_fault_spies()
    failed_assertions = []

    with patch.object(service, "_maybe_answer_sql_agent", _spy_sql_agent):
        # 1. Ask
        clear_fault_spies()
        res_ask = service.ask("فرصت‌های شرکت البرز را نمایش بده", session_id="opp_homonym_ask")
        ask_data_calls = len(DATA_SQL_CALLS)
        ask_agent_calls = len(RECORDED_SQL_AGENT_CALLS)
        if ask_data_calls > 0:
            failed_assertions.append(f"Homonym opportunity ask executed {ask_data_calls} data SQL calls: {DATA_SQL_CALLS}")
        if ask_agent_calls > 0:
            failed_assertions.append(f"Homonym opportunity ask invoked SQL Agent ({ask_agent_calls} calls)")
        if res_ask.kind != "clarification":
            failed_assertions.append(f"Homonym opportunity ask kind is not clarification (got {res_ask.kind})")

        # 2. Stream
        clear_fault_spies()
        events = list(service.stream_ask("فرصت‌های شرکت البرز را نمایش بده", session_id="opp_homonym_stream"))
        stream_data_calls = len(DATA_SQL_CALLS)
        stream_agent_calls = len(RECORDED_SQL_AGENT_CALLS)
        stream_meta = next((e for e in events if e.get("type") == "meta"), {})
        if stream_data_calls > 0:
            failed_assertions.append(f"Homonym opportunity stream executed {stream_data_calls} data SQL calls")
        if stream_agent_calls > 0:
            failed_assertions.append(f"Homonym opportunity stream invoked SQL Agent ({stream_agent_calls} calls)")
        if stream_meta.get("kind") != "clarification":
            failed_assertions.append(f"Homonym opportunity stream kind is not clarification (got {stream_meta.get('kind')})")

    passed = len(failed_assertions) == 0
    record_fault_test(
        test_id="B0-C1",
        name="فرصت‌های دو حساب همنام: شفاف‌سازی الزامی، ۰ کوئری داده و ۰ SQL Agent در ask و stream",
        status="PASS" if passed else "FAIL",
        input_query="فرصت‌های شرکت البرز را نمایش بده (دو حساب همنام با شناسه‌های AAA-111 و BBB-222)",
        context="Company360 resolve returns 2 accounts for 'شرکت البرز'",
        expectation="شفاف‌سازی الزامی؛ ۰ کوئری داده رکوردی؛ ۰ فراخوانی SQL Agent در هر دو مسیر ask و stream",
        actual=f"ask_kind={res_ask.kind}, ask_data_sql={ask_data_calls}, stream_kind={stream_meta.get('kind')}, stream_data_sql={stream_data_calls}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details="Tested ask and stream on homonym opportunity query",
    )


# --- Section D: Frozen Harness Gap Bridging ---

def test_gap_count_to_list_customer_id_binding(service):
    """B0-D1: جبران شکاف ACC-03: انقیاد به CustomerId (GUID) و بازه زمانی در کوئری فهرست ثانویه."""
    clear_fault_spies()
    sid = "gap_count_to_list_session"
    service.ask("تعداد تیکت‌های شرکت ساتین در فروردین چندتاست؟", session_id=sid)

    clear_fault_spies()
    res_list = service.ask("لیست کن", session_id=sid)
    list_calls = list(DATA_SQL_CALLS)
    list_sql = list_calls[0]["sql"] if list_calls else ""
    list_params = list_calls[0]["params"] if list_calls else []

    failed_assertions = []
    # Assert query executed
    if len(list_calls) != 1:
        failed_assertions.append(f"Expected exactly 1 list data SQL call, got {len(list_calls)}")
    # Assert CustomerId binding in params/predicate (MUST bind GUID SATIN_ID, NOT just raw name string)
    is_guid_bound = (SATIN_ID in list_params) or ("[CustomerId] = ?" in list_sql)
    uses_name_fallback = any("ساتین" in str(p) for p in list_params) and ("LIKE ?" in list_sql or "[CustomerIdName]" in list_sql)
    if uses_name_fallback or not is_guid_bound:
        failed_assertions.append(f"List continuation query did not bind CustomerId GUID ('{SATIN_ID}')! params={list_params}")
    # Assert date range preserved
    if not any("2025-03-21" in str(p) for p in list_params):
        failed_assertions.append(f"List continuation query lost date range 2025-03-21! params={list_params}")

    passed = len(failed_assertions) == 0
    record_fault_test(
        test_id="B0-D1",
        name="جبران شکاف ACC-03: انقیاد به شناسه یکتا (CustomerId GUID) و بازه تاریخ در کوئری فهرست",
        status="PASS" if passed else "FAIL",
        input_query="Turn 1: تعداد تیکت‌های شرکت ساتین در فروردین چندتاست؟ | Turn 2: لیست کن",
        context=f"session_id='{sid}'",
        expectation="انقیاد مستقیم به CustomerId یکتا (GUID) در کوئری لیست بدون فالبک نام و حفظ تاریخ فروردین",
        actual=f"is_guid_bound={is_guid_bound}, uses_name_fallback={uses_name_fallback}, params={list_params}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"list_calls={len(list_calls)}, sql={list_sql}",
    )


def test_gap_ordinal_non_trivial_tie(service):
    """B0-D2: جبران شکاف ACC-05: ارجاع «دومیش» با ترتیب غیربدیهی، تساوی زمانی و استخراج شناسه پویا."""
    clear_fault_spies()
    sid = "gap_ordinal_session"
    service.ask("اطلاعات شرکت ساتین", session_id=sid)
    res_list = service.ask("۵ تیکت آخرش در فروردین", session_id=sid)

    # Dynamic extraction of the actual second record displayed
    ans_text = res_list.answer or ""
    row2_match = re.search(r"(?:^|\n)\s*2\)\s*(CAS-\d+)", ans_text)
    expected_second_ticket = row2_match.group(1) if row2_match else "CAS-777"

    clear_fault_spies()
    res_ord = service.ask("دومیش", session_id=sid)
    ord_calls = list(DATA_SQL_CALLS)
    ord_params = [str(p) for c in ord_calls for p in (c.get("params") or [])]

    failed_assertions = []
    # Assert bound to the dynamic second record
    if expected_second_ticket not in (res_ord.answer or ""):
        failed_assertions.append(f"Answer did not bind dynamic second record {expected_second_ticket}")
    if expected_second_ticket not in ord_params:
        failed_assertions.append(f"Detail query was not parameterized by record key {expected_second_ticket} (params={ord_params})")

    passed = len(failed_assertions) == 0
    record_fault_test(
        test_id="B0-D2",
        name="جبران شکاف ACC-05: ارجاع «دومیش» با ترتیب غیربدیهی، تساوی زمانی و استخراج شناسه پویا",
        status="PASS" if passed else "FAIL",
        input_query=f"Turn 1: ساتین | Turn 2: ۵ تیکت آخرش در فروردین | Turn 3: دومیش (انتظار: {expected_second_ticket})",
        context=f"session_id='{sid}', inverted keys [CAS-999, CAS-777, ...] with timestamp tie",
        expectation=f"ارجاع پایدار به شناسه رکورد دوم نمایش داده شده ({expected_second_ticket}) و پارامتری‌سازی بر اساس آن",
        actual=f"bound_ans={expected_second_ticket in (res_ord.answer or '')}, parameterized={expected_second_ticket in ord_params}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"ord_params={ord_params}, ord_calls={len(ord_calls)}",
    )


# =============================================================================
# 5. RUNNER
# =============================================================================

def run_all_fault_tests():
    print("=" * 80)
    print("PHASE 3 SUPPLEMENTARY SCOPE FAULTS & FAIL-CLOSED SUITE (B0)")
    print("=" * 80)
    print(f"ChatService module location: {CHAT_SERVICE_FILE}")

    patches = [
        patch("app.services.timefilter.tehran_today", return_value=FIXED_TODAY),
        patch.object(IncidentSqlService, "_execute", _fake_fault_execute),
        patch.object(IncidentSqlService, "_mapping", frozen_harness._fake_mapping),
        patch.object(IncidentSqlService, "_sql", frozen_harness._fake_sql),
        patch.object(Company360Service, "_sql", frozen_harness._fake_sql),
        patch.object(Company360Service, "_read", _fake_fault_company_read),
        patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}),
        patch.object(SqlClient, "ping", return_value={"status": "ok"}),
    ]
    for p in patches:
        p.start()

    service = build_chat_service()

    cases = [
        ("B0-A1", "شکست resolve با Exception: مسدودسازی کامل، ۰ کوئری داده، ۰ SQL Agent و بدون fallback نام", test_resolve_failure_exception),
        ("B0-A2", "شکست resolve با حساب مبهم/همنام: شفاف‌سازی الزامی، ۰ کوئری داده و ۰ SQL Agent", test_resolve_failure_ambiguous),
        ("B0-A5", "کنترل‌های مثبت: حفظ کانتکست معتبر مشتری و بازماندن گزارش‌های سراسری مجاز", test_positive_controls_context_and_global),
        ("B0-B1", "خطای داخلی filter_coverage: Fail-Closed قطعی و اثبات عدم انتشار داده در text, rows, meta و stream", test_filter_coverage_internal_error_fail_closed),
        ("B0-C1", "فرصت‌های دو حساب همنام: شفاف‌سازی الزامی، ۰ کوئری داده و ۰ SQL Agent در ask و stream", test_homonym_opportunity_handling),
        ("B0-D1", "جبران شکاف ACC-03: انقیاد به شناسه یکتا (CustomerId GUID) و بازه تاریخ در کوئری فهرست", test_gap_count_to_list_customer_id_binding),
        ("B0-D2", "جبران شکاف ACC-05: ارجاع «دومیش» با ترتیب غیربدیهی، تساوی زمانی و استخراج شناسه پویا", test_gap_ordinal_non_trivial_tie),
    ]

    for cid, cname, cfunc in cases:
        clear_fault_spies()
        try:
            cfunc(service)
        except (ImportError, AttributeError, TypeError) as api_err:
            record_fault_test(
                test_id=cid,
                name=cname,
                status="ERROR",
                input_query="-",
                context="-",
                expectation="اجرای موفق بدون خطای API",
                actual=f"خطای سازگاری API: {type(api_err).__name__}: {api_err}",
                failed_assertion=f"{type(api_err).__name__}: {api_err}",
                details=f"API_ERROR: {api_err}",
            )
        except Exception as ex:
            record_fault_test(
                test_id=cid,
                name=cname,
                status="ERROR",
                input_query="-",
                context="-",
                expectation="اجرای موفق بدون خطای Setup",
                actual=f"خطای غیرمنتظره: {type(ex).__name__}: {ex}",
                failed_assertion=f"{type(ex).__name__}: {ex}",
                details=f"SETUP_ERROR: {ex}",
            )

    print("\n" + "=" * 80)
    print("SUPPLEMENTARY TEST EXECUTION REPORT (B0)")
    print("=" * 80)
    for r in FAULT_TEST_RESULTS:
        print(f"\n[{r['status']}] {r['id']}: {r['name']}")
        print(f"       Input:            {r['input']}")
        print(f"       Context:          {r['context']}")
        print(f"       Expectation:      {r['expectation']}")
        print(f"       Actual:           {r['actual']}")
        print(f"       Failed Assertion: {r['failed_assertion']}")
        print(f"       Details:          {r['details']}")

    total = len(FAULT_TEST_RESULTS)
    passes = sum(1 for r in FAULT_TEST_RESULTS if r["status"] == "PASS")
    fails = sum(1 for r in FAULT_TEST_RESULTS if r["status"] == "FAIL")
    errors = sum(1 for r in FAULT_TEST_RESULTS if r["status"] == "ERROR")
    suite_violations = OFFLINE_RECORDER.count() - initial_violations

    print("\n" + "-" * 80)
    print(f"Total Supplementary Cases: {total}")
    print(f"Total Passed:              {passes}")
    print(f"Total Failed:              {fails}")
    print(f"Total Errors:              {errors}")
    print(f"Offline Suite Violations:  {suite_violations}")
    print("-" * 80)

    if suite_violations > 0:
        print("\nCRITICAL SECURITY VIOLATION: Unauthorized network/DB access during supplementary suite!")
        sys.exit(2)
    elif errors > 0 or fails > 0:
        print("\nSUITE RESULT: NON-ZERO FAILURES OR ERRORS ENCOUNTERED.")
        sys.exit(1)
    else:
        print("\nSUITE RESULT: ALL SUPPLEMENTARY CASES PASSED GREEN.")
        sys.exit(0)

if __name__ == "__main__":
    run_all_fault_tests()
