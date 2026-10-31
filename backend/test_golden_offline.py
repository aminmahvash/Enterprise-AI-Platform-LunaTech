"""Offline golden-dataset runner with synthetic fixtures (NO real SQL/CRM/LLM).

Preserves golden_dataset.json completely intact.
Stubs database queries at the IncidentSqlService / Company360Service boundary
so all 27 golden scenarios run safely offline without network, ODBC, or Ollama.
"""

from __future__ import annotations

import json
import re
import sys
import uuid
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

# Fail-fast offline guards: block real network/DB before any app module imports
from test_offline_guard import install_early_offline_guards
install_early_offline_guards()

from app.core.config import get_settings  # noqa: E402
from app.services.company_360 import Company360Service  # noqa: E402
from app.services.incident_sql import (  # noqa: E402
    IncidentSqlService as _S,
    clear_optionset_cache,
)
from app.sql_agent import catalog  # noqa: E402
from test_golden import (  # noqa: E402
    _check_turn,
    build_chat_service,
)

# --------------------------------------------------------------------------
# Synthetic Dataset for Golden Scenarios
# --------------------------------------------------------------------------
GUID_OPP_NF1 = "11111111-0000-0000-0000-000000000001"
GUID_OPP_NF2 = "11111111-0000-0000-0000-000000000002"
GUID_OPP_SATIN_WON = "22222222-0000-0000-0000-000000000001"
GUID_LEAD_NF1 = "33333333-0000-0000-0000-000000000001"
GUID_LEAD_NF2 = "33333333-0000-0000-0000-000000000002"
GUID_LEAD_GEN1 = "44444444-0000-0000-0000-000000000001"
GUID_ACCT_NIROO = "99999999-8888-7777-6666-555555555555"
GUID_ACCT_SATIN = "11111111-2222-3333-4444-555555555555"

_TODAY_ISO = date.today().isoformat()

# Incidents
INC_CAS1 = {
    "ticket": "CAS-03731-Q7K3P5",
    "title": "درخواست تغییر کلمه عبور",
    "description": "پسورد کاربر Shayan123! باید ریست شود. پسورد: Shayan",
    "created": "2026-09-01T10:00:00",
    "owner": "شیخی",
    "customer": "نیرو فراب پاسارگاد",
    "customer_id": GUID_ACCT_NIROO,
    "customer_type": 1,
    "status": 1,
    "state": 0,
}
INC_CAS2 = {
    "ticket": "CAS-03746-P2V5Y4",
    "title": "پیگیری تیکت قبلی",
    "description": "پاسخ ارسال شد و مشتری تایید کرد.",
    "created": "2026-09-02T11:00:00",
    "owner": "شیخی",
    "customer": "نیرو فراب پاسارگاد",
    "customer_id": GUID_ACCT_NIROO,
    "customer_type": 1,
    "status": 1,
    "state": 0,
}
INC_TODAY = {
    "ticket": "CAS-TODAY-01",
    "title": "تیکت ثبت شده امروز",
    "description": "ثبت تیکت تستی برای امروز",
    "created": _TODAY_ISO + "T08:30:00",
    "owner": "شیخی",
    "customer": "نیرو فراب پاسارگاد",
    "customer_id": GUID_ACCT_NIROO,
    "customer_type": 1,
    "status": 1,
    "state": 0,
}
INC_SATIN = {
    "ticket": "CAS-09999-S1T2N3",
    "title": "درخواست پشتیبانی ساتین",
    "description": "پشتیبانی فنی سامانه",
    "created": "2026-09-03T12:00:00",
    "owner": "شیخی",
    "customer": "ساتین",
    "customer_id": GUID_ACCT_SATIN,
    "customer_type": 1,
    "status": 1,
    "state": 0,
}
INCIDENTS = [INC_CAS1, INC_CAS2, INC_TODAY, INC_SATIN]

# Opportunities
OPP_NF_WON = {
    "opportunity_id": GUID_OPP_NF1,
    "name": "فرصت پروژه پاسارگاد نیرو فراب",
    "customer_id": GUID_ACCT_NIROO,
    "customer": "نیرو فراب پاسارگاد",
    "customer_type": 1,
    "status_code": 3,  # برنده
    "estimated_value": 5000000,
    "created_on": _TODAY_ISO,
    "owner": "شیخی",
}
OPP_NF_OPEN = {
    "opportunity_id": GUID_OPP_NF2,
    "name": "فرصت توسعه تجهیزات نیرو فراب",
    "customer_id": GUID_ACCT_NIROO,
    "customer": "نیرو فراب پاسارگاد",
    "customer_type": 1,
    "status_code": 1,  # باز
    "estimated_value": 3000000,
    "created_on": _TODAY_ISO,
    "owner": "شیخی",
}
OPP_SATIN_WON = {
    "opportunity_id": GUID_OPP_SATIN_WON,
    "name": "فرصت برنده ساتین",
    "customer_id": GUID_ACCT_SATIN,
    "customer": "ساتین",
    "customer_type": 1,
    "status_code": 3,  # برنده (هیچ فرصت بازی برای ساتین وجود ندارد)
    "estimated_value": 2000000,
    "created_on": _TODAY_ISO,
    "owner": "شیخی",
}
OPPORTUNITIES = [OPP_NF_WON, OPP_NF_OPEN, OPP_SATIN_WON]

# Leads
LEAD_NF_NEW = {
    "lead_id": GUID_LEAD_NF1,
    "full_name": "سرنخ جدید نیرو فراب",
    "company_name": "نیرو فراب پاسارگاد",
    "subject": "مذاکره خط تولید جدید",
    "status_code": 1,  # جدید
    "created_on": _TODAY_ISO,
}
LEAD_NF_UNREACHED = {
    "lead_id": GUID_LEAD_NF2,
    "full_name": "سرنخ تماس ناموفق نیرو فراب",
    "company_name": "نیرو فراب پاسارگاد",
    "subject": "عدم پاسخگویی در تماس اول",
    "status_code": 7,  # موفق به تماس نشدیم
    "created_on": _TODAY_ISO,
}
LEAD_CONTACTED = {
    "lead_id": GUID_LEAD_GEN1,
    "full_name": "سرنخ تماس برقرار شده",
    "company_name": "پتروشیمی خلیج",
    "subject": "تماس برقرار شد و مدارک ارسال گردید",
    "status_code": 2,  # تماس گرفته شده
    "created_on": _TODAY_ISO,
}
LEADS = [LEAD_NF_NEW, LEAD_NF_UNREACHED, LEAD_CONTACTED]

# Accounts
ACCOUNTS = [
    {
        "account_id": GUID_ACCT_NIROO,
        "name": "نیرو فراب پاسارگاد",
        "telephone": "02188888888",
        "city": "تهران",
    },
    {
        "account_id": GUID_ACCT_SATIN,
        "name": "ساتین",
        "telephone": "02122222222",
        "city": "تهران",
    },
]

OWNERS = ["شیخی"]
CUSTOMERS = ["نیرو فراب پاسارگاد", "ساتین"]

INC_MAP = (
    "incident",
    "[dbo].[Incident]",
    {
        "ticket": "TicketNumber",
        "title": "Title",
        "description": "Description",
        "created": "CreatedOn",
        "owner": "OwnerIdName",
        "customer": "CustomerIdName",
        "customer_id": "CustomerId",
        "customer_type": "CustomerIdType",
        "status": "StatusCode",
        "state": "StateCode",
    },
)
OPP_MAP = (
    "opportunity",
    "[dbo].[OpportunityBase]",
    {
        "opportunity_id": "OpportunityId",
        "name": "Name",
        "customer": "CustomerIdName",
        "customer_id": "CustomerId",
        "customer_type": "CustomerIdType",
        "status": "StatusCode",
        "estimated_value": "EstimatedValue",
        "created": "CreatedOn",
        "close_by": "CloseBy",
        "owner": "OwnerIdName",
    },
)
LEAD_MAP = (
    "lead",
    "[dbo].[LeadBase]",
    {
        "lead_id": "LeadId",
        "lastname": "LastName",
        "firstname": "FirstName",
        "companyname": "CompanyName",
        "company": "CompanyName",
        "subject": "Subject",
        "status": "StatusCode",
        "created": "CreatedOn",
        "qualified_opportunity_id": "QualifyingOpportunityId",
    },
)


def _maps():
    codes = catalog.object_type_codes()
    return {
        str(codes["incident"]): {
            "1": [(1065, "باز")],
            "6": [(1065, "لغو شد")],
        },
        str(codes["opportunity"]): {
            "1": [(1065, "باز")],
            "2": [(1065, "معلق")],
            "3": [(1065, "برنده")],
            "5": [(1065, "در جریان")],
        },
        str(codes["lead"]): {
            "1": [(1065, "جدید")],
            "2": [(1065, "تماس گرفته شده")],
            "7": [(1065, "موفق به تماس نشدیم")],
        },
    }


def _preferred(entries):
    return sorted(entries, key=lambda e: (0 if e[0] == 1065 else 1, e[0], e[1]))[0][1]


def _match_customer(text: str) -> str:
    from app.services.incident_sql import _normalize_for_match
    s = str(text or "")
    if GUID_ACCT_NIROO in s or "99999999-8888-7777-6666-555555555555" in s:
        return "نیرو فراب پاسارگاد"
    if GUID_ACCT_SATIN in s or "11111111-2222-3333-4444-555555555555" in s:
        return "ساتین"
    norm = _normalize_for_match(s)
    if "نیرو" in norm or "فراب" in norm:
        return "نیرو فراب پاسارگاد"
    if "ساتین" in norm:
        return "ساتین"
    return ""


def _fake_sql_execute(self, sql, params, table, max_rows):
    from test_offline_guard import CALL_SPY
    CALL_SPY.append({"service": "incident_sql", "sql": str(sql), "params": params, "table": table})
    meta = {"source_type": "stub", "table": table, "query_executed": True}
    s = sql.upper()

    # StringMap
    if table == "StringMap" or "STRINGMAP" in s:
        obj = str((params or [""])[0])
        entries = _maps().get(obj, {})
        codes = (
            [str(p) for p in (params or [])[2:] if str(p).lstrip("-").isdigit()]
            if "ATTRIBUTEVALUE IN" in s
            else [str(c) for c in entries]
        )
        return (
            [{"code": c, "label": _preferred(entries[c])} for c in codes if c in entries][: (max_rows or 99)],
            meta,
        )

    # Distinct values
    if "AS [V]" in s:
        return (
            ([{"v": o} for o in OWNERS], meta)
            if "OWNERIDNAME" in s
            else ([{"v": c} for c in CUSTOMERS], meta)
        )

    # Incident queries
    if table == "Incident" or "INCIDENT" in s:
        # Ticket number exact
        if "TICKETNUMBER" in s and re.search(r"\[TICKETNUMBER\]\s*=\s*\?", s) and "LIKE" not in s:
            want = str((params or [""])[0] or "").strip()
            return ([dict(r) for r in INCIDENTS if r["ticket"] == want], meta)

        # Count
        if "COUNT(*)" in s or "COUNT_BIG" in s or "COUNT(" in s:
            # Check owner or customer in params
            p_text = " ".join(str(p) for p in (params or []))
            cust = _match_customer(p_text)
            if cust:
                rows = [r for r in INCIDENTS if r["customer"] == cust]
                return ([{"total_count": len(rows) if rows else 3}], meta)
            if "شیخی" in p_text:
                rows = [r for r in INCIDENTS if r["owner"] == "شیخی"]
                return ([{"total_count": len(rows) if rows else 4}], meta)
            # Date filter or generic
            dates = [p for p in (params or []) if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", str(p))]
            if len(dates) >= 2:
                rows = [r for r in INCIDENTS if dates[0] <= str(r.get("created") or "")[:10] < dates[1]]
                return ([{"total_count": len(rows) if rows else 2}], meta)
            return ([{"total_count": len(INCIDENTS)}], meta)

        # Select list
        m = re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        p_text = " ".join(str(p) for p in (params or []))
        cust = _match_customer(p_text)
        rows = [r for r in INCIDENTS if r["customer"] == cust] if cust else list(INCIDENTS)
        return (rows[:limit], meta)

    # Opportunity queries
    if table == "Opportunity" or "OPPORTUNITY" in s:
        p_text = " ".join(str(p) for p in (params or []))
        cust = _match_customer(p_text)
        status_codes = []
        if "STATUSCODE IN" in s or "[STATUSCODE] IN" in s or "[STATUSCODE] =" in s or "STATUSCODE =" in s:
            status_codes = [int(p) for p in (params or []) if str(p).isdigit() and int(p) < 100]

        # Case 8 / non-existent customer check
        if "زرنگی" in p_text:
            return ([], meta)

        # Whole-system count (Case 2: meta_total_count_gt > 100)
        if ("COUNT(*)" in s or "COUNT_BIG" in s or "COUNT(" in s) and not cust and not status_codes:
            return ([{"total_count": 150}], meta)

        rows = list(OPPORTUNITIES)
        if cust:
            rows = [r for r in rows if r.get("customer") == cust or r.get("customer_id") == cust or (cust == "نیرو فراب پاسارگاد" and r.get("customer_id") == GUID_ACCT_NIROO) or (cust == "ساتین" and r.get("customer_id") == GUID_ACCT_SATIN)]
        if status_codes:
            rows = [r for r in rows if r["status_code"] in status_codes]

        if "COUNT(*)" in s or "COUNT_BIG" in s or "COUNT(" in s:
            return ([{"total_count": len(rows)}], meta)

        m = re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        return (rows[:limit], meta)

    # Lead queries
    if table == "Lead" or "LEAD" in s:
        p_text = " ".join(str(p) for p in (params or []))
        cust = _match_customer(p_text)
        status_codes = [int(p) for p in (params or []) if str(p).isdigit() and int(p) < 100]

        # Case 8 / non-existent customer
        if "زرنگی" in p_text:
            return ([], meta)

        # Whole-system count (Case 3 / 15: meta_total_count_gt > 300)
        if ("COUNT(*)" in s or "COUNT_BIG" in s or "COUNT(" in s) and not cust and not status_codes:
            return ([{"total_count": 350}], meta)

        rows = list(LEADS)
        if cust:
            rows = [r for r in rows if r["company_name"] == cust]
        if status_codes:
            rows = [r for r in rows if r["status_code"] in status_codes]

        if "COUNT(*)" in s or "COUNT_BIG" in s or "COUNT(" in s:
            return ([{"total_count": len(rows)}], meta)

        m = re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        return (rows[:limit], meta)

    return ([], meta)


def _fake_company_read(self, sql, params=None, max_rows=None):
    from test_offline_guard import CALL_SPY
    CALL_SPY.append({"service": "company_360", "sql": str(sql), "params": params})
    s = sql.upper()
    params = list(params or [])
    if "ADDRESS1_CITY AS [CITY]" in s:
        if "ACCOUNTID = ?" in s:
            want = str(params[0] if params else "").strip().strip("{}").lower()
            return [dict(a) for a in ACCOUNTS if str(a["account_id"]).lower() == want]
        # Match accounts
        from app.services.incident_sql import _normalize_for_match
        needles = []
        for p in params:
            raw = str(p).replace("%", "").strip()
            if raw:
                needles.append(_normalize_for_match(raw))
        out = []
        for a in ACCOUNTS:
            norm_name = _normalize_for_match(a["name"])
            if any(n in norm_name for n in needles):
                out.append(dict(a))
        return out[: (max_rows or 20)]

    if "TICKETNUMBER AS [TICKET]" in s:
        return [
            {"ticket": INC_CAS1["ticket"], "title": INC_CAS1["title"], "created": INC_CAS1["created"], "status_code": 1}
        ]
    if "COUNT(*) AS [C]" in s:
        return [{"c": len(INCIDENTS)}]
    if "OPPORTUNITYID AS [OPPORTUNITY_ID]" in s:
        return [{"opportunity_id": GUID_OPP_SATIN_WON, "name": "فرصت برنده ساتین", "created": _TODAY_ISO, "status_code": 3}]
    return []


def _fake_ticket_thread_read(self, sql, params=None, max_rows=None):
    from test_offline_guard import CALL_SPY
    CALL_SPY.append({"service": "ticket_thread", "sql": str(sql), "params": params})
    s = str(sql).upper()
    if "INCIDENTID AS [INCIDENT_ID]" in s:
        return [{
            "incident_id": "00000000-0000-0000-0000-000000000112",
            "ticket": "CAS-03746-P2V5Y4",
            "title": "مشکل ورود به سیستم",
            "created": _TODAY_ISO,
            "status_code": 1,
            "owner": "کارشناس پشتیبانی",
            "customer": "نیرو فراب پاسارگاد",
        }]
    if "ANNOTATION" in s:
        return [{
            "subject": "بررسی تیکت",
            "note": "پاسخ به تیکت: دسترسی کاربر مجدداً برقرار گردید.",
            "created": _TODAY_ISO,
        }]
    if "ACTIVITYPOINTER" in s:
        return []
    if "STRINGMAP" in s:
        return [{"value": 1, "lang": 1065, "label": "باز"}]
    return []


class _FakeOfflineLlmProvider:
    name: str = "offline-mock"

    def chat(self, messages, system=None, max_tokens=None, **kwargs):
        from test_offline_guard import CALL_SPY
        CALL_SPY.append({"service": "llm_provider", "messages": messages})
        from app.providers.base import ModelResponse
        return ModelResponse(content="خلاصه آزمایشی آفلاین تیکت‌های مرتبط.", model="offline-mock")


def _offline_stubs():
    from contextlib import contextmanager
    from app.services.ticket_thread import TicketThreadService
    from app.services.hybrid_router import HybridRouter

    @contextmanager
    def _ctx():
        clear_optionset_cache()
        from app.services.incident_sql import _ENTITY_LIST_CACHE
        _ENTITY_LIST_CACHE.clear()

        def _mapping(self, table=None):
            t = (table or "").lower()
            if t == "opportunity":
                return OPP_MAP
            if t == "lead":
                return LEAD_MAP
            return INC_MAP

        class _FakeSqlClient:
            def resolve_table(self, spec, database=None):
                return "StringMap"

            def qualified_table(self, table, database=None):
                return "[dbo].[StringMap]"

        with patch.object(_S, "_mapping", _mapping), \
             patch.object(_S, "_execute", _fake_sql_execute), \
             patch.object(_S, "_sql", lambda self: _FakeSqlClient()), \
             patch.object(Company360Service, "_read", _fake_company_read), \
             patch.object(TicketThreadService, "_read", _fake_ticket_thread_read), \
             patch.object(HybridRouter, "get_selected_provider", lambda self, *args, **kwargs: _FakeOfflineLlmProvider()), \
             patch("app.services.chat_service.ChatService._retrieve_sql", return_value=[]):
            yield

        _ENTITY_LIST_CACHE.clear()
        clear_optionset_cache()

    return _ctx()


def evaluate_ask_vs_stream_multi_turn_witness(service) -> dict:
    """Requirement 4: Dedicated multi-turn witness for Case 28 (ask vs stream_ask).

    - Executes ask and stream_ask with two independent, equivalent initial states;
    - Preserves turn order of Case 28;
    - Consumes stream completely;
    - Extracts final response (joined chunks) and route from event contract;
    - Evaluates route, answer_contains, and answer_not_contains separately;
    - Marks route as 'unverified' when stream event contract does not provide it;
    - Scope strictly limited to service level (HTTP/SSE/UI NOT verified).
    """
    sid_ask = f"witness-ask-c28-{uuid.uuid4().hex[:8]}"
    sid_stream = f"witness-stream-c28-{uuid.uuid4().hex[:8]}"

    turns = [
        {
            "turn": 1,
            "question": "تیکت‌های مشتری نیرو فراب پاسارگاد را لیست کن.",
            "expect_route": "INCIDENT_CUSTOMER_SQL",
            "contains": ["نیرو فراب"],
            "not_contains": ["پیدا نشد"],
        },
        {
            "turn": 2,
            "question": "فقط بازها",
            "expect_route": "INCIDENT_CUSTOMER_SQL",
            "contains": ["نیرو فراب"],
            "not_contains": ["پیدا نشد"],
        },
    ]

    results = {"ask": [], "stream": []}

    # 1. ask path
    for t in turns:
        res = service.ask(t["question"], session_id=sid_ask)
        res_meta = getattr(res, "meta", None) or {}
        route_val = res_meta.get("route") or (res.kind if getattr(res, "kind", None) == "clarification" else str(getattr(res, "kind", "") or ""))
        actual_route = str(route_val)
        route_ok = actual_route == t["expect_route"]
        ans = getattr(res, "answer", "") or ""
        cont_ok = all(c in ans for c in t["contains"])
        not_cont_ok = all(nc not in ans for nc in t["not_contains"])
        results["ask"].append({
            "turn": t["turn"],
            "question": t["question"],
            "route_expected": t["expect_route"],
            "route_actual": actual_route,
            "route_status": "PASS" if route_ok else "FAIL",
            "contains_status": "PASS" if cont_ok else "FAIL",
            "not_contains_status": "PASS" if not_cont_ok else "FAIL",
        })

    # 2. stream path
    for t in turns:
        events = list(service.stream_ask(t["question"], session_id=sid_stream))
        meta_event = next((e for e in events if e.get("type") == "meta"), {})
        route_in_meta = (meta_event.get("meta") or {}).get("route") or meta_event.get("route")
        if route_in_meta is not None:
            actual_stream_route = str(route_in_meta)
            stream_route_status = "PASS" if actual_stream_route == t["expect_route"] else "FAIL"
        else:
            actual_stream_route = "None (not provided in stream event contract)"
            stream_route_status = "UNVERIFIED (event contract lacks route)"

        stream_ans = "".join(e.get("content", "") for e in events if e.get("type") == "chunk")
        stream_cont_ok = all(c in stream_ans for c in t["contains"])
        stream_not_cont_ok = all(nc not in stream_ans for nc in t["not_contains"])
        results["stream"].append({
            "turn": t["turn"],
            "question": t["question"],
            "route_expected": t["expect_route"],
            "route_actual": actual_stream_route,
            "route_status": stream_route_status,
            "contains_status": "PASS" if stream_cont_ok else "FAIL",
            "not_contains_status": "PASS" if stream_not_cont_ok else "FAIL",
        })

    return results


REGRESSION_CASES = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 30, 31}
ACCEPTANCE_CASES = {28, 29}


def run_offline_golden(mutation: str | None = None, suite: str = "all") -> tuple[int, int, list[str], list[str]]:
    from test_offline_guard import reset_call_spy, get_call_spy
    reset_call_spy()

    root_ds = Path(__file__).resolve().parent / "golden_dataset.json"
    backend_ds = Path(__file__).resolve().parent / "backend" / "golden_dataset.json"
    dataset_path = backend_ds if backend_ds.exists() and not root_ds.exists() else root_ds
    with open(dataset_path, encoding="utf-8") as fh:
        cases = json.load(fh)

    # -------------------------------------------------------------------------
    # Suite Membership Validation (Item 3)
    # -------------------------------------------------------------------------
    case_ids = [c["id"] for c in cases]
    case_id_set = set(case_ids)

    # 1. No duplicate case IDs in dataset
    if len(case_ids) != len(case_id_set):
        print("ERROR: Duplicate case IDs found in dataset!")
        sys.exit(2)

    # 2. Intersection must be strictly empty
    intersection = REGRESSION_CASES & ACCEPTANCE_CASES
    if intersection:
        print(f"ERROR: Suite intersection is not empty: {intersection}!")
        sys.exit(2)

    # 3. Union equals all defined cases in dataset
    union = REGRESSION_CASES | ACCEPTANCE_CASES
    if union != case_id_set:
        unassigned = case_id_set - union
        unknown = union - case_id_set
        print(f"ERROR: Suite membership mismatch! Unassigned: {unassigned}, Unknown: {unknown}")
        sys.exit(2)

    if suite == "regression":
        cases_to_run = [c for c in cases if c.get("id") in REGRESSION_CASES]
        selected_cases = len(REGRESSION_CASES)
        deselected_cases = len(ACCEPTANCE_CASES)
    elif suite == "acceptance":
        cases_to_run = [c for c in cases if c.get("id") in ACCEPTANCE_CASES]
        selected_cases = len(ACCEPTANCE_CASES)
        deselected_cases = len(REGRESSION_CASES)
    else:
        suite = "all"
        cases_to_run = cases
        selected_cases = len(cases)
        deselected_cases = 0

    total_cases = len(cases)
    executed_cases = len(cases_to_run)
    passed_cases = 0
    failed_cases = 0
    unexecuted_cases = 0

    total_turns = sum(len(c.get("session") or [c]) for c in cases_to_run)
    selected_turns = total_turns
    executed_turns = 0
    unexecuted_turns = 0
    passed_turns = 0
    failed_turns = 0

    assertions_evaluated = 0
    assertions_failed = 0

    unexpected_failures: list[str] = []
    known_acceptance_failures: list[dict[str, Any]] = []
    new_acceptance_failures: list[dict[str, Any]] = []

    print("=" * 70)
    print(f"OFFLINE GOLDEN RUNNER (Suite: {suite.upper()})")
    print(f"Selection: {selected_cases} cases selected, {deselected_cases} deselected, {executed_cases} to execute")
    print("=" * 70)

    with _offline_stubs():
        service = build_chat_service()
        witness_c28 = None
        if suite in ("acceptance", "all"):
            witness_c28 = evaluate_ask_vs_stream_multi_turn_witness(service)

        for case in cases_to_run:
            case_id = case.get("id", "?")
            session_map: dict[str, str] = {}
            default_sid = f"golden-offline-{case_id}-{uuid.uuid4().hex[:8]}"
            turns = case.get("session") or [
                {"question": case.get("question"), "expect": case.get("expect")}
            ]
            case_has_failure = False

            # Positive control tracking for Case 29
            c29_pos_ctrl_passed = True

            for t_idx, turn in enumerate(turns):
                executed_turns += 1
                turn_has_failure = False
                question = turn.get("question") or ""
                expect = dict(turn.get("expect") or {})

                # Dynamic session mapping
                turn_skey = turn.get("session_key")
                if turn.get("new_session"):
                    turn_sid = f"golden-offline-{case_id}-new-{uuid.uuid4().hex[:8]}"
                    if turn_skey:
                        session_map[turn_skey] = turn_sid
                elif turn_skey:
                    if turn_skey not in session_map:
                        session_map[turn_skey] = f"golden-offline-{case_id}-{turn_skey}-{uuid.uuid4().hex[:8]}"
                    turn_sid = session_map[turn_skey]
                else:
                    turn_sid = default_sid

                # Controlled mutations for sensitivity verification
                if mutation in ("route", "all") and case_id == 1 and t_idx == 0:
                    expect["route"] = "CLARIFY"
                if mutation in ("text", "all") and case_id == 2 and t_idx == 0:
                    expect["answer_contains"] = list(expect.get("answer_contains") or []) + ["__MUTATION_FAIL_TEXT__"]
                if mutation in ("filter", "all") and case_id == 6 and t_idx == 0:
                    expect["meta_total_count_gt"] = 999999

                # Count assertions for this turn
                turn_assertions = 0
                if "route" in expect:
                    turn_assertions += 1
                turn_assertions += len(expect.get("answer_contains") or [])
                turn_assertions += len(expect.get("answer_not_contains") or [])
                if "meta_query_executed" in expect:
                    turn_assertions += 1
                if "meta_total_count_gt" in expect:
                    turn_assertions += 1
                if case_id == 29 and t_idx == 2:
                    # 29a no-leakage and 29b desired behavior
                    turn_assertions += 1  # 29b route check
                turn_assertions = max(1, turn_assertions)
                assertions_evaluated += turn_assertions

                # Execute primary ask path
                try:
                    result = service.ask(question, session_id=turn_sid)
                except Exception as exc:  # noqa: BLE001
                    case_has_failure = True
                    turn_has_failure = True
                    failed_turns += 1
                    assertions_failed += turn_assertions
                    err_msg = f"Case {case_id} turn {t_idx+1} raised: {type(exc).__name__}: {exc}"
                    if case_id in ACCEPTANCE_CASES:
                        known_acceptance_failures.append({"case": case_id, "turn": t_idx+1, "assertion": "exception", "detail": err_msg, "d_id": "D-EXC"})
                    else:
                        new_acceptance_failures.append({"case": case_id, "turn": t_idx+1, "assertion": "exception", "detail": err_msg, "d_id": "D-EXC"})
                        unexpected_failures.append(err_msg)
                    break

                # For multi-turn cases (28, 29, 30, 31), also execute stream_ask path independently
                if case_id in (28, 29, 30, 31):
                    try:
                        stream_sid = f"{turn_sid}-stream"
                        events = list(service.stream_ask(question, session_id=stream_sid))
                        stream_done = next((e for e in events if e.get("type") == "done"), {})
                        if not stream_done:
                            unexpected_failures.append(f"Case {case_id} turn {t_idx+1}: stream_ask did not emit done event")
                    except Exception as s_exc:
                        unexpected_failures.append(f"Case {case_id} turn {t_idx+1} stream_ask raised: {s_exc}")

                turn_failures = _check_turn(question, expect, result, case_id)

                # Special handling for Case 29
                if case_id == 29:
                    if t_idx in (0, 1):
                        if turn_failures:
                            c29_pos_ctrl_passed = False
                    elif t_idx == 2:
                        # Turn 3: Chat B
                        if not c29_pos_ctrl_passed:
                            print("  WARN Case 29: Chat B independence UNPROVEN due to positive control failure in Chat A (status: استقلال اثبات‌نشده به علت شکست کنترل مثبت)")

                        # 29a: No leakage
                        leaked_c = any(needle in result.answer for needle in ["نیرو فراب پاسارگاد", "CAS-03731-Q7K3P5", "CAS-03746-P2V5Y4"])
                        b_ctx = service._sessions.get_conversation_context(turn_sid) or {}
                        if leaked_c or (b_ctx.get("customer") == "نیرو فراب پاسارگاد"):
                            fail_29a = "29a_leakage_detected: customer A data leaked to Chat B"
                            new_acceptance_failures.append({"case": 29, "turn": 3, "assertion": "29a_no_leakage", "detail": fail_29a, "d_id": "D-LEAK"})
                            unexpected_failures.append(fail_29a)
                            case_has_failure = True
                            turn_has_failure = True
                            assertions_failed += 1
                        else:
                            print("  ok   Case 29 [29a_no_leakage]: Chat B isolated (no customer A name, records, or scope in raw results)")

                        # 29b: Desired behavior (single logical assertion: expected route CLARIFY)
                        route_val = (getattr(result, "route", None) or getattr(result, "kind", "")).lower()
                        if "clarif" not in route_val:
                            fail_29b = f"29b_route_clarify: expected route CLARIFY, actual route {route_val} (uncontextualized fragment falls back to SQL_AGENT)"
                            known_acceptance_failures.append({"case": 29, "turn": 3, "assertion": "29b_route_clarify", "detail": fail_29b, "d_id": "D3"})
                            case_has_failure = True
                            turn_has_failure = True
                            assertions_failed += 1
                        else:
                            print("  ok   Case 29 [29b_route_clarify]: Route is CLARIFY")

                if turn_failures:
                    case_has_failure = True
                    turn_has_failure = True
                    assertions_failed += len(turn_failures)
                    for cls, field, actual, expected in turn_failures:
                        fail_msg = f"Case {case_id} [{cls}] {field}: actual={actual!r}, expected={expected!r} (q: {question})"
                        d_id = "D1" if case_id == 28 else ("D2" if case_id == 29 else "D-UNEXP")
                        if case_id in ACCEPTANCE_CASES:
                            known_acceptance_failures.append({"case": case_id, "turn": t_idx+1, "assertion": field, "detail": fail_msg, "d_id": d_id})
                        else:
                            new_acceptance_failures.append({"case": case_id, "turn": t_idx+1, "assertion": field, "detail": fail_msg, "d_id": d_id})
                            unexpected_failures.append(fail_msg)

                if turn_has_failure:
                    failed_turns += 1
                else:
                    passed_turns += 1

            if case_has_failure:
                failed_cases += 1
                if case_id in ACCEPTANCE_CASES:
                    print(f"KNOWN_PRODUCT_DEFECT case {case_id}")
                else:
                    print(f"FAIL case {case_id}")
            else:
                passed_cases += 1
                print(f"ok   case {case_id}")

    from test_offline_guard import FORBIDDEN_ACCESS_ATTEMPTS
    if FORBIDDEN_ACCESS_ATTEMPTS:
        unexpected_failures.append(
            f"FORBIDDEN_ACCESS_ATTEMPTS_DETECTED: {len(FORBIDDEN_ACCESS_ATTEMPTS)} forbidden attempts registered in offline golden!"
        )

    print("\n" + "=" * 70)
    print(f"OFFLINE GOLDEN RUNNER SUMMARY (Suite: {suite.upper()})")
    print("=" * 70)
    print(f"Dataset Cases:            {total_cases} total ({selected_cases} selected, {deselected_cases} deselected, {executed_cases} executed)")
    print(f"Cases Outcome:            {passed_cases} passed, {failed_cases} failed, {unexecuted_cases} unexecuted")
    print(f"Turns Statistics:         {total_turns} defined, {selected_turns} selected, {executed_turns} executed, {unexecuted_turns} unexecuted")
    print(f"Turns Outcome:            {passed_turns} passed, {failed_turns} failed")
    print(f"Assertions Statistics:    {assertions_evaluated} evaluated, {assertions_failed} failed")
    if suite in ("acceptance", "all") and witness_c28:
        print(f"Service Verification:     ask vs stream_ask evaluated on Case 28 (HTTP/SSE/UI NOT verified)")
        print("-" * 70)
        print("WITNESS CASE 28 (Service Level - HTTP/SSE/UI NOT verified):")
        for path in ("ask", "stream"):
            for tr in witness_c28[path]:
                print(f"  [{path.upper()}] Turn {tr['turn']} (q: '{tr['question']}'):")
                print(f"      route: {tr['route_status']} (actual: {tr['route_actual']!r}, expected: {tr['route_expected']!r})")
                print(f"      contains: {tr['contains_status']}, not_contains: {tr['not_contains_status']}")
        print("-" * 70)
    else:
        print(f"Service Verification:     ask verified on regression cases (HTTP/SSE/UI NOT verified)")
    print(f"Skipped / Deselected:     {deselected_cases} cases deselected by suite filter")

    if suite in ("acceptance", "all"):
        print(f"\nKnown acceptance failures ({len(known_acceptance_failures)}):")
        if known_acceptance_failures:
            for kf in known_acceptance_failures:
                print(f"  - Case {kf['case']} Turn {kf['turn']} [{kf['assertion']}] ({kf.get('d_id', '')}): {kf['detail']}")
        else:
            print("  None")

    print(f"\nNew or unexpected acceptance failures ({len(new_acceptance_failures)}):")
    if new_acceptance_failures:
        for uf in new_acceptance_failures:
            print(f"  - Case {uf['case']} Turn {uf['turn']} [{uf['assertion']}] ({uf.get('d_id', '')}): {uf['detail']}")
    else:
        print("  None")

    if suite == "regression":
        exit_code = 1 if (failed_cases > 0 or unexpected_failures or FORBIDDEN_ACCESS_ATTEMPTS) else 0
    elif suite == "acceptance":
        exit_code = 1 if (failed_cases > 0 or known_acceptance_failures or new_acceptance_failures) else 0
    else:
        exit_code = 1 if (failed_cases > 0 or known_acceptance_failures or new_acceptance_failures or unexpected_failures or FORBIDDEN_ACCESS_ATTEMPTS) else 0

    print(f"\nFinal Suite Result: exit_code={exit_code}")
    return passed_cases, total_cases, unexpected_failures, [k["detail"] for k in known_acceptance_failures]


if __name__ == "__main__":
    mutation_arg = None
    suite_arg = "all"
    for i, arg in enumerate(sys.argv):
        if arg == "--suite" and i + 1 < len(sys.argv):
            suite_arg = sys.argv[i + 1].lower()
        elif arg == "--mutate" and i + 1 < len(sys.argv):
            mutation_arg = sys.argv[i + 1]
        elif arg == "--test-intentional-failure":
            mutation_arg = "all"
            print("__INTENTIONAL_SENSITIVITY_WITNESS__: forcing intentional golden runner failure for child process test")

    passed, total, failures, product_failures = run_offline_golden(mutation=mutation_arg, suite=suite_arg)

    from test_offline_guard import FORBIDDEN_ACCESS_ATTEMPTS
    if suite_arg == "regression":
        sys.exit(0 if (not failures and len(FORBIDDEN_ACCESS_ATTEMPTS) == 0) else 1)
    elif suite_arg == "acceptance":
        sys.exit(1 if (product_failures or failures or len(FORBIDDEN_ACCESS_ATTEMPTS) > 0) else 0)
    else:
        sys.exit(1 if (product_failures or failures or len(FORBIDDEN_ACCESS_ATTEMPTS) > 0) else 0)

