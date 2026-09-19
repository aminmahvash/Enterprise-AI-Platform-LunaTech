"""Incident conversation reliability tests: follow-ups, context, comparison.

Standalone runner, same style as the other backend test_*.py files (no
pytest dependency). All CRM data is synthetic; SQL is stubbed at the
IncidentSqlService boundary with strict raise-if-called executors for
fail-closed paths.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_incident_conversation.py

Exit code 0 only if all checks pass.
"""

from __future__ import annotations

import inspect
import sys
import uuid
from contextlib import contextmanager
from unittest.mock import patch

sys.path.insert(0, "backend")

from app.services.chat_service import (  # noqa: E402
    _check_result_kind,
    _expected_answer_type,
    ChatResult,
)
from app.services.company_360 import Company360Service  # noqa: E402
from app.services.incident_sql import IncidentSqlService as _S  # noqa: E402
from app.services.question_router import QuestionRoute, get_question_router  # noqa: E402
from test_golden import build_chat_service  # noqa: E402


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
        print(f"  FAIL {label} {detail}"[:220])
        FAILURES.append(label)


# --------------------------------------------------------------------------
# Synthetic fixtures (no real CRM data).
# --------------------------------------------------------------------------
A1 = {"ticket": "T-001", "title": "Alpha one", "description": "Alpha body one",
      "created": "2026-09-01", "owner": "مالک آلفا", "customer": "آلفا",
      "status": 1, "state": 0}
A2 = {"ticket": "T-002", "title": "Alpha two", "description": "Alpha body two",
      "created": "2026-08-20", "owner": "مالک آلفا", "customer": "آلفا",
      "status": 2, "state": 1}
B1 = {"ticket": "T-010", "title": "Beta one", "description": "Beta body one",
      "created": "2026-09-05", "owner": "مالک بتا", "customer": "بتا",
      "status": 1, "state": 0}
B2 = {"ticket": "T-011", "title": "Beta two", "description": "Beta body two",
      "created": "2026-08-01", "owner": "مالک بتا", "customer": "بتا",
      "status": 2, "state": 1}
B3 = {"ticket": "T-012", "title": "Beta three", "description": "Beta body three",
      "created": "2026-07-01", "owner": "مالک بتا", "customer": "بتا",
      "status": 2, "state": 1}
ROWS = {"alpha": [dict(A1), dict(A2)], "beta": [dict(B1), dict(B2), dict(B3)]}
COUNTS = {"alpha": 2, "beta": 3}
OWNERS = ["مالک آلفا", "مالک بتا"]
CUSTOMERS = ["آلفا", "بتا", "گاما"]
LABELS = {"1": "باز", "2": "بسته"}

MAPPING = ("incident", "[dbo].[Incident]",
           {"ticket": "TicketNumber", "title": "Title",
            "description": "Description", "created": "CreatedOn",
            "owner": "OwnerIdName", "customer": "CustomerIdName",
            "status": "StatusCode", "state": "StateCode"})


class _FakeSqlClient:
    def resolve_table(self, spec, database=None):
        return "StringMap"

    def qualified_table(self, table, database=None):
        return "[dbo].[StringMap]"


def _customer_of(params) -> str:
    # LIKE params are alef-normalized by the service («آلفا» -> «الفا»).
    text = " ".join(str(p).lower() for p in (params or []))
    if "beta" in text or "بتا" in text:
        return "beta"
    if "alpha" in text or "آلفا" in text or "الفا" in text:
        return "alpha"
    return ""


def _fake_execute(self, sql, params, table, max_rows):
    meta = {"source_type": "stub", "table": table, "query_executed": True}
    s = sql.upper()
    if table == "StringMap" or "STRINGMAP" in s:
        codes = [str(p) for p in (params or [])[2:]]
        return ([{"code": c, "label": LABELS.get(c, c)} for c in codes], meta)
    if "AS [V]" in s:
        if "OWNERIDNAME" in s:
            return ([{"v": o} for o in OWNERS], meta)
        return ([{"v": c} for c in CUSTOMERS], meta)
    if "GROUP BY" in s and "[CODE]" in s:
        key = _customer_of(params)
        counts: dict[str, int] = {}
        for r in ROWS.get(key, []):
            counts[str(r["status"])] = counts.get(str(r["status"]), 0) + 1
        return ([{"code": c, "n": n} for c, n in sorted(counts.items())], meta)
    if "COUNT(*)" in s:
        key = _customer_of(params)
        return ([{"total_count": COUNTS.get(key, 0)}], meta)
    if "TOP 1" in s:
        key = _customer_of(params)
        rows = ROWS.get(key, [])
        return ([dict(rows[0])] if rows else [], meta)
    if "TOP " in s and "LIKE ?" in s:
        import re as _re

        key = _customer_of(params)
        m = _re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        return ([dict(r) for r in ROWS.get(key, [])[:limit]], meta)
    if "IN (" in s and "TICKETNUMBER" in s:
        wanted = {str(p).strip() for p in (params or []) if str(p).strip()}
        found = [dict(r) for rows in ROWS.values() for r in rows if str(r.get("ticket")) in wanted]
        return (found, meta)
    return ([], meta)


@contextmanager
def _incident_stubs():
    with patch.object(_S, "_mapping", lambda self, table=None: MAPPING), \
         patch.object(_S, "_execute", _fake_execute), \
         patch.object(_S, "_sql", lambda self: _FakeSqlClient()):
        yield


def _boom(calls: list):
    def _raise(sql, params=None, **kwargs):
        calls.append((sql, params))
        raise AssertionError("SQL must not execute here")
    return _raise


def _run_stream(service, question: str, session_id: str):
    events = list(service.stream_ask(question, session_id=session_id))
    meta_event = next((e for e in events if e.get("type") == "meta"), {})
    answer = "".join(e.get("content", "") for e in events if e.get("type") == "chunk")
    return meta_event, answer, events


def _ctx(service, session_id: str) -> dict:
    return service._sessions.get_conversation_context(session_id) or {}


def _turn(service, runner: str, question: str, session_id: str):
    if runner == "ask":
        result = service.ask(question, session_id=session_id)
        return result.kind, result.meta or {}, result.answer or ""
    meta_event, answer, _events = _run_stream(service, question, session_id)
    return meta_event.get("kind"), meta_event.get("meta") or {}, answer


CARD_ALPHA = {
    "account": {"name": "آلفا", "telephone": "", "city": ""},
    "ticket_count": 2,
    "tickets": [{"ticket": "T-001", "title": "Alpha one", "created": "2026-09-01", "status": "باز"}],
    "contact_count": 1,
    "contacts": [{"fullname": "Contact Alpha", "telephone": ""}],
    "opportunity_count": 1,
    "opportunities": [{"name": "Opp Alpha", "status": "برنده", "value": "100",
                       "created": "2026-08-01"}],
    "activities": [{"subject": "Call Alpha", "description": "", "created": "2026-09-03"}],
}
CARD_BETA = {
    "account": {"name": "بتا", "telephone": "", "city": ""},
    "ticket_count": 3,
    "tickets": [{"ticket": "T-010", "title": "Beta one", "created": "2026-09-05", "status": "باز"}],
    "contact_count": 2,
    "contacts": [{"fullname": "Contact Beta", "telephone": ""}],
    "opportunity_count": 2,
    "opportunities": [{"name": "Opp Beta", "status": "برنده", "value": "200",
                       "created": "2026-08-02"}],
    "activities": [{"subject": "Call Beta", "description": "", "created": "2026-09-04"}],
}


@contextmanager
def _company_stubs():
    cards = {"alpha": CARD_ALPHA, "beta": CARD_BETA}

    def _card(name):
        key = (name or "").strip().lower()
        if "beta" in key or "بتا" in key:
            return cards["beta"]
        if "alpha" in key or "آلفا" in key:
            return cards["alpha"]
        return None

    with patch.object(Company360Service, "resolve_account",
                      lambda self, name: ({"account_id": "A-" + (name or "?"), "name": name}
                                          if _card(name) else None)), \
         patch.object(Company360Service, "build", lambda self, name: _card(name)), \
         patch.object(Company360Service, "opportunity_count",
                      lambda self, acc: 2 if "Beta" in str(acc) or "بتا" in str(acc) else 1), \
         patch.object(Company360Service, "latest_opportunities",
                      lambda self, acc, limit=1: [dict(CARD_BETA["opportunities"][0])]
                      if "Beta" in str(acc) or "بتا" in str(acc)
                      else [dict(CARD_ALPHA["opportunities"][0])]), \
         patch.object(Company360Service, "latest_activities",
                      lambda self, acc, limit=1: [dict(CARD_BETA["activities"][0])]
                      if "Beta" in str(acc) or "بتا" in str(acc)
                      else [dict(CARD_ALPHA["activities"][0])]):
        yield


def _is_beta(name: str | None) -> bool:
    return "Beta" in str(name or "") or "بتا" in str(name or "")


def test_scenario_a_single_followups() -> None:
    """Scenario A: latest ticket, then date+status, owner (typo), summary."""
    print("A) single-ticket follow-ups")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"conv-a-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "آخرین تیکت آلفا", sid)
        check(f"{runner} T1 kind", kind, "incident_sql")
        check(f"{runner} T1 executed", meta.get("query_executed"), True)
        ctx = _ctx(service, sid)
        check_true(f"{runner} T1 record", bool((ctx.get("last_record") or {}).get("ticket")), ctx)
        check(f"{runner} T1 ticket", (ctx.get("last_record") or {}).get("ticket"), "T-001")
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(
                service, runner, "این تیکت چه زمانی ثبت شده و وضعیت فعلی آن چیست", sid)
        check(f"{runner} T2 kind", kind, "incident_sql")
        check(f"{runner} T2 executed", meta.get("query_executed"), True)
        check_true(f"{runner} T2 date", "2026-09-01" in answer, answer[:140])
        check_true(f"{runner} T2 status", "باز" in answer, answer[:140])
        check_true(f"{runner} T2 no schema", "جدول" not in answer, answer[:140])
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "مسعول پیگیری این تیکت کیست؟", sid)
        check(f"{runner} T3 kind", kind, "incident_sql")
        check_true(f"{runner} T3 owner", "مالک آلفا" in answer, answer[:140])
        check_true(f"{runner} T3 same ticket", "T-001" in answer, answer[:140])
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "خلاصه‌اش کن", sid)
        check(f"{runner} T4 kind", kind, "incident_sql")
        check_true(f"{runner} T4 summary", "T-001" in answer and "2026-09-01" in answer,
                   answer[:160])


def test_scenario_b_list_summary_ambiguity() -> None:
    """Scenario B: N-latest list, set summary, ambiguous singular status."""
    print("B) list summary then ambiguous status")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"conv-b-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(
                service, runner, "سه تیکت آخر آلفا را به ترتیب تاریخ نمایش بده", sid)
        check(f"{runner} T1 kind", kind, "incident_sql")
        check(f"{runner} T1 executed", meta.get("query_executed"), True)
        check_true(f"{runner} T1 lists both",
                   "T-001" in answer and "T-002" in answer, answer[:200])
        ctx = _ctx(service, sid)
        check(f"{runner} T1 set stored", (ctx.get("last_result_set") or {}).get("count"), 2)
        check(f"{runner} T1 no single", ctx.get("last_record"), None)
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "خلاصه‌شان کن", sid)
        check(f"{runner} T2 kind", kind, "incident_sql")
        check_true(f"{runner} T2 set summary",
                   "T-001" in answer and "T-002" in answer, answer[:200])
        with _incident_stubs(), _company_stubs():
            calls: list = []
            with patch.object(_S, "_execute", side_effect=_boom(calls)):
                kind, meta, answer = _turn(service, runner, "آیا هنوز بازه", sid)
        check(f"{runner} T3 clarification", kind, "clarification")
        check(f"{runner} T3 qe false", meta.get("query_executed"), False)
        check_true(f"{runner} T3 zero SQL", len(calls) == 0, "")
        check_true(f"{runner} T3 asks which", "کدام تیکت" in answer, answer[:160])
        check(f"{runner} T3 set kept", (_ctx(service, sid).get("last_result_set") or {}).get("count"), 2)


def test_scenario_c_suffix_normalization() -> None:
    """Scenario C: glued command suffix is not part of the customer name."""
    print("C) suffix normalization")
    check("candidate strips رابگو",
          _S.extract_entity_candidate("اخرین تیکت مشتری بتا رابگو"), ("customer", "بتا"))
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"conv-c-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            calls: list = []
            orig = _S._execute

            def _recording(self, sql, params, table, max_rows):
                calls.append([str(p) for p in (params or [])])
                return orig(self, sql, params, table, max_rows)

            with patch.object(_S, "_execute", _recording):
                kind, meta, answer = _turn(
                    service, runner, "اخرین تیکت مشتری بتا رابگو", sid)
        check(f"{runner} T1 kind", kind, "incident_sql")
        check(f"{runner} T1 executed", meta.get("query_executed"), True)
        check_true(f"{runner} T1 beta", "بتا" in answer, answer[:140])
        flat = " ".join(" ".join(p) for p in calls)
        check_true(f"{runner} no رابگو in SQL", "رابگو" not in flat, flat[:160])
        check(f"{runner} T1 customer ctx", (_ctx(service, sid).get("customer") or {}).get("name"), "بتا")


def test_scenario_d_explicit_replacement() -> None:
    """Scenario D: explicit current customer wins; follow-up tracks it."""
    print("D) explicit customer replacement")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"conv-d-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            _turn(service, runner, "آخرین تیکت بتا", sid)
            kind, meta, answer = _turn(service, runner, "این تیکت چه زمانی ثبت شده؟", sid)
        check(f"{runner} T3 kind", kind, "incident_sql")
        check_true(f"{runner} T3 beta date", "2026-09-05" in answer, answer[:140])
        check_true(f"{runner} T3 not alpha", "2026-09-01" not in answer, answer[:140])


def test_scenario_e_failed_lookup_preserves() -> None:
    """Scenario E: failed lookup keeps the last successful context."""
    print("E) failed lookup preserves context")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"conv-e-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            kind, meta, answer = _turn(
                service, runner, "آخرین تیکت مشتری نام‌ساختگی-آزمایشی", sid)
        check(f"{runner} T2 not found", "پیدا نشد" in answer, True)
        # Not-found runs its (empty) query honestly, but must not touch context.
        check(f"{runner} T2 ctx kept", (_ctx(service, sid).get("last_record") or {}).get("ticket"), "T-001")
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "مسئول این تیکت کیست؟", sid)
        check(f"{runner} T3 kind", kind, "incident_sql")
        check_true(f"{runner} T3 alpha owner", "مالک آلفا" in answer, answer[:140])


def test_scenario_f_comparison_and_ordinal() -> None:
    """Scenario F: two-customer comparison, then second-customer reference."""
    print("F) comparison then ordinal")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"conv-f-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت بتا", sid)
            kind, meta, answer = _turn(
                service, runner, "تفاوت وضعیت این مشتری با آلفا چیست؟", sid)
        check(f"{runner} T2 kind", kind, "incident_sql")
        check(f"{runner} T2 executed", meta.get("query_executed"), True)
        check_true(f"{runner} T2 both names", "بتا" in answer and "آلفا" in answer, answer[:200])
        comp = _ctx(service, sid).get("comparison") or {}
        check(f"{runner} T2 comparison stored",
              ((comp.get("first") or {}).get("name"), (comp.get("second") or {}).get("name")),
              ("بتا", "آلفا"))
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "اطلاعات مشتری دوم را خلاصه کن", sid)
        check(f"{runner} T3 kind", kind, "company_360")
        check_true(f"{runner} T3 alpha only",
                   "آلفا" in answer and "بتا" not in answer.split("منبع")[0], answer[:200])


def test_scenario_g_ambiguous_ordinal() -> None:
    """Scenario G: ordinal without an active comparison clarifies, zero SQL."""
    print("G) ambiguous ordinal")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"conv-g-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            calls: list = []
            with patch.object(_S, "_execute", side_effect=_boom(calls)):
                kind, meta, answer = _turn(service, runner, "اطلاعات مشتری دوم را خلاصه کن", sid)
        check(f"{runner} clarification", kind, "clarification")
        check(f"{runner} qe false", meta.get("query_executed"), False)
        check_true(f"{runner} zero SQL", len(calls) == 0, "")
        check_true(f"{runner} asks which", "کدام مقایسه" in answer, answer[:160])
        check(f"{runner} no context", _ctx(service, sid), {})


def test_scenario_h_session_isolation() -> None:
    """Scenario H: per-session ticket/owner follow-ups never leak."""
    print("H) session isolation")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid1 = f"conv-h1-{runner}-{uuid.uuid4().hex[:8]}"
        sid2 = f"conv-h2-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid1)
            _turn(service, runner, "آخرین تیکت بتا", sid2)
            k1, m1, a1 = _turn(service, runner, "وضعیتش چیست؟", sid1)
            k2, m2, a2 = _turn(service, runner, "مسئولش کیست؟", sid2)
        check(f"{runner} s1 status", "باز" in a1, True)
        check_true(f"{runner} s1 alpha ticket", "T-001" in a1, a1[:140])
        check_true(f"{runner} s2 beta owner", "مالک بتا" in a2, a2[:140])
        check_true(f"{runner} s2 no alpha", "آلفا" not in a2 and "T-001" not in a2, a2[:140])


def test_scenario_i_sql_exception() -> None:
    """Scenario I: SQL errors are safe, silent on secrets, and stateless."""
    print("I) SQL exception safety")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"conv-i-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
        with patch.object(_S, "_mapping", lambda self, table=None: MAPPING), \
             patch.object(_S, "_execute", side_effect=RuntimeError("db down")):
            kind, meta, answer = _turn(service, runner, "وضعیتش چیست؟", sid)
        check(f"{runner} unavailable", meta.get("query_executed"), False)
        check_true(f"{runner} no raw error",
                   "RuntimeError" not in answer and "db down" not in answer, answer[:160])
        check(f"{runner} ctx kept", (_ctx(service, sid).get("last_record") or {}).get("ticket"), "T-001")


def test_router_followup_shapes() -> None:
    """Router: follow-up shapes reach INCIDENT_FOLLOWUP_SQL with params."""
    print("R) follow-up routing shapes")
    cases = [
        ("این تیکت چه زمانی ثبت شده و وضعیت فعلی آن چیست",
         {"intent": "date_status", "scope": "single"}),
        ("مسعول پیگیری این تیکت کیست؟", {"intent": "owner", "scope": "single"}),
        ("مسئول پیگیری آن چه کسی است؟", {"intent": "owner", "scope": "single"}),
        ("تاریخ ثبتش چیست؟", {"intent": "date", "scope": "single"}),
        ("وضعیتش چیست؟", {"intent": "status", "scope": "single"}),
        ("مسئولش کیست؟", {"intent": "owner", "scope": "single"}),
        ("خلاصه‌اش کن", {"intent": "summary", "scope": "single"}),
        ("خلاصه‌شان کن", {"intent": "summary", "scope": "set"}),
        ("آیا هنوز بازه", {"intent": "status", "scope": "unknown"}),
        ("اطلاعات مشتری دوم را خلاصه کن", {"intent": "customer", "scope": "ordinal"}),
    ]
    for question, want in cases:
        decision = get_question_router().classify(question)
        check(f"route: {question[:28]}", decision.route, QuestionRoute.INCIDENT_FOLLOWUP_SQL)
        params = decision.params or {}
        for key, value in want.items():
            check(f"param {key}: {question[:28]}", params.get(key), value)


def test_router_compare_shapes() -> None:
    """Router: comparison and N-latest shapes."""
    print("R) comparison and N-latest routing")
    decision = get_question_router().classify("تفاوت وضعیت این مشتری با آلفا چیست؟")
    check("pronoun compare route", decision.route, QuestionRoute.CUSTOMER_COMPARE_SQL)
    check("pronoun first", (decision.params or {}).get("first"), "@current")
    decision = get_question_router().classify("سه تیکت آخر آلفا را به ترتیب تاریخ نمایش بده")
    check("N-latest route", decision.route, QuestionRoute.INCIDENT_N_LATEST_SQL)
    check("N-latest limit", (decision.params or {}).get("limit"), 3)
    decision = get_question_router().classify("کدام‌یک تیکت باز بیشتری دارد؟")
    check("compare_more route", decision.route, QuestionRoute.INCIDENT_FOLLOWUP_SQL)
    check("compare_more intent", (decision.params or {}).get("intent"), "compare_more")
    # Explicit schema questions keep their routes.
    for question, route in (
        ("اینسیدنت چیه", QuestionRoute.DEFINITION),
        ("این جدول چیست؟", QuestionRoute.DEFINITION),
        ("چه فیلدهایی برای تیکت داریم؟", QuestionRoute.SQL_AGENT),
    ):
        check(f"schema kept: {question[:24]}", get_question_router().classify(question).route, route)
    # Data questions never route to schema help.
    for question in (
        "این تیکت چه زمانی ثبت شده؟",
        "وضعیت این تیکت چیست؟",
        "مسئول این تیکت کیست؟",
    ):
        check(f"not schema: {question[:24]}",
              get_question_router().classify(question).route != QuestionRoute.DEFINITION, True)


def test_result_kind_contracts() -> None:
    """Result-kind guard: the five forbidden mismatches clarify."""
    print("K) result-kind contracts")
    bad_definition = ChatResult(
        answer="جدول «incident» ...", kind="definition", sources=[],
        table={"columns": [], "rows": []},
        meta={"route": "DEFINITION", "query_executed": False}, session_id="s")
    out = _check_result_kind("این تیکت چه زمانی ثبت شده؟", "DEFINITION", bad_definition)
    check_true("status->schema rejected", out is not None and out.kind == "clarification", out)
    lone_profile = ChatResult(
        answer="اطلاعات شرکت ...", kind="company_360", sources=[],
        table={"columns": [], "rows": []},
        meta={"route": "COMPANY_360", "query_executed": True}, session_id="s")
    out = _check_result_kind("تفاوت وضعیت آلفا با بتا چیست؟", "COMPANY_360", lone_profile)
    check_true("comparison->profile rejected", out is not None and out.kind == "clarification", out)
    ok_count = ChatResult(
        answer="5 تیکت", kind="incident_sql", sources=[],
        table={"columns": ["total_count"], "rows": [{"total_count": 5}]},
        meta={"route": "INCIDENT_COUNT_SQL", "query_executed": True}, session_id="s")
    check("count compatible", _check_result_kind("چند تیکت داریم؟", "INCIDENT_COUNT_SQL", ok_count), None)
    ok_schema = ChatResult(
        answer="جدول ...", kind="definition", sources=[],
        table={"columns": [], "rows": []},
        meta={"route": "DEFINITION", "query_executed": False}, session_id="s")
    check("schema compatible", _check_result_kind("اینسیدنت چیه", "DEFINITION", ok_schema), None)
    check("expected type field", _expected_answer_type("وضعیت این تیکت چیست؟"), "field")
    check("expected type schema", _expected_answer_type("این جدول چیست؟"), "schema")


def test_normalization_variants() -> None:
    """Typo tolerance, suffix stripping, spacing/ZWNJ/digits/punctuation."""
    print("N) normalization variants")
    from app.services.incident_sql import (
        OWNER_WORD_ALTS, _strip_command_suffix, _validate_candidate,
        normalize_customer_name,
    )

    for word in ("مسئول", "مسعول", "مسئوول"):
        check_true(f"owner alt {word}", word in OWNER_WORD_ALTS, "")
    check("رابگو stripped", _strip_command_suffix("بتا رابگو"), "بتا")
    check("را بگو stripped", _strip_command_suffix("بتا را بگو"), "بتا")
    check("نشان بده stripped", _strip_command_suffix("بتا را نشان بده"), "بتا")
    check("empty guard", _strip_command_suffix("بگو"), "بگو")
    check("plain name kept", _strip_command_suffix("آلفا"), "آلفا")
    check("candidate رابگو", _S.extract_entity_candidate("اخرین تیکت مشتری بتا رابگو"),
          ("customer", "بتا"))
    check("normalize keeps name", normalize_customer_name("بتا رابگو"), "بتا")
    check("ZWNJ digits",
          _S.extract_latest_limit("آخرین ۳ تیکت"), 3)
    check("punct entity",
          _S.extract_entity_candidate("آخرین تیکت آلفا؟"), (None, "الفا"))


def test_registered_in_main() -> None:
    """Dead-test audit: every test_* function must run via main()."""
    print("W) runner wiring audit")
    import test_incident_conversation as self_module

    defined = sorted(
        name for name, obj in inspect.getmembers(self_module, inspect.isfunction)
        if name.startswith("test_")
    )
    wired = sorted(f.__name__ for f in MAIN_TESTS)
    check("all tests wired", defined, wired)


MAIN_TESTS = (
    test_scenario_a_single_followups,
    test_scenario_b_list_summary_ambiguity,
    test_scenario_c_suffix_normalization,
    test_scenario_d_explicit_replacement,
    test_scenario_e_failed_lookup_preserves,
    test_scenario_f_comparison_and_ordinal,
    test_scenario_g_ambiguous_ordinal,
    test_scenario_h_session_isolation,
    test_scenario_i_sql_exception,
    test_router_followup_shapes,
    test_router_compare_shapes,
    test_result_kind_contracts,
    test_normalization_variants,
    test_registered_in_main,
)


def main() -> int:
    for test in MAIN_TESTS:
        test()
        print()
    if FAILURES:
        print(f"FAILED ({len(FAILURES)}): " + ", ".join(FAILURES))
        return 1
    print("ALL INCIDENT CONVERSATION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    raise SystemExit(main())
