"""Phase 3 corrective-closure regressions for confirmed manual-UAT failures.

Standalone runner, same style as the other backend test_*.py files (no
pytest dependency). All fixtures are synthetic; SQL is stubbed at the
IncidentSqlService boundary; the stub StringMap simulates correct server
semantics (one preferred row per code). SQLite/SQL Server never touched.

Covers the task contract:
  A. general metadata/ObjectTypeCode resolution
  B. multi-language status mapping (preferred 1065 over 1033 fallback)
  C. list/detail/ordinal status parity
  D. opportunity ordinals + owner from selected-opportunity evidence
  E. cross-domain result-set isolation
  F. negation/confirmation precedence
  G. time follow-up convergence on the record timestamp
  H. summary-form equivalence on one deterministic path
  I. compatible customer fragments (wrapper stripping + alias discovery)
  J. preservation of successful behavior
  K. valid empty results (no stale-set reuse, template preserved)
  L. service/ask/stream sessions A-E (synthetic equivalents)

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_phase3_corrective.py

Exit code 0 only if all checks pass.
"""

from __future__ import annotations

import sys
import uuid
from contextlib import contextmanager
from unittest.mock import patch

sys.path.insert(0, "backend")

from app.services import domain_registry as REG  # noqa: E402
from app.services.chat_service import (  # noqa: E402
    _has_effective_negation,
    _is_bare_affirmative,
    _is_bare_negative,
    _parse_count_fragment,
    compatible_scope_rebuild,
)
from app.services.incident_sql import (  # noqa: E402
    IncidentSqlService as _S,
    _code_text,
    _filter_scope_rows,
    _find_entity_matches,
    _preferred_label_sql,
    clear_optionset_cache,
    format_opportunity_detail_answer,
    strip_grammatical_wrapper,
)
from app.services.question_router import (  # noqa: E402
    QuestionRoute,
    _detect_incident_followup,
    _is_bare_summary_ask,
    _is_bare_time_ask,
    _norm,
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
# --------------------------------------------------------------------------
M1 = {"ticket": "T-301", "title": "Manager one", "description": "Manager body one",
      "created": "2026-09-12T09:23:11", "owner": "مالک مدیران", "customer": "مدیران",
      "status": 6, "state": 2}
M2 = {"ticket": "T-302", "title": "Manager two", "description": "Manager body two",
      "created": "2026-09-01", "owner": "مالک مدیران", "customer": "مدیران",
      "status": 1, "state": 0}
N1 = {"ticket": "T-311", "title": "Niroo one", "description": "Niroo body",
      "created": "2026-09-10", "owner": "مالک تیکت نیرو فراب", "customer": "نیرو فراب",
      "status": 1, "state": 0}
INCIDENTS = [dict(M1), dict(M2), dict(N1)]

OA1 = {"opportunity_id": "30000000-0000-0000-0000-000000000101", "name": "Alpha opp one", "customer_id": "آلفا",
       "status_code": 1, "estimated_value": 100, "created_on": "2026-09-02",
       "owner": "مالک آلفا یک"}
OA2 = {"opportunity_id": "30000000-0000-0000-0000-000000000102", "name": "Alpha opp two", "customer_id": "آلفا",
       "status_code": 3, "estimated_value": 200, "created_on": "2026-08-15",
       "owner": "مالک آلفا دو"}
ON1 = {"opportunity_id": "30000000-0000-0000-0000-000000000201", "name": "Niroo opp one", "customer_id": "نیرو فراب",
       "status_code": 1, "estimated_value": 500, "created_on": "2026-09-04",
       "owner": "مالک فرصت یک"}
ON2 = {"opportunity_id": "30000000-0000-0000-0000-000000000202", "name": "Niroo opp two", "customer_id": "نیرو فراب",
       "status_code": 3, "estimated_value": 700, "created_on": "2026-08-20",
       "owner": "مالک فرصت دو"}
OPPS = [dict(OA1), dict(OA2), dict(ON1), dict(ON2)]

LA1 = {"lead_id": "40000000-0000-0000-0000-000000000101", "full_name": "Lead A one", "company_name": "آلفا",
       "subject": "Sub A", "status_code": 1, "created_on": "2026-09-03"}
LA2 = {"lead_id": "40000000-0000-0000-0000-000000000102", "full_name": "Lead A two", "company_name": "آلفا",
       "subject": "Sub B", "status_code": 2, "created_on": "2026-08-11"}
LEADS = [dict(LA1), dict(LA2)]

OWNERS = ["مالک مدیران", "مالک تیکت نیرو فراب",
          "مالک فرصت یک", "مالک فرصت دو", "مالک آلفا یک", "مالک آلفا دو"]
CUSTOMERS = ["مدیران", "نیرو فراب", "فراب شرق", "بتا", "گاما", "آلفا"]

INC_MAP = ("incident", "[dbo].[Incident]",
           {"ticket": "TicketNumber", "title": "Title",
            "description": "Description", "created": "CreatedOn",
            "owner": "OwnerIdName", "customer": "CustomerIdName",
            "status": "StatusCode", "state": "StateCode"})
OPP_MAP = ("opportunity", "[dbo].[OpportunityBase]",
           {"opportunity_id": "OpportunityId", "name": "Name",
            "customer": "CustomerId", "status": "StatusCode",
            "estimated_value": "EstimatedValue", "created": "CreatedOn",
            "close_by": "CloseBy", "owner": "OwnerIdName"})
LEAD_MAP = ("lead", "[dbo].[LeadBase]",
            {"lead_id": "LeadId", "lastname": "LastName",
             "firstname": "FirstName", "companyname": "CompanyName",
             "company": "CompanyName", "subject": "Subject",
             "status": "StatusCode", "created": "CreatedOn",
             "qualified_opportunity_id": "QualifyingOpportunityId"})

# Per-entity StringMap programs: {obj_code_key: {code: [(lang, label), ...]}}.
# Keys are resolved from the approved catalog at stub-build time (never
# hard-coded here as jurisprudence: the test reads the same binding the
# implementation must use).
def _maps() -> dict:
    codes = catalog.object_type_codes()
    inc = str(codes["incident"])
    opp = str(codes["opportunity"])
    lead = str(codes["lead"])
    return {
        inc: {
            "0": [(1065, "صفر")],
            "1": [(1065, "باز")],
            "5": [(1065, "الف"), (1065, "ب")],
            "6": [(1033, "کنسل شده"), (1065, "لغو شد")],
        },
        opp: {
            "1": [(1065, "فعال")],
            "3": [(1065, "برنده")],
        },
        lead: {
            "1": [(1065, "جدید")],
            "2": [(1033, "Contacted")],
        },
    }


def _preferred(entries: list[tuple[int, str]]) -> str:
    ranked = sorted(entries, key=lambda e: (
        0 if e[0] == 1065 else 1 if e[0] == 1033 else 2, e[0], e[1]))
    return ranked[0][1]


FAIL_NEXT = {"on": False}


def _customer_key(params) -> str:
    text = " ".join(str(p).lower() for p in (params or []))
    if "مدیران" in text or "مدیران" in text:
        return "managers"
    if "شرق" in text:
        return "farabeast"
    if "فراب" in text:
        return "niroo"
    if "بتا" in text or "beta" in text:
        return "beta"
    if "گاما" in text or "gamma" in text:
        return "gamma"
    if "آلفا" in text or "الفا" in text or "alpha" in text:
        return "alpha"
    return ""


def _ordered_incident(rows):
    return sorted(rows, key=lambda r: (str(r.get("created") or ""),
                                       str(r.get("ticket") or "")), reverse=True)


def _ordered_opp(rows):
    return sorted(rows, key=lambda r: (str(r.get("created_on") or ""),
                                       str(r.get("opportunity_id") or "")), reverse=True)


def _ordered_lead(rows):
    return sorted(rows, key=lambda r: (str(r.get("created_on") or ""),
                                       str(r.get("lead_id") or "")), reverse=True)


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
    # ---- incident shapes ----
    if "TICKETNUMBER" in s and "= ?" in s and "LIKE" not in s and "IN (" not in s:
        want = str((params or [""])[0] or "").strip()
        found = [dict(r) for r in INCIDENTS if r["ticket"] == want]
        return (found, meta)
    if "TICKETNUMBER" in s and "IN (" in s:
        wanted = {str(p).strip() for p in (params or []) if str(p).strip()}
        found = [dict(r) for r in INCIDENTS if str(r.get("ticket")) in wanted]
        return (found, meta)
    if "GROUP BY" in s and "[CODE]" in s:
        key = _customer_key(params)
        counts: dict[str, int] = {}
        for r in INCIDENTS:
            hit = {"managers": "مدیران", "niroo": "نیرو فراب"}.get(key, "")
            if hit and r["customer"] == hit:
                counts[str(r["status"])] = counts.get(str(r["status"]), 0) + 1
        return ([{"code": c, "n": n} for c, n in sorted(counts.items())], meta)
    if "COUNT(*)" in s and "OPPORTUNITY" not in s and "LEAD" not in s:
        if "LIKE ?" in s:
            key = _customer_key(params)
            hit = {"managers": "مدیران", "niroo": "نیرو فراب"}.get(key, "")
            rows = [r for r in INCIDENTS if r["customer"] == hit] if hit else []
            return ([{"total_count": len(rows)}], meta)
        return ([{"total_count": len(INCIDENTS)}], meta)
    if "TICKETNUMBER" in s or ("FROM " in s and "NCIDENT" in s):
        m = _re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        if "LIKE ?" in s:
            key = _customer_key(params)
            hit = {"managers": "مدیران", "niroo": "نیرو فراب"}.get(key, "")
            rows = [r for r in INCIDENTS if r["customer"] == hit] if hit else []
        else:
            rows = list(INCIDENTS)
        if "COUNT(*)" in s:
            return ([{"total_count": len(rows)}], meta)
        return (_ordered_incident([dict(r) for r in rows])[:limit], meta)
    # ---- opportunity shapes (checked before lead: lead SQL carries a
    # qualifying-opportunity link that also mentions opportunity) ----
    if "QUALIFYINGOPPORTUNITYID" in s and "LEAD" in s:
        pass  # lead shape; handled below
    elif "OPPORTUNITY" in s:
        if "= ?" in s and "LIKE" not in s:
            want = str((params or [""])[0] or "").strip()
            return ([dict(r) for r in OPPS if r["opportunity_id"] == want], meta)
        m = _re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        if "LIKE ?" in s:
            key = _customer_key(params)
            hit = {"alpha": "آلفا", "niroo": "نیرو فراب"}.get(key, "")
            rows = [r for r in OPPS if r["customer_id"] == hit] if hit else []
        else:
            rows = list(OPPS)
        if "IN (" in s:
            want_codes = {str(p) for p in (params or [])[1:]
                          if str(p).lstrip("-").isdigit()}
            rows = [r for r in rows if str(r.get("status_code")) in want_codes]
        if "COUNT(*)" in s:
            return ([{"total_count": len(rows)}], meta)
        return (_ordered_opp([dict(r) for r in rows])[:limit], meta)
    # ---- lead shapes ----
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
        return (_ordered_lead([dict(r) for r in rows])[:limit], meta)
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


@contextmanager
def _stubs():
    clear_optionset_cache()
    from app.services.incident_sql import _ENTITY_LIST_CACHE

    _ENTITY_LIST_CACHE.clear()
    try:
        with patch.object(_S, "_mapping", _mapping), \
             patch.object(_S, "_execute", _fake_execute), \
             patch.object(_S, "_sql", lambda self: _FakeSqlClient()):
            yield
    finally:
        _ENTITY_LIST_CACHE.clear()
        clear_optionset_cache()


@contextmanager
def _recording(calls: list):
    def _rec(self, sql, params, table, max_rows):
        calls.append({"sql": sql, "params": [str(p) for p in (params or [])]})
        return _fake_execute(self, sql, params, table, max_rows)

    clear_optionset_cache()
    try:
        with patch.object(_S, "_mapping", _mapping), \
             patch.object(_S, "_execute", _rec), \
             patch.object(_S, "_sql", lambda self: _FakeSqlClient()):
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
# A. General metadata/ObjectTypeCode resolution.
# --------------------------------------------------------------------------
def test_metadata_contract() -> None:
    print("C0) metadata contract")
    check("registry valid", REG.validate_registry(), [])
    for key in ("incident", "opportunity", "lead"):
        check_true(f"{key} registered", REG.get_domain(key) is not None)
    service = build_chat_service()._incident_sql()
    _OPTIONSET = {"incident": "incident_status",
                  "opportunity": "opportunity_status",
                  "lead": "lead_status"}
    with _stubs():
        for key in ("incident", "opportunity", "lead"):
            spec = REG.get_domain(key)
            cfg = catalog.optionset(_OPTIONSET[key])
            expect = catalog.object_type_code(cfg.get("object_type") or key)
            check(f"{key} object code", service.resolve_object_type_code(key), expect)
    with _stubs():
        for bad in ("contract", "account", "", None):
            try:
                service.resolve_object_type_code(bad)
                check_true(f"unregistered {bad!r} fails closed", False)
            except (KeyError, ValueError, AttributeError):
                check_true(f"unregistered {bad!r} fails closed", True)
        for attr in ("statecode", "OwnerIdName", "1=1", ""):
            try:
                service.resolve_option_labels("incident", attr, {1})
                check_true(f"attribute {attr!r} fails closed", False)
            except (KeyError, ValueError):
                check_true(f"attribute {attr!r} fails closed", True)
    # Synthetic future domain: registered metadata validates, but execution
    # stays fail-closed without an approved catalog binding.
    future = REG.DomainSpec(
        key="contract", aliases=("قرارداد",), subjects=("قرارداد",),
        table="contract", id_column="ContractId", display_id="title",
        created_column="CreatedOn", secondary_key="ContractId",
        scope_kind="linked_customer", scope_column="CustomerId",
        status_resolver="contract_status_labels",
        supported_operations=frozenset({"latest_one", "latest_list", "count"}),
        default_list_limit=3, max_list_limit=50,
        ordering="CreatedOn DESC, ContractId DESC", global_policy="allow",
        object_type="contract", status_attribute="statuscode",
        state_attribute="", owner_supported=False, owner_role="",
        owner_label_column="", language_preference=(1065, 1033))
    extended = dict(REG.REGISTRY)
    extended["contract"] = future
    check("future validates", REG.validate_registry(extended), [])
    REG.REGISTRY["contract"] = future
    try:
        with _stubs():
            try:
                service.resolve_object_type_code("contract")
                check_true("future execution fails closed", False)
            except (KeyError, ValueError):
                check_true("future execution fails closed", True)
    finally:
        REG.REGISTRY.pop("contract", None)
    # SQL shape: partitioned identity + explicit 1065/1033 preference.
    shape = _preferred_label_sql("[dbo].[StringMapBase]", "?, ?")
    check_true("partition identity",
               "PARTITION BY ObjectTypeCode, AttributeName, AttributeValue" in shape, shape)
    check_true("language preference",
               "WHEN LangId = 1065 THEN 0 WHEN LangId = 1033 THEN 1 ELSE 2" in shape, shape)
    check_true("no user identifiers", "?" in shape and "112" not in shape, shape)


# --------------------------------------------------------------------------
# B. Multi-language status mapping.
# --------------------------------------------------------------------------
def test_status_mapping() -> None:
    print("C0) status mapping")
    service = build_chat_service()._incident_sql()
    with _stubs():
        labels = service.resolve_option_labels("incident", "statuscode", {0, 1, 5, 6})
    check("code 6 preferred", labels.get("6"), "لغو شد")
    check_true("fallback not leaked", labels.get("6") != "کنسل شده", labels.get("6"))
    check("code 0 preserved", labels.get("0"), "صفر")
    check("code 1", labels.get("1"), "باز")
    check("tie deterministic", labels.get("5"), "الف")
    check("one label per code", len(labels), 4)
    with _stubs():
        check("unknown unmapped", service.resolve_option_labels(
            "incident", "statuscode", {9}), {})
        check("empty no sql", service.resolve_option_labels(
            "incident", "statuscode", set()), {})
    # No cross-domain contamination: same numeric code, different labels.
    with _stubs():
        inc = service.resolve_option_labels("incident", "statuscode", {1})
        opp = service.resolve_option_labels("opportunity", "statuscode", {1})
    check("incident 1", inc.get("1"), "باز")
    check("opportunity 1", opp.get("1"), "فعال")
    check_true("domains differ", inc.get("1") != opp.get("1"))
    # Fallback-only row resolves when no preferred row exists.
    with _stubs():
        lead = service.resolve_option_labels("lead", "statuscode", {2})
    check("lead fallback", lead.get("2"), "Contacted")
    # Metadata failure differs from no mapping.
    with _stubs():
        FAIL_NEXT["on"] = True
        try:
            service.resolve_option_labels("incident", "statuscode", {1})
            check_true("metadata error raises", False)
        except RuntimeError:
            check_true("metadata error raises", True)
    # Cache: second identical lookup issues no new StringMap query; the
    # cached mapping is scoped (clearing forces exactly one reload).
    calls: list = []
    with _recording(calls):
        service.resolve_option_labels("incident", "statuscode", {1, 6})
        first = len([c for c in calls if "STRINGMAP" in c["sql"].upper()])
        service.resolve_option_labels("incident", "statuscode", {6, 1})
        second = len([c for c in calls if "STRINGMAP" in c["sql"].upper()])
    check("cache hit avoids reload", second, first)
    check_true("one metadata query", first == 1, first)
    check("code text zero", _code_text(0), "0")
    check("code text none", _code_text(None), "")


# --------------------------------------------------------------------------
# C. List/detail/ordinal status parity (incident code 6).
# --------------------------------------------------------------------------
def test_incident_status_parity() -> None:
    print("C1) incident status parity")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"c1-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            k1, m1, a1 = _turn(service, runner, "آخرین تیکت مدیران", sid)
            k2, m2, a2 = _turn(service, runner, "وضعیتش چیه؟", sid)
        check(f"{runner} latest kind", k1, "incident_sql")
        check_true(f"{runner} latest label", "لغو شد" in a1, a1[:200])
        check(f"{runner} followup kind", k2, "incident_sql")
        check_true(f"{runner} followup label", "لغو شد" in a2, a2[:200])
        check_true(f"{runner} no fallback", "کنسل شده" not in a2, a2[:200])
        service = build_chat_service()
        sid = f"c1b-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "۲ تیکت آخر مدیران", sid)
            k3, m3, a3 = _turn(service, runner, "وضعیت تیکت اول چیست؟", sid)
        check(f"{runner} ordinal kind", k3, "incident_sql")
        check_true(f"{runner} ordinal label", "لغو شد" in a3, a3[:200])


# --------------------------------------------------------------------------
# D. Opportunity ordinals + owner from selected-opportunity evidence.
# --------------------------------------------------------------------------
def test_opportunity_followups() -> None:
    print("C2) opportunity follow-ups")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"c2-{runner}-{uuid.uuid4().hex[:8]}"
        calls: list = []
        with _recording(calls), T._company_stubs():
            k0, m0, a0 = _turn(service, runner, "۲ فرصت آخر نیرو فراب", sid)
            stored = ((_ctx(service, sid).get("opp_last_set") or {}).get("ids") or [])
        check(f"{runner} list kind", k0, "incident_sql")
        check(f"{runner} stored ids", stored, ["30000000-0000-0000-0000-000000000201", "30000000-0000-0000-0000-000000000202"])
        with _recording(calls), T._company_stubs():
            k1, m1, a1 = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
        check(f"{runner} owner kind", k1, "incident_sql")
        check_true(f"{runner} owner grounded", "مالک فرصت یک" in a1, a1[:200])
        check_true(f"{runner} no incident owner", "مالک تیکت نیرو فراب" not in a1, a1[:200])
        check_true(f"{runner} no incident sql",
                   not any("TICKETNUMBER" in c["sql"].upper() for c in calls), "")
        with _recording([]), T._company_stubs():
            k2, m2, a2 = _turn(service, runner, "وضعیت فرصت دوم چیست؟", sid)
        check(f"{runner} status kind", k2, "incident_sql")
        check_true(f"{runner} status grounded", "برنده" in a2, a2[:200])
        with _recording([]), T._company_stubs():
            k3, m3, a3 = _turn(service, runner, "تاریخ ثبت فرصت دوم چیست؟", sid)
        check(f"{runner} date kind", k3, "incident_sql")
        check_true(f"{runner} date grounded", "2026-08-20" in a3, a3[:200])
        with _recording([]), T._company_stubs():
            k4, m4, a4 = _turn(service, runner, "فرصت دوم", sid)
        check(f"{runner} bare ordinal kind", k4, "incident_sql")
        check_true(f"{runner} bare ordinal record", "30000000-0000-0000-0000-000000000202" in a4, a4[:200])
        with _recording([]), T._company_stubs():
            k5, m5, a5 = _turn(service, runner, "مالک فرصت سوم کیست؟", sid)
        check(f"{runner} out-of-range clarifies", k5, "clarification")
    # Owner unsupported only when the projection is absent: with the
    # approved OwnerIdName projection the label must come through.
    row = dict(ON1)
    check("owner answer", format_opportunity_detail_answer(row, "owner"),
          "مالک/مسئول ثبت‌شده فرصت «30000000-0000-0000-0000-000000000201»: مالک فرصت یک.\nمنبع: SQL Server / opportunity")
    check("unsupported answer", format_opportunity_detail_answer({}, "owner"),
          "دریافت مالک فرصت در حال حاضر از منبع تأییدشده پشتیبانی نمی‌شود.\n"
          "منبع: SQL Server / opportunity")
    kept = _filter_scope_rows([{"customer_id": "نیرو فراب"}, {"customer_id": "فراب شرق"}],
                              "customer_id", "نیرو فراب")
    check("scope filter keeps canonical", [r["customer_id"] for r in kept], ["نیرو فراب"])


# --------------------------------------------------------------------------
# E. Cross-domain result-set isolation.
# --------------------------------------------------------------------------
def test_cross_domain_isolation() -> None:
    print("C3) cross-domain isolation")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"c3a-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "۲ تیکت آخر مدیران", sid)
            _turn(service, runner, "۲ فرصت آخر نیرو فراب", sid)
            kind, meta, answer = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
        check(f"{runner} opp owner kind", kind, "incident_sql")
        check_true(f"{runner} opp owner", "مالک فرصت یک" in answer, answer[:200])
        check_true(f"{runner} no ticket owner", "مالک مدیران" not in answer, answer[:200])

        service = build_chat_service()
        sid = f"c3b-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "۲ فرصت آخر نیرو فراب", sid)
            _turn(service, runner, "۲ تیکت آخر مدیران", sid)
            kind, meta, answer = _turn(service, runner, "وضعیت تیکت دوم چیست؟", sid)
        check(f"{runner} ticket status kind", kind, "incident_sql")
        check_true(f"{runner} ticket status", "باز" in answer, answer[:200])
        check_true(f"{runner} no opp leakage", "30000000-0000" not in answer, answer[:200])

        service = build_chat_service()
        sid = f"c3c-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "۲ سرنخ آخر آلفا", sid)
            kind, meta, answer = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
        check(f"{runner} lead->opp clarifies", kind, "clarification")
        check_true(f"{runner} no lead owner leak", "مالک" not in answer or "فرصت" in answer,
                   answer[:200])

        service = build_chat_service()
        sid = f"c3d-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "۲ فرصت آخر نیرو فراب", sid)
            kind, meta, answer = _turn(service, runner, "مالک تیکت اول کیست؟", sid)
        check(f"{runner} opp->ticket clarifies", kind, "clarification")
        check_true(f"{runner} no opp id leak", "30000000-0000" not in answer, answer[:200])


# --------------------------------------------------------------------------
# F. Negation and confirmation.
# --------------------------------------------------------------------------
def test_negation_units() -> None:
    print("C4) negation units")
    check("bare نه not nine", _parse_count_fragment(_norm("نه")), None)
    check("نه تا is nine", _parse_count_fragment(_norm("نه تا")), 9)
    check("سه stays three", _parse_count_fragment(_norm("سه")), 3)
    check("bare negative", _is_bare_negative(_norm("نه")), True)
    check("نه تا not bare negative", _is_bare_negative(_norm("نه تا")), False)
    check("long negative not bare", _is_bare_negative(_norm("نه، همون قبلی نه")), False)
    check("effective negation", _has_effective_negation(_norm("نه، همون قبلی نه")), True)
    check("count not negation", _has_effective_negation(_norm("نه تا")), False)
    check("negated not affirmative",
          _is_bare_affirmative(_norm("نه، همون قبلی نه")), False)
    check("corrected not affirmative",
          _is_bare_affirmative(_norm("بله، ولی مشتری نیرو فراب")), False)
    d = get_question_router().classify("نه")
    check("bare نه never data", d.route, QuestionRoute.CLARIFY)
    check("wrapper stripped", strip_grammatical_wrapper("برای نیرو فراب"), "نیرو فراب")
    check("alias discovery", _find_entity_matches("نیروفراب", ["نیرو فراب", "بتا"])[0],
          "نیرو فراب")


def test_negation_flows() -> None:
    print("C4) negation flows")
    for runner in ("ask", "stream"):
        # Rejection with pending state: nothing executes, state cleared.
        service = build_chat_service()
        sid = f"c4a-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "آخرین تیکت مدیران", sid)
            _turn(service, runner, "آخرین تیکت ناموجود", sid)
            _turn(service, runner, "مسئول این تیکت کیست؟", sid)
            kind, meta, answer = _turn(service, runner, "نه", sid)
        check(f"{runner} rejects نه", kind, "clarification")
        check_true(f"{runner} نه executes nothing",
                   meta.get("query_executed") is not True, meta)
        check(f"{runner} pending consumed",
              (_ctx(service, sid).get("pending_clarification")), None)

        # Negated referential message is rejection, never confirmation.
        service = build_chat_service()
        sid = f"c4b-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "آخرین تیکت مدیران", sid)
            _turn(service, runner, "آخرین تیکت ناموجود", sid)
            _turn(service, runner, "مسئول این تیکت کیست؟", sid)
            kind, meta, answer = _turn(service, runner, "نه، همون قبلی نه", sid)
        check(f"{runner} rejects qualified نه", kind, "clarification")
        check_true(f"{runner} qualified executes nothing",
                   "T-301" not in answer and "T-302" not in answer, answer[:200])

        # Rejection without pending state: benign, no replay, no count.
        service = build_chat_service()
        sid = f"c4c-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            kind, meta, answer = _turn(service, runner, "نه", sid)
        check(f"{runner} lone نه safe", kind, "clarification")
        check_true(f"{runner} lone نه no execution",
                   meta.get("query_executed") is not True, meta)
        with _stubs(), T._company_stubs():
            kind2, meta2, answer2 = _turn(service, runner, "نه", sid)
        check(f"{runner} repeated نه safe", kind2, "clarification")

        # Consumed confirmation cannot replay via bare affirmation.
        service = build_chat_service()
        sid = f"c4d-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "آخرین تیکت مدیران", sid)
            _turn(service, runner, "آخرین تیکت ناموجود", sid)
            _turn(service, runner, "مسئول این تیکت کیست؟", sid)
            _turn(service, runner, "نه", sid)
            kind, meta, answer = _turn(service, runner, "بله، همان قبلی", sid)
        check_true(f"{runner} consumed cannot replay",
                   "مالک مدیران" not in answer, f"{kind} {answer[:160]}")


# --------------------------------------------------------------------------
# G/H. Time and summary follow-up convergence.
# --------------------------------------------------------------------------
def test_time_summary_convergence() -> None:
    print("C5) time/summary convergence")
    check("bare time shape", _is_bare_time_ask(_norm("چه ساعتی؟")), True)
    check("bare summary shape", _is_bare_summary_ask(_norm("خلاصه کن")), True)
    check("rich summary excluded", _is_bare_summary_ask(_norm("خلاصه گزارش ماه")), False)
    for q in ("چه ساعتی؟", "ساعت ثبتش؟", "چه ساعتی ثبت شده؟", "ساعتش چنده؟"):
        d = get_question_router().classify(q)
        check(f"time route {q[:10]}", (d.route, (d.params or {}).get("intent")),
              (QuestionRoute.INCIDENT_FOLLOWUP_SQL, "date"))
    for q in ("خلاصه کن", "خلاصه‌اش کن", "خلاصه اش کن", "یه خلاصه بگو"):
        d = get_question_router().classify(q)
        check(f"summary route {q[:10]}", (d.route, (d.params or {}).get("intent")),
              (QuestionRoute.INCIDENT_FOLLOWUP_SQL, "summary"))
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"c5-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "آخرین تیکت مدیران", sid)
            times = [_turn(service, runner, q, sid)
                     for q in ("چه ساعتی؟", "ساعت ثبتش؟", "چه ساعتی ثبت شده؟")]
        for (kind, meta, answer), q in zip(times, ("t1", "t2", "t3")):
            check(f"{runner} {q} kind", kind, "incident_sql")
            check_true(f"{runner} {q} clock", "09:23:11" in answer, answer[:200])
            check_true(f"{runner} {q} identity", "T-301" in answer, answer[:200])
        with _stubs(), T._company_stubs():
            sums = [_turn(service, runner, q, sid)
                    for q in ("خلاصه کن", "خلاصه‌اش کن", "خلاصه اش کن", "یه خلاصه بگو")]
        for (kind, meta, answer), q in zip(sums, ("s1", "s2", "s3", "s4")):
            check(f"{runner} {q} kind", kind, "incident_sql")
            check_true(f"{runner} {q} excerpt", "گزیده" in answer, answer[:240])
            check_true(f"{runner} {q} identity", "T-301" in answer, answer[:240])


# --------------------------------------------------------------------------
# I. Compatible customer fragments.
# --------------------------------------------------------------------------
def test_compatible_fragments() -> None:
    print("C6) compatible fragments")
    tpl = {"route": "OPPORTUNITY_LIST_SQL", "raw_question": "3 فرصت آخر نیرو فراب"}
    for frag in ("برای نیرو فراب چطور؟", "برای نیروفراب چطور؟",
                 "برای نیرو‌فراب چطور؟", "برای مدیران چطور؟"):
        rebuilt = compatible_scope_rebuild(tpl, frag)
        check_true(f"rebuild {frag[:12]}", rebuilt is not None, rebuilt)
    check("same op preserved", compatible_scope_rebuild(tpl, "برای مدیران چطور؟"),
          "3 فرصت اخر مدیران")
    check("count fragment rejected", compatible_scope_rebuild(tpl, "۳ فرصت آخر مدیران"), None)
    check("no template", compatible_scope_rebuild(None, "برای مدیران چطور؟"), None)
    check("foreign noun rejected",
          compatible_scope_rebuild(tpl, "برای تیکت بتا چطور؟"), None)
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"c6-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "۳ فرصت آخر نیرو فراب", sid)
            kind, meta, answer = _turn(service, runner, "برای مدیران چطور؟", sid)
        check(f"{runner} fragment kind", kind, "incident_sql")
        check(f"{runner} operation kept", meta.get("domain_operation"), "latest_list")
        check_true(f"{runner} canonical scope", "مدیران" in answer, answer[:200])
        check_true(f"{runner} wrapper excluded", "برای مدیران" not in answer, answer[:200])
        with _stubs(), T._company_stubs():
            kind2, meta2, answer2 = _turn(service, runner, "برای نیروفراب چطور؟", sid)
        check(f"{runner} alias kind", kind2, "incident_sql")
        check_true(f"{runner} alias canonical", "Niroo opp one" in answer2, answer2[:200])


# --------------------------------------------------------------------------
# J. Preservation of successful behavior.
# --------------------------------------------------------------------------
def test_preserved_behavior() -> None:
    print("C7) preserved behavior")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"c7-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            kind, meta, answer = _turn(service, runner, "آخرین تیکت مدیران", sid)
        check(f"{runner} latest one", kind, "incident_sql")
        check_true(f"{runner} latest identity", "T-301" in answer, answer[:200])
        with _stubs(), T._company_stubs():
            kind, meta, answer = _turn(service, runner, "۳ تیکت آخر مدیران", sid)
        check(f"{runner} three latest", kind, "incident_sql")
        with _stubs(), T._company_stubs():
            kind, meta, answer = _turn(service, runner, "۳ فرصت آخر", sid)
        check(f"{runner} global opps", kind, "incident_sql")
        check_true(f"{runner} global rows", "Niroo opp one" in answer and "Alpha opp one" in answer,
                   answer[:240])
        with _stubs(), T._company_stubs():
            kind, meta, answer = _turn(service, runner, "تعداد فرصت‌ها", sid)
        check(f"{runner} opp count", kind, "incident_sql")
        check_true(f"{runner} opp total", "4" in answer, answer[:160])
        with _stubs(), T._company_stubs():
            kind, meta, answer = _turn(service, runner, "فرصت‌ها", sid)
        check(f"{runner} bare plural clarifies", kind, "clarification")
        with _stubs(), T._company_stubs():
            kind, meta, answer = _turn(service, runner, "۳ سرنخ آخر", sid)
        check(f"{runner} leads", kind, "incident_sql")
        check_true(f"{runner} lead rows", "Lead A one" in answer, answer[:200])
    d = get_question_router().classify("نه تا فرصت آخر")
    check("نه تا = nine route", d.route, QuestionRoute.OPPORTUNITY_LIST_SQL)
    check("نه تا = nine limit", (d.params or {}).get("limit"), 9)


# --------------------------------------------------------------------------
# K. Valid empty results.
# --------------------------------------------------------------------------
def test_empty_results() -> None:
    print("C8) empty results")
    for runner in ("ask", "stream"):
        # Nonempty -> empty -> ordinal must clarify (no stale alpha owner).
        service = build_chat_service()
        sid = f"c8-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "۳ فرصت آخر آلفا", sid)
            k0, m0, a0 = _turn(service, runner, "۳ فرصت آخر بتا", sid)
        check(f"{runner} empty kind", k0, "incident_sql")
        check_true(f"{runner} empty wording", "پیدا نشد" in a0, a0[:200])
        check_true(f"{runner} empty names beta", "بتا" in a0, a0[:200])
        stored = ((_ctx(service, sid).get("opp_last_set") or {}).get("ids") or [])
        check(f"{runner} empty overwrites set", stored, [])
        with _stubs(), T._company_stubs():
            kind, meta, answer = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
        check(f"{runner} ordinal after empty clarifies", kind, "clarification")
        check_true(f"{runner} no stale owner", "مالک آلفا" not in answer, answer[:200])
        # Empty result preserves the request template for scope fragments.
        with _stubs(), T._company_stubs():
            kind, meta, answer = _turn(service, runner, "برای آلفا چطور؟", sid)
        check(f"{runner} fragment after empty", kind, "incident_sql")
        check_true(f"{runner} fragment rows", "Alpha opp one" in answer, answer[:200])
        check(f"{runner} operation kept", meta.get("domain_operation"), "latest_list")
        # Independent global request after empty follows global policy.
        with _stubs(), T._company_stubs():
            kind, meta, answer = _turn(service, runner, "۳ فرصت آخر", sid)
        check(f"{runner} global after empty", kind, "incident_sql")
        check_true(f"{runner} global rows", "Niroo opp one" in answer, answer[:200])
        # Failed retrieval commits nothing: the last successful set stays
        # explicitly accessible, unlike a successful empty result.
        service = build_chat_service()
        sid = f"c8b-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            _turn(service, runner, "۲ فرصت آخر نیرو فراب", sid)
            FAIL_NEXT["on"] = True
            try:
                _turn(service, runner, "مالک فرصت اول کیست؟", sid)
            except RuntimeError:
                pass
            kind, meta, answer = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
        FAIL_NEXT["on"] = False
        check(f"{runner} failed keeps explicit set", kind, "incident_sql")
        check_true(f"{runner} failed keeps owner", "مالک فرصت یک" in answer,
                   answer[:200])


# --------------------------------------------------------------------------
# L. End-to-end sessions A-C (synthetic equivalents).
# --------------------------------------------------------------------------
def test_session_a() -> None:
    print("C9) session A (incident detail chain)")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"c9a-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            kinds = []
            k, m, a1 = _turn(service, runner, "آخرین تیکت مدیران", sid)
            kinds.append(k)
            k, m, a2 = _turn(service, runner, "این تیکت برای چه زمانی هست؟", sid)
            kinds.append(k)
            k, m, a3 = _turn(service, runner, "چه ساعتی؟", sid)
            kinds.append(k)
            k, m, a4 = _turn(service, runner, "وضعیتش چیه؟", sid)
            kinds.append(k)
            k, m, a5 = _turn(service, runner, "مسئول پیگیری این تیکت کیست؟", sid)
            kinds.append(k)
            k, m, a6 = _turn(service, runner, "خلاصه کن", sid)
            kinds.append(k)
            k, m, a7 = _turn(service, runner, "خلاصه‌اش کن", sid)
            kinds.append(k)
        check(f"{runner} all deterministic", kinds,
              ["incident_sql"] * 7)
        for label, ans in (("t1", a1), ("t2", a2), ("t3", a3), ("t4", a4),
                           ("t5", a5), ("t6", a6), ("t7", a7)):
            check_true(f"{runner} {label} identity", "T-301" in ans, ans[:200])
        check_true(f"{runner} status preferred", "لغو شد" in a4, a4[:200])
        check_true(f"{runner} clock", "09:23:11" in a3, a3[:200])
        check_true(f"{runner} owner", "مالک مدیران" in a5, a5[:200])
        check_true(f"{runner} summaries agree",
                   ("خلاصه تیکت" in a6) == ("خلاصه تیکت" in a7) and "T-301" in a7,
                   (a6[:160], a7[:160]))


def test_session_b() -> None:
    print("C9) session B (opportunity chain)")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"c9b-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            k1, m1, a1 = _turn(service, runner, "۳ فرصت آخر نیرو فراب", sid)
            k2, m2, a2 = _turn(service, runner, "مالک فرصت اول کیست؟", sid)
            k3, m3, a3 = _turn(service, runner, "وضعیت فرصت دوم چیست؟", sid)
            k4, m4, a4 = _turn(service, runner, "تاریخ ثبت فرصت دوم چیست؟", sid)
        check(f"{runner} kinds", [k1, k2, k3, k4], ["incident_sql"] * 4)
        check_true(f"{runner} owner", "مالک فرصت یک" in a2, a2[:200])
        check_true(f"{runner} status", "برنده" in a3, a3[:200])
        check_true(f"{runner} date", "2026-08-20" in a4, a4[:200])
        check_true(f"{runner} no incident", "T-3" not in a2 and "T-3" not in a3,
                   (a2[:160], a3[:160]))


def test_session_c() -> None:
    print("C9) session C (no stale leakage)")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"c9c-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubs(), T._company_stubs():
            k1, m1, a1 = _turn(service, runner, "۳ فرصت آخر آلفا", sid)
            k2, m2, a2 = _turn(service, runner, "آخرین تیکت نیرو فراب", sid)
            k3, m3, a3 = _turn(service, runner, "۳ فرصت آخر", sid)
            k4, m4, a4 = _turn(service, runner, "۳ سرنخ آخر", sid)
            k5, m5, a5 = _turn(service, runner, "آخرین تیکت", sid)
        check(f"{runner} kinds", [k1, k2, k3, k4, k5],
              ["incident_sql"] * 5)
        check_true(f"{runner} scoped opps", "Alpha opp one" in a1 and "Niroo opp one" not in a1,
                   a1[:200])
        check_true(f"{runner} ticket bind", "T-311" in a2, a2[:200])
        check_true(f"{runner} global opps unscoped", "Niroo opp one" in a3, a3[:240])
        check_true(f"{runner} leads", "Lead A one" in a4, a4[:200])
        check_true(f"{runner} latest ticket incident", "T-301" in a5 or "T-311" in a5,
                   a5[:200])


def test_http_corrective() -> None:
    """M: corrected behaviors over real ASGI routes (POST + SSE)."""
    print("C10) http routes")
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
    # HTTP contract: session ids must be UUID-shaped.
    sid = str(uuid.uuid4())
    with _stubs(), T._company_stubs():
        r1 = client.post("/api/chat", json={"question": "۲ فرصت آخر نیرو فراب",
                                            "session_id": sid})
        check("http list 200", r1.status_code, 200)
        check_true("http list rows", "Niroo opp one" in (r1.json().get("answer") or ""),
                   (r1.json().get("answer") or "")[:160])
        r2 = client.post("/api/chat", json={"question": "مالک فرصت اول کیست؟",
                                            "session_id": sid})
        check("http owner 200", r2.status_code, 200)
        check_true("http owner grounded",
                   "مالک فرصت یک" in (r2.json().get("answer") or ""),
                   (r2.json().get("answer") or "")[:160])
        r3 = client.post("/api/chat", json={"question": "نه", "session_id": sid})
        check("http negation 200", r3.status_code, 200)
        check_true("http negation safe",
                   (r3.json().get("meta") or {}).get("query_executed") is not True,
                   r3.json())
        events = []
        with client.stream("POST", "/api/chat/stream",
                           json={"question": "وضعیت فرصت دوم چیست؟",
                                 "session_id": sid,
                                 "request_id": "c10-stream-1"}) as resp:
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
    test_metadata_contract()
    test_status_mapping()
    test_incident_status_parity()
    test_opportunity_followups()
    test_cross_domain_isolation()
    test_negation_units()
    test_negation_flows()
    test_time_summary_convergence()
    test_compatible_fragments()
    test_preserved_behavior()
    test_empty_results()
    test_session_a()
    test_session_b()
    test_session_c()
    test_http_corrective()
    print()
    if FAILURES:
        print(f"CORRECTIVE: FAIL ({len(FAILURES)} failures)")
        for label in FAILURES:
            print(f"  - {label}")
        return 1
    print("ALL CORRECTIVE CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
