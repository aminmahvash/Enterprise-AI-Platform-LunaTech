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
    check("plan params", params, {"route", "name_param", "statuses",
                                   "status_canonicals", "effective_range", "semantic_terms_applied"})


def test_dimension_missing() -> None:
    """Pure unit checks on the dimension diff (no service, no SQL)."""
    print("P2.2) dimension diff semantics")
    # Acceptance: semantic term on a plain count route clarifies, and the
    # missing set names the semantic dimension + term. Route-scoped: this is
    # a Lead question, so only the Lead namespace is extracted (the unscoped
    # superset would also surface opp:foreign for «جدید», by design).
    extracted = extract_question_conditions("چند سرنخ جدید یادداشت داریم؟", route="LEAD_COUNT_SQL")
    check_true("semantic extracted", bool(extracted.semantic), f"got {extracted.semantic}")
    applied = conditions_from_query_plan(
        route="LEAD_COUNT_SQL", name_param="یادداشت", statuses=[1],
        status_canonicals=["new"],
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
    """Phase 3: a direct multi-status count now EXECUTES (was P2.5 clarify)."""
    print("P3) direct multi-status executes")
    service = build_chat_service()
    with _stubbed_table_data() as calls:
        result = service.ask(
            "تعداد فرصت های باز و برنده", session_id=f"p3-1-{uuid.uuid4().hex[:8]}",
        )
    _check_execution("direct multi", result, calls["count_all"], [1, 2, 3, 5])
    check_true(
        "global wording",
        "در کل" in (getattr(result, "answer", "") or "")
        and "باز و برنده" in (getattr(result, "answer", "") or ""),
    )


def test_phase25_explicit_customer_multi_status() -> None:
    """Phase 3: explicit customer + two disjoint statuses executes."""
    print("P3) explicit customer multi-status executes")
    service = build_chat_service()
    with _stubbed_table_data() as calls:
        result = service.ask(
            "فرصت های باز و برنده نیرو فراب", session_id=f"p3-2-{uuid.uuid4().hex[:8]}",
        )
    check("list_of calls", len(calls["list_of"]), 1)
    check("customer kept", calls["list_of"][0]["name"], "نیرو فراب")
    check("union codes", calls["list_of"][0]["statuses"], [1, 2, 3, 5])
    _check_execution("explicit customer multi", result, calls["list_of"], [1, 2, 3, 5])


from contextlib import contextmanager


@contextmanager
def _stubbed_table_data():
    """Stub the table data layer: name resolution + opportunity/lead fetch.

    No live SQL Server is required. Only the deterministic fetch/resolution
    layer is stubbed; router params, coverage guard, slot-fill, SQL-method
    arguments, formatting, and metadata stay real.
    """
    from app.services.incident_sql import IncidentSqlService as _S

    calls: dict[str, list] = {
        "count_of": [], "count_all": [], "list_of": [], "list_all": [],
        "lead_count_of": [], "lead_count_all": [],
        "lead_list_of": [], "lead_list_all": [],
    }

    def _meta(table: str) -> dict:
        return {"source_type": "stub", "table": table, "query_executed": True}

    def _resolve(self, question):
        q = question or ""
        if "نیرو فراب" in q:
            return ("customer", "نیرو فراب", False)
        if "ساتین" in q:
            return ("customer", "ساتین", False)
        return ("none", None, False)

    def _count_of(self, name, statuses=None, start_date=None, end_date=None):
        calls["count_of"].append({"name": name, "statuses": list(statuses or [])})
        return 3, _meta("opportunity")

    def _count_all(self, statuses=None, start_date=None, end_date=None):
        calls["count_all"].append({"statuses": list(statuses or [])})
        return 7, _meta("opportunity")

    def _list_of(self, name, statuses=None, limit=10, start_date=None, end_date=None):
        calls["list_of"].append({"name": name, "statuses": list(statuses or [])})
        return [], _meta("opportunity")

    def _list_all(self, statuses=None, limit=10, start_date=None, end_date=None):
        calls["list_all"].append({"statuses": list(statuses or [])})
        return [], _meta("opportunity")

    def _lead_count_of(self, name, statuses=None, start_date=None, end_date=None):
        calls["lead_count_of"].append({"name": name, "statuses": list(statuses or [])})
        return 2, _meta("lead")

    def _lead_count_all(self, statuses=None, start_date=None, end_date=None):
        calls["lead_count_all"].append({"statuses": list(statuses or [])})
        return 5, _meta("lead")

    def _lead_list_of(self, name, statuses=None, limit=10, start_date=None, end_date=None):
        calls["lead_list_of"].append({"name": name, "statuses": list(statuses or [])})
        return [], _meta("lead")

    def _lead_list_all(self, statuses=None, limit=10, start_date=None, end_date=None):
        calls["lead_list_all"].append({"statuses": list(statuses or [])})
        return [], _meta("lead")

    with patch.object(_S, "resolve_entity", _resolve), \
        patch.object(_S, "count_opportunities_of", _count_of), \
        patch.object(_S, "count_opportunities", _count_all), \
        patch.object(_S, "list_opportunities_of", _list_of), \
        patch.object(_S, "list_opportunities", _list_all), \
        patch.object(_S, "count_leads_of", _lead_count_of), \
        patch.object(_S, "count_leads", _lead_count_all), \
        patch.object(_S, "list_leads_of", _lead_list_of), \
        patch.object(_S, "list_leads", _lead_list_all):
        yield calls


def _check_execution(label: str, result, recorded: list, expected_statuses) -> None:
    """A successful deterministic execution: one SQL fetch, real metadata."""
    check(f"{label} kind", getattr(result, "kind", None), "incident_sql")
    meta = getattr(result, "meta", None) or {}
    check(f"{label} query_executed", meta.get("query_executed"), True)
    check(f"{label} status codes", meta.get("status_codes"), expected_statuses)
    check_true(
        f"{label} requested==applied",
        meta.get("requested_statuses") == meta.get("applied_statuses") and bool(meta.get("applied_statuses")),
        f"got {meta}",
    )
    check(f"{label} exactly one fetch", len(recorded), 1)
    check(f"{label} deduped statuses", recorded[0]["statuses"], expected_statuses)
    check_true(f"{label} no sources leak", getattr(result, "sources", None) == [], "")
    table = getattr(result, "table", None) or {}
    check_true(f"{label} has table", bool(table.get("rows") is not None), "")


def _two_turn_stubbed(first: str, second: str):
    """Two turns sharing one session with the stubbed data layer."""
    service = build_chat_service()
    session_id = f"p3-{uuid.uuid4().hex[:8]}"
    with _stubbed_table_data() as calls:
        r1 = service.ask(first, session_id=session_id)
        r2 = service.ask(second, session_id=session_id)
    return r1, r2, calls


def test_phase3_resolver_variants() -> None:
    """Phase 3/A: pure resolver checks for multi-status wording."""
    print("P3/A) resolver variants")
    from app.services import crm_vocabulary as vocab
    from app.services.question_router import _norm

    def canons(text: str) -> list[str]:
        return [
            canon
            for _, canon in vocab.resolve_statuses(
                _norm(text), vocab.OPPORTUNITY_STATUS_ALIASES.items(), vocab.OPPORTUNITY_PRECEDENCE
            )
        ]

    check("باز و برنده", canons("فرصت‌های باز و برنده"), ["open", "won"])
    check("باز، برنده", canons("فرصت‌های باز، برنده"), ["open", "won"])
    check("باز یا برنده", canons("فرصت‌های باز یا برنده"), ["open", "won"])
    check("triple", canons("فرصت‌های باز و برنده و معلق"), ["onhold", "open", "won"])
    for form in ("موقتا متوقف", "موقتاً متوقف", "موقت متوقف"):
        check(f"onhold {form}", canons("فرصت‌های " + form), ["onhold"])
    check("بازنده lost only", canons("فرصت‌های بازنده"), ["lost"])
    check("برنده؟", canons("فرصت‌های برنده؟"), ["won"])
    check("برنده،", canons("فرصت‌های برنده، ساتین"), ["won"])


def test_phase3_numeric_planning() -> None:
    """Phase 3/B: union codes are deduplicated with deterministic ordering."""
    print("P3/B) numeric planning")
    from app.services import crm_vocabulary as vocab
    from app.services.question_router import _norm

    def plan(text: str):
        resolved = vocab.resolve_statuses(
            _norm(text), vocab.OPPORTUNITY_STATUS_ALIASES.items(), vocab.OPPORTUNITY_PRECEDENCE
        )
        return vocab.build_opportunity_status_plan(resolved)

    check("open codes", list(plan("فرصت‌های باز").status_codes), [1, 2, 5])
    check("won codes", list(plan("فرصت‌های برنده").status_codes), [3])
    check("onhold codes", list(plan("فرصت‌های معلق").status_codes), [2])
    multi = plan("فرصت‌های باز و برنده")
    check("open+won codes", list(multi.status_codes), [1, 2, 3, 5])
    check("open+won canonicals", list(multi.canonical_statuses), ["open", "won"])
    check("open+onhold codes", list(plan("فرصت‌های باز و معلق").status_codes), [1, 2, 5])
    triple = plan("فرصت‌های باز و برنده و معلق")
    check("triple codes dedup 2", list(triple.status_codes), [1, 2, 3, 5])
    check("triple display", triple.display, "معلق و باز و برنده")
    check("pair display", multi.display, "باز و برنده")

    def lead_plan(text: str):
        resolved = vocab.resolve_statuses(
            _norm(text), vocab.LEAD_STATUS_ALIASES.items(), vocab.LEAD_PRECEDENCE
        )
        return vocab.build_lead_status_plan(resolved)

    check("lead new+cancelled", list(lead_plan("سرنخ‌های جدید و لغو شده").status_codes), [1, 7])
    check(
        "lead display",
        lead_plan("سرنخ‌های جدید و لغو شده").display,
        "جدید و لغو شده",
    )


def test_phase3_coverage_multi() -> None:
    """Phase 3/C: full union executes; a dropped status still clarifies."""
    print("P3/C) coverage for unions")
    full = extract_question_conditions("فرصت‌های باز و برنده ساتین", route="OPPORTUNITY_LIST_SQL")
    applied = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param="ساتین", statuses=[1, 2, 3, 5],
        status_canonicals=["open", "won"],
    )
    check("union executes", missing_conditions(full, applied), {})
    triple = extract_question_conditions(
        "فرصت‌های باز و برنده و معلق ساتین", route="OPPORTUNITY_LIST_SQL",
    )
    triple_applied = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param="ساتین", statuses=[1, 2, 3, 5],
        status_canonicals=["onhold", "open", "won"],
    )
    check("triple covered by union", missing_conditions(triple, triple_applied), {})
    check_true(
        "onhold missing from pair plan",
        "status" in missing_conditions(triple, applied),
        "pair plan must not absorb onhold",
    )
    dropped = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param="ساتین", statuses=[1, 2, 5],
        status_canonicals=["open"],
    )
    missing = missing_conditions(full, dropped)
    check_true("dropped won clarifies", "status" in missing, f"got {missing}")
    check("dropped names won", sorted(missing.get("status", set())), ["opp:won"])
    lead_q = extract_question_conditions("سرنخ‌های جدید و لغو شده", route="LEAD_COUNT_SQL")
    lead_ok = conditions_from_query_plan(
        route="LEAD_COUNT_SQL", name_param=None, statuses=[1, 7],
        status_canonicals=["new", "cancelled"],
    )
    check("lead union executes", missing_conditions(lead_q, lead_ok), {})


def test_phase3v_canonical_code_contract() -> None:
    """Phase 3V/§3: canonicals and codes must agree; codes never imply intent."""
    print("P3V) canonical/code contract")
    # 1. requested [onhold], plan canonicals [open], codes [1,2,5] => FAIL.
    # The [2] inside open's codes must not read as onhold coverage.
    req_onhold = extract_question_conditions("x", route="OPPORTUNITY_LIST_SQL")
    req_onhold.status = {"opp:onhold"}
    plan_open = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param=None, statuses=[1, 2, 5],
        status_canonicals=["open"],
    )
    miss1 = missing_conditions(req_onhold, plan_open)
    check_true("onhold not covered by open plan", "status" in miss1, f"got {miss1}")
    # 2. requested [open], plan canonicals [onhold], codes [2] => FAIL.
    req_open = extract_question_conditions("x", route="OPPORTUNITY_LIST_SQL")
    req_open.status = {"opp:open"}
    plan_onhold = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param=None, statuses=[2],
        status_canonicals=["onhold"],
    )
    miss2 = missing_conditions(req_open, plan_onhold)
    check_true("open not covered by onhold plan", "status" in miss2, f"got {miss2}")
    # 3. requested/planned [open,won], codes [1,2,3,5] => PASS.
    req_both = extract_question_conditions("x", route="OPPORTUNITY_LIST_SQL")
    req_both.status = {"opp:open", "opp:won"}
    plan_both = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param=None, statuses=[1, 2, 3, 5],
        status_canonicals=["open", "won"],
    )
    check("union pass", missing_conditions(req_both, plan_both), {})
    # 4. plan canonicals [open,won] but codes [1,2,5] => FAIL (no partial).
    plan_short = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param=None, statuses=[1, 2, 5],
        status_canonicals=["open", "won"],
    )
    miss4 = missing_conditions(req_both, plan_short)
    check_true("short codes fail", "status" in miss4, f"got {miss4}")
    # 5. requested [open,cancelled], plan applies open only => clarification.
    req_cancel = extract_question_conditions("x", route="OPPORTUNITY_LIST_SQL")
    req_cancel.status = {"opp:open", "opp:cancelled"}
    plan_open_only = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param=None, statuses=[1, 2, 5],
        status_canonicals=["open"],
    )
    miss5 = missing_conditions(req_cancel, plan_open_only)
    check("cancelled missing", sorted(miss5.get("status", set())), ["opp:cancelled"])
    # open+onhold share codes [1,2,5] but intents differ: canonicals decide.
    plan_open_onhold = conditions_from_query_plan(
        route="OPPORTUNITY_LIST_SQL", name_param=None, statuses=[1, 2, 5],
        status_canonicals=["open", "onhold"],
    )
    req_open_onhold = extract_question_conditions("x", route="OPPORTUNITY_LIST_SQL")
    req_open_onhold.status = {"opp:open", "opp:onhold"}
    check("open+onhold pass", missing_conditions(req_open_onhold, plan_open_onhold), {})


def test_phase3_dropped_status_zero_sql() -> None:
    """Phase 3/C: a genuinely uncovered status clarifies with zero SQL."""
    print("P3/C) dropped status executes zero SQL")
    service = build_chat_service()
    calls: list[tuple] = []
    with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(calls)):
        result = service.ask(
            "چند سرنخ موفق به تماس نکردیم داریم؟", session_id=f"p3-c-{uuid.uuid4().hex[:8]}",
        )
    _check_clarification("uncovered lead status", result, calls)


def test_phase3_single_sql_call_deduped() -> None:
    """Phase 3/C: one parameterized IN query with deduplicated codes."""
    print("P3/C) single SQL call, deduped params")
    from app.services.incident_sql import IncidentSqlService as _S

    mapping = ("opportunity", "[dbo].[Opportunity]", {"customer": "CustomerId", "status": "StatusCode"})
    exec_calls: list[dict] = []

    def _fake_execute(self, sql, params, table, max_rows):
        exec_calls.append({"sql": sql, "params": list(params or [])})
        meta = {"source_type": "stub", "table": table, "query_executed": True}
        if sql.strip().upper().startswith("SELECT COUNT"):
            return [{"total_count": 9}], meta
        return [], meta

    with patch.object(_S, "_mapping", lambda self, table=None: mapping), \
        patch.object(_S, "_execute", _fake_execute):
        svc = _S()
        count, _meta = svc.count_opportunities([1, 2, 3, 5])
        check("count value", count, 9)
        rows, _meta2 = svc.list_opportunities([1, 2, 3, 5], limit=10)
        check("empty list rows", rows, [])
    check("exactly two data calls", len(exec_calls), 2)
    for call in exec_calls:
        check_true("IN clause", "IN (" in call["sql"], call["sql"][:120])
        check("deduped integer params", call["params"], [1, 2, 3, 5])
        check_true("params are ints", all(type(p) is int for p in call["params"]),
                   call["params"])
        check_true("no string interpolation", "ساتین" not in call["sql"], "")


def test_phase3_direct_questions() -> None:
    """Phase 3/D: every required direct multi-status form executes."""
    print("P3/D) direct questions")
    service = build_chat_service()
    cases = [
        ("فرصت‌های باز و برنده ساتین", "list_of", "ساتین"),
        ("فرصت‌های باز و برنده نیرو فراب", "list_of", "نیرو فراب"),
        ("فرصت‌های باز و برنده و معلق ساتین", "list_of", "ساتین"),
    ]
    for question, bucket, name in cases:
        with _stubbed_table_data() as calls:
            result = service.ask(question, session_id=f"p3-d-{uuid.uuid4().hex[:8]}")
        check(f"{question} fetch count", len(calls[bucket]), 1)
        check(f"{question} customer", calls[bucket][0]["name"], name)
        check(f"{question} union codes", calls[bucket][0]["statuses"], [1, 2, 3, 5])
        _check_execution(question, result, calls[bucket], [1, 2, 3, 5])
        check_true(f"{question} names both", "باز و برنده" in (result.answer or ""), result.answer[:120])
    for question in ("فرصت‌های باز و برنده در کل", "فرصت‌های باز و برنده در مجموع"):
        with _stubbed_table_data() as calls:
            result = service.ask(question, session_id=f"p3-d-{uuid.uuid4().hex[:8]}")
        check(f"{question} global fetch", len(calls["list_all"]), 1)
        check(f"{question} union codes", calls["list_all"][0]["statuses"], [1, 2, 3, 5])
        check_true(f"{question} no satin", "ساتین" not in (result.answer or ""), result.answer[:120])


def test_phase3_same_session() -> None:
    """Phase 3/E: inheritance keeps both statuses; globals stay global."""
    print("P3/E) same-session contract")
    first = "فرصت‌های موقتا متوقف ساتین"
    _r1, r2, calls = _two_turn_stubbed(first, "تعداد فرصت‌های باز")
    check("single inherits fetch", len(calls["count_of"]), 1)
    check("single inherits satin", calls["count_of"][0]["name"], "ساتین")
    check("single open codes", calls["count_of"][0]["statuses"], [1, 2, 5])
    check_true("single not clarify", r2.kind != "clarification", r2.kind)

    _r1, r2, calls = _two_turn_stubbed(first, "تعداد فرصت‌های باز و برنده")
    check("multi inherits fetch", len(calls["count_of"]), 1)
    check("multi inherits satin", calls["count_of"][0]["name"], "ساتین")
    check("multi union codes", calls["count_of"][0]["statuses"], [1, 2, 3, 5])
    _check_execution("inherited multi", r2, calls["count_of"], [1, 2, 3, 5])

    for global_q in ("تعداد فرصت‌های باز و برنده در کل", "تعداد فرصت‌های باز و برنده در مجموع"):
        _r1, r2, calls = _two_turn_stubbed(first, global_q)
        check(f"{global_q} global fetch", len(calls["count_all"]), 1)
        check(f"{global_q} no entity fetch", len(calls["count_of"]), 0)
        check_true(f"{global_q} no satin", "ساتین" not in (r2.answer or ""), (r2.answer or "")[:120])
        _check_execution(global_q, r2, calls["count_all"], [1, 2, 3, 5])

    _r1, r2, calls = _two_turn_stubbed(first, "تعداد فرصت‌های برنده در مجموع")
    check("single global fetch", len(calls["count_all"]), 1)
    check("single global codes", calls["count_all"][0]["statuses"], [3])
    check_true("single global no satin", "ساتین" not in (r2.answer or ""), (r2.answer or "")[:120])

    for punct_q in ("فرصت‌های برنده،", "فرصت‌های برنده؟"):
        _r1, r2, calls = _two_turn_stubbed(first, punct_q)
        check(f"{punct_q} inherits", len(calls["count_of"]), 1)
        check(f"{punct_q} satin", calls["count_of"][0]["name"], "ساتین")
        check(f"{punct_q} won codes", calls["count_of"][0]["statuses"], [3])


def test_phase3_explicit_entity_precedence() -> None:
    """Phase 3/F: a current-turn customer wins over inherited context."""
    print("P3/F) explicit entity precedence")
    _r1, r2, calls = _two_turn_stubbed(
        "فرصت‌های موقتا متوقف ساتین", "فرصت‌های باز و برنده نیرو فراب",
    )
    # Turn 1 (onhold Satin) + Turn 2 (union Niroo Farab) share the bucket.
    check("both turns fetched", len(calls["list_of"]), 2)
    check("current customer wins", calls["list_of"][-1]["name"], "نیرو فراب")
    check("union codes", calls["list_of"][-1]["statuses"], [1, 2, 3, 5])
    check_true("satin gone", "ساتین" not in (r2.answer or ""), (r2.answer or "")[:160])
    check_true("niroo present", "نیرو فراب" in (r2.answer or ""), (r2.answer or "")[:160])


def test_phase3_lead_multi() -> None:
    """Phase 3/Lead: shared union pipeline for deterministic lead statuses."""
    print("P3/Lead) lead multi-status")
    service = build_chat_service()
    with _stubbed_table_data() as calls:
        result = service.ask(
            "تعداد سرنخ‌های جدید و لغو شده", session_id=f"p3-l-{uuid.uuid4().hex[:8]}",
        )
    check("lead fetch", len(calls["lead_count_all"]), 1)
    check("lead union codes", calls["lead_count_all"][0]["statuses"], [1, 7])
    check("lead kind", result.kind, "incident_sql")
    meta = result.meta or {}
    check("lead query_executed", meta.get("query_executed"), True)
    check_true("lead names both", "جدید و لغو شده" in (result.answer or ""), (result.answer or "")[:120])


def test_phase3v_session_a_reject_then_valid() -> None:
    """Phase 3V/§5 Session A: rejected open+lost stores nothing; next turn is clean."""
    print("P3V) session A: reject then valid")
    service = build_chat_service()
    session_id = f"p3v-a-{uuid.uuid4().hex[:8]}"
    boom_calls: list[tuple] = []
    with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom_calls)):
        r1 = service.ask("فرصت‌های باز و بازنده ساتین", session_id=session_id)
    check("T1 clarification", r1.kind, "clarification")
    check("T1 query_executed", (r1.meta or {}).get("query_executed"), False)
    check_true("T1 zero SQL", len(boom_calls) == 0, f"calls={len(boom_calls)}")
    check("T1 no template", service._sessions.get_template(session_id), None)
    with _stubbed_table_data() as calls:
        r2 = service.ask("فرصت های در جریان و متوقف", session_id=session_id)
    check("T2 executes", (r2.meta or {}).get("query_executed"), True)
    check("T2 one fetch", len(calls["list_all"]), 1)
    check("T2 open+onhold codes", calls["list_all"][0]["statuses"], [1, 2, 5])
    check("T2 canonicals", (r2.meta or {}).get("applied_statuses"), ["onhold", "open"])
    check_true("T2 both labels", "معلق" in (r2.answer or "") and "باز" in (r2.answer or ""),
               (r2.answer or "")[:120])
    check_true("T2 no stale lost", "بازنده" not in (r2.answer or ""), (r2.answer or "")[:120])
    check_true("T2 global no satin", "ساتین" not in (r2.answer or ""), (r2.answer or "")[:120])


def test_phase3v_session_b_valid_reject_followup() -> None:
    """Phase 3V/§5 Session B: rejection keeps the prior valid template."""
    print("P3V) session B: valid, reject, follow-up")
    import json as _json

    service = build_chat_service()
    session_id = f"p3v-b-{uuid.uuid4().hex[:8]}"
    with _stubbed_table_data() as calls:
        r1 = service.ask("فرصت‌های باز ساتین", session_id=session_id)
    check("T1 executes", (r1.meta or {}).get("query_executed"), True)
    template_t1 = service._sessions.get_template(session_id)
    check_true("T1 template stored", bool(template_t1 and template_t1.get("raw_question")), template_t1)
    template_t1_bytes = _json.dumps(template_t1, ensure_ascii=False, sort_keys=True)
    boom_calls: list[tuple] = []
    with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom_calls)):
        r2 = service.ask("فرصت‌های باز و بازنده نیرو فراب", session_id=session_id)
    check("T2 clarification", r2.kind, "clarification")
    check("T2 query_executed", (r2.meta or {}).get("query_executed"), False)
    check_true("T2 zero SQL", len(boom_calls) == 0, f"calls={len(boom_calls)}")
    check("T2 template unchanged", service._sessions.get_template(session_id), template_t1)
    check("T2 template byte-identical", _json.dumps(
        service._sessions.get_template(session_id), ensure_ascii=False, sort_keys=True),
        template_t1_bytes)
    with _stubbed_table_data() as calls3:
        r3 = service.ask("برنده چطور؟", session_id=session_id)
    check("T3 executes", (r3.meta or {}).get("query_executed"), True)
    check("T3 inherits fetch", len(calls3["count_of"]), 1)
    check("T3 inherits satin", calls3["count_of"][0]["name"], "ساتین")
    check("T3 won codes", calls3["count_of"][0]["statuses"], [3])
    check_true("T3 no niroo", "نیرو فراب" not in (r3.answer or ""), (r3.answer or "")[:160])
    check_true("T3 no lost", "بازنده" not in (r3.answer or ""), (r3.answer or "")[:160])


def test_phase3v_session_isolation() -> None:
    """Phase 3V/§5: two synthetic session IDs never share templates."""
    print("P3V) session isolation")
    service = build_chat_service()
    sid1 = f"p3v-i1-{uuid.uuid4().hex[:8]}"
    sid2 = f"p3v-i2-{uuid.uuid4().hex[:8]}"
    with _stubbed_table_data():
        service.ask("فرصت‌های باز ساتین", session_id=sid1)
    check_true("sid1 has template", service._sessions.get_template(sid1) is not None, "")
    check("sid2 has no template", service._sessions.get_template(sid2), None)
    with _stubbed_table_data() as calls:
        r = service.ask("تعداد فرصت‌های باز", session_id=sid2)
    check("sid2 whole-system fetch", len(calls["count_all"]), 1)
    check_true("sid2 no satin leak", "ساتین" not in (r.answer or ""), (r.answer or "")[:120])


def _run_stream(service, question: str, session_id: str):
    """Collect the real stream_ask events: (meta_event, answer_text, events)."""
    events = list(service.stream_ask(question, session_id=session_id))
    meta_event = next((e for e in events if e.get("type") == "meta"), {})
    answer = "".join(e.get("content", "") for e in events if e.get("type") == "chunk")
    return meta_event, answer, events


def _check_stream_parity(label: str, ask_result, meta_event, answer) -> None:
    check(f"{label} kind", meta_event.get("kind"), ask_result.kind)
    check(f"{label} query_executed", (meta_event.get("meta") or {}).get("query_executed"),
          (ask_result.meta or {}).get("query_executed"))
    check(f"{label} answer", answer, ask_result.answer)


def test_phase3v_stream_parity() -> None:
    """Phase 3V/§7: ask and the real stream_ask behave equivalently."""
    print("P3V) ask/stream parity")
    # Successful open+won.
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"p3v-s-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubbed_table_data() as calls:
            if runner == "ask":
                result = service.ask("تعداد فرصت‌های باز و برنده", session_id=sid)
                kind, meta, answer = result.kind, result.meta or {}, result.answer or ""
            else:
                meta_event, answer, _ev = _run_stream(service, "تعداد فرصت‌های باز و برنده", sid)
                kind, meta = meta_event.get("kind"), meta_event.get("meta") or {}
            check(f"{runner} kind", kind, "incident_sql")
            check(f"{runner} query_executed", meta.get("query_executed"), True)
            check(f"{runner} codes", meta.get("status_codes"), [1, 2, 3, 5])
            check(f"{runner} canonicals", meta.get("applied_statuses"), ["open", "won"])
            check_true(f"{runner} labels", "باز و برنده" in answer, answer[:100])
            check(f"{runner} one fetch", len(calls["count_all"]), 1)
            check_true(f"{runner} template", (service._sessions.get_template(sid) or {}).get("route")
                       == "OPPORTUNITY_COUNT_SQL", service._sessions.get_template(sid))
    # Rejected open+lost: clarification, zero SQL, no template (both paths).
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"p3v-sl-{runner}-{uuid.uuid4().hex[:8]}"
        boom: list[tuple] = []
        with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom)):
            if runner == "ask":
                result = service.ask("فرصت‌های باز و بازنده ساتین", session_id=sid)
                kind, meta = result.kind, result.meta or {}
            else:
                meta_event, _ans, _ev = _run_stream(service, "فرصت‌های باز و بازنده ساتین", sid)
                kind, meta = meta_event.get("kind"), meta_event.get("meta") or {}
            check(f"{runner} reject kind", kind, "clarification")
            check(f"{runner} reject qe", meta.get("query_executed"), False)
            check_true(f"{runner} zero SQL", len(boom) == 0, f"calls={len(boom)}")
            check(f"{runner} no template", service._sessions.get_template(sid), None)
    # Successful در جریان و متوقف (in-progress + onhold).
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"p3v-so-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubbed_table_data() as calls:
            if runner == "ask":
                result = service.ask("فرصت های در جریان و متوقف", session_id=sid)
                kind, meta, answer = result.kind, result.meta or {}, result.answer or ""
            else:
                meta_event, answer, _ev = _run_stream(service, "فرصت های در جریان و متوقف", sid)
                kind, meta = meta_event.get("kind"), meta_event.get("meta") or {}
            check(f"{runner} oh kind", kind, "incident_sql")
            check(f"{runner} oh codes", meta.get("status_codes"), [1, 2, 5])
            check(f"{runner} oh canonicals", meta.get("applied_statuses"), ["onhold", "open"])
    # Successful Lead new+cancelled.
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"p3v-slead-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubbed_table_data() as calls:
            if runner == "ask":
                result = service.ask("تعداد سرنخ‌های جدید و لغو شده", session_id=sid)
                kind, meta, answer = result.kind, result.meta or {}, result.answer or ""
            else:
                meta_event, answer, _ev = _run_stream(service, "تعداد سرنخ‌های جدید و لغو شده", sid)
                kind, meta = meta_event.get("kind"), meta_event.get("meta") or {}
            check(f"{runner} lead kind", kind, "incident_sql")
            check(f"{runner} lead codes", meta.get("status_codes"), [1, 7])
            check_true(f"{runner} lead labels", "جدید و لغو شده" in answer, answer[:100])
    # Successful won+onhold preserves both labels.
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"p3v-sw-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubbed_table_data() as calls:
            if runner == "ask":
                result = service.ask("فرصت‌های برنده و معلق ساتین", session_id=sid)
                meta, answer = result.meta or {}, result.answer or ""
            else:
                meta_event, answer, _ev = _run_stream(service, "فرصت‌های برنده و معلق ساتین", sid)
                meta = meta_event.get("meta") or {}
            check(f"{runner} wh canonicals", meta.get("applied_statuses"), ["onhold", "won"])
            check(f"{runner} wh codes", meta.get("status_codes"), [2, 3])
            check_true(f"{runner} wh labels", "معلق و برنده" in answer, answer[:120])
            check(f"{runner} wh one fetch", len(calls["list_of"]), 1)
            check(f"{runner} wh fetch params", calls["list_of"][0]["statuses"], [2, 3])


def test_phase3v_stream_invalid_then_valid() -> None:
    """Phase 3V/§7: stream rejects first, then executes cleanly (Session A)."""
    print("P3V) stream invalid then valid")
    service = build_chat_service()
    sid = f"p3v-siv-{uuid.uuid4().hex[:8]}"
    boom: list[tuple] = []
    with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom)):
        meta_event, _ans, _ev = _run_stream(service, "فرصت‌های باز و بازنده ساتین", sid)
    check("stream T1 kind", meta_event.get("kind"), "clarification")
    check_true("stream T1 zero SQL", len(boom) == 0, "")
    check("stream T1 no template", service._sessions.get_template(sid), None)
    with _stubbed_table_data() as calls:
        meta_event2, answer2, _ev2 = _run_stream(service, "فرصت های در جریان و متوقف", sid)
    check("stream T2 qe", (meta_event2.get("meta") or {}).get("query_executed"), True)
    check("stream T2 fetch", len(calls["list_all"]), 1)
    check_true("stream T2 labels", "معلق" in answer2 and "باز" in answer2, answer2[:120])


def test_phase3v_stream_valid_invalid_followup() -> None:
    """Phase 3V/§7: stream keeps the valid template across a rejection (Session B)."""
    print("P3V) stream valid, invalid, follow-up")
    service = build_chat_service()
    sid = f"p3v-svif-{uuid.uuid4().hex[:8]}"
    with _stubbed_table_data():
        _m1, _a1, _e1 = _run_stream(service, "فرصت‌های باز ساتین", sid)
    template_t1 = service._sessions.get_template(sid)
    check_true("stream T1 template", bool(template_t1), template_t1)
    boom: list[tuple] = []
    with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom)):
        meta_event, _ans, _ev = _run_stream(service, "فرصت‌های باز و بازنده نیرو فراب", sid)
    check("stream T2 kind", meta_event.get("kind"), "clarification")
    check_true("stream T2 zero SQL", len(boom) == 0, "")
    check("stream T2 template unchanged", service._sessions.get_template(sid), template_t1)
    with _stubbed_table_data() as calls:
        _m3, answer3, _e3 = _run_stream(service, "برنده چطور؟", sid)
    check("stream T3 fetch", len(calls["count_of"]), 1)
    check("stream T3 satin", calls["count_of"][0]["name"], "ساتین")
    check("stream T3 won", calls["count_of"][0]["statuses"], [3])
    check_true("stream T3 clean", "نیرو فراب" not in answer3 and "بازنده" not in answer3,
               answer3[:160])


def test_phase3v_reported_phrases() -> None:
    """Phase 3V/§8: reported phrases, fresh session first, then shared."""
    print("P3V) reported phrases")
    service = build_chat_service()
    rejected = [
        ("فرصت‌های باز و بازنده ساتین", "unknown_status"),
        ("فرصت های برنده و لغو شده ساتین", "filter_coverage"),
        ("فرصت های برنده و لغوشده ساتین", "filter_coverage"),
        ("تعداد فرصت های باز و بازنده", "unknown_status"),
    ]
    for question, reason in rejected:
        sid = f"p3v-r-{uuid.uuid4().hex[:8]}"
        boom: list[tuple] = []
        with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom)):
            result = service.ask(question, session_id=sid)
        check(f"fresh reject kind: {question[:24]}", result.kind, "clarification")
        check(f"fresh reject reason: {question[:24]}", (result.meta or {}).get("reason"), reason)
        check(f"fresh reject qe: {question[:24]}", (result.meta or {}).get("query_executed"), False)
        check_true(f"fresh zero SQL: {question[:24]}", len(boom) == 0, f"calls={len(boom)}")
        check(f"fresh no template: {question[:24]}", service._sessions.get_template(sid), None)
    # Shared session: rejections store nothing, later turns stay clean.
    sid = f"p3v-rs-{uuid.uuid4().hex[:8]}"
    with _stubbed_table_data() as calls:
        for question, reason in rejected:
            result = service.ask(question, session_id=sid)
            check(f"shared reject: {question[:24]}", result.kind, "clarification")
            check(f"shared reason: {question[:24]}", (result.meta or {}).get("reason"), reason)
        check("shared no fetches for rejects", len(calls["list_of"]) + len(calls["count_all"])
              + len(calls["count_of"]) + len(calls["list_all"]), 0)
        valid = service.ask("فرصت های در جریان و متوقف", session_id=sid)
        check("shared valid executes", (valid.meta or {}).get("query_executed"), True)
        check("shared valid codes", (valid.meta or {}).get("status_codes"), [1, 2, 5])
        check_true("shared no stale lost", "بازنده" not in (valid.answer or ""), (valid.answer or "")[:120])
    # «جدید/نکردیم» under an Opportunity subject: «جدید» is a foreign
    # (Lead-namespace) condition, so the request clarifies with zero SQL and
    # no template -- it never executes as an unfiltered Opportunity query.
    sid5 = f"p3v-r5-{uuid.uuid4().hex[:8]}"
    boom5: list[tuple] = []
    with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom5)):
        r5 = service.ask("فرصت های جدید و نکردیم", session_id=sid5)
    check("foreign adjectives clarify", r5.kind, "clarification")
    check("foreign qe false", (r5.meta or {}).get("query_executed"), False)
    check_true("foreign zero SQL", len(boom5) == 0, f"calls={len(boom5)}")
    check("foreign no template", service._sessions.get_template(sid5), None)
    check_true("foreign names condition", "جدید" in (r5.answer or "") or "شرطی" in (r5.answer or ""),
               (r5.answer or "")[:120])


def test_phase3v_guard_level_mismatch() -> None:
    """Phase 3V rows 8/9/10: the real _coverage_guard fails closed, SQL=0.

    Each row reports requested canonicals, planned canonicals, actual codes,
    the comparison result, and the primary SQL call count (boom executor).
    """
    print("P3V) guard-level mismatch rows 8/9/10")
    from app.services.chat_service import _coverage_guard

    rows = [
        # (label, question, route, planned canonicals, actual codes)
        ("row8 onhold-vs-open", "فرصت‌های معلق", "OPPORTUNITY_LIST_SQL", ["open"], [1, 2, 5]),
        ("row9 open-vs-onhold", "فرصت‌های باز", "OPPORTUNITY_LIST_SQL", ["onhold"], [2]),
        ("row10 pair-short-codes", "فرصت‌های باز و برنده", "OPPORTUNITY_LIST_SQL",
         ["open", "won"], [1, 2, 5]),
    ]
    for label, question, route, planned_canonicals, codes in rows:
        boom: list[tuple] = []
        with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom)):
            result = _coverage_guard(
                question=question, route=route, name_param=None,
                statuses=codes, status_canonicals=planned_canonicals,
                session_id=f"p3v-g-{uuid.uuid4().hex[:8]}",
            )
        requested = sorted(
            extract_question_conditions(question, route=route).status
        )
        print(f"  info {label}: requested={requested} planned={planned_canonicals} "
              f"codes={codes} missing={(result.meta or {}).get('missing_conditions') if result else None} "
              f"sql={len(boom)}")
        check_true(f"{label} clarifies", result is not None and result.kind == "clarification",
                   result.kind if result else None)
        check(f"{label} query_executed", (result.meta or {}).get("query_executed"), False)
        check_true(f"{label} SQL=0", len(boom) == 0, f"calls={len(boom)}")
    # Row 11: exact open+won canonical/code plan passes the same wrapper.
    ok = _coverage_guard(
        question="فرصت‌های باز و برنده", route="OPPORTUNITY_LIST_SQL", name_param=None,
        statuses=[1, 2, 3, 5], status_canonicals=["open", "won"],
        session_id=f"p3v-g-{uuid.uuid4().hex[:8]}",
    )
    check("row11 exact plan passes", ok, None)


def test_phase3v_numeric_status_regression() -> None:
    """Phase 3V row 19: legacy numeric «وضعیت N» keeps working end to end."""
    print("P3V) numeric status regression")
    from app.services.question_router import QuestionRoute, get_question_router

    decision = get_question_router().classify("تعداد فرصت‌های وضعیت 3")
    check("numeric route", decision.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
    check("numeric codes", (decision.params or {}).get("statuses"), [3])
    check("numeric canonicals", (decision.params or {}).get("status_canonicals"), [])
    service = build_chat_service()
    with _stubbed_table_data() as calls:
        result = service.ask("تعداد فرصت‌های وضعیت 3", session_id=f"p3v-n-{uuid.uuid4().hex[:8]}")
    check("numeric executes", (result.meta or {}).get("query_executed"), True)
    check("numeric one fetch", len(calls["count_all"]), 1)
    check("numeric fetch codes", calls["count_all"][0]["statuses"], [3])


def _turn(service, runner: str, question: str, session_id: str):
    """One turn via ask or the real stream_ask: (kind, meta, answer)."""
    if runner == "ask":
        result = service.ask(question, session_id=session_id)
        return result.kind, result.meta or {}, result.answer or ""
    meta_event, answer, _events = _run_stream(service, question, session_id)
    return meta_event.get("kind"), meta_event.get("meta") or {}, answer


def test_phase3v_fresh_unsupported_opportunity() -> None:
    """Phase 3V/§10.1: fresh-session unsupported Opportunity phrases fail closed."""
    print("P3V) fresh unsupported opportunity")
    phrases = [
        "فرصت‌های جدید",
        "فرصت های جدید",
        "فرصتهای جدید",
        "فرصت‌های جدید ساتین",
        "فرصتهای جدید ساتین",
        "فرصت‌های جدید نیرو فراب",
        "فرصت‌های باز و جدید ساتین",
        "فرصت‌های برنده و جدید ساتین",
        "فرصت‌های برنده و لغو شده ساتین",
        "فرصت‌های برنده و لغوشده ساتین",
        "فرصت‌های باز و بازنده ساتین",
    ]
    service = build_chat_service()
    for question in phrases:
        sid = f"p3v-f-{uuid.uuid4().hex[:8]}"
        boom: list[tuple] = []
        with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom)):
            result = service.ask(question, session_id=sid)
        label = question[:26]
        check(f"clarify: {label}", result.kind, "clarification")
        check(f"qe false: {label}", (result.meta or {}).get("query_executed"), False)
        check_true(f"SQL=0: {label}", len(boom) == 0, f"calls={len(boom)}")
        check(f"no template: {label}", service._sessions.get_template(sid), None)
        check_true(f"no rows: {label}", not ((result.table or {}).get("rows") or []), "")
        answer = result.answer or ""
        check_true(f"no result claim: {label}",
                   "وجود دارد" not in answer and "مورد" not in answer, answer[:100])


def test_phase3v_lead_glued_cancelled() -> None:
    """Phase 3V/§10.2: Lead glued «لغوشده» unions to [1,7] (ask+stream)."""
    print("P3V) lead glued cancelled")
    for runner in ("ask", "stream"):
        for question in ("سرنخ‌های جدید و لغو شده", "سرنخ‌های جدید و لغوشده",
                         "سرنخهای جدید و لغوشده"):
            service = build_chat_service()
            sid = f"p3v-lg-{runner}-{uuid.uuid4().hex[:8]}"
            with _stubbed_table_data() as calls:
                kind, meta, answer = _turn(service, runner, question, sid)
            label = f"{runner} {question[:26]}"
            check(f"{label} route", meta.get("route"), "LEAD_LIST_SQL")
            check(f"{label} kind", kind, "incident_sql")
            check(f"{label} canonicals", meta.get("applied_statuses"), ["new", "cancelled"])
            check(f"{label} codes", meta.get("status_codes"), [1, 7])
            check(f"{label} one fetch", len(calls["lead_list_all"]), 1)
            check_true(f"{label} labels", "جدید و لغو شده" in answer, answer[:100])
            check_true(f"{label} template", bool(service._sessions.get_template(sid)), "")
    # The same wording under an Opportunity subject is NOT a Lead query.
    service = build_chat_service()
    sid = f"p3v-lg-opp-{uuid.uuid4().hex[:8]}"
    boom: list[tuple] = []
    with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom)):
        result = service.ask("فرصت‌های جدید و لغوشده", session_id=sid)
    check("opp لغوشده clarifies", result.kind, "clarification")
    check("opp لغوشده qe", (result.meta or {}).get("query_executed"), False)
    check_true("opp لغوشده SQL=0", len(boom) == 0, "")
    check("opp لغوشده no template", service._sessions.get_template(sid), None)


def test_phase3v_context_replacement() -> None:
    """Phase 3V/§10.4: a later successful request legitimately replaces context."""
    print("P3V) valid context replacement")
    import json as _json

    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"p3v-cr-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubbed_table_data() as calls:
            k1, m1, _a1 = _turn(service, runner, "فرصت‌های باز ساتین", sid)
        check(f"{runner} T1 executes", m1.get("query_executed"), True)
        tpl_t1 = _json.dumps(service._sessions.get_template(sid), ensure_ascii=False, sort_keys=True)
        boom: list[tuple] = []
        with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom)):
            k2, m2, _a2 = _turn(service, runner, "فرصت‌های باز و بازنده نیرو فراب", sid)
        check(f"{runner} T2 clarification", k2, "clarification")
        check(f"{runner} T2 qe false", m2.get("query_executed"), False)
        check_true(f"{runner} T2 SQL=0", len(boom) == 0, "")
        check(f"{runner} T2 template kept", _json.dumps(
            service._sessions.get_template(sid), ensure_ascii=False, sort_keys=True), tpl_t1)
        with _stubbed_table_data() as calls3:
            k3, m3, _a3 = _turn(service, runner, "فرصت‌های باز نیرو فراب", sid)
        check(f"{runner} T3 executes", m3.get("query_executed"), True)
        check(f"{runner} T3 niroo fetch", len(calls3["list_of"]), 1)
        check(f"{runner} T3 niroo name", calls3["list_of"][0]["name"], "نیرو فراب")
        with _stubbed_table_data() as calls4:
            k4, m4, a4 = _turn(service, runner, "برنده چطور؟", sid)
        check(f"{runner} T4 executes", m4.get("query_executed"), True)
        check(f"{runner} T4 won codes", m4.get("status_codes"), [3])
        check(f"{runner} T4 niroo fetch", len(calls4["count_of"]), 1)
        check(f"{runner} T4 inherits niroo", calls4["count_of"][0]["name"], "نیرو فراب")
        check_true(f"{runner} T4 no satin", "ساتین" not in a4, a4[:160])
        check_true(f"{runner} T4 no lost", "بازنده" not in a4, a4[:160])


def test_phase3v_unsupported_after_valid() -> None:
    """Phase 3V/§10.5: rejected complete question keeps context; explicit wins."""
    print("P3V) unsupported after valid context")
    import json as _json

    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"p3v-uav-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubbed_table_data():
            k1, m1, _a1 = _turn(service, runner, "فرصت‌های باز نیرو فراب", sid)
        check(f"{runner} T1 executes", m1.get("query_executed"), True)
        tpl_t1 = _json.dumps(service._sessions.get_template(sid), ensure_ascii=False, sort_keys=True)
        boom: list[tuple] = []
        with patch.object(SqlClient, "exec_readonly", side_effect=_boom_executor(boom)):
            k2, m2, a2 = _turn(service, runner, "فرصت‌های جدید ساتین", sid)
        check(f"{runner} T2 clarification", k2, "clarification")
        check(f"{runner} T2 qe false", m2.get("query_executed"), False)
        check_true(f"{runner} T2 SQL=0", len(boom) == 0, "")
        check(f"{runner} T2 template kept", _json.dumps(
            service._sessions.get_template(sid), ensure_ascii=False, sort_keys=True), tpl_t1)
        check_true(f"{runner} T2 not against satin", "ساتین" not in a2 or "جدید" in a2 or "شرطی" in a2,
                   a2[:120])
        with _stubbed_table_data() as calls3:
            k3, m3, a3 = _turn(service, runner, "برنده چطور؟", sid)
        check(f"{runner} T3 executes", m3.get("query_executed"), True)
        check(f"{runner} T3 inherits niroo", calls3["count_of"][0]["name"], "نیرو فراب")
        check(f"{runner} T3 won", m3.get("status_codes"), [3])
        with _stubbed_table_data():
            k4, m4, _a4 = _turn(service, runner, "فرصت‌های باز ساتین", sid)
        check(f"{runner} T4 executes", m4.get("query_executed"), True)
        tpl_t4 = _json.dumps(service._sessions.get_template(sid), ensure_ascii=False, sort_keys=True)
        check_true(f"{runner} T4 template changed", tpl_t4 != tpl_t1, "")
        check_true(f"{runner} T4 satin now", "ساتین" in tpl_t4, tpl_t4[:120])
        with _stubbed_table_data() as calls5:
            k5, m5, _a5 = _turn(service, runner, "برنده چطور؟", sid)
        check(f"{runner} T5 executes", m5.get("query_executed"), True)
        check(f"{runner} T5 inherits satin", calls5["count_of"][0]["name"], "ساتین")
        check(f"{runner} T5 won", m5.get("status_codes"), [3])


def test_phase3v_explicit_global() -> None:
    """Phase 3V/§10.7: explicit global scope never inherits a customer."""
    print("P3V) explicit global scope")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = f"p3v-eg-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubbed_table_data():
            _turn(service, runner, "فرصت‌های باز ساتین", sid)
        cases = [
            ("فرصت‌های متوقف در کل", "list_all", [2]),
            ("فرصت‌های معلق در مجموع", "list_all", [2]),
            ("تعداد فرصت‌های باز و برنده در کل", "count_all", [1, 2, 3, 5]),
        ]
        for question, bucket, codes in cases:
            with _stubbed_table_data() as calls:
                kind, meta, answer = _turn(service, runner, question, sid)
            label = f"{runner} {question[:26]}"
            check(f"{label} executes", meta.get("query_executed"), True)
            check(f"{label} one fetch", len(calls[bucket]), 1)
            check(f"{label} codes", meta.get("status_codes"), codes)
            check_true(f"{label} no satin", "ساتین" not in answer, answer[:120])
            check_true(f"{label} no niroo", "نیرو فراب" not in answer, answer[:120])


def test_phase3v_isolation_exact() -> None:
    """Phase 3V/§10.8: identical follow-ups resolve per-session context."""
    print("P3V) exact session isolation")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid1 = f"p3v-x1-{runner}-{uuid.uuid4().hex[:8]}"
        sid2 = f"p3v-x2-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubbed_table_data():
            _turn(service, runner, "فرصت‌های باز ساتین", sid1)
            _turn(service, runner, "فرصت‌های باز نیرو فراب", sid2)
        with _stubbed_table_data() as calls:
            k1, m1, _a1 = _turn(service, runner, "برنده چطور؟", sid1)
            k2, m2, _a2 = _turn(service, runner, "برنده چطور؟", sid2)
        check(f"{runner} sid1 executes", m1.get("query_executed"), True)
        check(f"{runner} sid2 executes", m2.get("query_executed"), True)
        check(f"{runner} sid1 satin", calls["count_of"][0]["name"], "ساتین")
        check(f"{runner} sid2 niroo", calls["count_of"][1]["name"], "نیرو فراب")
        check(f"{runner} sid1 won", m1.get("status_codes"), [3])
        check(f"{runner} sid2 won", m2.get("status_codes"), [3])


def test_phase3v_sql_exception_zero_row() -> None:
    """Phase 3V/§10.9: SQL exception commits nothing; zero-row success may commit."""
    print("P3V) SQL exception and zero-row")
    from app.services.incident_sql import IncidentSqlService as _S

    mapping = ("opportunity", "[dbo].[Opportunity]",
               {"customer": "CustomerId", "status": "StatusCode"})
    for runner in ("ask", "stream"):
        # Exception on a fresh session: no template created.
        service = build_chat_service()
        sid = f"p3v-se-{runner}-{uuid.uuid4().hex[:8]}"
        with patch.object(_S, "_mapping", lambda self, table=None: mapping), \
             patch.object(_S, "_execute", side_effect=RuntimeError("db down")):
            kind, meta, _ans = _turn(service, runner, "تعداد فرصت‌های باز و برنده", sid)
        check(f"{runner} exc unavailable", meta.get("query_executed"), False)
        check(f"{runner} exc no template", service._sessions.get_template(sid), None)
        # Exception after a valid template: previous template kept.
        service2 = build_chat_service()
        sid2 = f"p3v-se2-{runner}-{uuid.uuid4().hex[:8]}"
        import json as _json
        with _stubbed_table_data():
            _turn(service2, runner, "فرصت‌های باز ساتین", sid2)
        tpl_before = _json.dumps(service2._sessions.get_template(sid2), ensure_ascii=False, sort_keys=True)
        with patch.object(_S, "_mapping", lambda self, table=None: mapping), \
             patch.object(_S, "_execute", side_effect=RuntimeError("db down")):
            kind2, meta2, _ans2 = _turn(service2, runner, "تعداد فرصت‌های باز و برنده", sid2)
        check(f"{runner} exc2 qe false", meta2.get("query_executed"), False)
        check(f"{runner} exc2 template kept", _json.dumps(
            service2._sessions.get_template(sid2), ensure_ascii=False, sort_keys=True), tpl_before)
        # Valid zero-row execution commits its template.
        service3 = build_chat_service()
        sid3 = f"p3v-se3-{runner}-{uuid.uuid4().hex[:8]}"
        with _stubbed_table_data():
            kind3, meta3, _ans3 = _turn(service3, runner, "فرصت‌های باز و برنده در کل", sid3)
        check(f"{runner} zero-row executes", meta3.get("query_executed"), True)
        check_true(f"{runner} zero-row commits", service3._sessions.get_template(sid3) is not None, "")


def test_phase25_inherited_context_multi_status() -> None:
    """Phase 3 (was P2.5/3): inherited customer + multi-status now executes."""
    print("P3) inherited context multi-status executes")
    _r1, r2, calls = _two_turn_stubbed("فرصت‌های موقتا متوقف ساتین", "فرصت‌های باز و برنده")
    # Turn 1 (onhold Satin) + Turn 2 (union Satin) share the bucket.
    check("inherited list fetch", len(calls["list_of"]), 2)
    check("inherited satin", calls["list_of"][-1]["name"], "ساتین")
    _check_execution("inherited multi", r2, calls["list_of"][-1:], [1, 2, 3, 5])


def test_phase25_global_scope_multi_status() -> None:
    """Phase 3 (was P2.5/4): «در کل» executes globally, never inherits."""
    print("P3) global wording executes globally")
    from app.services.chat_service import _has_global_scope, fill_slots

    check_true("در کل is global", _has_global_scope("فرصت‌های باز و برنده در کل"))
    check_true("در مجموع is global", _has_global_scope("تعداد فرصت‌های برنده در مجموع"))
    check_true("مجموعاً is global", _has_global_scope("فرصت‌های باز و برنده مجموعاً"))
    check_true("به طور کلی is global", _has_global_scope("فرصت‌ها به طور کلی"))
    check_true("plain not global", not _has_global_scope("فرصت‌های باز ساتین"))
    check(
        "global blocks slot-fill",
        fill_slots({"route": "OPPORTUNITY_LIST_SQL", "raw_question": "فرصت‌های موقتا متوقف ساتین"},
                   "فرصت‌های باز و برنده در کل"),
        None,
    )
    check(
        "aggregate blocks slot-fill",
        fill_slots({"route": "OPPORTUNITY_LIST_SQL", "raw_question": "فرصت‌های موقتا متوقف ساتین"},
                   "تعداد فرصت‌های باز و برنده در مجموع"),
        None,
    )
    _r1, r2, calls = _two_turn_stubbed("فرصت‌های موقتا متوقف ساتین", "فرصت‌های باز و برنده در کل")
    check("global fetch", len(calls["list_all"]), 1)
    _check_execution("global multi", r2, calls["list_all"], [1, 2, 3, 5])


def test_phase25_aggregate_wording_multi_status() -> None:
    """Phase 3 (was P2.5/5): «در مجموع» executes globally, never inherits."""
    print("P3) aggregate wording executes globally")
    _r1, r2, calls = _two_turn_stubbed("فرصت‌های موقتا متوقف ساتین", "فرصت‌های باز و برنده در مجموع")
    check("aggregate fetch", len(calls["list_all"]), 1)
    check("aggregate codes", calls["list_all"][0]["statuses"], [1, 2, 3, 5])
    _check_execution("aggregate multi", r2, calls["list_all"], [1, 2, 3, 5])


def test_phase25_single_status_context_preserved() -> None:
    """Phase 3 (was P2.5/6): valid single-status follow-up keeps «ساتین».

    Stubbed data layer (no live SQL Server): Turn 2 inherits «ساتین» and
    executes a real count through the real guard/router/slot-fill path.
    Must NOT clarify.
    """
    print("P3) single-status context preserved")
    _r1, result, calls = _two_turn_stubbed("فرصت‌های موقتا متوقف ساتین", "تعداد فرصت‌های باز")
    meta = getattr(result, "meta", None) or {}
    check_true("not filter_coverage", meta.get("reason") != "filter_coverage", f"got {meta}")
    check_true("not clarification", getattr(result, "kind", None) != "clarification", f"got kind={result.kind}")
    check("inherits satin", calls["count_of"][0]["name"], "ساتین")
    check("open codes", calls["count_of"][0]["statuses"], [1, 2, 5])
    check_true("inherits satin answer", "ساتین" in (getattr(result, "answer", "") or ""))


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
    test_phase3_resolver_variants()
    test_phase3_numeric_planning()
    test_phase3_coverage_multi()
    test_phase3v_canonical_code_contract()
    test_phase3v_session_a_reject_then_valid()
    test_phase3v_session_b_valid_reject_followup()
    test_phase3v_session_isolation()
    test_phase3v_stream_parity()
    test_phase3v_stream_invalid_then_valid()
    test_phase3v_stream_valid_invalid_followup()
    test_phase3v_reported_phrases()
    test_phase3v_guard_level_mismatch()
    test_phase3v_numeric_status_regression()
    test_phase3v_fresh_unsupported_opportunity()
    test_phase3v_lead_glued_cancelled()
    test_phase3v_context_replacement()
    test_phase3v_unsupported_after_valid()
    test_phase3v_explicit_global()
    test_phase3v_isolation_exact()
    test_phase3v_sql_exception_zero_row()
    test_phase3_dropped_status_zero_sql()
    test_phase3_single_sql_call_deduped()
    test_phase3_direct_questions()
    test_phase3_same_session()
    test_phase3_explicit_entity_precedence()
    test_phase3_lead_multi()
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
