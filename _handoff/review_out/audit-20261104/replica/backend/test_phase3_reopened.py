"""Phase 3 reopened-defect regressions (corrective continuation).

Standalone runner, same style as the other backend test_*.py files (no
pytest dependency). All fixtures are synthetic; SQL is stubbed at the
service boundary (IncidentSqlService._execute/_mapping and
Company360Service._read); the live database and models are never touched.

Covers:
  R0 rendered/committed ID invariant (incl. UUID/datetime/Decimal shapes,
     legacy/filtered lists, malformed IDs, requested/returned counts)
  R1 ordinal lifecycle (select-1-then-2, failed ordinal preserves set,
     expired/superseded, late-response guard, source error)
  R2 plural owner requests (set answer, no-set clarification, lead)
  R3 copied-row references (bind/conflict, no manufactured filters)
  R4 Customer 360 canonical resolution (unique/ambiguous/duplicate/
     wildcard/spaceless, all profile forms, zero-record accounts)
  R5 possessive latest via customer focus (sessions 1-5, 10)
  R6 selected-record field convergence (owner/title/date/time/weekday,
     excerpt, no count/aggregate execution)
  R7 preservation spot-checks + transport (ask/stream/POST/SSE)

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_phase3_reopened.py

Exit code 0 only if all checks pass.
"""

from __future__ import annotations

import sys
import uuid
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from unittest.mock import patch

sys.path.insert(0, "backend")

from app.services import domain_registry as REG  # noqa: E402
from app.services.chat_service import (  # noqa: E402
    _is_plural_owner_request,
    _validate_copied_reference,
)
from app.services.company_360 import Company360Service  # noqa: E402
from app.services.incident_sql import (  # noqa: E402
    IncidentSqlService as _S,
    canonical_row_id,
    clear_optionset_cache,
    format_ticket_weekday_answer,
)
from app.services.question_router import (  # noqa: E402
    QuestionRoute,
    get_question_router,
)
from app.sql_agent import catalog  # noqa: E402
from test_golden import build_chat_service  # noqa: E402
import test_ticket_context_patch as T  # noqa: E402


FAILURES: list[str] = []


def check(label: str, actual, expected) -> None:
    if actual == expected:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def check_true(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {detail}"[:260])
        FAILURES.append(label)


# --------------------------------------------------------------------------
# Synthetic fixtures (no real CRM data).
# A older latest, B newer (global latest is B), distinct identities.
# --------------------------------------------------------------------------
A1 = {"ticket": "T-A1", "title": "Title A old", "description": "Body A old",
      "created": "2026-08-01", "owner": "مالک آلفا", "customer": "آلفا",
      "status": 1, "state": 0}
A2 = {"ticket": "T-A2", "title": "Title A new", "description": "Body A new",
      "created": "2026-09-01T14:05:06", "owner": "مالک آلفا", "customer": "آلفا",
      "status": 6, "state": 2}
B1 = {"ticket": "T-B1", "title": "Title B", "description": "Body B",
      "created": "2026-09-10", "owner": "مالک بتا", "customer": "بتا",
      "status": 1, "state": 0}
INCIDENTS = [dict(A1), dict(A2), dict(B1)]

OA1 = {"opportunity_id": "50000000-0000-0000-0000-000000000101", "name": "Alpha opp one", "customer_id": "آلفا",
       "status_code": 1, "estimated_value": 100, "created_on": "2026-09-02",
       "owner": "مالک آلفا یک"}
OA2 = {"opportunity_id": "50000000-0000-0000-0000-000000000102", "name": "Alpha opp two", "customer_id": "آلفا",
       "status_code": 3, "estimated_value": 200, "created_on": "2026-08-15",
       "owner": "مالک آلفا دو"}
OPPS = [dict(OA1), dict(OA2)]

LA1 = {"lead_id": "60000000-0000-0000-0000-000000000101", "full_name": "Lead A one", "company_name": "آلفا",
       "subject": "Sub A", "status_code": 1, "created_on": "2026-09-03"}
LA2 = {"lead_id": "60000000-0000-0000-0000-000000000102", "full_name": "Lead A two", "company_name": "آلفا",
       "subject": "Sub B", "status_code": 2, "created_on": "2026-08-11"}
LEADS = [dict(LA1), dict(LA2)]

OWNERS = ["مالک آلفا", "مالک بتا"]
CUSTOMERS = ["آلفا", "بتا", "گاما"]

ACCOUNTS = [
    {"account_id": "ACC-A", "name": "آلفا", "telephone": "", "city": ""},
    {"account_id": "ACC-B", "name": "بتا", "telephone": "", "city": ""},
    {"account_id": "ACC-C", "name": "گاما", "telephone": "", "city": ""},
    {"account_id": "ACC-D1", "name": "مدیران", "telephone": "", "city": ""},
    {"account_id": "ACC-D2", "name": "مدیران", "telephone": "", "city": ""},
    {"account_id": "ACC-F1", "name": "نیرو فراب", "telephone": "", "city": ""},
    {"account_id": "ACC-F2", "name": "نیرو فراب پاسارگاد", "telephone": "", "city": ""},
    {"account_id": "ACC-G1", "name": "100% مطمئن", "telephone": "", "city": ""},
]
ACCOUNT_TICKETS = {
    "ACC-A": [dict(A2), dict(A1)],
    "ACC-B": [dict(B1)],
}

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

MALFORMED_OPPS = {"on": False}
FAIL_NEXT = {"on": False}


def _maps() -> dict:
    codes = catalog.object_type_codes()
    return {
        str(codes["incident"]): {
            "0": [(1065, "صفر")],
            "1": [(1065, "باز")],
            "6": [(1033, "کنسل شده"), (1065, "لغو شد")],
        },
        str(codes["opportunity"]): {
            "1": [(1065, "فعال")],
            "3": [(1065, "برنده")],
        },
        str(codes["lead"]): {
            "1": [(1065, "جدید")],
            "2": [(1033, "Contacted")],
        },
    }


def _preferred(entries) -> str:
    ranked = sorted(entries, key=lambda e: (
        0 if e[0] == 1065 else 1 if e[0] == 1033 else 2, e[0], e[1]))
    return ranked[0][1]


def _customer_key(params) -> str:
    text = " ".join(str(p).lower() for p in (params or []))
    if "بتا" in text or "beta" in text:
        return "beta"
    if "گاما" in text or "gamma" in text:
        return "gamma"
    if "آلفا" in text or "الفا" in text or "alpha" in text:
        return "alpha"
    return ""


def _ordered(rows, ck, ik):
    return sorted(rows, key=lambda r: (str(r.get(ck) or ""), str(r.get(ik) or "")),
                  reverse=True)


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
        if "ATTRIBUTEVALUE IN" in s:
            codes = [str(p) for p in (params or [])[2:] if str(p).lstrip("-").isdigit()]
        else:
            codes = [str(c) for c in entries.keys()]
        rows = [{"code": c, "label": _preferred(entries[c])}
                for c in codes if c in entries]
        return (rows[: (max_rows if max_rows is not None else len(rows))], meta)
    if "AS [V]" in s:
        if "OWNERIDNAME" in s:
            return ([{"v": o} for o in OWNERS], meta)
        return ([{"v": c} for c in CUSTOMERS], meta)
    if "TICKETNUMBER" in s and "= ?" in s and "LIKE" not in s and "IN (" not in s:
        want = str((params or [""])[0] or "").strip()
        return ([dict(r) for r in INCIDENTS if r["ticket"] == want], meta)
    if "TICKETNUMBER" in s and "IN (" in s:
        wanted = {str(p).strip() for p in (params or []) if str(p).strip()}
        return ([dict(r) for r in INCIDENTS if str(r.get("ticket")) in wanted], meta)
    if "GROUP BY" in s and "[CODE]" in s:
        key = _customer_key(params)
        hit = {"alpha": "آلفا", "beta": "بتا"}.get(key, "")
        counts: dict[str, int] = {}
        for r in INCIDENTS:
            if hit and r["customer"] == hit:
                counts[str(r["status"])] = counts.get(str(r["status"]), 0) + 1
        return ([{"code": c, "n": n} for c, n in sorted(counts.items())], meta)
    if "COUNT(*)" in s and "OPPORTUNITY" not in s and "LEAD" not in s:
        if "LIKE ?" in s:
            key = _customer_key(params)
            hit = {"alpha": "آلفا", "beta": "بتا"}.get(key, "")
            rows = [r for r in INCIDENTS if r["customer"] == hit] if hit else []
            return ([{"total_count": len(rows)}], meta)
        return ([{"total_count": len(INCIDENTS)}], meta)
    if "TICKETNUMBER" in s or ("FROM " in s and "NCIDENT" in s):
        m = _re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        if "LIKE ?" in s:
            key = _customer_key(params)
            hit = {"alpha": "آلفا", "beta": "بتا"}.get(key, "")
            rows = [r for r in INCIDENTS if r["customer"] == hit] if hit else []
        else:
            rows = list(INCIDENTS)
        if "COUNT(*)" in s:
            return ([{"total_count": len(rows)}], meta)
        return (_ordered([dict(r) for r in rows], "created", "ticket")[:limit], meta)
    if "OPPORTUNITY" in s and "QUALIFYINGOPPORTUNITYID" not in s:
        if "= ?" in s and "LIKE" not in s:
            want = str((params or [""])[0] or "").strip()
            return ([dict(r) for r in OPPS if str(r["opportunity_id"]) == want], meta)
        m = _re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        if "LIKE ?" in s:
            key = _customer_key(params)
            rows = [r for r in OPPS if r["customer_id"] == "آلفا"] if key == "alpha" else []
        else:
            rows = list(OPPS)
        if "IN (" in s:
            want_codes = {str(p) for p in (params or [])[1:] if str(p).lstrip("-").isdigit()}
            rows = [r for r in rows if str(r.get("status_code")) in want_codes]
        if "COUNT(*)" in s:
            return ([{"total_count": len(rows)}], meta)
        out = []
        for r in _ordered([dict(r) for r in rows], "created_on", "opportunity_id")[:limit]:
            if MALFORMED_OPPS["on"]:
                r = {k: v for k, v in r.items() if k != "opportunity_id"}
            out.append(r)
        return (out, meta)
    if "LEAD" in s:
        if "= ?" in s and "LIKE" not in s:
            want = str((params or [""])[0] or "").strip()
            return ([dict(r) for r in LEADS if r["lead_id"] == want], meta)
        m = _re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        if "LIKE ?" in s:
            key = _customer_key(params)
            rows = [r for r in LEADS if r["company_name"] == "آلفا"] if key == "alpha" else []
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

    params = list(params or [])
    meta_rows: list[dict] = []
    s = sql
    su = sql.upper()
    if "ADDRESS1_CITY AS [CITY]" in su:
        if "ACCOUNTID = ?" in su:
            want = str(params[0] if params else "").strip()
            found = [dict(a) for a in ACCOUNTS if a["account_id"] == want]
            return found
        # Server LIKE semantics under a Persian AI collation: alef/yeh/kaf
        # variants fold, so compare normalized forms on both sides.
        from app.services.incident_sql import _normalize_for_match

        needles = []
        for p in params:
            raw = str(p)
            # Mirror server LIKE semantics: %x% substring, x% prefix.
            # Unwrap exactly one layer (strip() would eat an escaped \%).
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
        out = []
        for a in ordered:
            normed = _normalize_for_match(a["name"])
            if any(n and (n in normed if m == "sub" else normed.startswith(n))
                   for m, n in needles):
                out.append(dict(a))
        return out[: (max_rows or 20)]
    if "TICKETNUMBER AS [TICKET]" in su:
        # latest_tickets(account_id, limit): newest-first per account.
        want = str(params[0] if params else "").strip() if params else ""
        tickets = ACCOUNT_TICKETS.get(want, [])
        m = _re.search(r"TOP (\d+)", su)
        limit = int(m.group(1)) if m else 5
        out = []
        for r in tickets[:limit]:
            out.append({"ticket": r["ticket"], "title": r["title"],
                        "created": r["created"], "status_code": r["status"]})
        return out
    if "COUNT(*) AS [C]" in su and "CUSTOMERIDTYPE" in su.replace(" ", ""):
        want = str(params[0] if params else "").strip() if params else ""
        return [{"c": len(ACCOUNT_TICKETS.get(want, []))}]
    if "COUNT(*) AS [C]" in su and "CONTACT" in su and "INCIDENT" not in su:
        return [{"c": 0}]
    if "FULLNAME AS [FULLNAME]" in su:
        return []
    if "REGARDINGOBJECTTYPECODE" in su:
        return []
    if "COUNT(*) AS [C]" in su:
        return [{"c": 0}]
    if "OPPORTUNITYID AS [OPPORTUNITY_ID]" in su or "STRINGMAP" in su:
        if "STRINGMAP" in su:
            got = [str(p) for p in params[2:] if str(p).lstrip("-").isdigit()] if len(params) > 2 else []
            entries = _maps()[str(params[0])] if params and str(params[0]) in _maps() else {}
            if not got:
                got = [str(c) for c in entries.keys()]
            return [{"code": c, "label": _preferred(entries[c])} for c in got if c in entries]
        return []
    return meta_rows


class _Fake360Sql:
    def exec_readonly(self, sql, params=None, max_rows=None, timeout=None):
        return {"columns": [], "rows": [], "truncated": False}


@contextmanager
def _stubs():
    clear_optionset_cache()
    from app.services.incident_sql import _ENTITY_LIST_CACHE

    _ENTITY_LIST_CACHE.clear()
    try:
        with patch.object(_S, "_mapping", _mapping), \
             patch.object(_S, "_execute", _fake_execute), \
             patch.object(_S, "_sql", lambda self: _FakeSqlClient()), \
             patch.object(Company360Service, "_read", _company_read):
            yield
    finally:
        _ENTITY_LIST_CACHE.clear()
        clear_optionset_cache()


@contextmanager
def _recording(calls: list):
    def _rec(self, sql, params, table, max_rows):
        calls.append({"sql": sql, "params": [str(p) for p in (params or [])]})
        return _fake_execute(self, sql, params, table, max_rows)

    def _crec(self, sql, params=None, max_rows=None):
        calls.append({"sql": sql, "params": [str(p) for p in (params or [])]})
        return _company_read(self, sql, params, max_rows)

    clear_optionset_cache()
    try:
        with patch.object(_S, "_mapping", _mapping), \
             patch.object(_S, "_execute", _rec), \
             patch.object(_S, "_sql", lambda self: _FakeSqlClient()), \
             patch.object(Company360Service, "_read", _crec):
            yield
    finally:
        clear_optionset_cache()


def _turn(service, runner: str, question: str, session_id: str, **kwargs):
    if runner == "ask":
        result = service.ask(question, session_id=session_id, **kwargs)
        return result.kind, result.meta or {}, result.answer or ""
    meta_event, answer, _events = T._run_stream(service, question, session_id, **kwargs)
    return meta_event.get("kind"), meta_event.get("meta") or {}, answer


def _ctx(service, session_id: str) -> dict:
    return service._sessions.get_conversation_context(session_id) or {}


# --------------------------------------------------------------------------
# R0. Rendered/committed ID invariant.
# --------------------------------------------------------------------------
def test_rendered_committed_invariant() -> None:
    print("R0) rendered == committed")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"r0-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            kind, meta, answer = _turn(service, runner, "۲ فرصت آخر آلفا", sid)
            table = None
        check(f"{runner} kind", kind, "incident_sql")
        # Re-fetch through a recording run to inspect rendered rows.
        service = build_chat_service()
        sid = f"r0b-{runner}-{uuid.uuid4().hex[:8]}"
        calls: list = []
        with _recording(calls):
            kind, meta, answer = _turn(service, runner, "۲ فرصت آخر آلفا", sid)
            stored = ((_ctx(service, sid).get("opp_last_set") or {}).get("ids") or [])
        check(f"{runner} stored", stored, ["50000000-0000-0000-0000-000000000101", "50000000-0000-0000-0000-000000000102"])
        check(f"{runner} count", (_ctx(service, sid).get("opp_last_set") or {}).get("count"), 2)
        # Malformed identity: rows displayed, zero IDs -> explicit failure.
        service = build_chat_service()
        sid = f"r0c-{runner}-{uuid.uuid4().hex[:8]}"
        MALFORMED_OPPS["on"] = True
        try:
            with _stubs():
                kind, meta, answer = _turn(service, runner, "۲ فرصت آخر آلفا", sid)
                outcome = (_ctx(service, sid).get("opp_last_set") or {}).get("outcome")
                kind2, meta2, answer2 = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
        finally:
            MALFORMED_OPPS["on"] = False
        check(f"{runner} identity outcome", outcome, "identity_failure")
        check(f"{runner} identity clarifies", kind2, "clarification")
        check_true(f"{runner} identity no rerun", "50000000-0000" not in answer2, answer2[:200])
    # Canonical boundary: UUID objects and serialized strings compare equal.
    check("uuid canonical", canonical_row_id("opportunity", {"opportunity_id": uuid.UUID(int=1)}),
          canonical_row_id("opportunity", {"opportunity_id": str(uuid.UUID(int=1))}))
    # Requested 1, returned 1: single-item list binds its ordinal; 2 is out of range.
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"r0d-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            k0, m0, a0 = _turn(service, runner, "فرصت آخر آلفا", sid)
            stored = ((_ctx(service, sid).get("opp_last_set") or {}).get("ids") or [])
        check(f"{runner} single stored", stored, ["50000000-0000-0000-0000-000000000101"])
        with _stubs():
            k1, m1, a1 = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
            k2, m2, a2 = _turn(service, runner, "وضعیت فرصت دوم چیست؟", sid)
        check(f"{runner} single binds", k1, "incident_sql")
        check_true(f"{runner} single owner", "مالک آلفا یک" in a1, a1[:160])
        check(f"{runner} single second clarifies", k2, "clarification")
    check("missing id", canonical_row_id("opportunity", {"name": "x"}), "")
    check("none id", canonical_row_id("opportunity", {"opportunity_id": None}), "")
    check("unregistered", canonical_row_id("contract", {"id": "1"}), "")
    check("registry keys", (REG.get_domain("opportunity").id_output_key,
                            REG.get_domain("lead").id_output_key,
                            REG.get_domain("incident").id_output_key),
          ("opportunity_id", "lead_id", "ticket"))
    check("registry valid", REG.validate_registry(), [])


# --------------------------------------------------------------------------
# R1. Ordinal lifecycle incl. failed-ordinal preservation.
# --------------------------------------------------------------------------
def test_ordinal_lifecycle() -> None:
    print("R1) ordinal lifecycle")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"r1-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "۲ فرصت آخر آلفا", sid)
            before = dict(_ctx(service, sid).get("opp_last_set") or {})
            k3, m3, a3 = _turn(service, runner, "مالک فرصت سوم کیست؟", sid)
            after = dict(_ctx(service, sid).get("opp_last_set") or {})
        check(f"{runner} ordinal3 clarifies", k3, "clarification")
        check(f"{runner} set preserved", after, before)
        check_true(f"{runner} set intact", (after.get("ids") or []) == ["50000000-0000-0000-0000-000000000101", "50000000-0000-0000-0000-000000000102"], after)
        with _stubs():
            k1, m1, a1 = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
            k2, m2, a2 = _turn(service, runner, "وضعیت فرصت دوم چیست؟", sid)
        check(f"{runner} owner1", k1, "incident_sql")
        check_true(f"{runner} owner1 grounded", "مالک آلفا یک" in a1, a1[:200])
        check(f"{runner} status2", k2, "incident_sql")
        check_true(f"{runner} status2 grounded", "برنده" in a2, a2[:200])
        # Supersession: a newer list replaces eligibility.
        with _stubs():
            _turn(service, runner, "۲ فرصت آخر بتا", sid)
            k4, m4, a4 = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
        check(f"{runner} superseded clarifies", k4, "clarification")
        # Source error after a good list: set stays explicitly usable.
        service = build_chat_service()
        sid = f"r1b-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "۲ فرصت آخر آلفا", sid)
            FAIL_NEXT["on"] = True
            try:
                k5, m5, a5 = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
            except RuntimeError:
                k5, m5, a5 = "raised", {}, ""
            FAIL_NEXT["on"] = False
            k6, m6, a6 = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
        check(f"{runner} error keeps set", k6, "incident_sql")
        check_true(f"{runner} error keeps owner", "مالک آلفا یک" in a6, a6[:200])
    # Late/stale commit guard: an older turn version cannot overwrite newer state.
    service = build_chat_service()
    stale = {"ids": ["OLD"], "count": 1, "version": 1}
    service._sessions._contexts["late"] = {"opp_last_set": {"ids": ["NEW"], "count": 1,
                                                            "version": 5}}
    service._sessions._versions["late"] = 5
    ok = service._sessions.commit_context("late", {"opp_last_set": stale}, 4)
    check("stale rejected", ok, False)
    check("newer intact", service._sessions._contexts["late"]["opp_last_set"]["ids"], ["NEW"])


# --------------------------------------------------------------------------
# R2. Plural owner requests.
# --------------------------------------------------------------------------
def test_plural_owner() -> None:
    print("R2) plural owner")
    check("plural detected", _is_plural_owner_request("مالک فرصت ها", "opportunity"), True)
    check("ordinal excluded", _is_plural_owner_request("مالک فرصت اول", "opportunity"), False)
    check("count excluded", _is_plural_owner_request("تعداد مالک فرصت‌ها", "opportunity"), False)
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"r2-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "۲ فرصت آخر آلفا", sid)
            before = dict(_ctx(service, sid).get("opp_last_set") or {})
            kind, meta, answer = _turn(service, runner, "مالک فرصت ها", sid)
            after = dict(_ctx(service, sid).get("opp_last_set") or {})
        check(f"{runner} plural kind", kind, "incident_sql")
        check_true(f"{runner} plural owners",
                   "مالک آلفا یک" in answer and "مالک آلفا دو" in answer, answer[:240])
        check(f"{runner} set untouched", after, before)
        check(f"{runner} route", (meta.get("route") or ""), "OPPORTUNITY_SET_OWNER_SQL")
        # No eligible set -> targeted selection question, never count/latest.
        service = build_chat_service()
        sid = f"r2b-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            kind, meta, answer = _turn(service, runner, "مالک فرصت ها", sid)
        check(f"{runner} no-set clarifies", kind, "clarification")
        check_true(f"{runner} no count/latest ask",
                   "تعداد" not in answer and "آخرین‌ها" not in answer, answer[:200])
        # Lead plural owner -> explicit unsupported.
        with _stubs():
            kind, meta, answer = _turn(service, runner, "مالک سرنخ ها", sid)
        check(f"{runner} lead unsupported", kind, "clarification")
        check_true(f"{runner} lead explicit", "پشتیبانی نمی‌شود" in answer, answer[:200])


# --------------------------------------------------------------------------
# R3. Copied-row references.
# --------------------------------------------------------------------------
def test_copied_rows() -> None:
    print("R3) copied rows")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"r3-{runner}-{uuid.uuid4().hex[:8]}"
        calls: list = []
        with _recording(calls):
            _turn(service, runner, "۲ فرصت آخر آلفا", sid)
            copied = ("مالک فرصت دوم 2) Alpha opp two — برنده — 200 — 2026-08-15")
            kind, meta, answer = _turn(service, runner, copied, sid)
        check(f"{runner} copied binds", kind, "incident_sql")
        check_true(f"{runner} copied owner", "مالک آلفا دو" in answer, answer[:200])
        turn_calls = [c for c in calls if "OPPORTUNITY" in c["sql"].upper()]
        check_true(f"{runner} no manufactured filters",
                   not any("IN (" in c["sql"] or "2026" in " ".join(c["params"]) for c in turn_calls),
                   turn_calls)
        # Conflicting ordinal/content clarifies.
        with _stubs():
            kind, meta, answer = _turn(
                service, runner,
                "مالک فرصت اول 1) Alpha opp two — برنده — 200 — 2026-08-15", sid)
        check(f"{runner} conflict clarifies", kind, "clarification")
        # Genuine filtered lists still filter.
        with _stubs():
            kind, meta, answer = _turn(service, runner, "فرصت‌های برنده آلفا", sid)
        check(f"{runner} genuine filter lists", kind, "incident_sql")
        check_true(f"{runner} genuine filter rows", "Alpha opp two" in answer, answer[:200])


def test_reference_validation_units() -> None:
    print("R3) reference units")
    row = dict(OA2)
    ok, _ = _validate_copied_reference(
        "2) Alpha opp two — برنده — 200 — 2026-08-15", row, "opportunity")
    check("agree binds", ok, True)
    ok, _ = _validate_copied_reference("Alpha opp one", row, "opportunity")
    check("wrong name clarifies", ok, False)
    ok, _ = _validate_copied_reference("2026-09-02", row, "opportunity")
    check("wrong date clarifies", ok, False)
    ok, _ = _validate_copied_reference("فعال", row, "opportunity")
    check("wrong status clarifies", ok, False)
    ok, _ = _validate_copied_reference("999", row, "opportunity")
    check("wrong amount clarifies", ok, False)


# --------------------------------------------------------------------------
# R4. Customer 360 canonical resolution.
# --------------------------------------------------------------------------
def test_canonical_resolution_units() -> None:
    print("R4) canonical units")
    with _stubs():
        svc = Company360Service()
        st, acc, alts = svc.resolve_account_canonical("آلفا").values()
        check("exact unique", (st, (acc or {}).get("account_id")), ("unique", "ACC-A"))
        out = svc.resolve_account_canonical("نیروفراب")
        check("spaceless unique", ((out["status"]), (out["account"] or {}).get("account_id")),
              ("unique", "ACC-F1"))
        out = svc.resolve_account_canonical("پاسارگاد")
        check("single substring", (out["status"], (out["account"] or {}).get("account_id")),
              ("unique", "ACC-F2"))
        out = svc.resolve_account_canonical("فراب")
        check("ambiguous", out["status"], "ambiguous")
        check_true("alternatives", "نیرو فراب" in out["alternatives"]
                   and "نیرو فراب پاسارگاد" in out["alternatives"], out["alternatives"])
        out = svc.resolve_account_canonical("مدیران")
        check("duplicates ambiguous", out["status"], "ambiguous")
        check("unknown", svc.resolve_account_canonical("زرنگی")["status"], "none")
        check("empty", svc.resolve_account_canonical("  ")["status"], "none")
        out = svc.resolve_account_canonical("100%")
        # Literal-wildcard proof: the escaped % matches exactly one account
        # (an unescaped % would return every account). A bare prefix is not
        # an approved exact name or alias, so it clarifies with the single
        # candidate named instead of resolving silently.
        check("wildcard literal", (out["status"], out["alternatives"]),
              ("ambiguous", ["100% مطمئن"]))
        check("legacy unique", (svc.resolve_account("آلفا") or {}).get("account_id"), "ACC-A")
        check("legacy ambiguous none", svc.resolve_account("فراب"), None)
        card = svc.build_by_id("ACC-C")
        check_true("zero-record profile", card is not None and card["ticket_count"] == 0, card)
        check("build unknown none", svc.build_by_id("NOPE"), None)


def test_profile_forms() -> None:
    print("R4) profile forms")
    forms = ["آلفا", "اطلاعات کامل آلفا", "اطلاعات شرکت آلفا",
             "مشخصات مشتری آلفا", "نمای 360 آلفا", "نمای ۳۶۰ آلفا"]
    for runner in ("ask", "stream"):
        for form in forms:
            service = build_chat_service()
            sid = f"r4-{runner}-{uuid.uuid4().hex[:8]}"
            with _stubs():
                kind, meta, answer = _turn(service, runner, form, sid)
            check(f"{runner} {form[:12]} card", kind, "company_360")
            check_true(f"{runner} {form[:12]} name", "آلفا" in answer, answer[:160])
            # Card ticket statuses go through the shared preferred-label
            # contract (T-A2 status 6 -> preferred label).
            check_true(f"{runner} {form[:12]} status parity", "لغو شد" in answer,
                       answer[:400])
            focus = _ctx(service, sid).get("account_focus") or {}
            check(f"{runner} {form[:12]} focus", focus.get("account_id"), "ACC-A")
    # Router gates without DB surprises.
    with _stubs():
        for form in forms:
            d = get_question_router().classify(form)
            check(f"route {form[:12]}", d.route, QuestionRoute.COMPANY_360)
        check("short resolves", get_question_router().classify("نیرو فراب").route,
              QuestionRoute.COMPANY_360)
        check("unknown clarifies", get_question_router().classify("زرنگی").route,
              QuestionRoute.CLARIFY)
        check("control safe", get_question_router().classify("بله").route
              in (QuestionRoute.COMPANY_360,), False)
    # Ambiguous + unknown handler behavior.
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"r4b-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            kind, meta, answer = _turn(service, runner, "اطلاعات کامل فراب", sid)
        check(f"{runner} ambiguous clarifies", kind, "clarification")
        check_true(f"{runner} ambiguous lists",
                   "نیرو فراب" in answer and "پاسارگاد" in answer, answer[:240])
        with _stubs():
            kind, meta, answer = _turn(service, runner, "اطلاعات کامل زرنگی", sid)
        check(f"{runner} unknown clarifies", kind, "clarification")


# --------------------------------------------------------------------------
# R5. Possessive latest via customer focus.
# --------------------------------------------------------------------------
def test_focus_latest() -> None:
    print("R5) focus latest")
    with _stubs():
        for q in ["آخرین تیکتش چیه؟", "اخرین تیکتش", "آخرین تیکت این مشتری",
                  "جدیدترین تیکتش را بگو"]:
            d = get_question_router().classify(q)
            check(f"route {q[:12]}", (d.route, (d.params or {}).get("intent")),
                  (QuestionRoute.INCIDENT_FOLLOWUP_SQL, "latest_scoped"))
        d = get_question_router().classify("آخرین تیکت")
        check_true("independent preserved", d.route != QuestionRoute.INCIDENT_FOLLOWUP_SQL
                   or (d.params or {}).get("intent") != "latest_scoped", d.route)
    for runner in ("ask", "stream"):
        # 1. Fresh profile -> possessive latest binds focus, never global B.
        service = build_chat_service()
        sid = f"r5a-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "اطلاعات شرکت آلفا", sid)
            kind, meta, answer = _turn(service, runner, "آخرین تیکتش چیه؟", sid)
        check(f"{runner} s1 kind", kind, "incident_sql")
        check_true(f"{runner} s1 A ticket", "T-A2" in answer, answer[:200])
        check_true(f"{runner} s1 not global", "T-B1" not in answer, answer[:200])
        # 2. Stale competing context loses to the newer profile.
        service = build_chat_service()
        sid = f"r5b-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "آخرین تیکت بتا", sid)
            _turn(service, runner, "اطلاعات شرکت آلفا", sid)
            kind, meta, answer = _turn(service, runner, "آخرین تیکتش چیه؟", sid)
        check(f"{runner} s2 kind", kind, "incident_sql")
        check_true(f"{runner} s2 A ticket", "T-A2" in answer, answer[:200])
        check_true(f"{runner} s2 not stale", "T-B1" not in answer, answer[:200])
        # 3. Empty scope -> scoped empty, never A/B/global.
        service = build_chat_service()
        sid = f"r5c-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "اطلاعات شرکت گاما", sid)
            kind, meta, answer = _turn(service, runner, "آخرین تیکتش؟", sid)
        check(f"{runner} s3 kind", kind, "incident_sql")
        check_true(f"{runner} s3 empty", "پیدا نشد" in answer, answer[:200])
        check_true(f"{runner} s3 scoped",
                   "T-A2" not in answer and "T-B1" not in answer, answer[:200])
        # 4. Missing referent -> clarification with zero business SQL.
        service = build_chat_service()
        sid = f"r5d-{runner}-{uuid.uuid4().hex[:8]}"
        calls: list = []
        with _recording(calls):
            kind, meta, answer = _turn(service, runner, "آخرین تیکتش؟", sid)
        check(f"{runner} s4 clarifies", kind, "clarification")
        check(f"{runner} s4 no sql", calls, [])
        # 5. Independent request keeps the global policy.
        service = build_chat_service()
        sid = f"r5e-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "اطلاعات شرکت آلفا", sid)
            kind, meta, answer = _turn(service, runner, "آخرین تیکت", sid)
        check_true(f"{runner} s5 global", "T-B1" in answer, answer[:200])
        # 10. Old B record + A profile + bare field -> clarify, never stale B.
        service = build_chat_service()
        sid = f"r5f-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            _turn(service, runner, "آخرین تیکت بتا", sid)
            _turn(service, runner, "اطلاعات شرکت آلفا", sid)
            kind, meta, answer = _turn(service, runner, "وضعیتش چیه؟", sid)
        check(f"{runner} s10 clarifies", kind, "clarification")
        # The clarification names the conflict instead of silently
        # answering from the stale record.
        check_true(f"{runner} s10 no stale answer", "مالک بتا" not in answer, answer[:200])


# --------------------------------------------------------------------------
# R6. Selected-record field convergence.
# --------------------------------------------------------------------------
def test_field_convergence() -> None:
    print("R6) field convergence")
    with _stubs():
        cases = {
            "مالکش کیه": "owner", "مالک آن کیست؟": "owner",
            "اونرش کیه": "owner", "اونر این تیکت کیه؟": "owner",
            "موضوعش چیه": "title", "عنوانش چیه": "title",
            "موضوع این تیکت چیست؟": "title",
            "چه روزی بوده": "date", "چه روزی ثبت شده": "date",
            "تاریخش کی بوده": "date", "تاریخ ثبتش چیه": "date",
            "چه ساعتی؟": "date", "ساعتش کی بوده": "date",
            "چه ساعتی بوده": "date", "ساعت ثبتش چنده؟": "date",
            "چه روز هفته‌ای بوده": "weekday",
        }
        for q, intent in cases.items():
            d = get_question_router().classify(q)
            check(f"route {q[:12]}", (d.route, (d.params or {}).get("intent")),
                  (QuestionRoute.INCIDENT_FOLLOWUP_SQL, intent))
    check("weekday derived", format_ticket_weekday_answer(dict(A2))[:40],
          "تیکت T-A2 — Title A new در روز سه‌شنبه (2026-09-01) ثبت شده است."[:40])
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"r6-{runner}-{uuid.uuid4().hex[:8]}"
        calls: list = []
        with _recording(calls):
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            turns = {}
            for q in ["موضوعش چیه", "اونرش کیه", "مالکش کیه", "وضعیتش چیه",
                      "چه روزی بوده", "تاریخش کی بوده", "ساعتش کی بوده", "خلاصه کن"]:
                turns[q] = _turn(service, runner, q, sid)
        for q, (kind, meta, answer) in turns.items():
            check(f"{runner} {q[:10]} kind", kind, "incident_sql")
            check_true(f"{runner} {q[:10]} bound", "T-A2" in answer, answer[:200])
        check_true(f"{runner} title", "Title A new" in turns["موضوعش چیه"][2],
                   turns["موضوعش چیه"][2][:160])
        check_true(f"{runner} owner alias", "مالک آلفا" in turns["اونرش کیه"][2],
                   turns["اونرش کیه"][2][:160])
        check_true(f"{runner} date", "2026-09-01" in turns["چه روزی بوده"][2],
                   turns["چه روزی بوده"][2][:160])
        check_true(f"{runner} clock", "14:05:06" in turns["ساعتش کی بوده"][2],
                   turns["ساعتش کی بوده"][2][:160])
        check_true(f"{runner} excerpt", "گزیده" in turns["خلاصه کن"][2],
                   turns["خلاصه کن"][2][:200])
        sqls = [c["sql"].upper() for c in calls]
        check_true(f"{runner} no count ops",
                   not any("AS [TOTAL_COUNT]" in s or "TICKET_COUNT" in s
                           or ("GROUP BY" in s and "[CODE]" in s) for s in sqls), "")
        check_true(f"{runner} incident only",
                   all("NCIDENT" in s or "STRINGMAP" in s for s in sqls), "")


# --------------------------------------------------------------------------
# R7. Preservation + transport.
# --------------------------------------------------------------------------
def test_preservation_transport() -> None:
    print("R7) preservation + transport")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"r7-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs():
            kind, meta, answer = _turn(service, runner, "نه", sid)
        check(f"{runner} rejection safe", kind, "clarification")
        check_true(f"{runner} no execution", meta.get("query_executed") is not True, meta)
        with _stubs():
            kind, meta, answer = _turn(service, runner, "۳ فرصت آخر", sid)
        check(f"{runner} global opps", kind, "incident_sql")
    # Real ASGI POST + SSE with carried sessions.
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
        r1 = client.post("/api/chat", json={"question": "اطلاعات شرکت آلفا",
                                            "session_id": sid})
        check("http profile", r1.status_code, 200)
        r2 = client.post("/api/chat", json={"question": "آخرین تیکتش چیه؟",
                                            "session_id": sid})
        check("http focus latest", r2.status_code, 200)
        check_true("http A ticket", "T-A2" in (r2.json().get("answer") or ""),
                   (r2.json().get("answer") or "")[:160])
        r3 = client.post("/api/chat", json={"question": "۲ فرصت آخر آلفا",
                                            "session_id": sid})
        check("http opp list", r3.status_code, 200)
        r4 = client.post("/api/chat", json={"question": "مالک فرصت اول کیست؟",
                                            "session_id": sid})
        check_true("http opp owner", "مالک آلفا یک" in (r4.json().get("answer") or ""),
                   (r4.json().get("answer") or "")[:160])
        events = []
        with client.stream("POST", "/api/chat/stream",
                           json={"question": "وضعیت فرصت دوم چیست؟",
                                 "session_id": sid,
                                 "request_id": "r7-stream-1"}) as resp:
            check("sse 200", resp.status_code, 200)
            for line in resp.iter_lines():
                if line.startswith("data:"):
                    events.append(_json.loads(line[len("data:"):].strip()))
        kinds = [e.get("type") for e in events]
        check_true("sse order", kinds and kinds[0] == "stream_started" and kinds[-1] == "done"
                   and "token" in kinds, kinds)
        check_true("sse status", any("برنده" in (e.get("content") or "") for e in events
                                     if e.get("type") == "token"), kinds)


def main() -> int:
    test_rendered_committed_invariant()
    test_ordinal_lifecycle()
    test_plural_owner()
    test_copied_rows()
    test_reference_validation_units()
    test_canonical_resolution_units()
    test_profile_forms()
    test_focus_latest()
    test_field_convergence()
    test_preservation_transport()
    print()
    if FAILURES:
        print(f"REOPENED: FAIL ({len(FAILURES)} failures)")
        for label in FAILURES:
            print(f"  - {label}")
        return 1
    print("ALL REOPENED CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
