"""Integration and acceptance tests for Context and Follow-up reliability.

Covers the three real conversation scenarios:
  A: «تعداد تیکتهای خانم خراسانی» -> «آخرین تیکتش»
  B: «آخرین تیکت خانم خراسانی»
  C: «فرصتهای نیرو فراب» -> «خلاصه کن» -> «فرصت اولش»

Additional regression and contract requirements:
  - Shared surname disambiguation (clarification on multiple matches, no silent auto-pick)
  - Ordinal reference resolution («اولش», «اولینش», «دومیش», «سومیش», «آخریش»)
  - Out of range and missing context guards
  - Domain isolation and scope preservation (owner vs customer non-destructive)
  - Session isolation and unauthorized record rejection
  - Full parity between ask and stream_ask

Run from repository root:
    python backend/test_context_followup.py
"""

from __future__ import annotations

import os
import re
import sys
import uuid
from contextlib import contextmanager
from datetime import date
from typing import Any

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, "backend")

# 1. Activate fail-fast offline isolation guard before any app imports
from test_offline_guard import install_early_offline_guards
install_early_offline_guards()

from app.core.config import get_settings
from app.services.company_360 import Company360Service
from app.services.incident_sql import (
    IncidentSqlService as _S,
    clear_optionset_cache,
)
from app.sql_agent import catalog
from test_golden import build_chat_service

FAILURES: list[str] = []


def check(label: str, actual: Any, expected: Any) -> None:
    if actual == expected:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def check_true(label: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {str(detail)[:240]}")
        FAILURES.append(label)


# -----------------------------------------------------------------------------
# Synthetic Data Fixtures (purely synthetic, offline)
# -----------------------------------------------------------------------------
GUID_OPP_1 = "11111111-0000-0000-0000-000000000001"
GUID_OPP_2 = "11111111-0000-0000-0000-000000000002"
GUID_OPP_3 = "11111111-0000-0000-0000-000000000003"

INC_KH_1 = {
    "ticket": "CAS-KH-01",
    "title": "درخواست تغییر دسترسی سامانه",
    "description": "دسترسی کاربر در پرتال تغییر کند.",
    "created": "2026-08-01T10:00:00",
    "owner": "زهرا خراسانی",
    "customer": "نیرو فراب",
    "status": 1,
    "state": 0,
}
INC_KH_2 = {
    "ticket": "CAS-KH-02",
    "title": "پیگیری ارتقای سرور داده",
    "description": "ارتقا با موفقیت انجام شد.",
    "created": "2026-09-15T12:00:00",
    "owner": "زهرا خراسانی",
    "customer": "نیرو فراب",
    "status": 2,
    "state": 1,
}
INC_SATIN_1 = {
    "ticket": "CAS-ST-01",
    "title": "پشتیبانی شبکه ساتین",
    "description": "بررسی اتصال پورت شبکه ساتین.",
    "created": "2026-09-02T11:00:00",
    "owner": "علی شیخی",
    "customer": "ساتین",
    "status": 1,
    "state": 0,
}
ALL_INCIDENTS = [INC_KH_1, INC_KH_2, INC_SATIN_1]

# Synthetic 360 card for the possessive follow-up acceptance scenario:
# Turn 1 «اطلاعات شرکت ساتین» -> Turn 2 «تعداد تیکت هایش چندتاست؟».
CARD_SATIN = {
    "account": {"account_id": "A-SATIN", "name": "ساتین"},
    "tickets": [INC_SATIN_1],
    "contacts": [],
    "opportunities": [],
    "activities": [],
}

OPP_NF_1 = {
    "opportunity_id": GUID_OPP_1,
    "name": "فرصت پروژه اول نیرو فراب",
    "customer": "نیرو فراب",
    "customer_id": "نیرو فراب",
    "status": 1,
    "status_code": 1,
    "estimated_value": 1000000,
    "created": "2026-09-10T08:00:00",
    "close_by": "2026-10-01",
    "owner": "علی شیخی",
}
OPP_NF_2 = {
    "opportunity_id": GUID_OPP_2,
    "name": "فرصت پروژه دوم نیرو فراب",
    "customer": "نیرو فراب",
    "customer_id": "نیرو فراب",
    "status": 3,
    "status_code": 3,
    "estimated_value": 2500000,
    "created": "2026-09-05T09:00:00",
    "close_by": "2026-10-15",
    "owner": "علی شیخی",
}
OPP_NF_3 = {
    "opportunity_id": GUID_OPP_3,
    "name": "فرصت پروژه سوم نیرو فراب",
    "customer": "نیرو فراب",
    "customer_id": "نیرو فراب",
    "status": 2,
    "status_code": 2,
    "estimated_value": 500000,
    "created": "2026-09-01T10:00:00",
    "close_by": "2026-11-01",
    "owner": "علی شیخی",
}
GUID_OPP_ALF_1 = "22222222-0000-0000-0000-000000000001"
OPP_ALF_1 = {
    "opportunity_id": GUID_OPP_ALF_1,
    "name": "فرصت ارتقای سیستم شرکت الف",
    "customer": "شرکت الف",
    "customer_id": "شرکت الف",
    "status": 1,
    "status_code": 1,
    "estimated_value": 3000000,
    "created": "2026-09-08T14:30:00",
    "close_by": "2026-11-15",
    "owner": "علی شیخی",
    "description": "پروژه ارتقای تجهیزات شبکه شرکت الف",
}
ALL_OPPORTUNITIES = [OPP_NF_1, OPP_NF_2, OPP_NF_3, OPP_ALF_1]

MAPPING_INC = (
    "incident",
    "[dbo].[Incident]",
    {
        "ticket": "TicketNumber",
        "title": "Title",
        "description": "Description",
        "created": "CreatedOn",
        "owner": "OwnerIdName",
        "customer": "CustomerIdName",
        "status": "StatusCode",
        "state": "StateCode",
    },
)
MAPPING_OPP = (
    "opportunity",
    "[dbo].[OpportunityBase]",
    {
        "opportunity_id": "OpportunityId",
        "name": "Name",
        "customer": "CustomerIdName",
        "status": "StatusCode",
        "estimated_value": "EstimatedValue",
        "created": "CreatedOn",
        "close_by": "CloseBy",
        "owner": "OwnerIdName",
    },
)


class FakeSqlClient:
    def resolve_table(self, spec, database=None):
        return "StringMap"

    def qualified_table(self, table, database=None):
        return f"[dbo].[{table}]"


@contextmanager
def synthetic_stubs(extra_owners: list[str] | None = None):
    """Context manager setting up deterministic stubs for incident and opportunity queries."""
    owners_list = ["زهرا خراسانی", "علی شیخی"]
    if extra_owners:
        owners_list.extend(extra_owners)

    customers_list = ["نیرو فراب", "ساتین", "شرکت الف"]

    def _mapping_func(self, table=None):
        if table == "opportunity":
            return MAPPING_OPP
        return MAPPING_INC

    def _execute_func(self, sql, params, table, max_rows):
        meta = {"source_type": "stub", "table": table, "query_executed": True}
        s = sql.upper()

        # StringMap status resolution
        if table == "StringMap" or "STRINGMAP" in s:
            codes = [str(p) for p in (params or [])[2:] if str(p).isdigit()]
            return ([{"code": c, "label": "باز" if c == "1" else "بسته" if c == "2" else "برنده"}
                     for c in (codes or ["1", "2", "3"])], meta)

        # Distinct entities
        if "AS [V]" in s:
            if "OWNERIDNAME" in s:
                return ([{"v": o} for o in owners_list], meta)
            return ([{"v": c} for c in customers_list], meta)

        # Incident queries
        if table == "Incident" or "INCIDENT" in s:
            # By TicketNumber
            if "TICKETNUMBER" in s and re.search(r"\[TICKETNUMBER\]\s*=\s*\?", s) and "LIKE" not in s:
                target = str((params or [""])[0] or "").strip()
                matches = [dict(r) for r in ALL_INCIDENTS if r["ticket"] == target]
                return (matches, meta)

            # COUNT(*)
            if "COUNT(*)" in s:
                p_text = " ".join(str(p) for p in (params or []))
                for o in owners_list:
                    if o in p_text:
                        matched = [r for r in ALL_INCIDENTS if r["owner"] == o]
                        return ([{"total_count": len(matched)}], meta)
                for c in customers_list:
                    if c in p_text:
                        matched = [r for r in ALL_INCIDENTS if r["customer"] == c]
                        return ([{"total_count": len(matched)}], meta)
                return ([{"total_count": len(ALL_INCIDENTS)}], meta)

            # TOP 1 latest
            if "TOP 1" in s:
                p_text = " ".join(str(p) for p in (params or []))
                matches = list(ALL_INCIDENTS)
                for o in owners_list:
                    if o in p_text:
                        matches = [r for r in matches if r["owner"] == o]
                        break
                for c in customers_list:
                    if c in p_text:
                        matches = [r for r in matches if r["customer"] == c]
                        break
                matches.sort(key=lambda r: (r["created"], r["ticket"]), reverse=True)
                return ([dict(matches[0])] if matches else [], meta)

            # TOP N list
            m = re.search(r"TOP (\d+)", s)
            limit = int(m.group(1)) if m else 50
            matches = list(ALL_INCIDENTS)
            matches.sort(key=lambda r: (r["created"], r["ticket"]), reverse=True)
            return ([dict(r) for r in matches[:limit]], meta)

        # Opportunity queries
        if table == "Opportunity" or "OPPORTUNITY" in s:
            if "OPPORTUNITYID" in s and ("= ?" in s or "IN (" in s):
                targets = {str(p).strip() for p in (params or []) if str(p).strip()}
                found = [dict(r) for r in ALL_OPPORTUNITIES if r["opportunity_id"] in targets]
                return (found, meta)

            p_text = " ".join(str(p) for p in (params or []))
            matches = list(ALL_OPPORTUNITIES)
            for c in customers_list:
                if c in p_text:
                    matches = [r for r in matches if r["customer"] == c]
                    break

            if "COUNT(*)" in s:
                return ([{"total_count": len(matches)}], meta)

            m = re.search(r"TOP (\d+)", s)
            limit = int(m.group(1)) if m else 50
            matches.sort(key=lambda r: (r["created"], r["opportunity_id"]), reverse=True)
            return ([dict(r) for r in matches[:limit]], meta)

        return ([], meta)

    clear_optionset_cache()
    from app.services.incident_sql import _ENTITY_LIST_CACHE
    _ENTITY_LIST_CACHE.clear()

    from unittest.mock import patch
    with patch.object(_S, "_mapping", _mapping_func), \
         patch.object(_S, "_execute", _execute_func), \
         patch.object(_S, "_sql", lambda self: FakeSqlClient()):
        try:
            yield
        finally:
            clear_optionset_cache()
            _ENTITY_LIST_CACHE.clear()


@contextmanager
def satin_360_stubs():
    """Offline Company360Service stub for the synthetic «ساتین» account."""

    def _card(name):
        return CARD_SATIN if "ساتین" in str(name or "") else None

    from unittest.mock import patch

    with patch.object(Company360Service, "resolve_account_canonical",
                      lambda self, name: {"status": "unique",
                                          "account": dict(CARD_SATIN["account"]),
                                          "alternatives": []}
                      if _card(name) else
                      {"status": "none", "account": None, "alternatives": []}), \
         patch.object(Company360Service, "build", lambda self, name: _card(name)), \
         patch.object(Company360Service, "build_by_id", lambda self, acc_id: CARD_SATIN), \
         patch.object(Company360Service, "latest_tickets",
                      lambda self, acc_id, limit=5: [dict(t) for t in CARD_SATIN["tickets"]]), \
         patch.object(Company360Service, "opportunity_count", lambda self, acc: 0), \
         patch.object(Company360Service, "latest_opportunities",
                      lambda self, acc, limit=1: []), \
         patch.object(Company360Service, "latest_activities",
                      lambda self, acc, limit=1: []):
        yield


# -----------------------------------------------------------------------------
# Test Cases
# -----------------------------------------------------------------------------
def test_scenario_a():
    """Scenario A:
    «تعداد تیکتهای خانم خراسانی» -> «آخرین تیکتش»
    """
    print("\n--- Test Scenario A ---")
    service = build_chat_service()
    sid = str(uuid.uuid4())

    with synthetic_stubs():
        # Turn 1
        res1 = service.ask("تعداد تیکتهای خانم خراسانی", session_id=sid)
        check("Turn 1 kind", res1.kind, "incident_sql")
        check("Turn 1 route", res1.meta.get("route"), "INCIDENT_OWNER_SQL")
        check_true("Turn 1 count is 2", "2" in res1.answer, res1.answer)
        check_true("Turn 1 mentions owner", "زهرا خراسانی" in res1.answer or "خراسانی" in res1.answer, res1.answer)

        # Context after turn 1 should preserve owner scope
        ctx1 = service._sessions.get_conversation_context(sid) or {}
        check("Turn 1 context owner preserved", (ctx1.get("owner") or {}).get("name"), "زهرا خراسانی")

        # Turn 2: Follow-up possessive latest
        res2 = service.ask("آخرین تیکتش", session_id=sid)
        check("Turn 2 kind", res2.kind, "incident_sql")
        check_true("Turn 2 answers with latest ticket", "CAS-KH-02" in res2.answer, res2.answer)
        check_true("Turn 2 mentions owner name", "زهرا خراسانی" in res2.answer, res2.answer)


def test_scenario_b():
    """Scenario B:
    «آخرین تیکت خانم خراسانی»
    """
    print("\n--- Test Scenario B ---")
    service = build_chat_service()
    sid = str(uuid.uuid4())

    with synthetic_stubs():
        res = service.ask("آخرین تیکت خانم خراسانی", session_id=sid)
        check("Scenario B kind", res.kind, "incident_sql")
        check_true("Scenario B answers with latest ticket", "CAS-KH-02" in res.answer, res.answer)
        check_true("Scenario B mentions owner name", "زهرا خراسانی" in res.answer, res.answer)


def test_scenario_c():
    """Scenario C:
    «فرصتهای نیرو فراب» -> «خلاصه کن» -> «فرصت اولش»
    """
    print("\n--- Test Scenario C ---")
    service = build_chat_service()
    sid = str(uuid.uuid4())

    with synthetic_stubs():
        # Turn 1: List opportunities
        res1 = service.ask("فرصتهای نیرو فراب", session_id=sid)
        check("Turn 1 kind", res1.kind, "incident_sql")
        check_true("Turn 1 has rows", "فرصت پروژه اول نیرو فراب" in res1.answer, res1.answer)

        # Turn 2: Clarification or summary request
        res2 = service.ask("خلاصه کن", session_id=sid)
        # Should ask which one or summarize while preserving the set
        check("Turn 2 kind", res2.kind in ("clarification", "incident_sql"), True)

        # Turn 3: «فرصت اولش» refers to first item of previous list
        res3 = service.ask("فرصت اولش", session_id=sid)
        check("Turn 3 kind", res3.kind, "incident_sql")
        check_true("Turn 3 binds GUID of first opportunity", GUID_OPP_1 in res3.answer or "پروژه اول" in res3.answer, res3.answer)


def test_shared_surname_ambiguity():
    """When multiple owners share a surname (e.g. زهرا خراسانی and مریم خراسانی):
    The system must ask for clarification and NEVER silently auto-pick.
    """
    print("\n--- Test Shared Surname Ambiguity ---")
    service = build_chat_service()
    sid = str(uuid.uuid4())

    # Add a second owner with the same surname
    with synthetic_stubs(extra_owners=["مریم خراسانی"]):
        # 1. Count question with ambiguous surname
        res1 = service.ask("تعداد تیکتهای خانم خراسانی", session_id=sid)
        check("Ambiguous count kind", res1.kind, "clarification")
        check_true("Mentions both names or asks for clarification",
                   "زهرا خراسانی" in res1.answer and "مریم خراسانی" in res1.answer, res1.answer)

        # 2. Latest question with ambiguous surname
        sid2 = str(uuid.uuid4())
        res2 = service.ask("آخرین تیکت خانم خراسانی", session_id=sid2)
        check("Ambiguous latest kind", res2.kind, "clarification")
        check_true("Clarification mentions candidates",
                   "زهرا خراسانی" in res2.answer and "مریم خراسانی" in res2.answer, res2.answer)


def test_ordinals_and_references():
    """Test references: «اولش», «دومیش», «سومیش», «آخریش»."""
    print("\n--- Test Ordinals and References ---")
    service = build_chat_service()
    sid = str(uuid.uuid4())

    with synthetic_stubs():
        # List 3 opportunities
        service.ask("فرصتهای نیرو فراب", session_id=sid)

        # «فرصت دومیش» -> 2nd opp
        r2 = service.ask("فرصت دومیش", session_id=sid)
        check("دومیش kind", r2.kind, "incident_sql")
        check_true("دومیش binds 2nd opp", GUID_OPP_2 in r2.answer or "پروژه دوم" in r2.answer, r2.answer)

        # «فرصت آخریش» -> 3rd opp (last)
        r3 = service.ask("فرصت آخریش", session_id=sid)
        check("آخریش kind", r3.kind, "incident_sql")
        check_true("آخریش binds 3rd opp (last)", GUID_OPP_3 in r3.answer or "پروژه سوم" in r3.answer, r3.answer)

        # Out of bounds: «فرصت چهارمش» (only 3 in list)
        r4 = service.ask("فرصت چهارمش", session_id=sid)
        check("Out of bounds kind", r4.kind, "clarification")

        # In a fresh session without a list, «فرصت اولش» must clarify, not guess!
        fresh_sid = str(uuid.uuid4())
        r_fresh = service.ask("فرصت اولش", session_id=fresh_sid)
        check("Fresh session ordinal kind", r_fresh.kind, "clarification")


def test_scope_preservation_and_isolation():
    """Test that:
    1. Owner and customer scope do not wipe each other out.
    2. Fresh session cannot access another session's scope.
    """
    print("\n--- Test Scope Preservation & Session Isolation ---")
    service = build_chat_service()
    sid1 = str(uuid.uuid4())
    sid2 = str(uuid.uuid4())

    with synthetic_stubs():
        # Session 1 sets customer focus via deterministic route
        # (INCIDENT_OWNER_SQL -> disambiguate_entity -> customer)
        service.ask("تعداد تیکتهای نیرو فراب", session_id=sid1)
        ctx1 = service._sessions.get_conversation_context(sid1) or {}
        check("Customer set in sid1", (ctx1.get("customer") or {}).get("name"), "نیرو فراب")

        # Session 1 then sets owner focus
        service.ask("تعداد تیکتهای خانم خراسانی", session_id=sid1)
        ctx1_after = service._sessions.get_conversation_context(sid1) or {}
        check("Owner set in sid1", (ctx1_after.get("owner") or {}).get("name"), "زهرا خراسانی")
        check("Customer NOT wiped out in sid1", (ctx1_after.get("customer") or {}).get("name"), "نیرو فراب")

        # Session 2 has no scope; asking «آخرین تیکتش» must clarify
        r_s2 = service.ask("آخرین تیکتش", session_id=sid2)
        check("Session 2 has no scope -> clarify", r_s2.kind, "clarification")


def test_ask_stream_parity():
    """Test that stream_ask produces identical semantic resolution and results as ask."""
    print("\n--- Test Ask vs Stream Parity ---")
    service = build_chat_service()

    with synthetic_stubs():
        # Scenario B via ask
        sid_ask = str(uuid.uuid4())
        res_ask = service.ask("آخرین تیکت خانم خراسانی", session_id=sid_ask)

        # Scenario B via stream
        sid_stream = str(uuid.uuid4())
        events = list(service.stream_ask("آخرین تیکت خانم خراسانی", session_id=sid_stream))
        meta_event = next((e for e in events if e.get("type") == "meta"), {})
        chunks = [e.get("content", "") for e in events if e.get("type") == "chunk"]
        stream_answer = "".join(chunks)

        check("Stream kind parity", meta_event.get("kind"), res_ask.kind)
        check_true("Stream answer contains ticket", "CAS-KH-02" in stream_answer, stream_answer)
        check_true("Stream answer contains owner", "زهرا خراسانی" in stream_answer, stream_answer)


def test_standalone_ordinals_opportunity():
    """Test Standalone Ordinals & Domain Stickiness in Opportunity domain:
    Turn 1: Get list of opportunities.
    Turn 2: «اولیش» -> First record summary + ID, domain preserved.
    Turn 3: «دومی را» -> Second record.
    Turn 4: «آخریش» -> Last record.
    """
    print("\n--- Test Standalone Ordinals & Domain Stickiness ---")
    service = build_chat_service()
    sid = str(uuid.uuid4())

    with synthetic_stubs():
        r1 = service.ask("فرصتهای نیرو فراب", session_id=sid)
        check("Turn 1 kind is incident_sql", r1.kind, "incident_sql")

        r2 = service.ask("اولیش", session_id=sid)
        check("Turn 2 (اولیش) kind is incident_sql", r2.kind, "incident_sql")
        check_true("Turn 2 binds 1st opp GUID", GUID_OPP_1 in r2.answer or "فرصت پروژه اول" in r2.answer, r2.answer)

        r3 = service.ask("دومی را", session_id=sid)
        check("Turn 3 (دومی را) kind is incident_sql", r3.kind, "incident_sql")
        check_true("Turn 3 binds 2nd opp GUID", GUID_OPP_2 in r3.answer or "فرصت پروژه دوم" in r3.answer, r3.answer)

        r4 = service.ask("آخریش", session_id=sid)
        check("Turn 4 (آخریش) kind is incident_sql", r4.kind, "incident_sql")
        check_true("Turn 4 binds last opp GUID", GUID_OPP_3 in r4.answer or "فرصت پروژه سوم" in r4.answer, r4.answer)


def test_explain_fast_path():
    """Test Fast-Path Fallback for «توضیح بده» / «توضیحش بده» / «بیشتر بگو»:
    Focus on active record, ask for explanation -> deterministic fast-path without LLM timeout.
    """
    print("\n--- Test Explain Fast-Path ---")
    service = build_chat_service()
    sid_opp = str(uuid.uuid4())

    with synthetic_stubs():
        # Opportunity focus
        service.ask("فرصتهای نیرو فراب", session_id=sid_opp)
        service.ask("اولیش", session_id=sid_opp)
        r_exp1 = service.ask("توضیح بده", session_id=sid_opp)
        check("Opportunity explain kind", r_exp1.kind, "incident_sql")
        check_true("Opportunity explain contains name", "فرصت پروژه اول" in r_exp1.answer, r_exp1.answer)

        r_exp2 = service.ask("توضیحش بده", session_id=sid_opp)
        check("Opportunity explain-clitic kind", r_exp2.kind, "incident_sql")
        check_true("Opportunity explain-clitic contains name", "فرصت پروژه اول" in r_exp2.answer, r_exp2.answer)

        # Ticket focus
        sid_inc = str(uuid.uuid4())
        service.ask("آخرین تیکت خانم خراسانی", session_id=sid_inc)
        r_inc_exp = service.ask("بیشتر بگو", session_id=sid_inc)
        check("Ticket explain kind", r_inc_exp.kind, "incident_sql")
        check_true("Ticket explain contains ticket", "CAS-KH-02" in r_inc_exp.answer, r_inc_exp.answer)
        check_true("Ticket explain contains description", "ارتقا با موفقیت انجام شد" in r_inc_exp.answer or "شرح" in r_inc_exp.answer, r_inc_exp.answer)


def test_opportunity_temporal_attribute():
    """Test Opportunity Temporal Attribute («چه زمانی بوده», «کی ثبت شده»):
    Focus on opportunity, ask temporal questions -> returns valid created_on date/time.
    """
    print("\n--- Test Opportunity Temporal Attribute ---")
    service = build_chat_service()
    sid = str(uuid.uuid4())

    with synthetic_stubs():
        service.ask("فرصتهای نیرو فراب", session_id=sid)
        service.ask("اولیش", session_id=sid)

        rt1 = service.ask("چه زمانی بوده", session_id=sid)
        check("Temporal ask 1 kind", rt1.kind, "incident_sql")
        check_true("Temporal ask 1 contains date", "2026-09-10" in rt1.answer, rt1.answer)

        rt2 = service.ask("کی ثبت شده", session_id=sid)
        check("Temporal ask 2 kind", rt2.kind, "incident_sql")
        check_true("Temporal ask 2 contains date", "2026-09-10" in rt2.answer, rt2.answer)


def test_compound_ordinal_query():
    """Test Compound Ordinal Query («فرصت اول شرکت الف را خلاصه کن»):
    Extracts domain, ordinal, entity, operation without degrading to whole-system count.
    """
    print("\n--- Test Compound Ordinal Query ---")
    service = build_chat_service()

    with synthetic_stubs():
        sid1 = str(uuid.uuid4())
        r1 = service.ask("فرصت اول شرکت الف را خلاصه کن", session_id=sid1)
        check("Compound kind is incident_sql", r1.kind, "incident_sql")
        check_true("Contains customer شرکت الف", "شرکت الف" in r1.answer, r1.answer)
        check_true("Contains opp name", "فرصت ارتقای سیستم" in r1.answer, r1.answer)
        check_true("Does not return total_count message", "در کل" not in r1.answer and "total_count" not in (r1.table or {}).get("columns", []), r1.answer)

        sid2 = str(uuid.uuid4())
        r2 = service.ask("فرصت اول نیرو فراب را خلاصه کن", session_id=sid2)
        check("Compound NF kind", r2.kind, "incident_sql")
        check_true("Contains first NF opp", "فرصت پروژه اول نیرو فراب" in r2.answer, r2.answer)
        check_true("Does not return total_count", "در کل" not in r2.answer, r2.answer)


def test_possessive_count_followup_after_360():
    """Acceptance: «اطلاعات شرکت ساتین» -> «تعداد تیکت هایش چندتاست؟».

    The customer filter derives from the session (inherited context), so the
    coverage guard must NOT demand «ساتین» in turn 2's wording and must never
    emit the «سؤال شما شرطی دارد ...» clarification. Both ask() and
    stream_ask() must answer with the customer's ticket count.
    """
    print("\n--- Test Possessive Count Follow-up after 360 ---")
    blocked = "در این مسیر اجرا نمی‌شود"
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = str(uuid.uuid4())
        with synthetic_stubs(), satin_360_stubs():
            # Turn 1: 360 view of ساتین (establishes the session customer).
            if runner == "ask":
                r1 = service.ask("اطلاعات شرکت ساتین", session_id=sid)
                k1, m1, a1 = r1.kind, r1.meta or {}, r1.answer
            else:
                ev1 = list(service.stream_ask("اطلاعات شرکت ساتین", session_id=sid))
                m1 = next((e.get("meta") or {} for e in ev1 if e.get("type") == "meta"), {})
                k1 = next((e.get("kind") for e in ev1
                           if e.get("type") == "meta" and e.get("kind")), m1.get("kind"))
                a1 = "".join(e.get("content", "") for e in ev1 if e.get("type") == "chunk")
            ctx = service._sessions.get_conversation_context(sid) or {}
            check(f"[{runner}] T1 360 kind", k1, "company_360")
            check(f"[{runner}] T1 session customer set",
                  (ctx.get("customer") or {}).get("name"), "ساتین")

            # Turn 2: exact possessive count follow-up.
            if runner == "ask":
                r2 = service.ask("تعداد تیکت هایش چندتاست؟", session_id=sid)
                k2, m2, a2 = r2.kind, r2.meta or {}, r2.answer
            else:
                ev2 = list(service.stream_ask("تعداد تیکت هایش چندتاست؟", session_id=sid))
                m2 = next((e.get("meta") or {} for e in ev2 if e.get("type") == "meta"), {})
                k2 = next((e.get("kind") for e in ev2
                           if e.get("type") == "meta" and e.get("kind")), m2.get("kind"))
                a2 = "".join(e.get("content", "") for e in ev2 if e.get("type") == "chunk")

        check_true(f"[{runner}] T2 not coverage-blocked", k2 != "clarification", k2)
        check_true(f"[{runner}] T2 reason not filter_coverage",
                   (m2 or {}).get("reason") != "filter_coverage",
                   str((m2 or {}).get("reason")))
        check_true(f"[{runner}] T2 no blocked message",
                   blocked not in (a2 or ""), (a2 or "")[:200])
        check(f"[{runner}] T2 route", (m2 or {}).get("route"), "INCIDENT_CUSTOMER_SQL")
        check_true(f"[{runner}] T2 names customer", "ساتین" in (a2 or ""), (a2 or "")[:200])
        check_true(f"[{runner}] T2 contains the ticket count",
                   "1" in (a2 or ""), (a2 or "")[:200])


def run_all():
    test_scenario_a()
    test_scenario_b()
    test_scenario_c()
    test_shared_surname_ambiguity()
    test_ordinals_and_references()
    test_scope_preservation_and_isolation()
    test_ask_stream_parity()
    test_standalone_ordinals_opportunity()
    test_explain_fast_path()
    test_opportunity_temporal_attribute()
    test_compound_ordinal_query()
    test_possessive_count_followup_after_360()

    print("\n==================================================")
    if FAILURES:
        print(f"FAILED ({len(FAILURES)} failures):")
        for f in FAILURES:
            print(f"  - {f}")
        sys.exit(1)
    else:
        print("ALL TESTS PASSED SUCCESSFULLY!")
        sys.exit(0)


if __name__ == "__main__":
    run_all()
