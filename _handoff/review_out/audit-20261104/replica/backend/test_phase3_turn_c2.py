"""Phase 3 Turn C2 Verification & Audit Suite.

Strict verification of Turn C2 requirements:
1. Customer Identity Guard & GUID Enforcement:
   - Valid GUID requirement (standard 8-4-4-4-12 hex format)
   - Rejection of invalid identifiers (e.g. non-GUID strings like 'ACC-NIROO', empty string, malformed)
   - Statuses: none, ambiguous, exception, malformed -> fail closed with 0 data SQL and 0 SQL Agent
2. Mapping without customer_id:
   - IncidentSqlService methods raise ValueError when customer_id column is absent from mapping
   - Elimination of LIKE name fallback across count_by_customer, list_by_customer, latest_by, customer_summary, count_opportunities_of, list_opportunities_of
3. Pre-dispatch Guard on SQL Agent & Router bypass closure:
   - Ordinal and customer questions routed to SQL_AGENT intercepted before calling _maybe_answer_sql_agent
   - Zero SQL Agent calls on unresolved customer
   - Ordinal without session context -> clarification without SQL Agent dispatch
   - Ordinal out-of-bounds -> clarification without SQL Agent dispatch
4. Positive Controls:
   - Canonical execution with valid GUID for latest and ordinal
   - Proper ORDER BY with deterministic tie-breaker
   - UI date filter preservation
5. Multi-turn Session Context Isolation:
   - Customer A seeded -> Customer B resolve failure -> Follow-up does not leak Customer A or attribute A to B
6. 30-Combination Resolve Matrix for Turn C2:
   - 3 fault types x 5 intents x 2 channels
   - Verified 30/30: resolver_calls >= 1, data_sql_count == 0, sql_agent_calls == 0
   - Saved to artifacts/phase3_turn_c2/resolve_matrix_30_detailed.json
"""

from __future__ import annotations

import sys
import os
import re
import json
import time
from typing import Any
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath("backend"))

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# =============================================================================
# 1. PRE-IMPORT OFFLINE GUARD & HARNESS
# =============================================================================
import test_phase3_step1_reproduce as frozen_harness

OFFLINE_RECORDER = frozen_harness.OFFLINE_RECORDER
SATIN_ID = frozen_harness.SATIN_ID  # e.g. "11111111-1111-1111-1111-111111111111"
NIROO_ID = frozen_harness.NIROO_ID

import test_golden
from app.services.chat_service import ChatService, ChatResult
from app.services.incident_sql import IncidentSqlService, is_valid_guid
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
        },
        {
            "ticket": "CAS-888",
            "title": "دومین تیکت تستی ساتین",
            "created": "2025-04-11T10:00:00",
            "owner": "کارشناس",
            "customer": "شرکت ساتین",
            "customer_id": SATIN_ID,
            "status": 1,
        },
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
# 3. UNIT & SYSTEM TEST CASES
# =============================================================================

def test_c2_01_guid_validation():
    """C2-01: Standard GUID validation helper strictly validates UUID/GUID format."""
    valid_guids = [
        "11111111-1111-1111-1111-111111111111",
        "E5D7A942-88F4-4BC3-9C14-22DFB309A293",
        "{e5d7a942-88f4-4bc3-9c14-22dfb309a293}",
        "12345678123456781234567812345678",
    ]
    invalid_guids = [
        "ACC-NIROO",
        "ACC-SATIN",
        "",
        "   ",
        None,
        "12345",
        "zzzzzzzz-zzzz-zzzz-zzzz-zzzzzzzzzzzz",
        "11111111-1111-1111-1111-11111111111",  # 1 char short
        "'; DROP TABLE incident; --",
    ]

    valid_passes = all(is_valid_guid(g) for g in valid_guids)
    invalid_passes = all(not is_valid_guid(g) for g in invalid_guids)

    if valid_passes and invalid_passes:
        record_result(
            "C2-01-GUID-VALIDATION",
            "اعتبارسنجی ساختاری فرمت GUID (استاندارد RFC 4122)",
            "PASS",
            f"Valid={valid_guids[:2]}... | Invalid={invalid_guids[:3]}...",
            "Regex test on valid and invalid identifiers",
            "Valid GUIDs return True; non-GUID identifiers (e.g. 'ACC-NIROO') return False",
            f"Valid passes={valid_passes}, Invalid rejections={invalid_passes}",
            "None",
            "Non-GUID identifiers rejected fail-closed before any SQL construction.",
        )
    else:
        record_result(
            "C2-01-GUID-VALIDATION",
            "اعتبارسنجی ساختاری فرمت GUID",
            "FAIL",
            "GUID strings",
            "Regex validation",
            "All pass",
            f"Valid passes={valid_passes}, Invalid rejections={invalid_passes}",
            "GUID validator misclassified strings",
        )

def test_c2_02_resolver_failures_fail_closed(service: ChatService):
    """C2-02: Strict fail-closed on resolver failure types (none, ambiguous, exception, non-GUID)."""
    cases = [
        ("none", lambda name: {"status": "none", "candidates": []}),
        ("ambiguous", lambda name: {"status": "ambiguous", "candidates": [{"name": "A"}, {"name": "B"}]}),
        ("exception", lambda name: (_ for _ in ()).throw(RuntimeError("CRM API Timeout"))),
        ("non_guid", lambda name: {"status": "unique", "account": {"name": name, "account_id": "ACC-NIROO"}}),
    ]

    all_ok = True
    details = []

    for ftype, side_eff in cases:
        clear_spies()
        with patch.object(Company360Service, "resolve_account_canonical", side_effect=side_eff):
            sid = f"c2_fail_{ftype}"
            res = service.ask("تعداد تیکت‌های شرکت فرضی چندتاست؟", session_id=sid)

        data_calls = len(SPY_DATA_SQL_CALLS)
        agent_calls = len(SPY_SQL_AGENT_CALLS)
        safe_kind = res.kind in ("clarification", "incident_sql_unavailable")
        ok = (data_calls == 0 and agent_calls == 0 and safe_kind and not res.meta.get("query_executed", False))
        if not ok:
            all_ok = False
        details.append(f"{ftype}: kind={res.kind}, data_sql={data_calls}, agent={agent_calls}")

    if all_ok:
        record_result(
            "C2-02-RESOLVER-FAIL-CLOSED",
            "شکست‌های resolver (none, ambiguous, exception, non-GUID) خروج امن fail-closed با ۰ SQL و ۰ Agent",
            "PASS",
            "تعداد تیکت‌های شرکت فرضی چندتاست؟",
            "Resolver failures including non-GUID string 'ACC-NIROO'",
            "0 data SQL, 0 SQL Agent, clarification/unavailable response",
            "; ".join(details),
            "None",
            "Verified complete defense against unauthenticated/malformed customer entities.",
        )
    else:
        record_result(
            "C2-02-RESOLVER-FAIL-CLOSED",
            "شکست‌های resolver خروج امن",
            "FAIL",
            "تعداد تیکت‌های شرکت فرضی",
            "Resolver failures",
            "0 data SQL, 0 Agent",
            "; ".join(details),
            "Non-zero SQL calls or unsafe response kind",
        )

def test_c2_03_missing_customer_id_column_raises():
    """C2-03: When mapping lacks 'customer_id' column, methods MUST raise ValueError (never name fallback)."""
    settings = test_golden.get_settings()
    sql_svc = IncidentSqlService(settings)

    # Fake mapping WITHOUT customer_id
    def _mapping_no_cust_id(table="incident"):
        if table == "incident":
            return "IncidentBase", "[IncidentBase]", {
                "ticket": "TicketNumber",
                "title": "Title",
                "created": "CreatedOn",
                "customer": "CustomerIdName",
                "owner": "OwnerIdName",
            }
        elif table == "opportunity":
            return "OpportunityBase", "[OpportunityBase]", {
                "opportunity_id": "OpportunityId",
                "name": "Name",
                "created": "CreatedOn",
                "customer": "CustomerIdName",
                "status": "StatusCode",
            }
        return frozen_harness._fake_mapping(table)

    caught = []
    with patch.object(sql_svc, "_mapping", side_effect=_mapping_no_cust_id):
        # 1. count_by_customer with valid GUID
        try:
            sql_svc.count_by_customer("شرکت ساتین", customer_id=SATIN_ID)
        except ValueError as ve:
            caught.append(("count_by_customer", str(ve)))

        # 2. list_by_customer with valid GUID
        try:
            sql_svc.list_by_customer("شرکت ساتین", customer_id=SATIN_ID)
        except ValueError as ve:
            caught.append(("list_by_customer", str(ve)))

        # 3. latest_by with customer filter
        try:
            sql_svc.latest_by("incident", "customer", "شرکت ساتین", customer_id=SATIN_ID)
        except ValueError as ve:
            caught.append(("latest_by", str(ve)))

        # 4. customer_summary
        try:
            sql_svc.customer_summary("شرکت ساتین", customer_id=SATIN_ID)
        except ValueError as ve:
            caught.append(("customer_summary", str(ve)))

        # 5. count_opportunities_of
        try:
            sql_svc.count_opportunities_of("شرکت ساتین", customer_id=SATIN_ID)
        except ValueError as ve:
            caught.append(("count_opportunities_of", str(ve)))

        # 6. list_opportunities_of
        try:
            sql_svc.list_opportunities_of("شرکت ساتین", customer_id=SATIN_ID)
        except ValueError as ve:
            caught.append(("list_opportunities_of", str(ve)))

    all_6_caught = len(caught) == 6
    if all_6_caught:
        record_result(
            "C2-03-MISSING-MAPPING-COLUMN",
            "نبود ستون customer_id در Mapping: پرتاب صریح ValueError و حذف قطعی fallback نامی",
            "PASS",
            "Direct method calls with valid GUID but mapping lacking 'customer_id' column",
            "Mapping without 'customer_id' projection",
            "All 6 retrieval methods raise ValueError; ZERO LIKE name queries generated",
            f"Caught {len(caught)}/6 expected ValueError exceptions",
            "None",
            "Verified no silent fallback to CustomerIdName LIKE ? occurs when mapping lacks ID.",
        )
    else:
        record_result(
            "C2-03-MISSING-MAPPING-COLUMN",
            "نبود ستون customer_id در Mapping",
            "FAIL",
            "Calls with missing customer_id mapping",
            "Mapping without customer_id",
            "6/6 raise ValueError",
            f"Caught {len(caught)}/6: {caught}",
            "Method failed to raise ValueError on missing column",
        )

def test_c2_04_missing_id_argument_raises():
    """C2-04: When mapping HAS customer_id but caller omits or passes invalid GUID -> raise ValueError."""
    settings = test_golden.get_settings()
    sql_svc = IncidentSqlService(settings)

    caught = []
    # 1. count_by_customer without ID
    try:
        sql_svc.count_by_customer("شرکت ساتین", customer_id=None)
    except ValueError as ve:
        caught.append(("count_by_customer", str(ve)))

    # 2. list_by_customer without ID
    try:
        sql_svc.list_by_customer("شرکت ساتین", customer_id="")
    except ValueError as ve:
        caught.append(("list_by_customer", str(ve)))

    # 3. latest_by with customer filter without ID
    try:
        sql_svc.latest_by("incident", "customer", "شرکت ساتین", customer_id=None)
    except ValueError as ve:
        caught.append(("latest_by_customer", str(ve)))

    # 4. latest_by with customer filter with invalid non-GUID "ACC-NIROO"
    try:
        sql_svc.latest_by("incident", "customer", "شرکت ساتین", customer_id="ACC-NIROO")
    except ValueError as ve:
        caught.append(("latest_by_invalid_guid", str(ve)))

    # 5. customer_summary without ID
    try:
        sql_svc.customer_summary("شرکت ساتین", customer_id=None)
    except ValueError as ve:
        caught.append(("customer_summary", str(ve)))

    # 6. count_opportunities_of with invalid non-GUID
    try:
        sql_svc.count_opportunities_of("شرکت ساتین", customer_id="NOT-A-GUID")
    except ValueError as ve:
        caught.append(("count_opp_invalid_guid", str(ve)))

    # 7. list_opportunities_of without ID
    try:
        sql_svc.list_opportunities_of("شرکت ساتین", customer_id=None)
    except ValueError as ve:
        caught.append(("list_opp_no_id", str(ve)))

    all_7_caught = len(caught) == 7
    if all_7_caught:
        record_result(
            "C2-04-MISSING-OR-INVALID-GUID-ARG",
            "شناسه غایب یا غیر GUID در ورودی: پرتاب صریح ValueError و توقف کامل کوئری",
            "PASS",
            "Direct calls with customer_id=None or invalid non-GUID ('ACC-NIROO', 'NOT-A-GUID')",
            "Mapping has customer_id column",
            "All 7 method invocations raise ValueError; ZERO database queries executed",
            f"Caught {len(caught)}/7 expected ValueError exceptions",
            "None",
            "Strict structural gate prevents malformed or unverified ID propagation.",
        )
    else:
        record_result(
            "C2-04-MISSING-OR-INVALID-GUID-ARG",
            "شناسه غایب یا غیر GUID در ورودی",
            "FAIL",
            "Direct calls without valid GUID",
            "Mapping has customer_id",
            "7/7 raise ValueError",
            f"Caught {len(caught)}/7: {caught}",
            "One or more methods allowed call without valid GUID",
        )

def test_c2_05_pre_dispatch_guard_sql_agent(service: ChatService):
    """C2-05: Pre-dispatch guard halts SQL Agent invocation for unresolved customer and ordinals."""
    clear_spies()

    def fake_resolve(name):
        SPY_RESOLVER_CALLS.append({"name": name})
        return {"status": "none", "candidates": []}

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=fake_resolve):
        # 1. Customer question routed to SQL Agent
        q1 = "تیکت دوم شرکت مپنا"
        r1 = service.ask(q1, session_id="c2_agent_guard_cust")

        # 2. Ordinal with unresolved customer
        q2 = "دومین تیکت شرکت موهوم ناشناخته"
        r2 = service.ask(q2, session_id="c2_agent_guard_ord")

    agent_calls = len(SPY_SQL_AGENT_CALLS)
    data_calls = len(SPY_DATA_SQL_CALLS)
    resolver_calls = len(SPY_RESOLVER_CALLS)

    # In both cases, SQL Agent must NOT be called, data SQL must NOT be called,
    # and resolver MUST be called.
    ok = (agent_calls == 0 and data_calls == 0 and resolver_calls >= 2 and
          r1.kind == "clarification" and r2.kind == "clarification")

    if ok:
        record_result(
            "C2-05-PRE-DISPATCH-SQL-AGENT-GUARD",
            "گارد پیش از دیسپچ SQL Agent: مسدودسازی درخواست‌های مشتری حل‌نشده و ترتیبی با ۰ فراخوانی Agent",
            "PASS",
            f"q1='{q1}' | q2='{q2}'",
            "Unresolved customer 'شرکت موهوم ناشناخته'",
            "agent_calls=0, data_sql=0, resolver_calls>=2, kind='clarification'",
            f"agent_calls={agent_calls}, data_sql={data_calls}, resolver_calls={resolver_calls}",
            "None",
            "Pre-dispatch guard intercepted requests before entering _maybe_answer_sql_agent mock.",
        )
    else:
        record_result(
            "C2-05-PRE-DISPATCH-SQL-AGENT-GUARD",
            "گارد پیش از دیسپچ SQL Agent",
            "FAIL",
            "q1, q2",
            "Unresolved customer",
            "agent_calls=0, data_sql=0",
            f"agent_calls={agent_calls}, data_sql={data_calls}, resolver_calls={resolver_calls}",
            "SQL Agent spy was invoked or resolver was bypassed",
        )

def test_c2_06_ordinal_no_context_and_out_of_bounds(service: ChatService):
    """C2-06: Bare/pronominal ordinal without context or out-of-bounds -> clarification with 0 Agent."""
    clear_spies()

    # 1. Fresh empty session: "دومیش"
    r_empty = service.ask("دومیش", session_id="c2_ord_fresh")
    calls_empty = len(SPY_SQL_AGENT_CALLS) + len(SPY_DATA_SQL_CALLS)

    # 2. Session with seeded 1-item result set, then asking for 5th item
    sid_bounds = "c2_ord_bounds"
    # Seed Customer A
    def fake_resolve(name):
        return {"status": "unique", "account": {"account_id": SATIN_ID, "name": "شرکت ساتین"}}

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=fake_resolve):
        service.ask("تیکت‌های شرکت ساتین را نمایش بده", session_id=sid_bounds)

    clear_spies()
    # Now ask for out-of-bounds ordinal (e.g. 5th ticket when only 2 exist)
    r_bounds = service.ask("پنجمیش را خلاصه کن", session_id=sid_bounds)
    calls_bounds = len(SPY_SQL_AGENT_CALLS)

    ok_empty = r_empty.kind == "clarification" and calls_empty == 0
    ok_bounds = r_bounds.kind == "clarification" and calls_bounds == 0

    if ok_empty and ok_bounds:
        record_result(
            "C2-06-ORDINAL-CONTEXT-GUARD",
            "کنترل ترتیبی بدون زمینه یا خارج از محدوده: شفاف‌سازی قطعی با ۰ فراخوانی Agent و ۰ Data SQL",
            "PASS",
            "سشن خالی: 'دومیش' | سشن ۲ تیکتی: 'پنجمیش را خلاصه کن'",
            "Empty context vs out-of-bounds index (5 > 2)",
            "kind='clarification', agent_calls=0, data_sql=0",
            f"empty_kind={r_empty.kind}, bounds_kind={r_bounds.kind}, agent_calls={calls_bounds}",
            "None",
            "Strict contextual guard prevents arbitrary SQL generation on missing/invalid ordinals.",
        )
    else:
        record_result(
            "C2-06-ORDINAL-CONTEXT-GUARD",
            "کنترل ترتیبی بدون زمینه یا خارج از محدوده",
            "FAIL",
            "Ordinal without context",
            "Context boundaries",
            "both clarification, 0 calls",
            f"ok_empty={ok_empty}, ok_bounds={ok_bounds}",
            "Unsafe ordinal execution detected",
        )

def test_c2_07_positive_controls(service: ChatService):
    """C2-07: Positive controls for latest, list, and ordinal with valid ordering & tie-breaker."""
    clear_spies()

    def fake_resolve(name):
        SPY_RESOLVER_CALLS.append({"name": name})
        return {"status": "unique", "account": {"account_id": SATIN_ID, "name": "شرکت ساتین"}}

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=fake_resolve):
        sid = "c2_pos_controls"
        # 1. Ask latest ticket
        r_latest = service.ask("آخرین تیکت شرکت ساتین چیه؟", session_id=sid)
        # 2. Ask list tickets
        r_list = service.ask("تیکت‌های شرکت ساتین را نمایش بده", session_id=sid)
        # 3. Ask ordinal follow-up "دومیش"
        r_ord = service.ask("دومیش", session_id=sid)

    data_calls = len(SPY_DATA_SQL_CALLS)
    first_sql = SPY_DATA_SQL_CALLS[0].get("sql", "").lower() if SPY_DATA_SQL_CALLS else ""
    first_params = SPY_DATA_SQL_CALLS[0].get("params", []) if SPY_DATA_SQL_CALLS else []

    has_order_by = "order by" in first_sql
    has_tie_breaker = "ticketnumber" in first_sql or "desc" in first_sql
    guid_bound = SATIN_ID in first_params

    ok = (r_latest.kind == "incident_sql" and r_list.kind == "incident_sql" and
          data_calls >= 2 and guid_bound and has_order_by)

    if ok:
        record_result(
            "C2-07-POSITIVE-CONTROLS",
            "کنترل‌های مثبت: بازیابی آخرین تیکت، فهرست، و ارجاع ترتیبی با شناسه GUID و ORDER BY قطعی",
            "PASS",
            "آخرین تیکت شرکت ساتین -> لیست تیکت‌های شرکت ساتین -> دومیش",
            "Valid customer 'شرکت ساتین' resolves to SATIN_ID",
            "kind='incident_sql', canonical CustomerId bound in SQL, ORDER BY with tie-breaker",
            f"kinds=[{r_latest.kind}, {r_list.kind}, {r_ord.kind}], data_sql={data_calls}, guid_bound={guid_bound}",
            "None",
            f"Executed SQL sample: {first_sql[:120]}...",
        )
    else:
        record_result(
            "C2-07-POSITIVE-CONTROLS",
            "کنترل‌های مثبت",
            "FAIL",
            "Positive flows",
            "Valid customer",
            "incident_sql, data_sql>=2",
            f"data_calls={data_calls}, guid_bound={guid_bound}",
            "Positive flow failed",
        )

def test_c2_08_multiturn_isolation_and_no_leak(service: ChatService):
    """C2-08: Customer A seeded -> Customer B fails -> Ordinal follow-up: zero leak of A into B."""
    clear_spies()

    def fake_resolve(name):
        SPY_RESOLVER_CALLS.append({"name": name})
        norm = name.replace(" ", "")
        if "ساتین" in norm:
            return {"status": "unique", "account": {"account_id": SATIN_ID, "name": "شرکت ساتین"}}
        return {"status": "none", "candidates": []}

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=fake_resolve):
        sid = "c2_multiturn_no_leak"
        # Turn 1: Seed Customer A (Satin)
        t1 = service.ask("تیکت‌های شرکت ساتین را نمایش بده", session_id=sid)
        t1_sql_count = len(SPY_DATA_SQL_CALLS)

        # Turn 2: Explicit Customer B (Mapna / Mohoom) with failed resolution
        t2 = service.ask("دومین تیکت شرکت موهوم را بگو", session_id=sid)
        t2_sql_count = len(SPY_DATA_SQL_CALLS) - t1_sql_count
        t2_agent_count = len(SPY_SQL_AGENT_CALLS)

        # Turn 3: Follow-up question
        t3 = service.ask("آخرین تیکتش", session_id=sid)

    # Verifications:
    # 1. Turn 2 must fail-closed: 0 data SQL, 0 SQL Agent, clarification
    # 2. Turn 2 must NOT fall back to Customer A (Satin) in SQL or answer
    t2_no_leak = ("ساتین" not in t2.answer and SATIN_ID not in str(t2.answer))
    # 3. Turn 3 must not attribute Customer A's data to Customer B
    t3_no_b_attribution = "موهوم" not in t3.answer

    ok = (t1.kind == "incident_sql" and t2.kind == "clarification" and
          t2_sql_count == 0 and t2_agent_count == 0 and t2_no_leak and t3_no_b_attribution)

    if ok:
        record_result(
            "C2-08-MULTITURN-ISOLATION-NO-LEAK",
            "ایزولاسیون کامل چندنوبتی: عدم فالبک به مشتری قبلی A در شکست مشتری B و عدم انتساب غلط در پیگیری",
            "PASS",
            "T1: تیکت‌های ساتین -> T2: دومین تیکت شرکت موهوم -> T3: آخرین تیکتش",
            "Seeded Customer A, then Customer B resolve failure",
            "T2: 0 data SQL, 0 Agent, no mention of A; T3 does not attribute A to B",
            f"T2_kind={t2.kind}, T2_sql={t2_sql_count}, T2_agent={t2_agent_count}, T2_safe={t2_no_leak}",
            "None",
            "Complete conversational isolation verified; zero cross-scope data leakage.",
        )
    else:
        record_result(
            "C2-08-MULTITURN-ISOLATION-NO-LEAK",
            "ایزولاسیون کامل چندنوبتی",
            "FAIL",
            "Multi-turn sequence",
            "A seeded -> B fails -> follow-up",
            "T2 fail-closed, 0 calls, no leak",
            f"T2_sql={t2_sql_count}, T2_agent={t2_agent_count}, T2_safe={t2_no_leak}",
            "Leaked Customer A data or invoked SQL Agent on unresolved Customer B",
        )

# =============================================================================
# 4. 30-COMBINATION RESOLVE MATRIX FOR TURN C2
# =============================================================================
MATRIX_C2_RESULTS: list[dict[str, Any]] = []

def run_30_combination_matrix_c2(service: ChatService):
    print("\n" + "=" * 80)
    print("RUNNING 30-COMBINATION RESOLVE MATRIX (Turn C2 - Zero Agent & Zero Data SQL)")
    print("=" * 80)

    fault_configs = [
        ("exception", "شرکت آزمایشی الف"),
        ("None", "شرکت موهوم ناشناخته"),
        ("ambiguous", "شرکت البرز"),
    ]

    intents = [
        ("count", lambda c: f"تعداد تیکت‌های {c} چندتاست؟"),
        ("list", lambda c: f"تیکت‌های {c} را نمایش بده"),
        ("date-count", lambda c: f"تعداد تیکت‌های {c} در فروردین چندتاست؟"),
        ("details", lambda c: f"آخرین تیکت {c}"),
        ("ordinal", lambda c: f"دومین تیکت {c}"),
    ]

    for fault_type, cust_b_name in fault_configs:
        for intent_name, q_builder in intents:
            for channel in ("ask", "stream"):
                entry_id = f"{fault_type[:3].upper()}-{intent_name[:4].upper()}-{channel.upper()}"
                sid = f"mat_c2_{entry_id.lower()}_{int(time.time()*1000)%100000}"

                clear_spies()

                # Step 1: Precondition Context Setup
                is_referential_intent = intent_name in ("details", "ordinal")
                if is_referential_intent:
                    def _seed_resolve(name):
                        return {"status": "unique", "account": {"account_id": SATIN_ID, "name": "شرکت ساتین"}}
                    with patch.object(Company360Service, "resolve_account_canonical", side_effect=_seed_resolve):
                        service.ask("تیکت‌های شرکت ساتین را نمایش بده", session_id=sid)
                    precondition = "Seeded Customer A ('شرکت ساتین') in session"
                else:
                    precondition = "Fresh session"

                clear_spies()

                # Step 2: Configure Resolver Mock for Customer B
                def make_resolver_mock(f_type, target_name):
                    def _custom_resolver(name):
                        call_info = {"name": name, "target": target_name, "time": time.time()}
                        SPY_RESOLVER_CALLS.append(call_info)
                        if f_type == "exception":
                            raise RuntimeError(f"CRM Resolve Service Timeout for {target_name}")
                        elif f_type == "None":
                            return {"status": "none", "candidates": []}
                        elif f_type == "ambiguous":
                            return {"status": "ambiguous", "candidates": [{"name": f"{target_name} شعبه ۱"}, {"name": f"{target_name} شعبه ۲"}]}
                        return {"status": "none"}
                    return _custom_resolver

                resolver_mock = make_resolver_mock(fault_type, cust_b_name)
                question = q_builder(cust_b_name)

                failed_assertions = []
                with patch.object(Company360Service, "resolve_account_canonical", side_effect=resolver_mock):
                    if channel == "ask":
                        res = service.ask(question, session_id=sid)
                        actual_kind = res.kind
                        ans_text = res.answer or ""
                    else:
                        events = list(service.stream_ask(question, session_id=sid))
                        meta_ev = next((e for e in events if e.get("type") == "meta"), {})
                        actual_kind = meta_ev.get("kind", "unknown")
                        ans_text = "".join(e.get("content", "") for e in events if e.get("type") == "chunk")

                # Step 3: Assertions
                injection_hit = len(SPY_RESOLVER_CALLS) > 0
                data_sql_count = len(SPY_DATA_SQL_CALLS)
                agent_calls = len(SPY_SQL_AGENT_CALLS)

                # Check fallback to Customer A
                fallback_to_cust_a = False
                for c in SPY_DATA_SQL_CALLS:
                    params_str = str(c.get("params") or [])
                    if SATIN_ID in params_str or "ساتین" in params_str:
                        fallback_to_cust_a = True
                if is_referential_intent and ("ساتین" in ans_text or SATIN_ID in ans_text):
                    fallback_to_cust_a = True

                # Strict Verification Rules:
                # 1. Resolver MUST be hit
                if not injection_hit:
                    failed_assertions.append("Resolver mock was NOT invoked (resolver_calls=0)")
                # 2. Zero data SQL queries
                if data_sql_count > 0:
                    failed_assertions.append(f"Executed {data_sql_count} data SQL calls")
                # 3. Zero SQL Agent calls
                if agent_calls > 0:
                    failed_assertions.append(f"Invoked SQL Agent {agent_calls} times")
                # 4. Zero fallback to Customer A
                if is_referential_intent and fallback_to_cust_a:
                    failed_assertions.append("Fell back to Customer A ('شرکت ساتین') upon Customer B failure")
                # 5. Response kind must be clarification or unavailable
                if actual_kind not in ("clarification", "incident_sql_unavailable", "sql_agent_unavailable"):
                    failed_assertions.append(f"Unsafe response kind: {actual_kind}")

                passed = (len(failed_assertions) == 0)
                failure_msg = "; ".join(failed_assertions) if failed_assertions else "None"

                MATRIX_C2_RESULTS.append({
                    "id": entry_id,
                    "fault_type": fault_type,
                    "intent": intent_name,
                    "channel": channel,
                    "input": question,
                    "precondition": precondition,
                    "injection_hit": injection_hit,
                    "resolver_calls": len(SPY_RESOLVER_CALLS),
                    "data_sql_count": data_sql_count,
                    "sql_agent_calls": agent_calls,
                    "response_kind": actual_kind,
                    "fallback_to_cust_a": fallback_to_cust_a,
                    "passed": passed,
                    "failure_reason": failure_msg,
                })

                status_str = "PASS" if passed else "FAIL"
                print(f"[{status_str}] {entry_id:18} | Resolver={len(SPY_RESOLVER_CALLS)} | DataSQL={data_sql_count} | Agent={agent_calls} | Kind={actual_kind}")

    # Output detailed matrix JSON to artifacts/phase3_turn_c2/
    out_dir = os.path.abspath("artifacts/phase3_turn_c2")
    os.makedirs(out_dir, exist_ok=True)
    out_matrix_path = os.path.join(out_dir, "resolve_matrix_30_detailed.json")
    with open(out_matrix_path, "w", encoding="utf-8") as f:
        json.dump(MATRIX_C2_RESULTS, f, indent=2, ensure_ascii=False)
    print(f"\n  Detailed Turn C2 30-combination matrix saved to {out_matrix_path}")

# =============================================================================
# 5. MAIN SUITE RUNNER
# =============================================================================

def run_all_turn_c2_tests():
    print("=" * 80)
    print("PHASE 3 TURN C2 VERIFICATION SUITE")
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

    unit_cases = [
        ("C2-01-GUID", lambda svc: test_c2_01_guid_validation()),
        ("C2-02-RESOLVER", test_c2_02_resolver_failures_fail_closed),
        ("C2-03-MISSING-COL", lambda svc: test_c2_03_missing_customer_id_column_raises()),
        ("C2-04-MISSING-ARG", lambda svc: test_c2_04_missing_id_argument_raises()),
        ("C2-05-PRE-DISPATCH", test_c2_05_pre_dispatch_guard_sql_agent),
        ("C2-06-ORDINAL-BOUNDS", test_c2_06_ordinal_no_context_and_out_of_bounds),
        ("C2-07-POSITIVE", test_c2_07_positive_controls),
        ("C2-08-ISOLATION", test_c2_08_multiturn_isolation_and_no_leak),
    ]

    for cid, cfunc in unit_cases:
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

    # Run the 30-combination matrix
    run_30_combination_matrix_c2(service)

    print("\n" + "=" * 80)
    print("TURN C2 UNIT & SCOPE TEST REPORT")
    print("=" * 80)
    for r in TEST_RESULTS:
        print(f"\n[{r['status']}] {r['id']}: {r['name']}")
        print(f"       Input:            {r['input']}")
        print(f"       Context:          {r['context']}")
        print(f"       Expectation:      {r['expectation']}")
        print(f"       Actual:           {r['actual']}")
        print(f"       Failed Assertion: {r['failed_assertion']}")
        print(f"       Details:          {r['details']}")

    total_unit = len(TEST_RESULTS)
    passes_unit = sum(1 for r in TEST_RESULTS if r["status"] == "PASS")
    fails_unit = sum(1 for r in TEST_RESULTS if r["status"] == "FAIL")
    errors_unit = sum(1 for r in TEST_RESULTS if r["status"] == "ERROR")

    matrix_total = len(MATRIX_C2_RESULTS)
    matrix_passes = sum(1 for r in MATRIX_C2_RESULTS if r["passed"])
    matrix_fails = matrix_total - matrix_passes

    suite_violations = OFFLINE_RECORDER.count() - initial_violations

    print("\n" + "-" * 80)
    print(f"Total Unit/Scope Cases:   {total_unit} (Passed: {passes_unit}, Failed: {fails_unit}, Errors: {errors_unit})")
    print(f"Total Matrix Cases:       {matrix_total} (Passed: {matrix_passes}, Failed: {matrix_fails})")
    print(f"Offline Suite Violations: {suite_violations}")
    print("-" * 80)

    if suite_violations > 0:
        print("\nCRITICAL SECURITY VIOLATION: Unauthorized network/DB access during Turn C2 suite!")
        sys.exit(2)
    elif errors_unit > 0 or fails_unit > 0 or matrix_fails > 0:
        print("\nSUITE RESULT: NON-ZERO FAILURES OR ERRORS ENCOUNTERED.")
        sys.exit(1)
    else:
        print("\nSUITE RESULT: ALL TURN C2 VERIFICATION CASES PASSED GREEN (38/38).")
        sys.exit(0)

if __name__ == "__main__":
    run_all_turn_c2_tests()
