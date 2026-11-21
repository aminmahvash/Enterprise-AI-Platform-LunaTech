"""Phase 3 Turn C Comprehensive Verification Suite.

Validates the root-cause fixes implemented in Turn C:
1. Strict Elimination of Name-based Fallbacks (CustomerIdName LIKE ?) on resolve failure.
2. Strict Canonical ID Requirement for Incident Latest Entity SQL.
3. Pre-dispatch Guard on SQL Agent preventing unresolved CRM scope dispatch.
4. Multi-turn Session Context Isolation (Customer A seeded -> Customer B fails -> follow-up).
5. Deep Defense-in-Depth validation in IncidentSqlService (ValueError on empty ID).
6. Full Offline Isolation (pre-import guards, zero external network/DB calls).
"""

from __future__ import annotations

import sys
import os
import re
import json
from typing import Any
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath("backend"))

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# =============================================================================
# 1. PRE-IMPORT OFFLINE GUARD & RECORDER
# =============================================================================
import test_phase3_step1_reproduce as frozen_harness

OFFLINE_RECORDER = frozen_harness.OFFLINE_RECORDER
SATIN_ID = frozen_harness.SATIN_ID
NIROO_ID = frozen_harness.NIROO_ID
UNKNOWN_CUST_ID = "00000000-0000-0000-0000-000000000000"

import test_golden
from app.services.chat_service import ChatService, ChatResult
from app.services.incident_sql import IncidentSqlService
from app.services.company_360 import Company360Service
from app.sql.client import SqlClient
from app.services.question_router import get_question_router, QuestionRoute

# =============================================================================
# 2. SPY FIXTURES & TELEMETRY
# =============================================================================
SPY_DATA_SQL_CALLS: list[dict[str, Any]] = []
SPY_SQL_AGENT_CALLS: list[dict[str, Any]] = []
SPY_RESOLVER_CALLS: list[dict[str, Any]] = []

def clear_spies():
    SPY_DATA_SQL_CALLS.clear()
    SPY_SQL_AGENT_CALLS.clear()
    SPY_RESOLVER_CALLS.clear()

def _spy_sql_agent(self, question, *args, **kwargs):
    sid = kwargs.get("session_id", "")
    SPY_SQL_AGENT_CALLS.append({"question": question, "session_id": sid})
    return ChatResult(
        answer="پاسخ شبیه‌سازی‌شده SQL Agent",
        kind="sql_agent",
        sources=[],
        table={"columns": [], "rows": []},
        meta={"source_type": "sql_agent", "route": "SQL_AGENT", "query_executed": True},
        session_id=sid,
    )

def _spy_execute(self, sql, params=None, table_name="incident", max_rows=None):
    call_entry = {"sql": sql, "params": params or [], "table": table_name}
    SPY_DATA_SQL_CALLS.append(call_entry)
    s = sql.lower()

    if "as [total_count]" in s or "count(*)" in s:
        return [{"total_count": 5}], {"query_executed": True, "table": table_name}

    if "where [ticketnumber] = ?" in s:
        t_param = str(params[0]) if params else "CAS-101"
        return [
            {
                "ticket": t_param,
                "title": f"عنوان تیکت {t_param}",
                "created": "2025-04-10T10:00:00",
                "owner": "کارشناس پشتیبانی",
                "customer": "شرکت ساتین",
                "customer_id": SATIN_ID,
                "status": 1,
            }
        ], {"query_executed": True, "table": table_name}

    # Latest / List
    return [
        {
            "ticket": "CAS-999",
            "title": "تیکت تستی ساتین",
            "created": "2025-04-12T10:00:00",
            "owner": "کارشناس",
            "customer": "شرکت ساتین",
            "customer_id": SATIN_ID,
            "status": 1,
        }
    ], {"query_executed": True, "table": table_name}

TEST_RESULTS: list[dict[str, Any]] = []

def record_result(
    test_id: str,
    name: str,
    status: str,
    input_query: str,
    context: str,
    expectation: str,
    actual: str,
    failed_assertion: str = "None",
    details: str = "",
):
    TEST_RESULTS.append({
        "id": test_id,
        "name": name,
        "status": status,
        "input": input_query,
        "context": context,
        "expectation": expectation,
        "actual": actual,
        "failed_assertion": failed_assertion,
        "details": details,
    })

# =============================================================================
# 3. TEST CASES
# =============================================================================

def test_c1_resolve_none_fail_closed(service: ChatService):
    """C1: Resolver status == 'none' must fail-closed with 0 data SQL and 0 SQL agent."""
    clear_spies()
    
    def fake_resolve(name):
        SPY_RESOLVER_CALLS.append({"name": name})
        return {"status": "none", "candidates": []}

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=fake_resolve):
        # 1. Ask count
        res_count = service.ask("تعداد تیکت‌های شرکت موهوم ناشناخته چندتاست؟", session_id="c1_count")
        # 2. Ask list
        res_list = service.ask("لیست تیکت‌های شرکت موهوم ناشناخته", session_id="c1_list")
        # 3. Ask latest
        res_latest = service.ask("آخرین تیکت شرکت موهوم ناشناخته", session_id="c1_latest")

    data_calls = len(SPY_DATA_SQL_CALLS)
    agent_calls = len(SPY_SQL_AGENT_CALLS)
    all_clarification = all(r.kind == "clarification" for r in (res_count, res_list, res_latest))
    no_query_executed = all(not r.meta.get("query_executed", False) for r in (res_count, res_list, res_latest))

    if data_calls == 0 and agent_calls == 0 and all_clarification and no_query_executed:
        record_result(
            "C1-NONE",
            "حل‌نشدن مشتری (status=none): مسدودسازی قطعی، ۰ کوئری داده، ۰ SQL Agent و بدون fallback نام",
            "PASS",
            "تعداد تیکت‌ها | لیست تیکت‌ها | آخرین تیکت شرکت موهوم ناشناخته",
            "Resolver returns status='none'",
            "kind='clarification', query_executed=False, data_sql=0, sql_agent=0",
            f"kinds={[r.kind for r in (res_count, res_list, res_latest)]}, data_sql={data_calls}, agent={agent_calls}",
            "None",
            "No LIKE fallback executed; complete fail-closed behavior.",
        )
    else:
        record_result(
            "C1-NONE",
            "حل‌نشدن مشتری (status=none): مسدودسازی قطعی",
            "FAIL",
            "تعداد تیکت‌ها | لیست تیکت‌ها | آخرین تیکت شرکت موهوم ناشناخته",
            "Resolver returns status='none'",
            "data_sql=0, agent=0, all clarification",
            f"kinds={[r.kind for r in (res_count, res_list, res_latest)]}, data_sql={data_calls}, agent={agent_calls}",
            "Unsafe SQL execution or fallback detected",
            f"SQL calls: {SPY_DATA_SQL_CALLS}",
        )

def test_c2_resolve_exception_fail_closed(service: ChatService):
    """C2: Resolver raises exception -> Fail-closed unavailable/clarification with 0 data SQL."""
    clear_spies()

    def fake_resolve_exc(name):
        SPY_RESOLVER_CALLS.append({"name": name})
        raise RuntimeError("CRM Gateway Connection Timeout")

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=fake_resolve_exc):
        res_count = service.ask("تعداد تیکت‌های شرکت ساتین چندتاست؟", session_id="c2_count")
        res_list = service.ask("تیکت‌های شرکت ساتین را نمایش بده", session_id="c2_list")

    data_calls = len(SPY_DATA_SQL_CALLS)
    agent_calls = len(SPY_SQL_AGENT_CALLS)
    kinds_safe = all(r.kind in ("incident_sql_unavailable", "clarification") for r in (res_count, res_list))

    if data_calls == 0 and agent_calls == 0 and kinds_safe:
        record_result(
            "C2-EXCEPTION",
            "خطای سیستمی در resolve مشتری: خروج امن fail-closed با ۰ کوئری داده و ۰ SQL Agent",
            "PASS",
            "تعداد تیکت‌ها | لیست تیکت‌های شرکت ساتین (با بروز خطای CRM)",
            "Resolver throws RuntimeError('CRM Gateway Connection Timeout')",
            "kind in (incident_sql_unavailable, clarification), data_sql=0, agent=0",
            f"kinds={[r.kind for r in (res_count, res_list)]}, data_sql={data_calls}, agent={agent_calls}",
            "None",
            "Verified system gracefully aborts without leaking data or attempting fallback.",
        )
    else:
        record_result(
            "C2-EXCEPTION",
            "خطای سیستمی در resolve مشتری",
            "FAIL",
            "تعداد تیکت‌ها | لیست تیکت‌های شرکت ساتین",
            "Resolver throws RuntimeError",
            "data_sql=0, agent=0",
            f"data_sql={data_calls}, agent={agent_calls}",
            "Non-zero data SQL calls executed on exception",
        )

def test_c3_resolve_malformed_fail_closed(service: ChatService):
    """C3: Resolver returns malformed output (empty string account_id or missing fields)."""
    clear_spies()

    def fake_resolve_malformed(name):
        SPY_RESOLVER_CALLS.append({"name": name})
        return {"status": "unique", "account": {"name": name, "account_id": ""}}

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=fake_resolve_malformed):
        res = service.ask("تعداد تیکت‌های شرکت ساتین چندتاست؟", session_id="c3_malformed")

    data_calls = len(SPY_DATA_SQL_CALLS)
    if data_calls == 0 and res.kind == "clarification":
        record_result(
            "C3-MALFORMED",
            "شناسه مشتری ناقص/خالی (empty account_id): رد ساختاری و عدم اجرای SQL",
            "PASS",
            "تعداد تیکت‌های شرکت ساتین چندتاست؟ (با بازگشت account_id='')",
            "Resolver status='unique' but account_id is empty string",
            "kind='clarification', data_sql=0",
            f"kind={res.kind}, data_sql={data_calls}",
            "None",
            "Strict validation correctly detected missing identifier and rejected query.",
        )
    else:
        record_result(
            "C3-MALFORMED",
            "شناسه مشتری ناقص/خالی",
            "FAIL",
            "تعداد تیکت‌های شرکت ساتین",
            "empty account_id",
            "data_sql=0, kind=clarification",
            f"kind={res.kind}, data_sql={data_calls}",
            "Failed to reject empty account_id",
        )

def test_c4_sql_agent_guard(service: ChatService):
    """C4: Question targeting unresolved customer must not dispatch to SQL Agent."""
    clear_spies()

    def fake_resolve(name):
        SPY_RESOLVER_CALLS.append({"name": name})
        return {"status": "none", "candidates": []}

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=fake_resolve):
        # Query intentionally phrased so router could consider SQL Agent
        q = "لیست تیکت‌های شرکت موهوم با اولویت بالا و وضعیت باز را استخراج کن"
        res = service.ask(q, session_id="c4_agent_guard")

    agent_calls = len(SPY_SQL_AGENT_CALLS)
    data_calls = len(SPY_DATA_SQL_CALLS)

    if agent_calls == 0 and res.kind == "clarification":
        record_result(
            "C4-SQL-AGENT-GUARD",
            "گارد ساختاری SQL Agent: جلوگیری از انتقال درخواست مشتری حل‌نشده به SQL Agent",
            "PASS",
            q,
            "Customer 'شرکت موهوم' fails canonical resolution (status='none')",
            "Blocked with clarification BEFORE SQL Agent dispatch; sql_agent_calls=0",
            f"res_kind={res.kind}, sql_agent_calls={agent_calls}, data_sql={data_calls}",
            "None",
            "Zero LLM / Text-to-SQL invocations on unresolved customer request.",
        )
    else:
        record_result(
            "C4-SQL-AGENT-GUARD",
            "گارد ساختاری SQL Agent",
            "FAIL",
            q,
            "Unresolved customer",
            "sql_agent_calls=0, kind=clarification",
            f"sql_agent_calls={agent_calls}, kind={res.kind}",
            "SQL Agent was invoked or improper response kind",
        )

def test_c5_multiturn_context_isolation(service: ChatService):
    """C5: Multi-turn context isolation: Customer A seeds -> Customer B fails -> follow-up."""
    clear_spies()

    def fake_resolve(name):
        SPY_RESOLVER_CALLS.append({"name": name})
        norm = name.replace(" ", "")
        if "ساتین" in norm:
            return {
                "status": "unique",
                "account": {"account_id": SATIN_ID, "name": "شرکت ساتین"},
            }
        return {"status": "none", "candidates": []}

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=fake_resolve):
        sid = "c5_multiturn_isolation"
        # Turn 1: Valid Customer A
        t1 = service.ask("تعداد تیکت‌های شرکت ساتین چندتاست؟", session_id=sid)
        t1_calls = len(SPY_DATA_SQL_CALLS)

        # Turn 2: Invalid Customer B (explicit)
        t2 = service.ask("آخرین تیکت شرکت موهوم ناشناخته چیه؟", session_id=sid)
        t2_calls = len(SPY_DATA_SQL_CALLS) - t1_calls

        # Turn 3: Pronoun follow-up "آخرین تیکتش"
        # Since Turn 2 failed closed, follow-up must not attribute Customer A's data to Customer B!
        t3 = service.ask("آخرین تیکتش", session_id=sid)

    t1_ok = t1.kind == "incident_sql" and t1_calls == 1
    t2_ok = t2.kind == "clarification" and t2_calls == 0
    # In Turn 3, if answered, it must strictly be for Customer A (not Customer B) or clarify
    t3_not_b = "موهوم" not in t3.answer

    if t1_ok and t2_ok and t3_not_b:
        record_result(
            "C5-CONTEXT-ISOLATION",
            "ایزولاسیون کانتکست سشن: شکست مشتری B نباید به مشتری A فالبک داده یا داده نشت دهد",
            "PASS",
            "Turn 1: ساتین -> Turn 2: شرکت موهوم -> Turn 3: آخرین تیکتش",
            "Seeded Customer A, followed by failing Customer B",
            "Turn 2 blocked fail-closed; Turn 3 does not conflate B with A; 0 data SQL in Turn 2",
            f"T1_kind={t1.kind}, T2_kind={t2.kind}, T2_sql={t2_calls}, T3_safe={t3_not_b}",
            "None",
            "Verified strict conversational boundary and zero cross-contamination.",
        )
    else:
        record_result(
            "C5-CONTEXT-ISOLATION",
            "ایزولاسیون کانتکست سشن",
            "FAIL",
            "Turn 1: ساتین -> Turn 2: شرکت موهوم -> Turn 3: آخرین تیکتش",
            "Multi-turn sequence",
            "T1 ok, T2 blocked, T3 safe",
            f"T1_ok={t1_ok}, T2_ok={t2_ok}, T3_not_b={t3_not_b}",
            "Session context contamination or unsafe fallback detected",
        )

def test_c6_incident_sql_deep_defense():
    """C6: IncidentSqlService deep defense: ValueError thrown if customer_id missing."""
    service = IncidentSqlService(test_golden.get_settings())

    errors_caught = []
    
    # 1. count_by_customer
    try:
        service.count_by_customer("شرکت تست", customer_id=None)
    except ValueError as ve:
        errors_caught.append(("count_by_customer", str(ve)))

    # 2. list_by_customer
    try:
        service.list_by_customer("شرکت تست", customer_id=None)
    except ValueError as ve:
        errors_caught.append(("list_by_customer", str(ve)))

    # 3. latest_incident_by_entity for customer
    try:
        service.latest_incident_by_entity("customer", "شرکت تست", customer_id=None)
    except ValueError as ve:
        errors_caught.append(("latest_incident_by_entity", str(ve)))

    # 4. count_opportunities_of
    try:
        service.count_opportunities_of("شرکت تست", customer_id=None)
    except ValueError as ve:
        errors_caught.append(("count_opportunities_of", str(ve)))

    # 5. list_opportunities_of
    try:
        service.list_opportunities_of("شرکت تست", customer_id=None)
    except ValueError as ve:
        errors_caught.append(("list_opportunities_of", str(ve)))

    all_caught = len(errors_caught) == 5

    if all_caught:
        record_result(
            "C6-DEEP-DEFENSE",
            "دفاع در عمق لایه SQL: پرتاب خطای صریح ValueError در صورت فراخوانی بدون شناسه مشتری",
            "PASS",
            "Direct calls to IncidentSqlService methods with customer_id=None",
            "SQL service mapping contains 'customer_id' column",
            "All 5 methods throw ValueError('customer_id is required...') instead of generating name LIKE SQL",
            f"Caught {len(errors_caught)}/5 expected ValueError exceptions",
            "None",
            "Verified IncidentSqlService will never execute name LIKE fallback when customer_id is missing.",
        )
    else:
        record_result(
            "C6-DEEP-DEFENSE",
            "دفاع در عمق لایه SQL",
            "FAIL",
            "Direct calls with customer_id=None",
            "Mapping contains customer_id",
            "5/5 caught",
            f"Caught {len(errors_caught)}/5: {errors_caught}",
            "One or more methods failed to enforce customer_id requirement",
        )

def test_c7_positive_canonical_execution(service: ChatService):
    """C7: Positive control: valid customer executes parameterized SQL with CustomerId."""
    clear_spies()

    def fake_resolve(name):
        SPY_RESOLVER_CALLS.append({"name": name})
        return {
            "status": "unique",
            "account": {"account_id": SATIN_ID, "name": "شرکت ساتین"},
        }

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=fake_resolve):
        res = service.ask("تعداد تیکت‌های شرکت ساتین چندتاست؟", session_id="c7_pos")

    data_calls = len(SPY_DATA_SQL_CALLS)
    first_call = SPY_DATA_SQL_CALLS[0] if SPY_DATA_SQL_CALLS else {}
    params = first_call.get("params", [])
    sql = first_call.get("sql", "").lower()

    guid_used = SATIN_ID in params
    no_like_fallback = "like" not in sql or "customerid = ?" in sql

    if res.kind == "incident_sql" and data_calls == 1 and guid_used:
        record_result(
            "C7-POSITIVE-CANONICAL",
            "کنترل مثبت: اجرای صحیح و پارامتری با شناسه کانونیکال (CustomerId GUID) برای مشتری معتبر",
            "PASS",
            "تعداد تیکت‌های شرکت ساتین چندتاست؟",
            "Valid customer 'شرکت ساتین' resolves to SATIN_ID",
            "kind='incident_sql', data_sql=1, CustomerId parameter bound to SATIN_ID",
            f"kind={res.kind}, data_sql={data_calls}, bound_guid={guid_used}",
            "None",
            f"Executed SQL: {first_call.get('sql')}; params: {params}",
        )
    else:
        record_result(
            "C7-POSITIVE-CANONICAL",
            "کنترل مثبت با شناسه کانونیکال",
            "FAIL",
            "تعداد تیکت‌های شرکت ساتین چندتاست؟",
            "Valid customer",
            "kind=incident_sql, data_sql=1, bound_guid=True",
            f"kind={res.kind}, data_sql={data_calls}, bound_guid={guid_used}",
            "Positive flow failed or did not bind canonical GUID",
        )

# =============================================================================
# 4. RUNNER
# =============================================================================

def run_all_turn_c_tests():
    print("=" * 80)
    print("PHASE 3 TURN C COMPREHENSIVE VERIFICATION SUITE")
    print("=" * 80)

    initial_violations = OFFLINE_RECORDER.count()

    patches = [
        patch.object(IncidentSqlService, "_execute", _spy_execute),
        patch.object(IncidentSqlService, "_sql", frozen_harness._fake_sql),
        patch.object(IncidentSqlService, "_mapping", frozen_harness._fake_mapping),
        patch.object(ChatService, "_maybe_answer_sql_agent", _spy_sql_agent),
        patch.object(Company360Service, "_sql", frozen_harness._fake_sql),
        patch.object(Company360Service, "_read", frozen_harness._fake_company_read),
        patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}),
        patch.object(SqlClient, "ping", return_value={"status": "ok"}),
    ]
    for p in patches:
        p.start()

    service = test_golden.build_chat_service()

    cases = [
        ("C1-NONE", test_c1_resolve_none_fail_closed),
        ("C2-EXCEPTION", test_c2_resolve_exception_fail_closed),
        ("C3-MALFORMED", test_c3_resolve_malformed_fail_closed),
        ("C4-SQL-AGENT-GUARD", test_c4_sql_agent_guard),
        ("C5-CONTEXT-ISOLATION", test_c5_multiturn_context_isolation),
        ("C6-DEEP-DEFENSE", lambda svc: test_c6_incident_sql_deep_defense()),
        ("C7-POSITIVE-CANONICAL", test_c7_positive_canonical_execution),
    ]

    for cid, cfunc in cases:
        try:
            cfunc(service)
        except Exception as ex:
            record_result(
                cid,
                f"تست {cid}",
                "ERROR",
                "-",
                "-",
                "اجرای موفق بدون خطای زمان اجرا",
                f"Exception: {type(ex).__name__}: {ex}",
                f"{type(ex).__name__}: {ex}",
                f"RUNTIME_ERROR: {ex}",
            )

    print("\n" + "=" * 80)
    print("TURN C TEST EXECUTION REPORT")
    print("=" * 80)
    for r in TEST_RESULTS:
        print(f"\n[{r['status']}] {r['id']}: {r['name']}")
        print(f"       Input:            {r['input']}")
        print(f"       Context:          {r['context']}")
        print(f"       Expectation:      {r['expectation']}")
        print(f"       Actual:           {r['actual']}")
        print(f"       Failed Assertion: {r['failed_assertion']}")
        print(f"       Details:          {r['details']}")

    total = len(TEST_RESULTS)
    passes = sum(1 for r in TEST_RESULTS if r["status"] == "PASS")
    fails = sum(1 for r in TEST_RESULTS if r["status"] == "FAIL")
    errors = sum(1 for r in TEST_RESULTS if r["status"] == "ERROR")
    suite_violations = OFFLINE_RECORDER.count() - initial_violations

    print("\n" + "-" * 80)
    print(f"Total Turn C Cases:       {total}")
    print(f"Total Passed:             {passes}")
    print(f"Total Failed:             {fails}")
    print(f"Total Errors:             {errors}")
    print(f"Offline Suite Violations: {suite_violations}")
    print("-" * 80)

    if suite_violations > 0:
        print("\nCRITICAL SECURITY VIOLATION: Unauthorized network/DB access during Turn C suite!")
        sys.exit(2)
    elif errors > 0 or fails > 0:
        print("\nSUITE RESULT: NON-ZERO FAILURES OR ERRORS ENCOUNTERED.")
        sys.exit(1)
    else:
        print("\nSUITE RESULT: ALL TURN C VERIFICATION CASES PASSED GREEN.")
        sys.exit(0)

if __name__ == "__main__":
    run_all_turn_c_tests()
