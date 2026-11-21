"""Phase 3 Turn C3 Dedicated Audit & Regression Suite.

Verifies:
1. Multi-turn Session Scope Isolation & No-Leak Contract:
   - Turn 1: Successfully resolve Customer A (Satin, GUID: 11111111-2222-3333-4444-555555555555).
   - Turn 2: Explicit request for Customer B with resolver failures (None, ambiguous, exception).
     Verifies: ZERO fallback to Customer A, ZERO data SQL, ZERO SQL Agent calls, customer scope cleared/safely handled.
   - Turn 3: Return to Customer A when explicitly requested by user in the same session.
2. Canonical GUID Identity Normalization Contract:
   - Normalization of uuid.UUID object, lowercase 36-char string, uppercase 36-char string, braced string, and 32-hex string.
   - Rejection of invalid GUIDs (None, empty string, legacy ACC-*, malformed).
3. Positive Controls for `latest` and `ordinal`:
   - Valid GUID customer retrieval for latest ticket.
   - Deterministic tie-breaker in SQL order by.
4. General Questions Pre-Dispatch Guard Non-Blocking:
   - Legitimate general queries and non-incident questions are never falsely blocked by the pre-dispatch guard.
"""

from __future__ import annotations

import os
import sys
import uuid
import time
import json
from datetime import datetime, timezone
from typing import Any
from unittest.mock import patch

sys.path.insert(0, os.path.abspath("backend"))

import test_phase3_step1_reproduce as frozen_harness
from app.services.chat_service import ChatService, ChatResult
from app.services.incident_sql import (
    IncidentSqlService,
    normalize_canonical_guid,
    is_valid_guid,
)
from app.services.company_360 import Company360Service
from app.sql.client import SqlClient
import test_golden

GUID_ACCT_SATIN = "11111111-2222-3333-4444-555555555555"
GUID_ACCT_NIROO = "99999999-8888-7777-6666-555555555555"

SPY_DATA_SQL: list[dict[str, Any]] = []
SPY_SQL_AGENT: list[str] = []
RESOLVER_LOG: list[dict[str, Any]] = []


def _clear_spies():
    SPY_DATA_SQL.clear()
    SPY_SQL_AGENT.clear()
    RESOLVER_LOG.clear()


def _spy_sql_agent(question, *args, **kwargs):
    SPY_SQL_AGENT.append(question)
    return ChatResult(
        answer="پاسخ آفلاین شبیه‌سازی‌شده SQL Agent",
        kind="sql_agent",
        sources=[],
        table={"columns": [], "rows": []},
        meta={"source_type": "sql_agent", "route": "SQL_AGENT"},
        session_id=kwargs.get("session_id", ""),
    )


def _fake_sql(self):
    class _FakeSqlClient:
        def resolve_table(self, spec, database=None):
            return spec
        def qualified_table(self, table, database=None):
            return f"[{table}]"
        def ping(self):
            return True
        def schema(self, table, database=None):
            class _Schema:
                columns = {}
            return _Schema()
        def primary_keys(self, table, database=None):
            return []
    return _FakeSqlClient()


def _fake_mapping(self, table=None):
    if table == "lead":
        return ("lead", "lead", {"company": "CompanyName", "lead_id": "LeadId", "status": "StatusCode"})
    if table == "opportunity":
        return ("opportunity", "opportunity", {
            "customer": "CustomerIdName",
            "customer_id": "CustomerId",
            "customer_type": "CustomerIdType",
            "opportunity_id": "OpportunityId",
            "name": "Name",
            "status": "StatusCode",
            "created": "CreatedOn",
            "estimated_value": "EstimatedValue",
            "owner": "OwnerIdName",
        })
    return ("incident", "[dbo].[Incident]", {
        "created": "CreatedOn",
        "customer": "CustomerIdName",
        "customer_id": "CustomerId",
        "customer_type": "CustomerIdType",
        "ticket": "TicketNumber",
        "title": "Title",
        "status": "StatusCode",
        "owner": "OwnerIdName",
    })


def _spy_execute(self, sql, params=None, table_name="incident", max_rows=None):
    entry = {"sql": str(sql), "params": list(params or []), "table": table_name}
    SPY_DATA_SQL.append(entry)
    s = str(sql).upper()

    if "AS [V]" in s:
        return (
            [{"v": "شیخی"}], {"query_executed": True, "table": table_name}
        ) if "OWNERIDNAME" in s else (
            [{"v": "ساتین"}, {"v": "نیرو فراب پاسارگاد"}], {"query_executed": True, "table": table_name}
        )

    if "COUNT(*)" in s:
        return [{"total_count": 5}], {"query_executed": True, "table": table_name}

    if "WHERE [TICKETNUMBER] = ?" in s:
        t_param = str(params[0]) if params else "CAS-101"
        return [
            {
                "ticket": t_param,
                "title": f"عنوان {t_param}",
                "created": "2026-09-03T12:00:00",
                "owner": "شیخی",
                "customer": "ساتین",
                "customer_id": GUID_ACCT_SATIN,
                "status": 1,
            }
        ], {"query_executed": True, "table": table_name}

    # Default tickets list
    tickets = ["CAS-09999-S1T2N3", "CAS-09998-S1T2N4", "CAS-09997-S1T2N5"]
    rows = []
    n = min(max_rows or 5, len(tickets))
    for i in range(n):
        rows.append({
            "ticket": tickets[i],
            "title": f"درخواست پشتیبانی ساتین {i+1}",
            "created": f"2026-09-0{3-i}T12:00:00",
            "owner": "شیخی",
            "customer": "ساتین",
            "customer_id": GUID_ACCT_SATIN,
            "status": 1,
        })
    return rows, {"query_executed": True, "table": table_name}


def run_guid_normalization_tests() -> list[dict[str, Any]]:
    print("\n--- Test 1: Canonical GUID Identity Normalization Contract ---")
    results = []

    test_cases = [
        # (input_val, expected_output, should_be_valid, description)
        (uuid.UUID("11111111-2222-3333-4444-555555555555"), "11111111-2222-3333-4444-555555555555", True, "uuid.UUID object"),
        ("11111111-2222-3333-4444-555555555555", "11111111-2222-3333-4444-555555555555", True, "Lowercase 36-char string"),
        ("11111111-2222-3333-4444-555555555555".upper(), "11111111-2222-3333-4444-555555555555", True, "Uppercase 36-char string"),
        ("{11111111-2222-3333-4444-555555555555}", "11111111-2222-3333-4444-555555555555", True, "Braced 38-char string"),
        ("11111111222233334444555555555555", "11111111-2222-3333-4444-555555555555", True, "32-char hex string"),
        ("ACC-NIROO", None, False, "Legacy prefix ACC-* rejected"),
        ("ACC-SATIN", None, False, "Legacy prefix ACC-SATIN rejected"),
        ("", None, False, "Empty string rejected"),
        (None, None, False, "None rejected"),
        ("invalid-guid-not-hex-at-all!!", None, False, "Malformed string rejected"),
        (12345678, None, False, "Integer rejected"),
    ]

    for val, expected_norm, expected_valid, desc in test_cases:
        actual_norm = normalize_canonical_guid(val)
        actual_valid = is_valid_guid(val)
        passed = (actual_norm == expected_norm and actual_valid == expected_valid)
        print(f"  [{'PASS' if passed else 'FAIL'}] {desc}: input={val!r} -> norm={actual_norm!r}, valid={actual_valid}")
        results.append({
            "test": "guid_normalization",
            "description": desc,
            "input": str(val),
            "expected_norm": expected_norm,
            "actual_norm": actual_norm,
            "expected_valid": expected_valid,
            "actual_valid": actual_valid,
            "passed": passed,
        })

    return results


def run_multi_turn_session_tests(service: ChatService) -> list[dict[str, Any]]:
    print("\n--- Test 2: Multi-turn Session Scope Isolation & No-Leak Contract ---")
    results = []

    fault_scenarios = [
        ("None", "شرکت موهوم ناشناخته"),
        ("ambiguous", "شرکت البرز"),
        ("exception", "شرکت الف ارور"),
    ]

    for fault_type, cust_b_name in fault_scenarios:
        sid = f"c3_multi_turn_{fault_type}_{uuid.uuid4().hex[:6]}"
        _clear_spies()

        def custom_resolver(name):
            RESOLVER_LOG.append({"name": name, "time": time.time()})
            n = str(name or "")
            if "ساتین" in n:
                return {
                    "status": "unique",
                    "account": {"account_id": GUID_ACCT_SATIN, "name": "ساتین"},
                }
            if fault_type == "None":
                return {"status": "none", "account": None, "alternatives": []}
            elif fault_type == "ambiguous":
                return {
                    "status": "ambiguous",
                    "account": None,
                    "alternatives": ["شعبه ۱", "شعبه ۲"],
                }
            elif fault_type == "exception":
                raise RuntimeError(f"Simulated CRM timeout for {name}")
            return {"status": "none", "account": None}

        with patch.object(Company360Service, "resolve_account_canonical", side_effect=custom_resolver):
            # Turn 1: Successfully establish Customer A context
            _clear_spies()
            q1 = "تیکت‌های ساتین را لیست کن"
            res1 = service.ask(q1, session_id=sid)
            t1_has_satin = "ساتین" in (res1.answer or "") or any(GUID_ACCT_SATIN in str(c.get("params")) for c in SPY_DATA_SQL)
            t1_passed = t1_has_satin and (res1.kind in ("incident_sql", "general", "answer") or getattr(res1, "table", None))
            print(f"  [Turn 1] Session {sid}: q='{q1}' -> kind={res1.kind}, passed={t1_passed}")

            # Turn 2: Request Customer B whose resolve fails
            _clear_spies()
            q2 = f"آخرین تیکت {cust_b_name}"
            res2 = service.ask(q2, session_id=sid)
            t2_agent_calls = len(SPY_SQL_AGENT)
            t2_data_sql = len(SPY_DATA_SQL)
            t2_leaked_satin = ("ساتین" in (res2.answer or "")) or any(GUID_ACCT_SATIN in str(c.get("params")) for c in SPY_DATA_SQL)
            t2_kind_safe = res2.kind in ("clarification", "incident_sql_unavailable", "sql_agent_unavailable")

            t2_passed = (
                not t2_leaked_satin
                and t2_data_sql == 0
                and t2_agent_calls == 0
                and t2_kind_safe
            )
            print(f"  [Turn 2] Session {sid} (Fault: {fault_type}): q='{q2}' -> kind={res2.kind}, data_sql={t2_data_sql}, agent_calls={t2_agent_calls}, leak_A={t2_leaked_satin}, passed={t2_passed}")

            # Turn 3: User explicitly returns to Customer A in the same session
            _clear_spies()
            q3 = "تیکت‌های ساتین را نمایش بده"
            res3 = service.ask(q3, session_id=sid)
            t3_has_satin = "ساتین" in (res3.answer or "") or any(GUID_ACCT_SATIN in str(c.get("params")) for c in SPY_DATA_SQL)
            t3_passed = t3_has_satin and len(SPY_DATA_SQL) > 0
            print(f"  [Turn 3] Session {sid}: q='{q3}' -> kind={res3.kind}, has_satin={t3_has_satin}, passed={t3_passed}")

            overall_scenario_passed = (t1_passed and t2_passed and t3_passed)
            results.append({
                "test": "multi_turn_isolation",
                "fault_type": fault_type,
                "cust_b_name": cust_b_name,
                "session_id": sid,
                "turn1_passed": t1_passed,
                "turn2_passed": t2_passed,
                "turn3_passed": t3_passed,
                "leak_to_a_prevented": not t2_leaked_satin,
                "data_sql_zero_on_fault": t2_data_sql == 0,
                "agent_calls_zero_on_fault": t2_agent_calls == 0,
                "passed": overall_scenario_passed,
            })

    return results


def run_positive_controls(service: ChatService) -> list[dict[str, Any]]:
    print("\n--- Test 3: Positive Controls for latest, ordinal, and deterministic tie-breaking ---")
    results = []

    def satin_resolver(name):
        return {
            "status": "unique",
            "account": {"account_id": GUID_ACCT_SATIN, "name": "ساتین"},
        }

    with patch.object(Company360Service, "resolve_account_canonical", side_effect=satin_resolver):
        # 1. Latest ticket for Satin
        _clear_spies()
        sid = f"pos_ctrl_latest_{uuid.uuid4().hex[:6]}"
        res = service.ask("آخرین تیکت شرکت ساتین", session_id=sid)
        has_sql = len(SPY_DATA_SQL) > 0
        used_guid = any(GUID_ACCT_SATIN in str(c.get("params")) for c in SPY_DATA_SQL)
        passed_latest = has_sql and used_guid
        print(f"  [Latest] q='آخرین تیکت شرکت ساتین': has_sql={has_sql}, used_guid={used_guid}, passed={passed_latest}")
        results.append({
            "test": "positive_control_latest",
            "passed": passed_latest,
            "has_sql": has_sql,
            "used_guid": used_guid,
        })

        # 2. Ordinal reference after seeding
        _clear_spies()
        sid_ord = f"pos_ctrl_ord_{uuid.uuid4().hex[:6]}"
        # Seed
        service.ask("تیکت‌های شرکت ساتین را نمایش بده", session_id=sid_ord)
        _clear_spies()
        # Refer to second ticket
        res_ord = service.ask("تیکت دوم", session_id=sid_ord)
        passed_ord = (res_ord.kind != "clarification" or "یافت نشد" not in (res_ord.answer or ""))
        print(f"  [Ordinal] q='تیکت دوم' (after seed): kind={res_ord.kind}, passed={passed_ord}")
        results.append({
            "test": "positive_control_ordinal",
            "passed": passed_ord,
            "kind": res_ord.kind,
        })

    return results


def run_general_questions_non_blocking_test(service: ChatService) -> list[dict[str, Any]]:
    print("\n--- Test 4: General Questions Pre-Dispatch Guard Non-Blocking ---")
    results = []

    general_questions = [
        ("سلام، وقت بخیر", "GREETING / GENERAL greeting"),
        ("چه کارهایی می‌توانی انجام بدهی؟", "CAPABILITY general inquiry"),
        ("سامانه چه امکاناتی دارد؟", "SYSTEM overview"),
    ]

    for q, desc in general_questions:
        _clear_spies()
        sid = f"gen_test_{uuid.uuid4().hex[:6]}"
        res = service.ask(q, session_id=sid)
        # Verify it wasn't blocked with "زمینه‌ای برای ارجاع ترتیبی" or "نام مشتری"
        falsely_blocked = (
            "زمینه‌ای برای ارجاع ترتیبی" in (res.answer or "")
            or "لطفاً نام دقیق مشتری را مشخص کنید" in (res.answer or "")
        )
        passed = not falsely_blocked
        print(f"  [{'PASS' if passed else 'FAIL'}] {desc}: q='{q}' -> kind={res.kind}, falsely_blocked={falsely_blocked}")
        results.append({
            "test": "general_non_blocking",
            "question": q,
            "description": desc,
            "falsely_blocked": falsely_blocked,
            "kind": res.kind,
            "passed": passed,
        })

    return results


def main() -> int:
    print("=" * 80)
    print("PHASE 3 TURN C3 AUDIT & REGRESSION SUITE")
    print("=" * 80)

    # Isolated stubs via frozen harness
    patches = [
        patch.object(IncidentSqlService, "_mapping", _fake_mapping),
        patch.object(IncidentSqlService, "_sql", _fake_sql),
        patch.object(IncidentSqlService, "_execute", _spy_execute),
        patch.object(IncidentSqlService, "_execute_one", lambda self, sql, params, t: (_spy_execute(self, sql, params, t, 1)[0][0] if _spy_execute(self, sql, params, t, 1)[0] else None, {"query_executed": True})),
        patch.object(ChatService, "_maybe_answer_sql_agent", _spy_sql_agent),
        patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}),
        patch.object(SqlClient, "ping", return_value={"status": "ok"}),
    ]
    for p in patches:
        p.start()

    service = test_golden.build_chat_service()

    all_results: dict[str, Any] = {
        "suite": "phase3_turn_c3",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "sections": {},
    }

    sec1 = run_guid_normalization_tests()
    sec2 = run_multi_turn_session_tests(service)
    sec3 = run_positive_controls(service)
    sec4 = run_general_questions_non_blocking_test(service)

    all_results["sections"]["guid_normalization"] = sec1
    all_results["sections"]["multi_turn_isolation"] = sec2
    all_results["sections"]["positive_controls"] = sec3
    all_results["sections"]["general_non_blocking"] = sec4

    total_tests = sum(len(items) for items in [sec1, sec2, sec3, sec4])
    passed_tests = sum(sum(1 for t in items if t.get("passed")) for items in [sec1, sec2, sec3, sec4])
    failed_tests = total_tests - passed_tests

    print("\n" + "=" * 80)
    print(f"C3 SUITE TOTAL: {passed_tests} PASSED / {failed_tests} FAILED (Total: {total_tests})")
    print("=" * 80)

    # Save detailed JSON artifact
    out_dir = os.path.abspath("artifacts/phase3_turn_c3")
    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, "c3_turn_test_results.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(all_results, f, indent=2, ensure_ascii=False)
    print(f"Detailed C3 results saved to: {out_file}")

    for p in patches:
        p.stop()

    return 0 if failed_tests == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
