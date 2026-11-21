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
B4 = {"ticket": "T-014", "title": "Beta four", "description": "Beta body four",
      "created": "2026-08-01", "owner": "مالک بتا", "customer": "بتا",
      "status": 1, "state": 0}
ROWS = {"alpha": [dict(A1), dict(A2)], "beta": [dict(B1), dict(B2), dict(B3), dict(B4)]}
COUNTS = {"alpha": 2, "beta": 4}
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


def _ordered(rows: list[dict]) -> list[dict]:
    """Deterministic newest-first order (created DESC, ticket DESC tiebreak)."""
    return sorted(rows, key=lambda r: (str(r.get("created") or ""), str(r.get("ticket") or "")),
                reverse=True)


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
        if not codes and "ATTRIBUTEVALUE IN" not in s:
            # Full approved-mapping load (no IN filter): the server returns
            # one preferred row per code for the whole entity/attribute.
            codes = [str(c) for c in LABELS.keys()]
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
    if "TOP 1" in s and "TICKETNUMBER" in s and "= ?" in s and "LIKE" not in s:
        wanted = {str(p).strip() for p in params}
        for rows in ROWS.values():
            for r in rows:
                if str(r.get("ticket")) in wanted:
                    return ([dict(r)], meta)
        return ([], meta)
    if "TOP 1" in s:
        key = _customer_of(params)
        rows = _ordered([dict(r) for r in ROWS.get(key, [])])
        return ([rows[0]] if rows else [], meta)
    if "TOP " in s and "LIKE ?" in s:
        import re as _re

        key = _customer_of(params)
        m = _re.search(r"TOP (\d+)", s)
        limit = int(m.group(1)) if m else 50
        return (_ordered([dict(r) for r in ROWS.get(key, [])])[:limit], meta)
    if "IN (" in s and "TICKETNUMBER" in s:
        wanted = {str(p).strip() for p in (params or []) if str(p).strip()}
        found = [dict(r) for rows in ROWS.values() for r in rows if str(r.get("ticket")) in wanted]
        return (found, meta)
    return ([], meta)


@contextmanager
def _incident_stubs():
    # Order-independence: the module-global DISTINCT-name cache may hold rows
    # from an earlier (possibly unstubbed) lookup. Clear it on entry and exit
    # so every test resolves against the synthetic fixtures only.
    from app.services.incident_sql import _ENTITY_LIST_CACHE

    _ENTITY_LIST_CACHE.clear()
    try:
        with patch.object(_S, "_mapping", lambda self, table=None: MAPPING), \
             patch.object(_S, "_execute", _fake_execute), \
             patch.object(_S, "_sql", lambda self: _FakeSqlClient()):
            yield
    finally:
        _ENTITY_LIST_CACHE.clear()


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

    def _card_by_id(acc_id):
        key = str(acc_id or "")
        name = key.split("A-", 1)[-1] if "A-" in key else key
        return _card(name)

    def _tickets_for(acc_id, limit=5):
        card = _card_by_id(acc_id) or {}
        out = []
        for row in (card.get("tickets") or [])[:limit]:
            out.append({"ticket": row.get("ticket"), "title": row.get("title"),
                        "created": row.get("created"), "status_code": 1})
        return out

    with patch.object(Company360Service, "resolve_account",
                      lambda self, name: ({"account_id": "A-" + (name or "?"), "name": name}
                                          if _card(name) else None)), \
         patch.object(Company360Service, "resolve_account_canonical",
                      lambda self, name: ({"status": "unique",
                                           "account": {"account_id": "A-" + (name or "?"),
                                                      "name": name},
                                           "alternatives": []}
                                          if _card(name) else
                                          {"status": "none", "account": None,
                                           "alternatives": []})), \
          patch.object(Company360Service, "build", lambda self, name: _card(name)), \
          patch.object(Company360Service, "build_by_id", lambda self, acc_id: _card_by_id(acc_id)), \
          patch.object(Company360Service, "latest_tickets",
                       lambda self, acc_id, limit=5: _tickets_for(acc_id, limit)), \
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
    """Scenario E: failed lookup blocks silent reuse; confirmation resumes.

    REPLACED expectation (§16.5): the old suite asserted that T3 silently
    answered from the previous Alpha record after a failed Beta lookup.
    That is exactly the unsafe behavior corrected here -- T3 must propose
    an explicit return, and only a confirmation resumes the owner question.
    The original scenario (failed lookup keeps prior context internally)
    is retained via the failed_topic_change marker assertions.
    """
    print("E) failed lookup preserves context")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"conv-e-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            kind, meta, answer = _turn(
                service, runner, "آخرین تیکت مشتری نام‌ساختگی-آزمایشی", sid)
        check(f"{runner} T2 not found", "پیدا نشد" in answer, True)
        # Prior context is preserved internally but marked ineligible.
        check(f"{runner} T2 ctx kept", (_ctx(service, sid).get("last_record") or {}).get("ticket"), "T-001")
        check_true(f"{runner} T2 marker set",
                   bool((_ctx(service, sid).get("failed_topic_change") or {}).get("category")),
                   _ctx(service, sid))
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "مسئول این تیکت کیست؟", sid)
        check(f"{runner} T3 proposes", kind, "clarification")
        check_true(f"{runner} T3 no silent answer", "مالک آلفا" not in answer, answer[:160])
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "بله", sid)
        check(f"{runner} T4 resumes", kind, "incident_sql")
        check_true(f"{runner} T4 alpha owner", "مالک آلفا" in answer, answer[:160])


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


def test_matrix_ordinal_pending() -> None:
    """Matrix 1: pending status + «تیکت اول» continues the operation."""
    print("M1) ordinal continues pending status")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx1-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "سه تیکت آخر آلفا", sid)
            kind, meta, answer = _turn(service, runner, "آیا هنوز بازه", sid)
            check(f"{runner} pending clarifies", kind, "clarification")
            pending = (_ctx(service, sid).get("pending_clarification") or {})
            check(f"{runner} pending type", pending.get("type"), "which_ticket")
            check(f"{runner} pending choices",
                  [c.get("ticket") for c in pending.get("choices") or []],
                  ["T-001", "T-002"])
            check(f"{runner} pending op", (pending.get("operation") or {}).get("intent"), "status")
            check_true(f"{runner} pending scope",
                       bool((pending.get("scope") or {}).get("customer")), pending.get("scope"))
            check_true(f"{runner} pending asks which",
                       "T-001" in answer and "T-002" in answer, answer[:160])
            kind, meta, answer = _turn(service, runner, "تیکت اول", sid)
        check(f"{runner} continues", kind, "incident_sql")
        check_true(f"{runner} first ticket", "T-001" in answer, answer[:160])
        check_true(f"{runner} status answered", "باز" in answer, answer[:160])
        check_true(f"{runner} no comparison", "مقایسه" not in answer, answer[:160])


def test_matrix_bare_ordinal() -> None:
    """Matrix 2: bare «اولی» after clarification continues identically."""
    print("M2) bare ordinal continues pending")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx2-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "سه تیکت آخر آلفا", sid)
            _turn(service, runner, "آیا هنوز بازه", sid)
            kind, meta, answer = _turn(service, runner, "اولی", sid)
        check(f"{runner} continues", kind, "incident_sql")
        check_true(f"{runner} first ticket", "T-001" in answer, answer[:160])


def test_matrix_direct_ticket_ordinal() -> None:
    """Matrix 3: «تیکت اول هنوز باز است؟» binds the displayed first ticket."""
    print("M3) direct ticket ordinal")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx3-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "پنج تیکت آخر بتا", sid)
            kind, meta, answer = _turn(service, runner, "تیکت اول هنوز باز است؟", sid)
        check(f"{runner} binds", kind, "incident_sql")
        check_true(f"{runner} newest ticket", "T-010" in answer, answer[:160])
        check_true(f"{runner} verified status", "باز" in answer, answer[:160])


def test_matrix_second_ticket() -> None:
    """Matrix 4: «وضعیت تیکت دوم چیست؟» binds the second displayed ticket."""
    print("M4) second ticket status")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx4-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "پنج تیکت آخر بتا", sid)
            kind, meta, answer = _turn(service, runner, "وضعیت تیکت دوم چیست؟", sid)
        check(f"{runner} binds second", kind, "incident_sql")
        check_true(f"{runner} tiebreak ticket", "T-014" in answer, answer[:160])


def test_matrix_out_of_range() -> None:
    """Matrix 5: out-of-range ordinal clarifies; pending stays usable."""
    print("M5) out-of-range ordinal")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx5-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "سه تیکت آخر آلفا", sid)
            _turn(service, runner, "آیا هنوز بازه", sid)
            calls: list = []
            with patch.object(_S, "_execute", side_effect=_boom(calls)):
                kind, meta, answer = _turn(service, runner, "تیکت سوم", sid)
        check(f"{runner} clarifies", kind, "clarification")
        check(f"{runner} qe false", meta.get("query_executed"), False)
        check_true(f"{runner} zero business SQL", len(calls) == 0, "")
        check_true(f"{runner} pending kept",
                   (_ctx(service, sid).get("pending_clarification") or {}).get("type") == "which_ticket",
                   _ctx(service, sid))
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "تیکت دوم", sid)
        check(f"{runner} recovers", kind, "incident_sql")
        check_true(f"{runner} second ticket", "T-002" in answer, answer[:160])


def test_matrix_recent_ticket() -> None:
    """Matrix 6: «تیکت اخیر» keeps Alpha scope with no customer lookup."""
    print("M6) recent ticket reference")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx6-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "سه تیکت آخر آلفا", sid)
            calls: list = []
            orig = _S._execute

            def _recording(self, sql, params, table, max_rows):
                calls.append((sql, [str(p) for p in (params or [])]))
                return orig(self, sql, params, table, max_rows)

            with patch.object(_S, "_execute", _recording):
                kind, meta, answer = _turn(service, runner, "تیکت اخیر", sid)
        check(f"{runner} binds", kind, "incident_sql")
        check_true(f"{runner} newest", "T-001" in answer, answer[:160])
        check_true(f"{runner} no LIKE lookup",
                   all("LIKE ?" not in sql for sql, _p in calls), calls)


def test_matrix_recent_no_scope() -> None:
    """Matrix 6b: «تیکت اخیر» with no context clarifies, zero business SQL."""
    print("M6b) recent reference without scope")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx6b-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            calls: list = []
            with patch.object(_S, "_execute", side_effect=_boom(calls)):
                kind, meta, answer = _turn(service, runner, "تیکت اخیر", sid)
        check(f"{runner} clarifies", kind, "clarification")
        check(f"{runner} qe false", meta.get("query_executed"), False)
        check_true(f"{runner} zero business SQL", len(calls) == 0, "")
        check_true(f"{runner} no ticket answered",
                   "T-001" not in answer and "T-010" not in answer, answer[:160])


def test_matrix_last_vs_newest() -> None:
    """Matrix 7/8: pending «آخرین تیکت» continues; last item is positional."""
    print("M7/8) last-item versus newest")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx78-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "پنج تیکت آخر بتا", sid)
            _turn(service, runner, "آیا هنوز بازه", sid)
            kind, meta, answer = _turn(service, runner, "منظورم آخرین تیکت است", sid)
        check(f"{runner} newest continues", kind, "incident_sql")
        check_true(f"{runner} newest ticket", "T-010" in answer, answer[:160])
        check_true(f"{runner} pending status continued", "باز" in answer, answer[:160])
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "آخرین مورد", sid)
        check(f"{runner} last item", kind, "incident_sql")
        check_true(f"{runner} positional last", "T-012" in answer, answer[:160])
        check_true(f"{runner} distinct from newest", "T-010" not in answer, answer[:160])


def test_matrix_explicit_name_rule() -> None:
    """Matrix 9: explicit «مشتری با نام …» follows explicit-name rules."""
    print("M9) explicit-name syntax")
    decision = get_question_router().classify("مشتری با نام «تیکت اخیر»")
    check_true("not a ticket reference",
               decision.route != QuestionRoute.INCIDENT_FOLLOWUP_SQL, decision.route)
    service = build_chat_service()
    sid = f"mx9-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        kind, meta, answer = _turn(service, "ask", "مشتری با نام «تیکت اخیر»", sid)
    check_true("no ticket record answer",
               "T-001" not in answer and "T-010" not in answer, answer[:160])


def test_matrix_failed_confirm() -> None:
    """Matrix 10: failed lookup -> pronoun -> confirmation resumes owner op."""
    print("M10) failed topic change with confirmation")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx10-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            kind, meta, answer = _turn(service, runner, "آخرین تیکت ناموجود", sid)
        check(f"{runner} T2 not found", "پیدا نشد" in answer, True)
        failed = _ctx(service, sid).get("failed_topic_change") or {}
        check_true(f"{runner} marker set", bool(failed.get("category")), failed)
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "مسئول این تیکت کیست؟", sid)
        check(f"{runner} T3 proposes", kind, "clarification")
        check_true(f"{runner} T3 no silent answer", "مالک آلفا" not in answer, answer[:160])
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "بله، همان قبلی", sid)
        check(f"{runner} T4 resumes", kind, "incident_sql")
        check_true(f"{runner} T4 owner labeled", "مالک آلفا" in answer, answer[:160])
        check_true(f"{runner} T4 same ticket", "T-001" in answer, answer[:160])


def test_matrix_no_ticket_customer() -> None:
    """Matrix 11: valid customer, no ticket -> distinct wording, no reuse."""
    print("M11) customer without tickets")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx11-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            kind, meta, answer = _turn(service, runner, "آخرین تیکت گاما", sid)
        check_true(f"{runner} no-ticket wording",
                   "پیدا نشد" in answer and "مشتری یا مالکی" not in answer, answer[:160])
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "مسئول این تیکت کیست؟", sid)
        check(f"{runner} T3 clarifies", kind, "clarification")
        check_true(f"{runner} no silent alpha", "مالک آلفا" not in answer, answer[:160])


def test_matrix_source_failure() -> None:
    """Matrix 12: tool failure during topic change is safe and contained."""
    print("M12) source failure during topic change")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx12-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
        with patch.object(_S, "_mapping", lambda self, table=None: MAPPING), \
             patch.object(_S, "_execute", side_effect=RuntimeError("db down")):
            kind, meta, answer = _turn(service, runner, "آخرین تیکت بتا", sid)
        check(f"{runner} safe error", meta.get("query_executed"), False)
        failed = _ctx(service, sid).get("failed_topic_change") or {}
        check(f"{runner} marker category", failed.get("category"), "source_unavailable")
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "مسئول این تیکت کیست؟", sid)
        check(f"{runner} proposes, not answers", kind, "clarification")
        check_true(f"{runner} old not reactivated", "مالک آلفا" not in answer, answer[:160])


def test_matrix_explicit_switch() -> None:
    """Matrix 13: explicit Alpha->Beta switch deactivates Alpha pointers."""
    print("M13) explicit switch deactivates old pointers")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx13-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            _turn(service, runner, "آخرین تیکت بتا", sid)
            kind, meta, answer = _turn(service, runner, "مسئولش کیست؟", sid)
        check(f"{runner} beta owner", kind, "incident_sql")
        check_true(f"{runner} owner beta", "مالک بتا" in answer, answer[:160])
        check_true(f"{runner} no alpha", "T-001" not in answer and "مالک آلفا" not in answer,
                   answer[:160])


def test_matrix_override_operation() -> None:
    """Matrix 14: explicit operation in a reply overrides the pending one."""
    print("M14) operation override")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx14-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "پنج تیکت آخر بتا", sid)
            _turn(service, runner, "آیا هنوز بازه", sid)
            kind, meta, answer = _turn(service, runner, "مالک تیکت دوم کیست؟", sid)
        check(f"{runner} answers owner", kind, "incident_sql")
        check_true(f"{runner} second ticket", "T-014" in answer, answer[:160])
        check_true(f"{runner} owner not status", "مالک بتا" in answer, answer[:160])


def test_matrix_pending_expiry() -> None:
    """Matrix 15: expired pending is never silently applied."""
    print("M15) pending expiry")
    service = build_chat_service()
    sid = f"mx15-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        _turn(service, "ask", "سه تیکت آخر آلفا", sid)
        _turn(service, "ask", "آیا هنوز بازه", sid)
        # Unrelated clarification turns (no LLM involved) advance the turn
        # counter past the pending TTL without touching control state.
        for _ in range(5):
            _turn(service, "ask", "xyzxyz", sid)
        pending = (_ctx(service, sid).get("pending_clarification") or {})
        check("pending expired away", pending, {})
        kind, meta, answer = _turn(service, "ask", "تیکت اول", sid)
    check("fresh ordinal binds set", kind, "incident_sql")
    check_true("binds current set", "T-001" in answer, answer[:160])


def test_matrix_unrelated_replaces() -> None:
    """Matrix 16: unrelated explicit request supersedes pending op."""
    print("M16) unrelated request replaces pending")
    service = build_chat_service()
    sid = f"mx16-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        _turn(service, "ask", "سه تیکت آخر آلفا", sid)
        _turn(service, "ask", "آیا هنوز بازه", sid)
        kind, meta, answer = _turn(service, "ask", "آخرین تیکت بتا", sid)
    check("explicit beta latest", kind, "incident_sql")
    check_true("beta ticket", "T-010" in answer, answer[:160])
    check("pending cleared", (_ctx(service, sid).get("pending_clarification") or {}), {})
    with _incident_stubs(), _company_stubs():
        kind, meta, answer = _turn(service, "ask", "اولی", sid)
    # Single unambiguous referent (Beta's record): binding is legitimate;
    # the key point is the stale Alpha operation never executes.
    check("bare ordinal binds single", kind, "incident_sql")
    check_true("binds beta record", "T-010" in answer, answer[:160])
    check_true("old op not executed", "T-001" not in answer, answer[:160])


def test_matrix_bare_affirmative() -> None:
    """Matrix 17: bare «باشه» without confirmation state activates nothing."""
    print("M17) bare affirmative without pending")
    service = build_chat_service()
    sid = f"mx17-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        kind, meta, answer = _turn(service, "ask", "باشه", sid)
    check_true("no ticket activation",
               "T-001" not in answer and "T-010" not in answer, answer[:160])
    check("no context", _ctx(service, sid).get("last_record"), None)


def test_matrix_compare_chain() -> None:
    """Matrix 18: comparison -> summary -> repeat -> open-compare, same order."""
    print("M18) comparison chain preserves identities")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx18-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(
                service, runner, "تفاوت وضعیت مشتری آلفا با مشتری بتا چیست؟", sid)
        check(f"{runner} compare", kind, "incident_sql")
        comp = _ctx(service, sid).get("comparison") or {}
        check(f"{runner} order",
              ((comp.get("first") or {}).get("name"), (comp.get("second") or {}).get("name")),
              ("آلفا", "بتا"))
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "اطلاعات مشتری دوم را خلاصه کن", sid)
        check(f"{runner} second summary", kind, "company_360")
        check(f"{runner} comparison kept",
              ((_ctx(service, sid).get("comparison") or {}).get("second") or {}).get("name"), "بتا")
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "فقط تفاوت تیکت‌هایشان را بگو", sid)
        check(f"{runner} repeat", kind, "incident_sql")
        check_true(f"{runner} repeat both", "آلفا" in answer and "بتا" in answer, answer[:200])
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "کدام‌یک تیکت باز بیشتری دارد؟", sid)
        check(f"{runner} open compare", kind, "incident_sql")
        check_true(f"{runner} open verdict", "تیکت باز" in answer, answer[:200])


def test_matrix_coexist() -> None:
    """Matrix 20: ticket list + comparison coexist with distinct ordinals."""
    print("M20) list and comparison coexist")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"mx20-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "تفاوت وضعیت مشتری آلفا با مشتری بتا چیست؟", sid)
            _turn(service, runner, "پنج تیکت آخر بتا", sid)
            k1, m1, a1 = _turn(service, runner, "تیکت اول", sid)
            k2, m2, a2 = _turn(service, runner, "مشتری دوم", sid)
        check(f"{runner} ticket ordinal", k1, "incident_sql")
        check_true(f"{runner} ticket bound", "T-010" in a1, a1[:160])
        check(f"{runner} customer ordinal", k2, "company_360")
        check_true(f"{runner} customer bound", "بتا" in a2, a2[:200])


def test_matrix_isolation_lists() -> None:
    """Matrix 21: two sessions with different lists/comparisons stay separate."""
    print("M21) list/comparison isolation")
    service = build_chat_service()
    sid1 = f"mx21a-{uuid.uuid4().hex[:8]}"
    sid2 = f"mx21b-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        _turn(service, "ask", "تفاوت وضعیت مشتری آلفا با مشتری بتا چیست؟", sid1)
        _turn(service, "ask", "سه تیکت آخر آلفا", sid2)
        k1, m1, a1 = _turn(service, "ask", "مشتری دوم", sid1)
        k2, m2, a2 = _turn(service, "ask", "تیکت اول", sid2)
    check("sid1 customer ordinal", k1, "company_360")
    check_true("sid1 beta", "بتا" in a1, a1[:200])
    check("sid2 ticket ordinal", k2, "incident_sql")
    check_true("sid2 alpha ticket", "T-001" in a2, a2[:160])


def test_matrix_tie_order() -> None:
    """Matrix 22: equal timestamps fall back to the ticket-ID tiebreak."""
    print("M22) stable order with tied timestamps")
    service = build_chat_service()
    sid = f"mx22-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        kind, meta, answer = _turn(service, "ask", "پنج تیکت آخر بتا", sid)
    check("tie order", kind, "incident_sql")
    positions = [answer.find(t) for t in ("T-010", "T-014", "T-011", "T-012")]
    check_true("ordered newest-first with tiebreak",
               all(p >= 0 for p in positions) and positions == sorted(positions), positions)
    with _incident_stubs(), _company_stubs():
        kind, meta, answer = _turn(service, "ask", "تیکت دوم", sid)
    check_true("tiebreak ordinal", "T-014" in answer, answer[:160])


def test_matrix_freshness_flip() -> None:
    """Matrix 23: status flips after list creation; identity is preserved."""
    print("M23) status freshness flip")
    service = build_chat_service()
    sid = f"mx23-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        _turn(service, "ask", "پنج تیکت آخر بتا", sid)
        ROWS["beta"][0]["status"] = 2
        try:
            kind, meta, answer = _turn(service, "ask", "وضعیت تیکت اول چیست؟", sid)
        finally:
            ROWS["beta"][0]["status"] = 1
    check("fresh status", kind, "incident_sql")
    check_true("flipped label", "بسته" in answer, answer[:160])
    check_true("same identity", "T-010" in answer, answer[:160])


def test_matrix_missing_record() -> None:
    """Matrix 24: vanished selected record is never substituted."""
    print("M24) missing selected record")
    service = build_chat_service()
    sid = f"mx24-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        _turn(service, "ask", "پنج تیکت آخر بتا", sid)
        removed = [r for r in ROWS["beta"] if r.get("ticket") == "T-010"]
        ROWS["beta"] = [r for r in ROWS["beta"] if r.get("ticket") != "T-010"]
        try:
            kind, meta, answer = _turn(service, "ask", "وضعیت تیکت اول چیست؟", sid)
        finally:
            ROWS["beta"] = removed + [r for r in ROWS["beta"]]
            ROWS["beta"] = sorted(ROWS["beta"], key=lambda r: r.get("ticket") or "")
    check("safe outcome", kind, "clarification")
    check_true("no substitution",
               "T-014" not in answer and "T-011" not in answer, answer[:160])


def test_matrix_concurrency() -> None:
    """Matrix 25: version guard + per-session lock (deterministic, no sleeps)."""
    print("M25) concurrency guards")
    import threading

    service = build_chat_service()
    sid = f"mx25-{uuid.uuid4().hex[:8]}"
    store = service._sessions
    v1 = store.begin_turn(sid)
    v2 = store.begin_turn(sid)
    check("versions bump", (v1, v2), (1, 2))
    stale = {"customer": {"name": "Stale"}, "recent_customers": [],
             "last_record": None, "last_result_set": None, "comparison": None}
    check("stale rejected", store.commit_context(sid, dict(stale), v1), False)
    check("state untouched", store.get_conversation_context(sid), None)
    fresh = dict(stale)
    fresh["customer"] = {"name": "Fresh"}
    check("fresh accepted", store.commit_context(sid, fresh, v2), True)
    check("final is fresh",
          (store.get_conversation_context(sid) or {}).get("customer"), {"name": "Fresh"})
    lock = store._lock_for(sid)
    check("same lock identity", store._lock_for(sid) is lock, True)
    lock.acquire()
    try:
        outcome = []

        def _probe():
            outcome.append(lock.acquire(blocking=False))
            if outcome[-1]:
                lock.release()

        worker = threading.Thread(target=_probe)
        worker.start()
        worker.join(timeout=10)
        check("exclusive while held", outcome, [False])
    finally:
        lock.release()
    check("reacquirable", lock.acquire(blocking=False), True)
    lock.release()


def test_matrix_cancel() -> None:
    """Matrix 26: pre-cancelled stream commits nothing."""
    print("M26) cancellation safety")
    import threading

    service = build_chat_service()
    sid = f"mx26-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        _turn(service, "ask", "آخرین تیکت آلفا", sid)
    before_version = service._sessions.current_version(sid)
    before_ctx = dict(service._sessions.get_conversation_context(sid) or {})
    cancel = threading.Event()
    cancel.set()
    events = list(service.stream_ask("وضعیتش چیست؟", session_id=sid, cancel_event=cancel))
    kinds = [e.get("type") for e in events]
    check_true("done cancelled", any(
        e.get("type") == "done" and e.get("cancelled") for e in events), kinds)
    check("version unchanged", service._sessions.current_version(sid), before_version)
    check("context unchanged", service._sessions.get_conversation_context(sid), before_ctx)


def test_matrix_bare_latest() -> None:
    """Matrix 28: bare «آخرین تیکت» keeps the pinned whole-system route."""
    print("M28) bare latest stays global")
    decision = get_question_router().classify("آخرین تیکت")
    check("route pinned", decision.route, QuestionRoute.INCIDENT_LATEST_SQL)


def test_matrix_global_total() -> None:
    """Matrix 29: explicit global total carries no customer scope."""
    print("M29) explicit global total")
    service = build_chat_service()
    sid = f"mx29-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        _turn(service, "ask", "آخرین تیکت آلفا", sid)
        kind, meta, answer = _turn(service, "ask", "در کل چند تیکت داریم؟", sid)
    check("global executes", meta.get("query_executed"), True)
    check_true("no customer filter", "آلفا" not in answer, answer[:160])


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
    test_matrix_ordinal_pending,
    test_matrix_bare_ordinal,
    test_matrix_direct_ticket_ordinal,
    test_matrix_second_ticket,
    test_matrix_out_of_range,
    test_matrix_recent_ticket,
    test_matrix_recent_no_scope,
    test_matrix_last_vs_newest,
    test_matrix_explicit_name_rule,
    test_matrix_failed_confirm,
    test_matrix_no_ticket_customer,
    test_matrix_source_failure,
    test_matrix_explicit_switch,
    test_matrix_override_operation,
    test_matrix_pending_expiry,
    test_matrix_unrelated_replaces,
    test_matrix_bare_affirmative,
    test_matrix_compare_chain,
    test_matrix_coexist,
    test_matrix_isolation_lists,
    test_matrix_tie_order,
    test_matrix_freshness_flip,
    test_matrix_missing_record,
    test_matrix_concurrency,
    test_matrix_cancel,
    test_matrix_bare_latest,
    test_matrix_global_total,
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
