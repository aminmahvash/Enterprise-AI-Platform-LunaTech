"""Ticket Count and Explicit-Request Context reliability regressions.

Standalone runner, same style as the other backend test_*.py files (no
pytest dependency). All CRM data is synthetic; SQL is stubbed at the
IncidentSqlService boundary with strict raise-if-called executors for
fail-closed paths.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_ticket_context_patch.py

Exit code 0 only if all checks pass.
"""

from __future__ import annotations

import inspect
import logging
import sys
import uuid
from contextlib import contextmanager
from unittest.mock import patch

sys.path.insert(0, "backend")

from app.services.chat_service import (  # noqa: E402
    ChatResult,
    _parse_count_fragment,
    _record_to_context_row,
    fill_slots,
)
from app.services.company_360 import Company360Service  # noqa: E402
from app.services.filter_coverage import FilterSet, missing_conditions  # noqa: E402
from app.services.incident_sql import IncidentSqlService as _S  # noqa: E402
from app.services.incident_sql import format_ticket_status_answer  # noqa: E402
from app.services.incident_sql import (  # noqa: E402
    N_LATEST_MAX,
    _find_entity_matches,
)
from app.services.question_router import (  # noqa: E402
    QuestionRoute,
    RouteDecision,
    get_question_router,
)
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
        print(f"  FAIL {label} {detail}"[:240])
        FAILURES.append(label)


# --------------------------------------------------------------------------
# Synthetic fixtures (no real CRM data).
# --------------------------------------------------------------------------
A1 = {"ticket": "T-001", "title": "Alpha one", "description": "Alpha body one",
      "created": "2026-09-01", "owner": "مالک آلفا", "customer": "آلفا",
      "status": 1, "state": 0}
A2 = {"ticket": "T-002", "title": "Alpha two", "description": "Alpha body two",
      "created": "2026-08-20", "owner": "مالک آلفا", "customer": "آلفا",
      "status": 1, "state": 0}
A3 = {"ticket": "T-003", "title": "Alpha three", "description": "Alpha body three",
      "created": "2026-08-10", "owner": "مالک آلفا", "customer": "آلفا",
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
W1 = {"ticket": "T-020", "title": "West one", "description": "West body",
      "created": "2026-09-10", "owner": "مالک غرب", "customer": "بتا غرب",
      "status": 1, "state": 0}
ROWS = {
    "alpha": [dict(A1), dict(A2), dict(A3)],
    "beta": [dict(B1), dict(B2), dict(B3), dict(B4)],
    "betawest": [dict(W1)],
    "gamma": [],
}
COUNTS = {"alpha": 3, "beta": 4, "betawest": 1, "gamma": 0}
OWNERS = ["مالک آلفا", "مالک بتا", "مالک غرب"]
CUSTOMERS = ["آلفا", "بتا", "بتا غرب", "گاما"]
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
    text = " ".join(str(p).lower() for p in (params or []))
    if "غرب" in text:
        return "betawest"
    if "بتا" in text or "beta" in text:
        return "beta"
    if "آلفا" in text or "الفا" in text or "alpha" in text:
        return "alpha"
    if "گاما" in text:
        return "gamma"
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
    def _raise(self, sql, params=None, **kwargs):
        calls.append((sql, params))
        raise AssertionError("SQL must not execute here")
    return _raise


@contextmanager
def _recording(calls: list):
    def _rec(self, sql, params, table, max_rows):
        calls.append({"sql": sql, "params": [str(p) for p in (params or [])]})
        return _fake_execute(self, sql, params, table, max_rows)

    with patch.object(_S, "_mapping", lambda self, table=None: MAPPING), \
         patch.object(_S, "_execute", _rec), \
         patch.object(_S, "_sql", lambda self: _FakeSqlClient()):
        from app.services.incident_sql import _ENTITY_LIST_CACHE

        _ENTITY_LIST_CACHE.clear()
        try:
            yield
        finally:
            _ENTITY_LIST_CACHE.clear()


def _categories(calls: list) -> dict[str, int]:
    out = {"entity": 0, "business": 0, "metadata": 0}
    for call in calls:
        s = (call.get("sql") or "").upper()
        if "AS [V]" in s:
            out["entity"] += 1
        elif "STRINGMAP" in s:
            out["metadata"] += 1
        else:
            out["business"] += 1
    return out


def _run_stream(service, question: str, session_id: str, **kwargs):
    events = list(service.stream_ask(question, session_id=session_id, **kwargs))
    meta_event = next((e for e in events if e.get("type") == "meta"), {})
    answer = "".join(e.get("content", "") for e in events if e.get("type") == "chunk")
    return meta_event, answer, events


def _ctx(service, session_id: str) -> dict:
    return service._sessions.get_conversation_context(session_id) or {}


def _turn(service, runner: str, question: str, session_id: str, **kwargs):
    if runner == "ask":
        result = service.ask(question, session_id=session_id, **kwargs)
        return result.kind, result.meta or {}, result.answer or ""
    meta_event, answer, _events = _run_stream(service, question, session_id, **kwargs)
    return meta_event.get("kind"), meta_event.get("meta") or {}, answer


CARD_ALPHA = {
    "account": {"name": "آلفا", "telephone": "", "city": ""},
    "ticket_count": 3,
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
    "ticket_count": 4,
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
        if "غرب" in key:
            return None
        if "بتا" in key or "beta" in key:
            return cards["beta"]
        if "آلفا" in key or "alpha" in key:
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
                       lambda self, acc: 2 if "بتا" in str(acc) else 1), \
          patch.object(Company360Service, "latest_opportunities",
                       lambda self, acc, limit=1: [dict(CARD_BETA["opportunities"][0])]
                       if "بتا" in str(acc)
                       else [dict(CARD_ALPHA["opportunities"][0])]), \
          patch.object(Company360Service, "latest_activities",
                       lambda self, acc, limit=1: [dict(CARD_BETA["activities"][0])]
                       if "بتا" in str(acc)
                       else [dict(CARD_ALPHA["activities"][0])]):
        yield


# --------------------------------------------------------------------------
# 1. Equivalent count forms (digits fa/ar/ascii, words, تا/از, no مشتری).
# --------------------------------------------------------------------------
COUNT_FORMS = [
    "۳ تیکت آخر مشتری آلفا",
    "3 تیکت آخر مشتری آلفا",
    "٣ تیکت آخر مشتری آلفا",
    "سه تیکت آخر مشتری آلفا",
    "۳ تا تیکت آخر مشتری آلفا",
    "۳ تا از آخرین تیکت‌های مشتری آلفا",
    "سه تا از آخرین تیکت های مشتری آلفا",
    "آخرین ۳ تیکت مشتری آلفا",
    "سه مورد از آخرین تیکت‌های مشتری آلفا را نمایش بده",
    "سه تیکت آخر آلفا",
]


def test_count_forms_equivalent() -> None:
    """Matrix 1: every supported count form returns the same ordered three."""
    print("T1) equivalent count forms")
    for runner in ("ask", "stream"):
        for question in COUNT_FORMS:
            service = build_chat_service()
            sid = f"t1-{runner}-{uuid.uuid4().hex[:8]}"
            calls: list = []
            with _recording(calls):
                with _company_stubs():
                    kind, meta, answer = _turn(service, runner, question, sid)
            check(f"{runner} kind {question[:22]}", kind, "incident_sql")
            check(f"{runner} route {question[:22]}", meta.get("route"), "INCIDENT_N_LATEST_SQL")
            check(f"{runner} requested {question[:22]}", meta.get("requested_count"), 3)
            ctx = _ctx(service, sid)
            stored = ((ctx.get("last_result_set") or {}).get("tickets") or [])
            check(f"{runner} stored order {question[:22]}", stored, ["T-001", "T-002", "T-003"])
            check_true(f"{runner} lists all {question[:22]}",
                       all(t in answer for t in ("T-001", "T-002", "T-003")), answer[:160])
            cats = _categories(calls)
            check_true(f"{runner} one retrieval {question[:22]}", cats["business"] == 1, cats)


def test_counts_other_than_three() -> None:
    """Matrix 2: counts 1/2/5 incl. fewer-than-requested partial results."""
    print("T2) other counts")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t2-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "۲ تیکت آخر بتا", sid)
        check(f"{runner} two kind", kind, "incident_sql")
        check(f"{runner} two requested", meta.get("requested_count"), 2)
        stored = ((_ctx(service, sid).get("last_result_set") or {}).get("tickets") or [])
        check(f"{runner} two order", stored, ["T-010", "T-014"])
        service = build_chat_service()
        sid = f"t2b-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "۵ تیکت آخر بتا", sid)
        check(f"{runner} five kind", kind, "incident_sql")
        check(f"{runner} five requested", meta.get("requested_count"), 5)
        check_true(f"{runner} partial reported", "4 تیکت آخر" in answer, answer[:120])
        stored = ((_ctx(service, sid).get("last_result_set") or {}).get("tickets") or [])
        check(f"{runner} five stored", stored, ["T-010", "T-014", "T-011", "T-012"])
        service = build_chat_service()
        sid = f"t2c-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "۱ تیکت آخر آلفا", sid)
        check(f"{runner} one kind", kind, "incident_sql")
        check(f"{runner} one requested", meta.get("requested_count"), 1)
        check_true(f"{runner} one row", "T-001" in answer and "T-002" not in answer, answer[:160])


def test_singular_latest_forms() -> None:
    """Matrix 3: singular latest keeps single-record behavior."""
    print("T3) singular latest")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t3-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "آخرین تیکت آلفا", sid)
        check(f"{runner} kind", kind, "incident_sql")
        check_true(f"{runner} single", "T-001" in answer and "T-002" not in answer, answer[:160])
        record = _ctx(service, sid).get("last_record") or {}
        check(f"{runner} record", record.get("ticket"), "T-001")


def test_number_disambiguation() -> None:
    """Matrix 4: ordinals/dates/aggregates are not retrieval limits."""
    print("T4) number disambiguation")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t4-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "سه تیکت آخر آلفا", sid)
            kind, meta, answer = _turn(service, runner, "تیکت سوم", sid)
        check(f"{runner} ordinal kind", kind, "incident_sql")
        check_true(f"{runner} ordinal third", "T-003" in answer, answer[:160])
    decision = get_question_router().classify("تیکت‌های ۳ روز اخیر آلفا")
    check("date route", decision.route, QuestionRoute.INCIDENT_DATE_COUNT_SQL)
    decision = get_question_router().classify("تعداد تیکت‌های آلفا")
    check_true("aggregate not N-latest", decision.route != QuestionRoute.INCIDENT_N_LATEST_SQL, decision.route)
    decision = get_question_router().classify("تیکت سوم آلفا")
    check_true("bare ordinal not N-latest", decision.route != QuestionRoute.INCIDENT_N_LATEST_SQL, decision.route)


def test_invalid_counts() -> None:
    """Matrix 5: zero/excessive/decimal/conflicting counts clarify, zero SQL."""
    print("T5) invalid counts")
    bad = ["۰ تیکت آخر آلفا", "۱۰۰ تیکت آخر آلفا", "۲.۵ تیکت آخر آلفا", "۳ تیکت آخر ۵"]
    for runner in ("ask", "stream"):
        for question in bad:
            service = build_chat_service()
            sid = f"t5-{runner}-{uuid.uuid4().hex[:8]}"
            calls: list = []
            with _incident_stubs(), _company_stubs():
                with patch.object(_S, "_execute", side_effect=_boom(calls)):
                    kind, meta, answer = _turn(service, runner, question, sid)
            check(f"{runner} clarifies {question[:16]}", kind, "clarification")
            check(f"{runner} qe false {question[:16]}", meta.get("query_executed"), False)
            check_true(f"{runner} zero business {question[:16]}", len(calls) == 0, "")
            pending = _ctx(service, sid).get("pending_clarification") or {}
            check(f"{runner} count pending {question[:16]}", pending.get("type"), "count_choice")
            check_true(f"{runner} no silent single {question[:16]}",
                  "T-001" not in answer, answer[:160])


def test_count_pending_resolved_by_fragment() -> None:
    """Matrix 5b: an invalid count followed by «۳ تا» executes the correction."""
    print("T5b) count clarification resolved")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t5b-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "۰ تیکت آخر آلفا", sid)
            check(f"{runner} clarifies", kind, "clarification")
            kind, meta, answer = _turn(service, runner, "۳ تا", sid)
        check(f"{runner} executes", kind, "incident_sql")
        check_true(f"{runner} three tickets", all(t in answer for t in ("T-001", "T-002", "T-003")), answer[:160])
        check(f"{runner} pending cleared", _ctx(service, sid).get("pending_clarification"), None)


def test_explicit_beta_after_chain() -> None:
    """Matrix 6: explicit Beta switch after an Alpha owner/summary chain."""
    print("T6) beta switch after chain")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t6-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            _turn(service, runner, "مسئول این تیکت کیست؟", sid)
            _turn(service, runner, "خلاصه‌اش کن", sid)
            kind, meta, answer = _turn(service, runner, "تیکت آخر مشتری بتا", sid)
        check(f"{runner} beta kind", kind, "incident_sql")
        check_true(f"{runner} beta ticket", "T-010" in answer, answer[:160])
        check_true(f"{runner} no alpha", "آلفا" not in answer and "T-001" not in answer, answer[:200])
        check(f"{runner} scope beta", (_ctx(service, sid).get("customer") or {}).get("name"), "بتا")


def test_explicit_beta_after_failure() -> None:
    """Matrix 7: explicit Beta count request after a missing-customer failure."""
    print("T7) beta count after failure")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t7-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            _turn(service, runner, "آخرین تیکت ناموجود", sid)
            kind, meta, answer = _turn(service, runner, "۳ تا از آخرین تیکت‌های مشتری بتا", sid)
        check(f"{runner} beta kind", kind, "incident_sql")
        check(f"{runner} beta requested", meta.get("requested_count"), 3)
        check_true(f"{runner} beta rows", "T-010" in answer, answer[:160])
        check_true(f"{runner} no alpha op", "مالک آلفا" not in answer, answer[:200])


def test_explicit_beta_while_confirm_pending() -> None:
    """Matrix 8: Beta switch while a return-to-Alpha confirmation is pending."""
    print("T8) beta switch supersedes confirmation")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t8-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            _turn(service, runner, "آخرین تیکت ناموجود", sid)
            _turn(service, runner, "مسئول این تیکت کیست؟", sid)
            check(f"{runner} confirm pending",
                  (_ctx(service, sid).get("pending_clarification") or {}).get("type"), "confirm_return")
            kind, meta, answer = _turn(service, runner, "تیکت آخر مشتری بتا", sid)
        check(f"{runner} beta kind", kind, "incident_sql")
        check_true(f"{runner} beta ticket", "T-010" in answer, answer[:160])
        check(f"{runner} pending cleared", _ctx(service, sid).get("pending_clarification"), None)
        check(f"{runner} failed cleared", _ctx(service, sid).get("failed_topic_change"), None)
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "بله", sid)
        check_true(f"{runner} no resurrection",
                   "مالک آلفا" not in answer and "T-001" not in answer, answer[:200])


def test_ambiguous_beta_new_clarification() -> None:
    """Matrix 9: ambiguous Beta creates a NEW clarification keeping the count."""
    print("T9) ambiguous beta")
    best, alt = _find_entity_matches("بت", CUSTOMERS)
    check("fixture ambiguous", (best, alt), ("بتا", "بتا غرب"))
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t9-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            kind, meta, answer = _turn(service, runner, "۳ تیکت آخر بت", sid)
        check(f"{runner} clarifies", kind, "clarification")
        check_true(f"{runner} names options",
                   "بتا" in answer and "بتا غرب" in answer, answer[:200])
        check_true(f"{runner} no alpha answer", "T-001" not in answer, answer[:200])
        pending = _ctx(service, sid).get("pending_clarification") or {}
        check(f"{runner} entity pending", pending.get("type"), "entity_choice")
        check(f"{runner} count kept", pending.get("requested_count"), 3)
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "۳ تا", sid)
        check(f"{runner} still ambiguous", kind, "clarification")
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "بتا", sid)
        check(f"{runner} executes", kind, "incident_sql")
        check_true(f"{runner} beta rows",
                   all(t in answer for t in ("T-010", "T-014", "T-011")), answer[:200])
        check(f"{runner} pending cleared", _ctx(service, sid).get("pending_clarification"), None)


def test_kamel_does_not_inherit() -> None:
    """Matrix 10: «... بتا را کامل بده» never becomes the old Alpha question."""
    print("T10) kamel supersession")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t10-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            _turn(service, runner, "مسئول این تیکت کیست؟", sid)
            kind, meta, answer = _turn(service, runner, "اطلاعات مشتری بتا را کامل بده", sid)
        check_true(f"{runner} beta answered", "بتا" in answer, answer[:200])
        check_true(f"{runner} no alpha", "آلفا" not in answer and "T-001" not in answer, answer[:200])
    check("fragment guard", fill_slots(
        {"route": "INCIDENT_LATEST_ENTITY_SQL", "raw_question": "آخرین تیکت آلفا"},
        "بتا کامل") is None, True)


def test_short_correction_compatible() -> None:
    """Matrix 11: «۳ تا» amends the immediately preceding retrieval."""
    print("T11) short correction")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t11-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            kind, meta, answer = _turn(service, runner, "۳ تا", sid)
        check(f"{runner} corrects", kind, "incident_sql")
        check_true(f"{runner} three", all(t in answer for t in ("T-001", "T-002", "T-003")), answer[:160])
        service = build_chat_service()
        sid = f"t11b-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "پنج تیکت آخر بتا", sid)
            kind, meta, answer = _turn(service, runner, "۳ تا", sid)
        check(f"{runner} replaces five", kind, "incident_sql")
        check_true(f"{runner} three beta",
                   all(t in answer for t in ("T-010", "T-014", "T-011")) and "T-012" not in answer,
                   answer[:200])


def test_short_correction_ineligible() -> None:
    """Matrix 12: «۳ تا» is refused after fresh/failed/unrelated/ordinal states."""
    print("T12) correction ineligible")
    for runner in ("ask", "stream"):
        # Fresh session.
        service = build_chat_service()
        sid = f"t12a-{runner}-{uuid.uuid4().hex[:8]}"
        calls: list = []
        with _incident_stubs(), _company_stubs():
            with patch.object(_S, "_execute", side_effect=_boom(calls)):
                kind, meta, answer = _turn(service, runner, "۳ تا", sid)
        check(f"{runner} fresh clarifies", kind, "clarification")
        check_true(f"{runner} fresh zero SQL", len(calls) == 0, "")
        check(f"{runner} fresh no ctx", _ctx(service, sid), {})
        # Failed topic change.
        service = build_chat_service()
        sid = f"t12b-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            _turn(service, runner, "آخرین تیکت ناموجود", sid)
            calls = []
            with patch.object(_S, "_execute", side_effect=_boom(calls)):
                kind, meta, answer = _turn(service, runner, "۳ تا", sid)
        check(f"{runner} failed clarifies", kind, "clarification")
        check_true(f"{runner} failed zero business", len(calls) == 0, "")
        # Unrelated intervening request (company summary sets no retrieval).
        service = build_chat_service()
        sid = f"t12c-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "آخرین تیکت آلفا", sid)
            _turn(service, runner, "اطلاعات مشتری بتا را خلاصه کن", sid)
            kind, meta, answer = _turn(service, runner, "۳ تا", sid)
        check(f"{runner} unrelated clarifies", kind, "clarification")
        # Ordinal-choice clarification must not be stolen.
        service = build_chat_service()
        sid = f"t12d-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "سه تیکت آخر آلفا", sid)
            _turn(service, runner, "آیا هنوز بازه", sid)
            check(f"{runner} ordinal pending",
                  (_ctx(service, sid).get("pending_clarification") or {}).get("type"), "which_ticket")
            kind, meta, answer = _turn(service, runner, "۳ تا", sid)
        check(f"{runner} ordinal clarifies", kind, "clarification")
        check(f"{runner} ordinal kept",
              (_ctx(service, sid).get("pending_clarification") or {}).get("type"), "which_ticket")
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "تیکت دوم", sid)
        check(f"{runner} ordinal recovers", kind, "incident_sql")
        check_true(f"{runner} second ticket", "T-002" in answer, answer[:160])


def test_correction_preserves_filters() -> None:
    """Matrix 13: a count correction reuses the stored range filters."""
    print("T13) filter preservation")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t13-{runner}-{uuid.uuid4().hex[:8]}"
        calls: list = []
        with _recording(calls):
            with _company_stubs():
                _turn(service, runner, "سه تیکت آخر آلفا", sid, date_filter="30d")
                first_dates = [c["params"] for c in calls if "LIKE ?" in (c.get("sql") or "")]
                calls.clear()
                kind, meta, answer = _turn(service, runner, "۳ تا", sid)
                second_dates = [c["params"] for c in calls if "LIKE ?" in (c.get("sql") or "")]
        check(f"{runner} corrects", kind, "incident_sql")
        check(f"{runner} same range", second_dates, first_dates)
        check_true(f"{runner} range stored",
                   bool((_ctx(service, sid).get("last_retrieval") or {}).get("range_start")), "")


def test_list_status_chain() -> None:
    """Matrix 14: list -> status question -> «تیکت اول» resumes the op."""
    print("T14) list status chain")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t14-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            kind, meta, answer = _turn(service, runner, "۳ تیکت آخر آلفا", sid)
            check(f"{runner} contract", (meta.get("requested_count"), (meta.get("route") or "")), (3, "INCIDENT_N_LATEST_SQL"))
            _turn(service, runner, "آیا هنوز بازه؟", sid)
            kind, meta, answer = _turn(service, runner, "تیکت اول", sid)
        check(f"{runner} resumes", kind, "incident_sql")
        check_true(f"{runner} status answered", "باز" in answer and "T-001" in answer, answer[:160])


def test_contract_gate_rejects_mismatch() -> None:
    """Matrix 15: requested_count=3 with planned_limit=1 is rejected pre-SQL."""
    print("T15) contract gate")
    router = get_question_router()
    original = router.classify

    def _crafted(question, today=None, history=None):
        return RouteDecision(
            QuestionRoute.INCIDENT_N_LATEST_SQL, 0.95, "crafted",
            {"kind": "customer", "name": "آلفا", "limit": 1,
             "requested_count": 3, "count_reason": "ok"},
        )

    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t15-{runner}-{uuid.uuid4().hex[:8]}"
        calls: list = []
        router.classify = _crafted
        try:
            with _incident_stubs(), _company_stubs():
                with patch.object(_S, "_execute", side_effect=_boom(calls)):
                    kind, meta, answer = _turn(service, runner, "۳ تیکت آخر آلفا", sid)
        finally:
            router.classify = original
        check(f"{runner} rejected", kind, "clarification")
        check(f"{runner} qe false", meta.get("query_executed"), False)
        check_true(f"{runner} zero SQL", len(calls) == 0, "")


def test_status_projection_units() -> None:
    """Matrix 17: None-aware status/state projection (zero preserved)."""
    print("T17) status projection")
    check("absent falls back", _record_to_context_row({"status": 5}).get("status_code"), 5)
    check("none falls back", _record_to_context_row({"status_code": None, "status": 5}).get("status_code"), 5)
    check("zero kept", _record_to_context_row({"status_code": 0, "status": 5}).get("status_code"), 0)
    check("state none falls back", _record_to_context_row({"state_code": None, "state": 2}).get("state_code"), 2)
    check("state zero kept", _record_to_context_row({"state_code": 0}).get("state_code"), 0)
    row = {"ticket": "T-009", "status": 9}
    answer = format_ticket_status_answer(row, None)
    check_true("code reported", "9" in answer, answer[:160])
    check_true("not claimed missing", "بازیابی نشد" not in answer, answer[:160])
    answer = format_ticket_status_answer({"ticket": "T-009"}, None)
    check_true("missing reported", "بازیابی نشد" in answer, answer[:160])


def test_list_followup_status_parity() -> None:
    """Matrix 18: list labels and follow-up status agree on fixed data."""
    print("T18) status parity")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"t18-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _k, _m, list_answer = _turn(service, runner, "۳ تیکت آخر آلفا", sid)
            _k, _m, answer = _turn(service, runner, "وضعیت تیکت اول چیست؟", sid)
        check_true(f"{runner} list label", "باز" in list_answer and "T-001" in list_answer, list_answer[:200])
        check_true(f"{runner} followup label", "باز" in answer and "T-001" in answer, answer[:160])


def test_coverage_log_redaction() -> None:
    """Matrix 19: coverage diagnostics never carry customer names."""
    print("T19) log redaction")
    records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    logger = logging.getLogger("app.services.filter_coverage")
    handler = _Capture()
    level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        extracted = FilterSet(entity={"آلفا", "محرمانه"}, status={"باز"}, date=set(), semantic=set())
        applied = FilterSet(entity=set(), status=set(), date=set(), semantic=set())
        missing = missing_conditions(extracted, applied)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
    check("missing detected", sorted(missing), ["entity", "status"])
    text = " ".join(records)
    check_true("no customer name", "آلفا" not in text and "محرمانه" not in text, text[:200])
    check_true("dimensions present", "entity" in text and "status" in text, text[:200])


def test_state_snapshot_protection() -> None:
    """Matrix 20: stale turns cannot mutate live state before rejection."""
    print("T20) snapshot protection")
    service = build_chat_service()
    sid = f"t20-{uuid.uuid4().hex[:8]}"
    with _incident_stubs(), _company_stubs():
        v1 = service._sessions.begin_turn(sid)
        before = {"customer": {"name": "آلفا"}}
        service._sessions.commit_context(sid, dict(before), v1)
        v2 = service._sessions.begin_turn(sid)
        outcome = service._sessions.commit_context(sid, {"customer": {"name": "بتا"}}, v1)
        check("stale rejected", outcome, False)
        check("live untouched", service._sessions.get_conversation_context(sid), before)
        stored = service._sessions.get_conversation_context(sid)
        check("live untouched", stored, before)
        outcome = service._store_pending(sid, {"type": "x", "created_turn": v1}, None, v1)
        check("stale pending rejected", outcome, "rejected_stale")
        check("pending absent", "pending_clarification" in service._sessions.get_conversation_context(sid), False)
        outcome = service._store_pending(sid, {"type": "x", "created_turn": v2}, None, v2)
        check("fresh pending committed", outcome, "committed")
        _ = v2


def test_count_fragment_units() -> None:
    """Unit: standalone count-fragment parsing (digits/words/markers)."""
    print("TU) count fragment units")
    check("fa digit + ta", _parse_count_fragment("۳ تا"), 3)
    check("ascii digit + ta", _parse_count_fragment("3 تا"), 3)
    check("arabic digit + ta", _parse_count_fragment("٣ تا"), 3)
    check("word", _parse_count_fragment("سه"), 3)
    check("word + ta", _parse_count_fragment("پنج تا"), 5)
    check("bare digits rejected", _parse_count_fragment("3"), None)
    check("ordinal rejected", _parse_count_fragment("اول"), None)
    check("noun rejected", _parse_count_fragment("۳ تیکت"), None)
    check("aggregate rejected", _parse_count_fragment("تعداد"), None)
    check("sentence rejected", _parse_count_fragment("۳ تا بده"), None)


def test_session_isolation() -> None:
    """Sessions never share retrieval state."""
    print("T21) session isolation")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        s1 = f"t21a-{runner}-{uuid.uuid4().hex[:8]}"
        s2 = f"t21b-{runner}-{uuid.uuid4().hex[:8]}"
        with _incident_stubs(), _company_stubs():
            _turn(service, runner, "۳ تیکت آخر آلفا", s1)
            _turn(service, runner, "۲ تیکت آخر بتا", s2)
        t1 = ((_ctx(service, s1).get("last_result_set") or {}).get("tickets") or [])
        t2 = ((_ctx(service, s2).get("last_result_set") or {}).get("tickets") or [])
        check(f"{runner} s1", t1, ["T-001", "T-002", "T-003"])
        check(f"{runner} s2", t2, ["T-010", "T-014"])


def test_stream_event_contract() -> None:
    """Ask/stream parity incl. event shape and single-retrieval execution."""
    print("T22) stream contract")
    for question in ("۳ تیکت آخر آلفا", "آخرین تیکت بتا"):
        ask_service = build_chat_service()
        stream_service = build_chat_service()
        ask_calls: list = []
        stream_calls: list = []
        with _recording(ask_calls):
            with _company_stubs():
                ask_kind, ask_meta, ask_answer = _turn(ask_service, "ask", question, "t22ask")
        with _recording(stream_calls):
            with _company_stubs():
                meta_event, stream_answer, events = _run_stream(stream_service, question, "t22stream")
        check(f"kind {question[:14]}", meta_event.get("kind"), ask_kind)
        import re as _re

        ask_ids = sorted(set(_re.findall(r"T-\d+", ask_answer)))
        stream_ids = sorted(set(_re.findall(r"T-\d+", stream_answer)))
        check(f"ids {question[:14]}", stream_ids, ask_ids)
        types = [e.get("type") for e in events]
        check_true(f"event order {question[:14]}",
                   types[0] == "meta" and types[-1] == "done" and "chunk" in types, types)
        check(f"business parity {question[:14]}",
              _categories(stream_calls)["business"], _categories(ask_calls)["business"])
        check(f"ctx parity {question[:14]}",
              (_ctx(stream_service, "t22stream").get("last_result_set") or {}).get("tickets"),
              (_ctx(ask_service, "t22ask").get("last_result_set") or {}).get("tickets"))


def test_registered_in_main() -> None:
    """Dead-test audit: every test_* function must run via main()."""
    print("W) runner wiring audit")
    import test_ticket_context_patch as self_module

    defined = sorted(
        name for name, obj in inspect.getmembers(self_module, inspect.isfunction)
        if name.startswith("test_")
    )
    wired = sorted(f.__name__ for f in MAIN_TESTS)
    check("all tests wired", defined, wired)


MAIN_TESTS = (
    test_count_forms_equivalent,
    test_counts_other_than_three,
    test_singular_latest_forms,
    test_number_disambiguation,
    test_invalid_counts,
    test_count_pending_resolved_by_fragment,
    test_explicit_beta_after_chain,
    test_explicit_beta_after_failure,
    test_explicit_beta_while_confirm_pending,
    test_ambiguous_beta_new_clarification,
    test_kamel_does_not_inherit,
    test_short_correction_compatible,
    test_short_correction_ineligible,
    test_correction_preserves_filters,
    test_list_status_chain,
    test_contract_gate_rejects_mismatch,
    test_status_projection_units,
    test_list_followup_status_parity,
    test_coverage_log_redaction,
    test_state_snapshot_protection,
    test_count_fragment_units,
    test_session_isolation,
    test_stream_event_contract,
    test_registered_in_main,
)


def main() -> int:
    for test in MAIN_TESTS:
        test()
        print()
    if FAILURES:
        print(f"FAILED ({len(FAILURES)}): " + ", ".join(FAILURES))
        return 1
    print("ALL TICKET CONTEXT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    raise SystemExit(main())
