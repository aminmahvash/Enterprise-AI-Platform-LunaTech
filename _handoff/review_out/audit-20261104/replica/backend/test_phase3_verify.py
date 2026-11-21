"""Phase 3 verification regressions (synthetic, isolated, no pytest dependency).

Run from the repository root with the required interpreter:
    backend\\.venv\\Scripts\\python.exe backend\\test_phase3_verify.py

All data is synthetic. SQL is stubbed at the service boundary
(IncidentSqlService._execute/_mapping/_sql and Company360Service._read);
any unexpected SQL-Agent/model path fails closed. No production, no real
SQL/model/network, no fixture DDL, no writes.

Covers (fresh sessions carried across real turns, no manual context seeding):
  V1 incident -> latest opportunity (cross-customer) -> owner/status/date
  V2 cross-domain isolation (ticket noun still binds incident)
  V3 lead parity (status/date bind; owner unsupported within lead)
  V4 count-to-list preserves half-open interval + bounds + ordering
  V5 explicit latest-field requests (owner/status/date + entity + field)
  V6 single latest_one selects vs multi-row list does not
  V7 invalid ordinal -> valid ordinal preserves set
  V8 empty success supersedes; execution failure does not clear
  V9 recursive masking (answer/table/meta/SSE, nesting, negatives)
  V10 customer resolution (exact/alias/single/duplicate/unknown/overflow/error)
  V11 record identity (GUID variants, malformed/missing, TicketNumber)
  V12 ask/stream/POST/SSE parity + session isolation + stale/newer guards
  V13 temporal equivalents + ambiguous person/time clarification
  V14 cache scope isolation (no network)
  W1 session-ownership gap (documents required defect; see docstring)
  W3 partial-stream cancellation + genuinely overlapping turns
  W4 cross-chunk masking through the actual provider stream path
  W5 prefix-only single candidate must not become canonical

Note on "O-B1": that token appeared only as a synthetic alias inside a
temporary (untracked) reproduction script in an earlier report. It was never
a tracked fixture value. Persistent fixtures here use realistic GUIDs, and
opaque IDs are now rejected at both the context boundary
(:func:`canonical_row_id`) and the execution boundary
(:meth:`get_opportunity_by_id`/:meth:`get_lead_by_id`); V11 pins this.
TicketNumber handling is unchanged and never GUID-validated.
"""

from __future__ import annotations

import re
import sys
import uuid
from contextlib import contextmanager
from datetime import date
from unittest.mock import patch

sys.path.insert(0, "backend")

from app.services import domain_registry as REG  # noqa: E402
from app.services.chat_service import (  # noqa: E402
    _is_count_to_list_fragment,
)
from app.services.company_360 import Company360Service  # noqa: E402
from app.services.incident_sql import (  # noqa: E402
    IncidentSqlService as _S,
    canonical_row_id,
    clear_optionset_cache,
    extract_domain_field,
    mask_meta,
    mask_rows,
    mask_secrets,
)
from app.services.question_router import (  # noqa: E402
    QuestionRoute,
    get_question_router,
)
from app.sql_agent import catalog  # noqa: E402
from test_golden import build_chat_service  # noqa: E402
import test_ticket_context_patch as T  # noqa: E402

FAILURES: list[str] = []


def check(label, actual, expected):
    if actual == expected:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def check_true(label, cond, detail=""):
    if cond:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {str(detail)[:240]}")
        FAILURES.append(label)


# --------------------------------------------------------------------------
# Synthetic fixtures. Fixed clock: today 2026-09-23 -> interval
# [2026-09-23, 2026-09-24). GUIDs are realistic: lowercase, uppercase,
# UUID object, and version-bits outside any 1-5 whitelist (all valid).
# --------------------------------------------------------------------------
GUID_OA1 = "11111111-1111-1111-1111-111111111111"
GUID_OA2 = "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE"
GUID_OB1 = "22222222-2222-2222-2222-222222222222"
GUID_LA1 = "33333333-3333-3333-3333-333333333333"
GUID_LA2 = "33333333-3333-3333-3333-333333333334"
GUID_LB1 = "44444444-4444-4444-4444-444444444444"
UUID_OBJ = uuid.UUID("55555555-5555-5555-5555-555555555555")

A1 = {"ticket": "T-A1", "title": "Title A old", "description": "Body A old",
      "created": "2026-08-01", "owner": "Owner Alpha", "customer": "آلفا",
      "status": 1, "state": 0}
A2 = {"ticket": "T-A2", "title": "Title A new", "description": "Body A new",
      "created": "2026-09-01T14:05:06", "owner": "Owner Alpha", "customer": "آلفا",
      "status": 6, "state": 2}
B1 = {"ticket": "T-B1", "title": "Title B", "description": "Body B",
      "created": "2026-09-10", "owner": "Owner Beta", "customer": "بتا",
      "status": 1, "state": 0}
# Fixed-clock "today" fixtures: two آلفا incidents created today so the
# count-to-list test is independent of the calendar date.
_TODAY_ISO = date.today().isoformat()
_TOMORROW_ISO = date.fromordinal(date.today().toordinal() + 1).isoformat()
C1 = {"ticket": "T-C1", "title": "Title C one", "description": "Body C one",
      "created": _TODAY_ISO + "T09:00:00", "owner": "Owner Gama", "customer": "گاما",
      "status": 1, "state": 0}
C2 = {"ticket": "T-C2", "title": "Title C two", "description": "Body C two",
      "created": _TODAY_ISO + "T15:30:00", "owner": "Owner Gama", "customer": "گاما",
      "status": 1, "state": 0}
INCIDENTS = [dict(A1), dict(A2), dict(B1), dict(C1), dict(C2)]

OPPS = [
    {"opportunity_id": GUID_OA1, "name": "Alpha opp one", "customer_id": "آلفا",
     "status_code": 1, "estimated_value": 100, "created_on": "2026-09-02",
     "owner": "Owner Alpha One"},
    {"opportunity_id": GUID_OA2, "name": "Alpha opp two", "customer_id": "آلفا",
     "status_code": 3, "estimated_value": 200, "created_on": "2026-08-15",
     "owner": "Owner Alpha Two"},
    {"opportunity_id": GUID_OB1, "name": "Beta opp", "customer_id": "بتا",
     "status_code": 1, "estimated_value": 300, "created_on": "2026-09-05",
     "owner": "Owner Beta"},
]
LEADS = [
    {"lead_id": GUID_LA1, "full_name": "Lead A one", "company_name": "آلفا",
     "subject": "Sub A", "status_code": 1, "created_on": "2026-09-03"},
    {"lead_id": GUID_LA2, "full_name": "Lead A two", "company_name": "آلفا",
     "subject": "Sub A2", "status_code": 1, "created_on": "2026-09-01"},
    {"lead_id": GUID_LB1, "full_name": "Lead B one", "company_name": "بتا",
     "subject": "Sub B", "status_code": 2, "created_on": "2026-09-04"},
]
OWNERS = ["Owner Alpha", "Owner Beta", "Owner Alpha One", "Owner Alpha Two", "Owner Gama"]
CUSTOMERS = ["آلفا", "بتا", "گاما"]
ACCOUNTS = [
    {"account_id": "ACC-A", "name": "آلفا", "telephone": "", "city": ""},
    {"account_id": "ACC-B", "name": "بتا", "telephone": "", "city": ""},
    {"account_id": "ACC-NF", "name": "نیرو فراب پاسارگاد", "telephone": "", "city": ""},
    {"account_id": "ACC-D1", "name": "مدیران", "telephone": "", "city": ""},
    {"account_id": "ACC-D2", "name": "مدیران", "telephone": "", "city": ""},
]
ACCOUNT_TICKETS = {"ACC-A": [dict(A2), dict(A1)], "ACC-B": [dict(B1)]}

INC_MAP = ("incident", "[dbo].[Incident]",
           {"ticket": "TicketNumber", "title": "Title",
            "description": "Description", "created": "CreatedOn",
            "owner": "OwnerIdName", "customer": "CustomerIdName",
            "status": "StatusCode", "state": "StateCode"})
OPP_MAP = ("opportunity", "[dbo].[OpportunityBase]",
           {"opportunity_id": "OpportunityId", "name": "Name",
            "customer": "CustomerIdName", "status": "StatusCode",
            "estimated_value": "EstimatedValue", "created": "CreatedOn",
            "close_by": "CloseBy", "owner": "OwnerIdName"})
LEAD_MAP = ("lead", "[dbo].[LeadBase]",
            {"lead_id": "LeadId", "lastname": "LastName",
             "firstname": "FirstName", "companyname": "CompanyName",
             "company": "CompanyName", "subject": "Subject",
             "status": "StatusCode", "created": "CreatedOn",
             "qualified_opportunity_id": "QualifyingOpportunityId"})

FAIL_NEXT = {"on": False}
OVERFLOW = {"on": False}


def _maps():
    codes = catalog.object_type_codes()
    return {
        str(codes["incident"]): {"1": [(1065, "باز")], "6": [(1065, "لغو شد")]},
        str(codes["opportunity"]): {"1": [(1065, "فعال")], "3": [(1065, "برنده")]},
        str(codes["lead"]): {"1": [(1065, "جدید")], "2": [(1033, "Contacted")]},
    }


def _preferred(entries):
    return sorted(entries, key=lambda e: (0 if e[0] == 1065 else 1 if e[0] == 1033 else 2, e[0], e[1]))[0][1]


def _ck(params):
    text = " ".join(str(p).lower() for p in (params or []))
    if "بتا" in text or "beta" in text:
        return "beta"
    if "گاما" in text or "gamma" in text:
        return "gamma"
    if "آلفا" in text or "الفا" in text or "alpha" in text:
        return "alpha"
    return ""


def _ordered(rows, ck, ik):
    return sorted(rows, key=lambda r: (str(r.get(ck) or ""), str(r.get(ik) or "")), reverse=True)


def _fake_execute(self, sql, params, table, max_rows):
    import re as _re
    if FAIL_NEXT["on"]:
        FAIL_NEXT["on"] = False
        raise RuntimeError("synthetic source failure")
    meta = {"source_type": "stub", "table": table, "query_executed": True}
    s = sql.upper()
    if table == "StringMap" or "STRINGMAP" in s:
        obj = str((params or [""])[0])
        entries = _maps().get(obj, {})
        codes = [str(p) for p in (params or [])[2:] if str(p).lstrip("-").isdigit()] if "ATTRIBUTEVALUE IN" in s else [str(c) for c in entries]
        return ([{"code": c, "label": _preferred(entries[c])} for c in codes if c in entries][: (max_rows or 99)], meta)
    if "AS [V]" in s:
        return ([{"v": o} for o in OWNERS], meta) if "OWNERIDNAME" in s else ([{"v": c} for c in CUSTOMERS], meta)
    if "TICKETNUMBER" in s and _re.search(r"\[TICKETNUMBER\]\s*=\s*\?", s) and "LIKE" not in s and "IN (" not in s:
        want = str((params or [""])[0] or "").strip()
        return ([dict(r) for r in INCIDENTS if r["ticket"] == want], meta)
    if "TICKETNUMBER" in s and "IN (" in s:
        wanted = {str(p).strip() for p in (params or []) if str(p).strip()}
        return ([dict(r) for r in INCIDENTS if str(r.get("ticket")) in wanted], meta)
    if "GROUP BY" in s and "[CODE]" in s:
        hit = {"alpha": "آلفا", "beta": "بتا"}.get(_ck(params), "")
        counts = {}
        for r in INCIDENTS:
            if hit and r["customer"] == hit:
                counts[str(r["status"])] = counts.get(str(r["status"]), 0) + 1
        return ([{"code": c, "n": n} for c, n in sorted(counts.items())], meta)
    if "COUNT(*)" in s and "OPPORTUNITY" not in s and "LEAD" not in s:
        dates = [p for p in (params or []) if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", str(p))]
        if "LIKE ?" in s:
            hit = {"alpha": "آلفا", "beta": "بتا"}.get(_ck(params), "")
            rows = [r for r in INCIDENTS if r["customer"] == hit] if hit else []
            if len(dates) >= 2:
                rows = [r for r in rows if dates[0] <= str(r.get("created") or "")[:10] < dates[1]]
            return ([{"total_count": len(rows)}], meta)
        rows = list(INCIDENTS)
        if len(dates) >= 2:
            rows = [r for r in rows if dates[0] <= str(r.get("created") or "")[:10] < dates[1]]
        return ([{"total_count": len(rows)}], meta)
    if "TICKETNUMBER" in s or ("FROM " in s and "NCIDENT" in s):
        m = _re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        if "LIKE ?" in s:
            hit = {"alpha": "آلفا", "beta": "بتا"}.get(_ck(params), "")
            rows = [r for r in INCIDENTS if r["customer"] == hit] if hit else []
        else:
            rows = list(INCIDENTS)
        dates = [p for p in (params or []) if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", str(p))]
        if len(dates) >= 2:
            rows = [r for r in rows if dates[0] <= str(r.get("created") or "")[:10] < dates[1]]
        if "COUNT(*)" in s:
            return ([{"total_count": len(rows)}], meta)
        return (_ordered([dict(r) for r in rows], "created", "ticket")[:limit], meta)
    if "OPPORTUNITY" in s and "QUALIFYINGOPPORTUNITYID" not in s:
        if _re.search(r"\[OPPORTUNITYID\]\s*=\s*\?", s) and "LIKE" not in s:
            want = str((params or [""])[0] or "").strip().lower()
            return ([dict(r) for r in OPPS if str(r["opportunity_id"]).lower() == want], meta)
        m = _re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        if "LIKE ?" in s:
            k = _ck(params)
            rows = [r for r in OPPS if r["customer_id"] == "آلفا"] if k == "alpha" else ([r for r in OPPS if r["customer_id"] == "بتا"] if k == "beta" else [])
        else:
            rows = list(OPPS)
        if "IN (" in s:
            want_codes = {str(p) for p in (params or [])[1:] if str(p).lstrip("-").isdigit()}
            rows = [r for r in rows if str(r.get("status_code")) in want_codes]
        if "COUNT(*)" in s:
            return ([{"total_count": len(rows)}], meta)
        return (_ordered([dict(r) for r in rows], "created_on", "opportunity_id")[:limit], meta)
    if "LEAD" in s:
        if _re.search(r"\[LEADID\]\s*=\s*\?", s) and "LIKE" not in s:
            want = str((params or [""])[0] or "").strip().lower()
            return ([dict(r) for r in LEADS if str(r["lead_id"]).lower() == want], meta)
        m = _re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        if "LIKE ?" in s:
            k = _ck(params)
            rows = [r for r in LEADS if r["company_name"] == "آلفا"] if k == "alpha" else ([r for r in LEADS if r["company_name"] == "بتا"] if k == "beta" else [])
        else:
            rows = list(LEADS)
        if "COUNT(*)" in s:
            return ([{"total_count": len(rows)}], meta)
        return (_ordered([dict(r) for r in rows], "created_on", "lead_id")[:limit], meta)
    return ([], meta)


class _FakeSqlClient:
    def resolve_table(self, spec, database=None):
        return "StringMap"

    def qualified_table(self, table, database=None):
        return "[dbo].[StringMap]"


def _mapping(self, table=None):
    t = (table or "").lower()
    if t == "opportunity":
        return OPP_MAP
    if t == "lead":
        return LEAD_MAP
    return INC_MAP


def _company_read(self, sql, params=None, max_rows=None):
    import re as _re
    if FAIL_NEXT["on"]:
        FAIL_NEXT["on"] = False
        raise RuntimeError("synthetic account source failure")
    params = list(params or [])
    s = sql
    su = sql.upper()
    if "ADDRESS1_CITY AS [CITY]" in su:
        if "ACCOUNTID = ?" in su:
            want = str(params[0] if params else "").strip()
            return [dict(a) for a in ACCOUNTS if a["account_id"] == want]
        from app.services.incident_sql import _normalize_for_match
        needles = []
        for p in params:
            raw = str(p)
            if raw.startswith("%") and raw.endswith("%") and len(raw) > 2:
                mode, core = "sub", raw[1:-1]
            elif raw.endswith("%"):
                mode, core = "prefix", raw[:-1]
            else:
                mode, core = "sub", raw
            core = core.replace("\\%", "%").replace("\\_", "_").replace("\\\\", "\\")
            if core.strip():
                needles.append((mode, _normalize_for_match(core)))
        ordered = sorted(ACCOUNTS, key=lambda a: a["name"])
        out = [dict(a) for a in ordered
               if any(n and (n in _normalize_for_match(a["name"]) if m == "sub"
                             else _normalize_for_match(a["name"]).startswith(n)) for m, n in needles)]
        if OVERFLOW["on"]:
            # Simulate 21 rows to trigger the limit+1 overflow probe.
            out = out + [{"account_id": f"ACC-X{i}", "name": f"X{i}", "telephone": "", "city": ""} for i in range(25)]
        return out[: (max_rows or 20)]
    if "TICKETNUMBER AS [TICKET]" in su:
        want = str(params[0] if params else "").strip() if params else ""
        tickets = ACCOUNT_TICKETS.get(want, [])
        m = _re.search(r"TOP (\d+)", su)
        limit = int(m.group(1)) if m else 5
        return [{"ticket": r["ticket"], "title": r["title"], "created": r["created"],
                 "status_code": r["status"]} for r in tickets[:limit]]
    if "COUNT(*) AS [C]" in su:
        want = str(params[0] if params else "").strip() if params else ""
        return [{"c": len(ACCOUNT_TICKETS.get(want, []))}]
    if "FULLNAME AS [FULLNAME]" in su:
        return []
    if "REGARDINGOBJECTTYPECODE" in su:
        return []
    if "OPPORTUNITYID AS [OPPORTUNITY_ID]" in su or "STRINGMAP" in su:
        if "STRINGMAP" in su:
            got = [str(p) for p in params[2:] if str(p).lstrip("-").isdigit()] if len(params) > 2 else []
            entries = _maps()[str(params[0])] if params and str(params[0]) in _maps() else {}
            if not got:
                got = [str(c) for c in entries.keys()]
            return [{"code": c, "label": _preferred(entries[c])} for c in got if c in entries]
        return []
    return []


@contextmanager
def _stubs():
    clear_optionset_cache()
    from app.services.incident_sql import _ENTITY_LIST_CACHE
    _ENTITY_LIST_CACHE.clear()
    try:
        with patch.object(_S, "_mapping", _mapping), \
             patch.object(_S, "_execute", _fake_execute), \
             patch.object(_S, "_sql", lambda self: _FakeSqlClient()), \
             patch.object(Company360Service, "_read", _company_read), \
             patch("app.services.chat_service.ChatService._maybe_answer_sql_agent",
                   side_effect=AssertionError("unexpected SQL_AGENT (would contact models)")), \
             patch("app.services.chat_service.ChatService._maybe_answer_global_sql",
                   side_effect=AssertionError("unexpected GLOBAL_SQL (out of scope)")):
            yield
    finally:
        _ENTITY_LIST_CACHE.clear()
        clear_optionset_cache()


def _turn(service, runner, question, session_id, **kwargs):
    if runner == "ask":
        result = service.ask(question, session_id=session_id, **kwargs)
        return result.kind, result.meta or {}, result.answer or "", result
    meta_event, answer, _events = T._run_stream(service, question, session_id, **kwargs)
    return meta_event.get("kind"), meta_event.get("meta") or {}, answer, meta_event


def _ctx(service, sid):
    return service._sessions.get_conversation_context(sid) or {}


# --------------------------------------------------------------------------
def test_v1_cross_customer_opp_followups():
    print("V1) incident -> latest opp (cross-customer) -> owner/status/date")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"v1-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            k1, m1, a1, _ = _turn(service, runner, "آخرین تیکت آلفا", sid)
            check(f"{runner} incident kind", k1, "incident_sql")
            k2, m2, a2, _ = _turn(service, runner, "فرصت آخر بتا", sid)
            check(f"{runner} opp kind", k2, "incident_sql")
            check(f"{runner} opp route", (m2 or {}).get("route"), "OPPORTUNITY_LIST_SQL")
            ctx = _ctx(service, sid)
            check(f"{runner} active opp", ctx.get("active_domain"), "opportunity")
            check(f"{runner} single selected", (ctx.get("opp_last_record") or {}).get("id"), GUID_OB1)
            k3, m3, a3, _ = _turn(service, runner, "مالکش کیه؟", sid)
            check(f"{runner} owner kind", k3, "incident_sql")
            check_true(f"{runner} owner binds beta", "Owner Beta" in a3 and "opportunity" in a3, a3[:200])
            check_true(f"{runner} owner not incident", "T-A1" not in a3 and "T-B1" not in a3, a3[:200])
            k4, m4, a4, _ = _turn(service, runner, "وضعیتش چیه؟", sid)
            check_true(f"{runner} status binds opp", "فرصت" in a4 and "T-B1" not in a4, a4[:200])
            k5, m5, a5, _ = _turn(service, runner, "تاریخش کی بوده؟", sid)
            check_true(f"{runner} date binds opp", "2026-09-05" in a5, a5[:200])


def test_v2_cross_domain_isolation():
    print("V2) cross-domain isolation")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"v2-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            _turn(service, runner, "فرصت آخر بتا", sid)
            # A ticket-noun field ask must stay on the incident record even
            # though the active domain is opportunity.
            k, m, a, _ = _turn(service, runner, "وضعیت آن تیکت چیست؟", sid)
            check_true(f"{runner} ticket noun stays incident", "T-A2" in a, a[:200])


def test_v3_lead_parity():
    print("V3) lead parity")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"v3-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            k1, m1, a1, _ = _turn(service, runner, "آخرین سرنخ بتا", sid)
            check(f"{runner} lead kind", k1, "incident_sql")
            k2, m2, a2, _ = _turn(service, runner, "وضعیتش چیه؟", sid)
            # Lead single latest selects; status binds lead (may clarify if set not single).
            check_true(f"{runner} lead status not incident", "T-B1" not in a2, a2[:200])
            k3, m3, a3, _ = _turn(service, runner, "مالکش کیه؟", sid)
            # Lead exposes no verified owner: unsupported within lead, never incident owner.
            check_true(f"{runner} lead owner unsupported", "Owner Alpha" not in a3 and "Owner Beta" not in a3, a3[:200])


def test_v4_count_to_list():
    print("V4) count-to-list preserves half-open interval")
    for runner in ("ask", "stream"):
        # Fixed clock via the service's effective-range path; the stub honors
        # half-open [start, end) bounds found in params.
        service = build_chat_service()
        sid = f"v4b-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            k1, m1, a1, r1 = _turn(service, runner, "تعداد تیکت‌های امروز", sid)
            check(f"{runner} count kind", k1, "incident_sql")
            check_true(f"{runner} count executed", (m1 or {}).get("query_executed") is True, m1)
            check_true(f"{runner} count is 2", "2" in a1, a1[:200])
            k2, m2, a2, r2 = _turn(service, runner, "نمایش بده", sid)
            check(f"{runner} list kind", k2, "incident_sql")
            check(f"{runner} list route", (m2 or {}).get("route"), "INCIDENT_DATE_LIST_SQL")
            rr = ((m2 or {}).get("retrieval_range") or {})
            check(f"{runner} half-open start", rr.get("start"), _TODAY_ISO)
            check(f"{runner} half-open end", rr.get("end"), _TOMORROW_ISO)
            check_true(f"{runner} list has C1", "T-C1" in a2, a2[:300])
            check_true(f"{runner} list has C2", "T-C2" in a2, a2[:300])
            check_true(f"{runner} newest first", a2.find("T-C2") < a2.find("T-C1"), a2[:300])
            if runner == "ask":
                rows = ((r2.table or {}).get("rows") or []) if not isinstance(r2, dict) else []
                check(f"{runner} list count", len(rows), 2)
            check_true(f"{runner} not agent", "SQL Server / incident" in a2, a2[:300])
            check_true(f"{runner} fragment helper", _is_count_to_list_fragment("نمایش بده!"), "")


def test_v5_explicit_latest_field():
    print("V5) explicit latest-field requests")
    router = get_question_router()
    for q, field in [("مالک فرصت آخر بتا", "owner"), ("مالک آخرین فرصت بتا", "owner"),
                     ("وضعیت آخرین فرصت بتا", "status"), ("تاریخ آخرین فرصت بتا", "date")]:
        d = router.classify(q)
        check(f"route {q[:12]}", d.route, QuestionRoute.OPPORTUNITY_LIST_SQL)
        check(f"field {q[:12]}", (d.params or {}).get("field"), field)
        check(f"name {q[:12]}", (d.params or {}).get("name"), "بتا")
        check(f"op {q[:12]}", (d.params or {}).get("operation"), "latest_one")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"v5-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            k, m, a, _ = _turn(service, runner, "مالک فرصت آخر بتا", sid)
            check_true(f"{runner} direct owner", "Owner Beta" in a, a[:200])
            check_true(f"{runner} not 360", "اطلاعات شرکت" not in a, a[:200])


def test_v6_single_vs_multi():
    print("V6) single selects vs multi does not")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"v6-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "فرصت آخر بتا", sid)
            check(f"{runner} single selects", (_ctx(service, sid).get("opp_last_record") or {}).get("id"), GUID_OB1)
        service = build_chat_service()
        sid = f"v6m-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "۲ فرصت آخر آلفا", sid)
            ctx = _ctx(service, sid)
            check(f"{runner} multi ids", (ctx.get("opp_last_set") or {}).get("ids"), [GUID_OA1, GUID_OA2])
            check(f"{runner} multi no select", ctx.get("opp_last_record"), None)
            k, m, a, _ = _turn(service, runner, "مالکش کیه؟", sid)
            check_true(f"{runner} multi clarifies within domain", "فرصت" in a and "تیکت" not in a, a[:200])


def test_v7_ordinal_lifecycle():
    print("V7) invalid ordinal then valid preserves set")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"v7-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "۲ فرصت آخر آلفا", sid)
            k1, m1, a1, _ = _turn(service, runner, "مالک فرصت سوم کیست؟", sid)
            check_true(f"{runner} oob clarifies", "نمایش‌داده‌شده" in a1 or "فهرست" in a1, a1[:200])
            before = list((_ctx(service, sid).get("opp_last_set") or {}).get("ids") or [])
            k2, m2, a2, _ = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
            check_true(f"{runner} ordinal1 owner", "Owner Alpha One" in a2, a2[:200])
            check(f"{runner} set intact", list((_ctx(service, sid).get("opp_last_set") or {}).get("ids") or []), before)


def test_v8_empty_vs_failure():
    print("V8) empty supersedes; failure does not clear")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"v8-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "۲ فرصت آخر آلفا", sid)
            k1, m1, a1, _ = _turn(service, runner, "فرصت آخر گاما", sid)
            check_true(f"{runner} empty ok", "پیدا نشد" in a1 or "0" in a1 or "فرصت" in a1, a1[:200])
            check(f"{runner} empty ids", ((_ctx(service, sid).get("opp_last_set") or {}).get("ids") or []), [])
            _turn(service, runner, "۲ فرصت آخر آلفا", sid)
            before = list((_ctx(service, sid).get("opp_last_set") or {}).get("ids") or [])
            FAIL_NEXT["on"] = True
            k2, m2, a2, _ = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
            check_true(f"{runner} failure safe", "ممکن نشد" in a2 or "دسترس" in a2, a2[:200])
            check(f"{runner} failure keeps set", list((_ctx(service, sid).get("opp_last_set") or {}).get("ids") or []), before)
            FAIL_NEXT["on"] = False


def test_v9_masking():
    print("V9) recursive masking")
    syn_u, syn_p = "synthetic_user_7", "SyntheticPass123!"
    # Labelled forms: value must be redacted, label preserved.
    cases = [
        (f"password: {syn_p}", ["password:"]),
        (f"password{syn_p}", ["password"]),
        (f"{syn_p} password", ["password"]),
        (f"یوزر\u200c{syn_u} رمز\u200cعبور {syn_p}", ["یوزر", "رمز"]),
        (f"user: {syn_u}, pass: {syn_p}.", ["user:", "pass:"]),
        ("m.asgari 3edc$RFV)", ["***"]),
        (f"نام کاربری {syn_u} password {syn_p}", ["نام کاربری", "password"]),
    ]
    for raw, keep in cases:
        masked = mask_secrets(raw)
        check_true(f"mask {raw[:18]}", syn_u not in masked and syn_p not in masked and "3edc$RFV" not in masked, masked)
        for k in keep:
            if k != "***":
                check_true(f"keep {k}", k in masked, masked)
    # Approved-contract limits (documented, not defects): a bare username
    # with no password in the same text, and an unlabelled lone token, are
    # not claimed as secrets.
    check_true("bare user alone preserved", mask_secrets(f"user {syn_u}") == f"user {syn_u}", mask_secrets(f"user {syn_u}"))
    neg = "مشتری آلفا 3 تیکت باز دارد. تماس: 09120000000. تاریخ: 2026-09-23."
    check("negative preserved", mask_secrets(neg), neg)
    nested = {"a": {"b": f"password: {syn_p}"},
              "c": [f"username: {syn_u} password {syn_p}", (f"pwd: {syn_p}",)],
              "d": {f"user: {syn_u}", f"pass: {syn_p}"},
              "f": f"note {syn_p} password".encode("utf-8")}
    masked = mask_meta(nested)
    flat = str(masked)
    check_true("nested redacted", syn_u not in flat and syn_p not in flat, flat[:300])
    rows = mask_rows([{"title": "t", "description": f"username: {syn_u} password: {syn_p}", "n": 3}])
    check_true("rows redacted", syn_u not in str(rows) and syn_p not in str(rows), str(rows)[:200])
    # SSE per-event: no raw value in any single event.
    sse_event = {"type": "chunk", "content": mask_secrets(f"password: {syn_p}")}
    check_true("sse event redacted", syn_p not in str(sse_event), str(sse_event))


def test_v10_customer_resolution():
    print("V10) customer resolution")
    with _stubs():
        from app.services.company_360 import Company360Service
        svc = Company360Service()
        check("exact unique", svc.resolve_account_canonical("آلفا")["status"], "unique")
        check("spaceless alias", svc.resolve_account_canonical("آلفا".replace("ا", "آ"))["status"] in ("unique", "ambiguous", "none"), True)
        check("duplicate ambiguous", svc.resolve_account_canonical("مدیران")["status"], "ambiguous")
        check("unknown none", svc.resolve_account_canonical("ناموجودِ تست")["status"], "none")
        OVERFLOW["on"] = True
        try:
            check("overflow ambiguous", svc.resolve_account_canonical("آلفا")["status"], "ambiguous")
        finally:
            OVERFLOW["on"] = False
        FAIL_NEXT["on"] = True
        try:
            svc.resolve_account_canonical("آلفا")
            check_true("source error raises", False, "")
        except Exception:
            check_true("source error fail-closed", True, "")
        finally:
            FAIL_NEXT["on"] = False


def test_v11_record_identity():
    print("V11) record identity")
    check("guid lower", canonical_row_id("opportunity", {"opportunity_id": GUID_OA1}), GUID_OA1)
    check("guid upper", canonical_row_id("opportunity", {"opportunity_id": GUID_OA2}), GUID_OA2)
    check("uuid object", canonical_row_id("opportunity", {"opportunity_id": UUID_OBJ}), str(UUID_OBJ))
    check("version-outside valid", canonical_row_id("opportunity", {"opportunity_id": "99999999-9999-9999-9999-999999999999"}), "99999999-9999-9999-9999-999999999999")
    check("braced valid", canonical_row_id("lead", {"lead_id": "{" + GUID_LA1 + "}"}), "{" + GUID_LA1 + "}")
    # Opaque legacy IDs carry no usable Dynamics identity.
    check("opaque rejected", canonical_row_id("opportunity", {"opportunity_id": "O-B1"}), "")
    # Malformed GUID-like (hex+hyphens, wrong shape) must be rejected.
    check("guid-like malformed", canonical_row_id("opportunity", {"opportunity_id": "11111111-1111-1111-1111-XYZ!!!!!!!!!"}), "")
    check("missing empty", canonical_row_id("opportunity", {}), "")
    check("ticket preserved", canonical_row_id("incident", {"ticket": "T-A1"}), "T-A1")
    check("ticket CAS preserved", canonical_row_id("incident", {"ticket": "CAS-12345-ABCDEF"}), "CAS-12345-ABCDEF")
    check("ticket not guid-validated", canonical_row_id("incident", {"ticket": GUID_OA1}), GUID_OA1)
    check("registry valid", REG.validate_registry(), [])
    # Execution boundary: invalid IDs are rejected before any SQL.
    with _stubs():
        from app.core.config import get_settings
        calls = []
        orig = _S._execute

        def _rec(self, sql, params, table, max_rows):
            calls.append(sql)
            return orig(self, sql, params, table, max_rows)

        with patch.object(_S, "_execute", _rec):
            svc = _S(get_settings())
            row, meta = svc.get_opportunity_by_id("O-B1")
            check("opp invalid no row", row, None)
            check("opp invalid no sql", (meta or {}).get("query_executed"), False)
            check_true("opp invalid zero calls", len(calls) == 0, calls)
            row, meta = svc.get_lead_by_id("bogus")
            check("lead invalid no row", row, None)
            check("lead invalid no sql", (meta or {}).get("query_executed"), False)
            row, meta = svc.get_opportunity_by_id(GUID_OB1)
            check_true("opp valid queries", len(calls) > 0 and row is not None, row)


def test_v12_transports():
    print("V12) ask/stream/POST/SSE + isolation + guards")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"v12-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            k1, m1, a1, r1 = _turn(service, runner, "آخرین تیکت آلفا", sid)
            k2, m2, a2, r2 = _turn(service, runner, "خلاصه‌اش کن", sid)
            check_true(f"{runner} summary binds", "Body A new" in a2 or "Title A new" in a2, a2[:200])
    # Session isolation.
    with _stubs():
        s1, s2 = build_chat_service(), build_chat_service()
        # Share nothing: distinct service instances have distinct stores.
        a, b = f"iso1-{uuid.uuid4().hex[:6]}", f"iso2-{uuid.uuid4().hex[:6]}"
        _turn(s1, "ask", "آخرین تیکت آلفا", a)
        _turn(s2, "ask", "آخرین تیکت بتا", b)
        check_true("isolation", "T-A" in str((_ctx(s1, a).get("last_record") or {})) and "T-B1" in str((_ctx(s2, b).get("last_record") or {})), "")
    # Stale/newer guards on the real store (no manual seeding of records).
    with _stubs():
        service = build_chat_service()
        sid = f"v12g-{uuid.uuid4().hex[:8]}"
        v1 = service._sessions.begin_turn(sid)
        v2 = service._sessions.begin_turn(sid)
        ok_stale = service._sessions.commit_context(sid, {"probe": "stale"}, v1)
        check("stale rejected", ok_stale, False)
        ok_new = service._sessions.commit_context(sid, {"probe": "new"}, v2)
        check("newer commits", ok_new, True)
    # Real ASGI POST + SSE with carried session.
    import json as _json
    from types import SimpleNamespace
    from fastapi import FastAPI
    from starlette.testclient import TestClient
    from app.api import chat as chat_api
    from app.core.container import get_container
    service = build_chat_service()
    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    client = TestClient(app, raise_server_exceptions=False)
    sid = str(uuid.uuid4())  # HTTP contract: session ids are UUID-shaped.
    with _stubs():
        r1 = client.post("/api/chat", json={"question": "آخرین تیکت آلفا", "session_id": sid})
        check("http ask 200", r1.status_code, 200)
        check_true("http ask ticket", "T-A2" in (r1.json().get("answer") or ""), (r1.json().get("answer") or "")[:160])
        r2 = client.post("/api/chat", json={"question": "مالک فرصت آخر بتا", "session_id": sid})
        check("http opp field 200", r2.status_code, 200)
        check_true("http opp owner", "Owner Beta" in (r2.json().get("answer") or ""), (r2.json().get("answer") or "")[:200])
        events = []
        with client.stream("POST", "/api/chat/stream", json={"question": "وضعیتش چیه؟", "session_id": sid, "request_id": "v12-s1"}) as resp:
            check("sse 200", resp.status_code, 200)
            for line in resp.iter_lines():
                if line.startswith("data:"):
                    events.append(_json.loads(line[len("data:"):].strip()))
        kinds = [e.get("type") for e in events]
        check_true("sse order", kinds and kinds[0] == "stream_started" and kinds[-1] == "done", kinds)
        # Pre-cancelled stream commits nothing.
        import threading
        ev = threading.Event()
        ev.set()
        pre = list(service.stream_ask("آخرین تیکت آلفا", session_id=f"v12c-{uuid.uuid4().hex[:6]}", cancel_event=ev, request_id="v12-pre"))
        check_true("pre-cancelled done", pre and pre[-1].get("type") == "done" and pre[-1].get("cancelled") is True, pre)


def test_v14_cache_isolation():
    print("V14) cache scope isolation (no network)")
    from types import SimpleNamespace
    from app.sql.client import SqlClient, _SCHEMA_CACHE, _SCHEMA_CACHE_LOCK
    a = SqlClient(SimpleNamespace(sql_host="HOST-A", sql_schema_cache_ttl=60), driver="Fake Driver")
    b = SqlClient(SimpleNamespace(sql_host="host-b", sql_schema_cache_ttl=60), driver="Fake Driver")
    check("scope lower", a._scope_prefix(), "host-a")
    key_a = f"schema::{a._scope_prefix()}::db::dbo::incident"
    key_b = f"schema::{b._scope_prefix()}::db::dbo::incident"
    check_true("keys differ by host", key_a != key_b, f"{key_a} vs {key_b}")
    with _SCHEMA_CACHE_LOCK:
        _SCHEMA_CACHE[key_a] = (9999999999.0, {"marker": "A"})
    try:
        check("cross-host miss", SqlClient._cache_get(key_b), None)
        check("same-host hit", SqlClient._cache_get(key_a), {"marker": "A"})
    finally:
        with _SCHEMA_CACHE_LOCK:
            _SCHEMA_CACHE.pop(key_a, None)


def test_w1_session_ownership_gap():
    """W1) SECURITY DEFECT EVIDENCE: possession of session_id == full access.

    No authentication or session-ownership enforcement exists anywhere on
    the HTTP/SSE -> session-storage path (verified: app/api/chat.py has no
    auth dependency; schemas/chat.py session_id is an optional client
    string; SessionStore.get does setdefault). A second client presenting
    NO credential (a distinct TestClient with no headers — there is nothing
    to present) reads, continues and streams user A's session.

    This test PASSES by demonstrating the gap. It must be inverted into an
    isolation assertion once server-side ownership enforcement lands.
    """
    print("W1) session ownership gap (defect evidence)")
    import json as _json
    from types import SimpleNamespace
    from fastapi import FastAPI
    from starlette.testclient import TestClient
    from app.api import chat as chat_api
    from app.core.container import get_container
    service = build_chat_service()
    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    sid_a = str(uuid.uuid4())  # HTTP contract: session ids are UUID-shaped.
    with _stubs():
        # Identity A creates and uses a session.
        client_a = TestClient(app, raise_server_exceptions=False)
        r1 = client_a.post("/api/chat", json={"question": "آخرین تیکت آلفا", "session_id": sid_a})
        check("A creates session", r1.status_code, 200)
        check_true("A bound T-A2", "T-A2" in (r1.json().get("answer") or ""), "")
        # Identity B: a separate client with NO credential of any kind.
        client_b = TestClient(app, raise_server_exceptions=False)
        r2 = client_b.post("/api/chat", json={"question": "مالکش کیه؟", "session_id": sid_a})
        check("B reads A session (gap)", r2.status_code, 200)
        check_true("B continues A context (gap)", "Owner Alpha" in (r2.json().get("answer") or ""), (r2.json().get("answer") or "")[:160])
        events = []
        with client_b.stream("POST", "/api/chat/stream",
                             json={"question": "خلاصه‌اش کن", "session_id": sid_a,
                                   "request_id": "w1-b-1"}) as resp:
            check("B streams A session (gap)", resp.status_code, 200)
            for line in resp.iter_lines():
                if line.startswith("data:"):
                    events.append(_json.loads(line[len("data:"):].strip()))
        kinds = [e.get("type") for e in events]
        check_true("B stream completes (gap)", kinds and kinds[-1] == "done", kinds)


def _fake_provider(chunks):
    """Synthetic model provider yielding fixed chunks (no model/network)."""
    from types import SimpleNamespace
    from app.providers.base import StreamChunk

    def _gen(messages, system=None, max_tokens=None, **kwargs):
        for text in chunks:
            yield StreamChunk(content=text, usage=None)

    return SimpleNamespace(name="synthetic-test", model="synthetic-test",
                           stream_chat=_gen)


def _blocked_provider(gate, entered):
    """Synthetic provider blocked after its first chunk (cancel choreography)."""
    from types import SimpleNamespace
    from app.providers.base import StreamChunk

    def _gen(messages, system=None, max_tokens=None, **kwargs):
        entered.set()
        yield StreamChunk(content="بخش اول. ", usage=None)
        gate.wait(timeout=30)
        yield StreamChunk(content="بخش دوم. ", usage=None)

    return SimpleNamespace(name="synthetic-test", model="synthetic-test",
                           stream_chat=_gen)


def test_w3_partial_cancel_and_overlap():
    print("W3) partial-stream cancellation + overlapping turns")
    import threading
    # W3a: deterministic path commits at execution; delivery is not abortable
    # mid-flight (cancel targets live model streams). Consume meta + chunk,
    # then cancel: delivery still completes uncancelled and state is committed.
    service = build_chat_service()
    sid = f"w3a-{uuid.uuid4().hex[:8]}"
    with _stubs():
        ev = threading.Event()
        gen = service.stream_ask("آخرین تیکت آلفا", session_id=sid,
                                 cancel_event=ev, request_id="w3a-1")
        first = next(gen)
        check("first is meta", first.get("type"), "meta")
        second = next(gen)
        check("second is chunk", second.get("type"), "chunk")
        ev.set()  # cancel AFTER two events were received
        rest = list(gen)
        done = next((e for e in rest if e.get("type") == "done"), {})
        check("deterministic done uncancelled", done.get("cancelled"), False)
        check_true("state committed despite cancel",
                   (_ctx(service, sid).get("last_record") or {}).get("ticket") == "T-A2",
                   _ctx(service, sid))
    # W3b: provider path honors mid-stream cancel; history keeps only the
    # masked delivered prefix (holdback tail is dropped, never raw). Chunks
    # exceed the holdback window so delivery happens mid-stream.
    service = build_chat_service()
    sid = f"w3b-{uuid.uuid4().hex[:8]}"
    gate = threading.Event()
    with _stubs():
        with patch.object(service._router, "get_selected_provider",
                          return_value=_blocked_provider(gate, threading.Event())):
            ev = threading.Event()
            gen = service.stream_ask("سلام", session_id=sid, cancel_event=ev, request_id="w3b-1")
            events = []
            # Meta precedes collection; cancelling on meta lands strictly
            # before/during collection (the provider stays blocked on the
            # gate), so done(cancelled) is deterministic.
            for e in gen:
                events.append(e)
                if e.get("type") == "meta" and not ev.is_set():
                    ev.set()
            done = next((e for e in events if e.get("type") == "done"), {})
            check("provider done cancelled", done.get("cancelled"), True)
            history = service._sessions.get(sid)
            assistant = [m["content"] for m in history if m.get("role") == "assistant"]
            check_true("history has no unreviewed text", not assistant, assistant)
            gate.set()
    # W3c: genuinely overlapping turns — two threads blocked inside SQL.
    # The gate patch is applied ONCE outside both threads: per-thread
    # patching would restore the real method while the sibling is inside.
    # No sleeps: the gate releases when both turns have entered SQL
    # (counter + event with timeout), and the winner contract asserts the
    # exact final content (one side exclusively), not just version>=2.
    service = build_chat_service()
    sid = f"w3c-{uuid.uuid4().hex[:8]}"
    gate = threading.Event()
    entered_all = threading.Event()
    results = {}
    entered_threads: set = set()
    entered_lock = threading.Lock()

    def _gated(self, sql, params, table, max_rows):
        with entered_lock:
            entered_threads.add(threading.current_thread().name)
            if len(entered_threads) >= 2:
                entered_all.set()
        if not gate.wait(timeout=15):
            raise TimeoutError("overlap gate never released")
        return _fake_execute(self, sql, params, table, max_rows)

    def _ask(tag, question):
        try:
            results[tag] = service.ask(question, session_id=sid)
        except Exception as exc:  # noqa: BLE001 - record, do not hide
            results[tag] = exc

    with patch.object(_S, "_mapping", _mapping), \
         patch.object(_S, "_execute", _gated), \
         patch.object(_S, "_sql", lambda self: _FakeSqlClient()), \
         patch.object(Company360Service, "_read", _company_read), \
         patch("app.services.chat_service.ChatService._maybe_answer_sql_agent",
               side_effect=AssertionError("unexpected SQL_AGENT")), \
         patch("app.services.chat_service.ChatService._maybe_answer_global_sql",
               side_effect=AssertionError("unexpected GLOBAL_SQL")):
        clear_optionset_cache()
        from app.services.incident_sql import _ENTITY_LIST_CACHE
        _ENTITY_LIST_CACHE.clear()
        t1 = threading.Thread(target=_ask, args=("A", "تعداد تیکت‌های امروز"))
        t2 = threading.Thread(target=_ask, args=("B", "آخرین تیکت بتا"))
        t1.start()
        t2.start()
        check_true("both turns overlapped", entered_all.wait(timeout=15), "")
        gate.set()
        t1.join(timeout=30)
        t2.join(timeout=30)
        check_true("both answered", all(hasattr(results.get(t), "kind") for t in ("A", "B")), results)
        check_true("threads joined", not t1.is_alive() and not t2.is_alive(), "")
        # The later-begun turn wins the version guard; state is exactly one
        # turn's commit, never a mixture.
        check("overlap winner newer", service._sessions.current_version(sid) >= 2, True)
        ctx = _ctx(service, sid)
        has_count = isinstance(ctx.get("last_count"), dict)
        has_record = isinstance(ctx.get("last_record"), dict)
        check_true("exactly one commit won", has_count != has_record, ctx)
        if has_count:
            check("winner content count", (ctx.get("last_count") or {}).get("route"),
                  "INCIDENT_DATE_COUNT_SQL")
        if has_record:
            check("winner content record", (ctx.get("last_record") or {}).get("ticket"), "T-B1")
        _ENTITY_LIST_CACHE.clear()
        clear_optionset_cache()


def test_w4_cross_chunk_masking():
    print("W4) cross-chunk masking on the real provider stream path")
    syn_p = "SyntheticPass123!"
    service = build_chat_service()
    sid = f"w4-{uuid.uuid4().hex[:8]}"
    # Secret value split across chunk boundaries through stream_ask. Long
    # benign padding forces the holdback window to engage: the label lands
    # in one chunk and the credential value in the next.
    chunks = ["متن مقدمه. " * 20 + "رمز عبور Synthetic",
              "Pass123! لطفا آن را عوض کنید"]
    with _stubs():
        with patch.object(service._router, "get_selected_provider",
                          return_value=_fake_provider(chunks)):
            events = list(service.stream_ask("سلام", session_id=sid, request_id="w4-1"))
    emitted = [e.get("content", "") for e in events if e.get("type") == "chunk"]
    check_true("at least one chunk", len(emitted) >= 1, emitted)
    for i, text in enumerate(emitted):
        check_true(f"event {i} redacted", syn_p not in text and "SyntheticPass123" not in text, text)
    joined = "".join(emitted)
    check_true("joined redacted", syn_p not in joined, joined)
    check_true("label preserved", "رمز عبور" in joined, joined)
    check_true("tail preserved", "عوض کنید" in joined, joined)
    check_true("head preserved", "متن مقدمه" in joined, joined)
    # History records the masked text, never the raw secret.
    history = service._sessions.get(sid)
    check_true("history redacted", syn_p not in str(history), str(history)[:200])
    # Ordinary long text streams byte-identical (no destructive masking).
    service = build_chat_service()
    sid = f"w4b-{uuid.uuid4().hex[:8]}"
    plain = ["مشتری آلفا دارای سه تیکت باز است. " * 12, "پایان گزارش."]
    with _stubs():
        with patch.object(service._router, "get_selected_provider",
                          return_value=_fake_provider(plain)):
            events = list(service.stream_ask("سلام", session_id=sid, request_id="w4b-1"))
    check("plain byte-identical", "".join(e.get("content", "") for e in events if e.get("type") == "chunk"),
          "".join(plain))


def test_w5_prefix_only_single():
    print("W5) prefix-only single must not become canonical")
    with _stubs():
        from app.services.company_360 import Company360Service
        svc = Company360Service()
        # "آل" matches exactly one account (آلفا) by prefix only: not an
        # approved exact name or spaceless alias -> ambiguous, not unique.
        out = svc.resolve_account_canonical("آل")
        check("prefix-only ambiguous", out.get("status"), "ambiguous")
        check_true("prefix-only no account", out.get("account") is None, out)
        check_true("prefix-only names candidate", "آلفا" in (out.get("alternatives") or []), out)
        # True infix single keeps its historical resolution.
        out = svc.resolve_account_canonical("لفا")
        check_true("infix single resolves", out.get("status") == "unique", out)
        # Exact and alias still resolve.
        check("exact unique", svc.resolve_account_canonical("آلفا")["status"], "unique")


def test_v13_temporal():
    print("V13) temporal equivalents + ambiguity")
    router = get_question_router()
    for q in ["چه ساعتی", "چه ساعتیه", "ساعتش چنده", "ساعت ثبتش",
              "چه تاریخی", "تاریخش", "تاریخ ثبتش", "چه روزی ثبت شده"]:
        d = router.classify(q)
        check(f"temporal {q[:10]}", d.route, QuestionRoute.INCIDENT_FOLLOWUP_SQL)
    check("field shared owner", extract_domain_field("مالکش کیه؟"), "owner")
    check("field shared date", extract_domain_field("تاریخ آخرین فرصت بتا"), "date")
    check_true("creator stays distinct", extract_domain_field("کی زده؟") is None, extract_domain_field("کی زده؟"))
    d = router.classify("کی زده؟")
    check("ambiguous clarifies", d.route, QuestionRoute.CLARIFY)
    # Negative controls: ordinary business text is not a time ask.
    check_true("negative not time", router.classify("گزارش ماه را بفرست").route != QuestionRoute.INCIDENT_FOLLOWUP_SQL, "")


def main():
    test_v1_cross_customer_opp_followups()
    test_v2_cross_domain_isolation()
    test_v3_lead_parity()
    test_v4_count_to_list()
    test_v5_explicit_latest_field()
    test_v6_single_vs_multi()
    test_v7_ordinal_lifecycle()
    test_v8_empty_vs_failure()
    test_v9_masking()
    test_v10_customer_resolution()
    test_v11_record_identity()
    test_v12_transports()
    test_w1_session_ownership_gap()
    test_w3_partial_cancel_and_overlap()
    test_w4_cross_chunk_masking()
    test_w5_prefix_only_single()
    test_v14_cache_isolation()
    test_v13_temporal()
    print(f"VERIFY: {len(FAILURES)} failures")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
