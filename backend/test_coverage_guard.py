"""Filter-coverage guard tests: dimension-based + SQL never executes (P2.2/P2.3).

Standalone runner, same style as test_golden.py / test_router_fixes.py
(no pytest dependency). No live SQL Server is required: the whole point of
the mocked-executor test is that a coverage clarification returns BEFORE
any SQL runs, so the executor is wrapped with a raising stub and must show
zero calls.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_coverage_guard.py

Exit code 0 only if all checks pass.
"""

from __future__ import annotations

import inspect
import sys
import uuid
from unittest.mock import patch

sys.path.insert(0, "backend")

from app.services import filter_coverage as fc  # noqa: E402
from app.services.filter_coverage import (  # noqa: E402
    conditions_from_query_plan,
    extract_question_conditions,
    missing_conditions,
)
from app.sql.client import SqlClient  # noqa: E402
from test_golden import build_chat_service  # noqa: E402


FAILURES: list[str] = []
from app.services.crm_vocabulary import (
    OPPORTUNITY_PRECEDENCE,
    OPPORTUNITY_STATUS_ALIASES,
    resolve_statuses,
)


def test_status_resolver_prefers_longest_overlapping_phrase():
    resolved = resolve_statuses(
        "فرصت موقتا متوقف ساتین",
        OPPORTUNITY_STATUS_ALIASES.items(),
        OPPORTUNITY_PRECEDENCE,
    )

    assert resolved == [
        ("موقتا متوقف", "onhold"),
    ], resolved


def test_status_resolver_keeps_disjoint_statuses():
    resolved = resolve_statuses(
        "فرصت باز و برنده",
        OPPORTUNITY_STATUS_ALIASES.items(),
        OPPORTUNITY_PRECEDENCE,
    )

    assert resolved == [
        ("باز", "open"),
        ("برنده", "won"),
    ], resolved


def test_status_resolver_does_not_match_open_inside_lost():
    resolved = resolve_statuses(
        "فرصت بازنده",
        OPPORTUNITY_STATUS_ALIASES.items(),
        OPPORTUNITY_PRECEDENCE,
    )

    assert resolved == [
        ("بازنده", "lost"),
    ], resolved



def check(label: str, actual, expected) -> None:
    if actual == expected:
        print(f"  ok   {label}: {actual!r}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def check_true(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {detail}")
        FAILURES.append(label)


def test_planned_name_removed() -> None:
    """Hard requirement: the question-text name fallback must be gone.

    conditions_from_query_plan derives ONLY from actual plan values
    (route/name_param/statuses/effective_range); anything else makes the
    guard blind to a dropped name filter.
    """
    print("P2.2) planned_name fallback removed")
    check_true("no planned_name symbol", not hasattr(fc, "planned_name"))
    params = set(inspect.signature(conditions_from_query_plan).parameters)
    check_true("no question param", "question" not in params, f"params={sorted(params)}")
    check("plan params", params, {"route", "name_param", "statuses", "effective_range", "semantic_filter_applied"})


def test_dimension_missing() -> None:
    """Pure unit checks on the dimension diff (no service, no SQL)."""
    print("P2.2) dimension diff semantics")
    # Acceptance: semantic term on a plain count route clarifies, and the
    # missing set names the semantic dimension + term.
    extracted = extract_question_conditions("چند سرنخ جدید یادداشت داریم؟")
    check_true("semantic extracted", bool(extracted.semantic), f"got {extracted.semantic}")
    applied = conditions_from_query_plan(
        route="LEAD_COUNT_SQL", name_param="یادداشت", statuses=[1],
    )
    missing = missing_conditions(extracted, applied)
    check_true("semantic missing", "semantic" in missing, f"got {missing}")
    check_true("entity covered", "entity" not in missing, f"got {missing}")
    check_true("status covered", "status" not in missing, f"got {missing}")

    # Acceptance: «فرصت‌های برنده ساتین» executes (both conditions in plan).
    ok_extracted = extract_question_conditions("فرصت‌های برنده ساتین")
    ok_applied = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param="ساتین", statuses=[3],
    )
    check("won+entity plan executes", missing_conditions(ok_extracted, ok_applied), {})

    # Rationale: a swapped dimension (status asked, date applied) is caught,
    # even though both sides carry "2 conditions" under count equality.
    swapped_extracted = extract_question_conditions("فرصت‌های برنده ساتین")
    swapped_applied = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param="ساتین",
        statuses=None, effective_range=_range("2026-08-23", "2026-09-16"),
    )
    swapped = missing_conditions(swapped_extracted, swapped_applied)
    check_true("swapped status caught", "status" in swapped, f"got {swapped}")


def _range(start: str, end: str):
    from datetime import date

    class _R:
        pass

    r = _R()
    r.start = date.fromisoformat(start)
    r.end = date.fromisoformat(end)
    r.start_iso = start
    r.end_iso = end
    return r


def test_route_aware_status_extraction() -> None:
    """H4: the route is authoritative for the status namespace."""
    print("H4) route-aware status extraction")
    # 1) Lead follow-up fragment on a LEAD route: canonical contact-failed.
    lead = extract_question_conditions("موفق به تماس نشدیم", route="LEAD_LIST_SQL")
    check("lead statuses", lead.status, {"lead:contact_failed"})
    # 2) Same text on an OPPORTUNITY route: no Lead semantics.
    opp = extract_question_conditions("موفق به تماس نشدیم", route="OPPORTUNITY_LIST_SQL")
    check_true("no lead: on opp route", not any(s.startswith("lead:") for s in opp.status), f"got {opp.status}")
    # 3) Absent route: explicit documented superset (both namespaces).
    both = extract_question_conditions("موفق به تماس نشدیم")
    check_true("unscoped covers lead", "lead:contact_failed" in both.status, f"got {both.status}")
    # 4) The rebuilt follow-up agrees with its plan (no missing -> executes).
    rebuilt = extract_question_conditions(
        "نیرو فراب چند سرنخ موفق به تماس نشدیم دارد؟", route="LEAD_COUNT_SQL",
    )
    applied = conditions_from_query_plan(
        route="LEAD_COUNT_SQL", name_param="نیرو فراب", statuses=[5],
    )
    check("follow-up plan executes", missing_conditions(rebuilt, applied), {})


def test_shared_precedence() -> None:
    """H6: router and coverage resolve overlapping aliases identically."""
    print("H6) shared precedence resolution")
    from app.services import crm_vocabulary as vocab
    from app.services.question_router import _norm

    opp_items = vocab.OPPORTUNITY_STATUS_ALIASES.items()
    opp_prec = vocab.OPPORTUNITY_PRECEDENCE
    check(
        "موقتا متوقف single onhold",
        [c for _, c in vocab.resolve_statuses(_norm("فرصت های موقتا متوقف ساتین"), opp_items, opp_prec)],
        ["onhold"],
    )
    check(
        "متوقف consistent",
        [c for _, c in vocab.resolve_statuses(_norm("فرصت های متوقف ساتین"), opp_items, opp_prec)],
        ["onhold"],
    )
    check(
        "بازنده lost only",
        [c for _, c in vocab.resolve_statuses(_norm("فرصت های بازنده ساتین"), opp_items, opp_prec)],
        ["lost"],
    )
    multi = vocab.resolve_statuses(_norm("فرصت های باز برنده ساتین"), opp_items, opp_prec)
    check("disjoint multi kept", [c for _, c in multi], ["open", "won"])
    # ... so coverage clarifies instead of silently discarding «won».
    multi_extracted = extract_question_conditions(
        "فرصت‌های باز برنده ساتین", route="OPPORTUNITY_LIST_SQL",
    )
    multi_applied = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param=None, statuses=[1, 2, 5],
    )
    check_true(
        "two-status clarifies",
        "status" in missing_conditions(multi_extracted, multi_applied),
        "must not silently discard one status",
    )
    # ... while a single overlapping spelling executes (H5: no false clarify).
    single_extracted = extract_question_conditions(
        "فرصت‌های موقتا متوقف ساتین", route="OPPORTUNITY_LIST_SQL",
    )
    single_applied = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param="ساتین", statuses=[2],
    )
    check("single spelling executes", missing_conditions(single_extracted, single_applied), {})


def test_h5_strip_variants() -> None:
    """H5: موقت/موقتا/موقتاً strip identically with one canonical status."""
    print("H5) موقت spelling variants")
    from app.services.incident_sql import IncidentSqlService as _S

    for form in ("موقت متوقف ساتین", "موقتا متوقف ساتین", "موقتاً متوقف ساتین"):
        question = "فرصت‌های " + form
        extracted = _S.extract_entity_candidate(question)
        name = (extracted or (None, None))[1]
        check(f"entity {form}", name, "ساتین")
        conditions = extract_question_conditions(question, route="OPPORTUNITY_LIST_SQL")
        check(f"status {form}", conditions.status, {"opp:onhold"})
    # H3 regression pin: punctuation-adjacent matching still works here.
    from app.services import crm_vocabulary as vocab

    check_true(
        "boundary برنده؟",
        vocab.contains_word("چند فرصت برنده؟", "برنده"),
    )


def test_sql_not_executed() -> None:
    """P2.3: a coverage clarification never reaches the SQL executor."""
    print("P2.3) clarification short-circuits before SQL")
    service = build_chat_service()
    calls: list[tuple] = []

    def _boom(sql, params=None, **kwargs):
        calls.append((sql, params))
        raise AssertionError("SQL executor must not be reached by a coverage clarification")

    with patch.object(SqlClient, "exec_readonly", side_effect=_boom):
        result = service.ask(
            "فرصت‌های فوری ساتین", session_id=f"coverage-{uuid.uuid4().hex[:8]}",
        )
    check("kind", getattr(result, "kind", None), "clarification")
    meta = getattr(result, "meta", None) or {}
    check("meta reason", meta.get("reason"), "filter_coverage")
    check("query_executed", meta.get("query_executed"), False)
    missing = meta.get("missing_conditions") or {}
    check_true("missing names semantic", "semantic" in missing, f"got {missing}")
    check_true("executor never reached", len(calls) == 0, f"calls={len(calls)}")


def _boom_executor(calls: list):
    def _boom(sql, params=None, **kwargs):
        calls.append((sql, params))
        raise AssertionError("SQL executor must not be reached by a coverage clarification")
    return _boom


def _check_clarification(label: str, result, calls: list) -> None:
    check(f"{label} kind", getattr(result, "kind", None), "clarification")
    meta = getattr(result, "meta", None) or {}
    check(f"{label} meta reason", meta.get("reason"), "filter_coverage")
    check(f"{label} query_executed", meta.get("query_executed"), False)
    check_true(f"{label} executor never reached", len(calls) == 0, f"calls={len(calls)}")


def test_phase25_direct_multi_status() -> None:
    """Phase 2.5 /1: direct multi-status without context clarifies, zero SQL."""
    print("P2.5/1) direct multi-status without context")
    service = build_chat_service()
    calls: list[tuple] = []
    with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(calls)):
        result = service.ask(
            "تعداد فرصت های باز و برنده", session_id=f"p25-1-{uuid.uuid4().hex[:8]}",
        )
    _check_clarification("direct multi", result, calls)


def test_phase25_explicit_customer_multi_status() -> None:
    """Phase 2.5 /2: explicit customer + two disjoint statuses clarifies."""
    print("P2.5/2) explicit customer multi-status")
    service = build_chat_service()
    calls: list[tuple] = []
    with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(calls)):
        result = service.ask(
            "فرصت های باز و برنده نیرو فراب", session_id=f"p25-2-{uuid.uuid4().hex[:8]}",
        )
    _check_clarification("explicit customer multi", result, calls)


def _two_turn(session_questions: list[str]):
    """Run two turns sharing one session with a boom executor (T1 template is
    still stored even though T1 SQL raises -> unavailable). Returns (svc, r1, r2, calls2)."""
    service = build_chat_service()
    session_id = f"p25-{uuid.uuid4().hex[:8]}"
    with patch.object(SqlClient, "exec_readonly", side_effect=AssertionError("boom-t1")):
        try:
            r1 = service.ask(session_questions[0], session_id=session_id)
        except Exception:  # noqa: BLE001 - ask catches executor errors itself
            r1 = None
    calls: list[tuple] = []
    with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(calls)):
        r2 = service.ask(session_questions[1], session_id=session_id)
    return service, session_id, r1, r2, calls


def test_phase25_inherited_context_multi_status() -> None:
    """Phase 2.5 /3: same-session inherited customer must not drop a status."""
    print("P2.5/3) inherited context multi-status")
    _svc, _sid, _r1, r2, calls = _two_turn(["فرصت‌های موقتا متوقف ساتین", "فرصت‌های باز و برنده"])
    _check_clarification("inherited multi", r2, calls)


def test_phase25_global_scope_multi_status() -> None:
    """Phase 2.5 /4: «در کل» after customer context clarifies; no inheritance."""
    print("P2.5/4) global wording after customer context")
    from app.services.chat_service import _has_global_scope, fill_slots

    check_true("در کل is global", _has_global_scope("فرصت‌های باز و برنده در کل"))
    check(
        "global blocks slot-fill",
        fill_slots({"route": "OPPORTUNITY_LIST_SQL", "raw_question": "فرصت‌های موقتا متوقف ساتین"},
                   "فرصت‌های باز و برنده در کل"),
        None,
    )
    _svc, _sid, _r1, r2, calls = _two_turn(["فرصت‌های موقتا متوقف ساتین", "فرصت‌های باز و برنده در کل"])
    _check_clarification("global multi", r2, calls)


def test_phase25_aggregate_wording_multi_status() -> None:
    """Phase 2.5 /5: «در مجموع» after customer context still clarifies."""
    print("P2.5/5) aggregate wording after customer context")
    _svc, _sid, _r1, r2, calls = _two_turn(["فرصت‌های موقتا متوقف ساتین", "فرصت‌های باز و برنده در مجموع"])
    _check_clarification("aggregate multi", r2, calls)


def test_phase25_single_status_context_preserved() -> None:
    """Phase 2.5 /6: valid single-status follow-up keeps inherited customer.

    Documented product behavior: Turn 2 inherits «ساتین» and executes a real
    count (live SQL Server, no executor mock). Must NOT clarify.
    """
    print("P2.5/6) single-status context preserved")
    service = build_chat_service()
    session_id = f"p25-6-{uuid.uuid4().hex[:8]}"
    service.ask("فرصت‌های موقتا متوقف ساتین", session_id=session_id)
    result = service.ask("تعداد فرصت‌های باز", session_id=session_id)
    meta = getattr(result, "meta", None) or {}
    check_true("not filter_coverage", meta.get("reason") != "filter_coverage", f"got {meta}")
    check_true("not clarification", getattr(result, "kind", None) != "clarification", f"got kind={result.kind}")
    check_true("inherits satin", "ساتین" in (getattr(result, "answer", "") or ""), f"got {getattr(result, 'answer', '')[:200]}")


def test_phase25_substring_and_compound() -> None:
    """Phase 2.5 /7-8: substring protection + compound onhold spellings."""
    print("P2.5/7-8) substring + compound")
    from app.services import crm_vocabulary as vocab
    from app.services.question_router import _norm

    opp_items = vocab.OPPORTUNITY_STATUS_ALIASES.items()
    opp_prec = vocab.OPPORTUNITY_PRECEDENCE
    check(
        "باز not inside بازنده",
        [c for _, c in vocab.resolve_statuses(_norm("فرصت های بازنده"), opp_items, opp_prec)],
        ["lost"],
    )
    for form, label in (("موقت متوقف", "short"), ("موقتا متوقف", "with-alef"), ("موقتاً متوقف", "tanwin")):
        resolved = vocab.resolve_statuses(_norm("فرصت های " + form), opp_items, opp_prec)
        check(f"compound {label} onhold", [c for _, c in resolved], ["onhold"])


def main() -> int:
    test_planned_name_removed()
    test_dimension_missing()
    test_route_aware_status_extraction()
    test_shared_precedence()
    test_h5_strip_variants()
    test_sql_not_executed()
    test_phase25_direct_multi_status()
    test_phase25_explicit_customer_multi_status()
    test_phase25_inherited_context_multi_status()
    test_phase25_global_scope_multi_status()
    test_phase25_aggregate_wording_multi_status()
    test_phase25_single_status_context_preserved()
    test_phase25_substring_and_compound()
    if FAILURES:
        print(f"COVERAGE_GUARD: {len(FAILURES)} FAILURES: {FAILURES}")
        return 1
    print("COVERAGE_GUARD: all checks passed")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    raise SystemExit(main())
