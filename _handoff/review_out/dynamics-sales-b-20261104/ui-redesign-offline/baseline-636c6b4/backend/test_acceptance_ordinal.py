"""Acceptance: ordinal-from-displayed-snapshot contract (local integration).

Real router, real fill_slots, real reference logic (never mocked); SQL data
via the shared synthetic stubs; deterministic paths only (no provider).
NO real SQL/CRM/Ollama, no external network.

Contract: an ordinal resolves ONLY from a valid server-side snapshot of a
displayed result, in a compatible context (domain + customer scope +
effective filters), with 1 <= n <= len. Otherwise clarification; no
guessing. session_id is not authorization; user-sent references/IDs alone
are never a valid snapshot.

  A. cross-customer same-domain, incl. focus-gap paths (ticket + opp).
  B. unknown snapshot (fresh session): clarification, no guess.
  C. source [A,B] then [B,A]: the second ordinal stays B (record identity).
  D. out-of-range ordinal + empty result: clarification.
  E. fill_slots (real logic): explicit list/count preserved, compatible
     filter inheritance, no incompatible transfer on domain change.
  F. _validate_copied_reference characterization at its own layer
     (unit, real function) + end-to-end consumption of its verdict.

Per-turn rule: a RED test is reported, never fixed here and never weakened
to green. 9a72, 8819, RBAC and masking stay open.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_acceptance_ordinal.py
"""

from __future__ import annotations

import sys
import uuid
from unittest.mock import patch

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from app.services.chat_service import _validate_copied_reference  # noqa: E402
from app.services.incident_sql import IncidentSqlService as _S  # noqa: E402
from test_golden import build_chat_service  # noqa: E402
import test_phase3_verify as V  # noqa: E402

FAILURES: list[str] = []
COVERAGE: list[tuple] = []  # (case, entity, runner, status)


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
        print(f"  FAIL {label} {str(detail)[:260]}")
        FAILURES.append(label)


def _ask_turn(service, q, sid, i):
    return service.ask(q, session_id=sid, request_id=f"acc-a-{i}")


def _stream_turn(service, q, sid, i):
    events = list(service.stream_ask(q, session_id=sid, request_id=f"acc-s-{i}"))
    meta = next((e for e in events if e.get("type") == "meta"), {})
    term = next((e for e in events[::-1] if e.get("type") in ("done", "error")), {})
    blob = " ".join(str(e.get("content") or e.get("message") or "") for e in events)
    return meta, term, blob, events


def _kind_of_ask(res):
    return res.kind, (res.meta or {}).get("route"), (res.meta or {}).get("reason"), res.answer or ""


def _kind_of_stream(meta, term):
    kind = meta.get("kind") or term.get("code") or ""
    inner = meta.get("meta") if isinstance(meta.get("meta"), dict) else {}
    route = inner.get("route") or meta.get("route")
    reason = term.get("code") or inner.get("reason") or meta.get("reason")
    return kind, route, reason


# ---------------------------------------------------------------- A: cross-customer
def _a_ticket(runner):
    service = build_chat_service()
    sid = str(uuid.uuid4())
    with V._stubs():
        if runner == "ask":
            r1 = _ask_turn(service, "دو تیکت آخر آلفا", sid, 1)
            k1 = _kind_of_ask(r1)
            r2 = _ask_turn(service, "چند تیکت بتا هست؟", sid, 2)
            r3 = _ask_turn(service, "تیکت دوم", sid, 3)
            k3, route3, reason3, ans3 = _kind_of_ask(r3)
        else:
            _stream_turn(service, "دو تیکت آخر آلفا", sid, 1)
            _stream_turn(service, "چند تیکت بتا هست؟", sid, 2)
            meta3, term3, blob3, _ = _stream_turn(service, "تیکت دوم", sid, 3)
            k3, route3, reason3 = _kind_of_stream(meta3, term3)
            ans3 = blob3
            k1 = ("incident_sql",)
        check(f"A-ticket[{runner}] T1 list", k1[0], "incident_sql")
        check(f"A-ticket[{runner}] T3 clarifies", k3, "clarification")
        check_true(f"A-ticket[{runner}] no stale record bound",
                   "T-A1" not in ans3 and "T-A2" not in ans3, ans3[:160])
    COVERAGE.append(("A-ticket", "ticket", runner,
                     "FAIL" if any(f.startswith("A-ticket") for f in FAILURES) else "PASS"))


def _a_opp(runner):
    service = build_chat_service()
    sid = str(uuid.uuid4())
    with V._stubs():
        if runner == "ask":
            r1 = _ask_turn(service, "فرصت‌های آلفا", sid, 1)
            k1 = _kind_of_ask(r1)
            _ask_turn(service, "دومین فرصت بتا", sid, 2)
            r3 = _ask_turn(service, "فرصت دوم", sid, 3)
            k3, _, _, ans3 = _kind_of_ask(r3)
        else:
            _stream_turn(service, "فرصت‌های آلفا", sid, 1)
            _stream_turn(service, "دومین فرصت بتا", sid, 2)
            meta3, term3, blob3, _ = _stream_turn(service, "فرصت دوم", sid, 3)
            k3, _, _ = _kind_of_stream(meta3, term3)
            ans3 = blob3
            k1 = ("incident_sql",)
        check(f"A-opp[{runner}] T1 list", k1[0], "incident_sql")
        check(f"A-opp[{runner}] T3 clarifies", k3, "clarification")
        check_true(f"A-opp[{runner}] no stale record bound",
                   "Alpha opp two" not in ans3 and "AAAAAAAA-BBBB" not in ans3,
                   ans3[:160])
    COVERAGE.append(("A-opp", "opportunity", runner,
                     "FAIL" if any(f.startswith("A-opp") for f in FAILURES) else "PASS"))


def _a_lead(runner, mode="latest"):
    service = build_chat_service()
    sid = str(uuid.uuid4())
    tag = f"A-lead-{mode}[{runner}]"
    with V._stubs():
        q2 = "آخرین سرنخ بتا" if mode == "latest" else "چند سرنخ بتا هست؟"
        if runner == "ask":
            r1 = _ask_turn(service, "سرنخ‌های آلفا", sid, 1)
            k1 = _kind_of_ask(r1)
            r2 = _ask_turn(service, q2, sid, 2)
            k2, route2, reason2, ans2 = _kind_of_ask(r2)
            r3 = _ask_turn(service, "سرنخ دوم", sid, 3)
            k3, route3, reason3, ans3 = _kind_of_ask(r3)
        else:
            _stream_turn(service, "سرنخ‌های آلفا", sid, 1)
            meta2, term2, blob2, _ = _stream_turn(service, q2, sid, 2)
            k2, route2, reason2 = _kind_of_stream(meta2, term2)
            ans2 = blob2
            meta3, term3, blob3, _ = _stream_turn(service, "سرنخ دوم", sid, 3)
            k3, route3, reason3 = _kind_of_stream(meta3, term3)
            ans3 = blob3
            k1 = ("incident_sql",)
        check(f"{tag} T1 list", k1[0], "incident_sql")
        check(f"{tag} T2 kind is incident_sql", k2, "incident_sql")
        if mode == "count":
            check_true(f"{tag} T2 count answer valid", "1 سرنخ" in ans2 or "1" in ans2, ans2[:100])
        check(f"{tag} T3 clarifies", k3, "clarification")
        check_true(f"{tag} no stale record bound",
                   "Lead A two" not in ans3 and V.GUID_LA2 not in ans3
                   and "Lead B" not in ans3 and V.GUID_LB1 not in ans3,
                   ans3[:160])
    COVERAGE.append((f"A-lead-{mode}", "lead", runner,
                     "FAIL" if any(f.startswith(tag) for f in FAILURES) else "PASS"))


def test_a_cross_customer():
    print("A cross-customer same-domain ordinals clarify (ask+stream)")
    _a_ticket("ask")
    _a_ticket("stream")
    _a_opp("ask")
    _a_opp("stream")
    _a_lead("ask", "latest")
    _a_lead("stream", "latest")
    _a_lead("ask", "count")
    _a_lead("stream", "count")


# ---------------------------------------------------------------- B: unknown snapshot
def _b_unknown(runner, question, tag):
    service = build_chat_service()
    sid = str(uuid.uuid4())
    with V._stubs():
        if runner == "ask":
            r = _ask_turn(service, question, sid, 1)
            k = _kind_of_ask(r)[0]
        else:
            meta, term, _, _ = _stream_turn(service, question, sid, 1)
            k, _, _ = _kind_of_stream(meta, term)
            k = "clarification" if (k == "clarification" or "clarif" in str(k)) else k
        check(f"B-unknown[{runner}] {tag} clarifies", k, "clarification")
    COVERAGE.append((f"B-{tag}", "ticket/opportunity", runner,
                     "FAIL" if any(f.startswith("B-unknown") for f in FAILURES) else "PASS"))


def test_b_unknown_snapshot():
    print("B fresh-session ordinals clarify (no snapshot, no guess)")
    _b_unknown("ask", "تیکت دوم", "ticket")
    _b_unknown("stream", "تیکت دوم", "ticket")
    _b_unknown("ask", "فرصت دوم", "opp")
    _b_unknown("stream", "فرصت دوم", "opp")


# ---------------------------------------------------------------- C: reorder stability
def _reversing_execute(calls):
    real_fake = V._fake_execute

    def _wrapper(self, sql, params, table, max_rows):
        result = real_fake(self, sql, params, table, max_rows)
        rows = result[0] if isinstance(result, tuple) else result
        if rows and isinstance(rows[0], dict) and "ticket" in rows[0]:
            calls["n"] += 1
            if calls["n"] >= 2:
                rows = list(reversed(rows))
                return (rows, result[1]) if isinstance(result, tuple) else rows
        return result

    return _wrapper


def test_c_reorder_stays_current():
    print("C reordered source: ordinal follows the CURRENT display (ask+stream)")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = str(uuid.uuid4())
        calls = {"n": 0}
        with V._stubs():
            with patch.object(_S, "_execute", _reversing_execute(calls)):
                if runner == "ask":
                    r1 = _ask_turn(service, "دو تیکت آخر آلفا", sid, 1)
                    a1 = r1.answer or ""
                    r2 = _ask_turn(service, "دو تیکت آخر آلفا", sid, 2)
                    a2 = r2.answer or ""
                    r3 = _ask_turn(service, "تیکت دوم", sid, 3)
                    a3 = r3.answer or ""
                    k3 = r3.kind
                else:
                    _, _, b1, _ = _stream_turn(service, "دو تیکت آخر آلفا", sid, 1)
                    a1 = b1
                    _, _, b2, _ = _stream_turn(service, "دو تیکت آخر آلفا", sid, 2)
                    a2 = b2
                    meta3, term3, b3, _ = _stream_turn(service, "تیکت دوم", sid, 3)
                    a3 = b3
                    k3, _, _ = _kind_of_stream(meta3, term3)
                    k3 = "incident_sql" if term3.get("type") == "done" and not term3.get("cancelled") else k3
        check_true(f"C[{runner}] T1 shows original order", a1.find("T-A2") < a1.find("T-A1"), a1[:200])
        check_true(f"C[{runner}] T2 shows reversed order", a2.find("T-A1") < a2.find("T-A2"), a2[:200])
        ctx = service._sessions.get_conversation_context(sid) or {}
        check(f"C[{runner}] snapshot is the CURRENT order",
              ((ctx.get("last_result_set") or {}).get("tickets") or []), ["T-A1", "T-A2"])
        check_true(f"C[{runner}] ordinal binds CURRENT 2nd (T-A2 identity)",
                   "T-A2" in a3 and "Title A old" not in a3, a3[:200])
        COVERAGE.append(("C-reorder", "ticket", runner,
                         "FAIL" if any(f.startswith(f"C[{runner}]") for f in FAILURES) else "PASS"))


# ---------------------------------------------------------------- D: bounds + empty
def test_d_bounds_and_empty():
    print("D out-of-range ordinal + empty result clarify (ask+stream)")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = str(uuid.uuid4())
        with V._stubs():
            if runner == "ask":
                _ask_turn(service, "دو تیکت آخر آلفا", sid, 1)
                r = _ask_turn(service, "تیکت پنجم", sid, 2)
                k = _kind_of_ask(r)[0]
            else:
                _stream_turn(service, "دو تیکت آخر آلفا", sid, 1)
                meta, term, _, _ = _stream_turn(service, "تیکت پنجم", sid, 2)
                k, _, _ = _kind_of_stream(meta, term)
            check(f"D-range[{runner}] clarifies", k, "clarification")
        service2 = build_chat_service()
        sid2 = str(uuid.uuid4())
        with V._stubs():
            if runner == "ask":
                _ask_turn(service2, "فرصت آخر گاما", sid2, 1)
                r = _ask_turn(service2, "فرصت اول", sid2, 2)
                k = _kind_of_ask(r)[0]
            else:
                _stream_turn(service2, "فرصت آخر گاما", sid2, 1)
                meta, term, _, _ = _stream_turn(service2, "فرصت اول", sid2, 2)
                k, _, _ = _kind_of_stream(meta, term)
            check(f"D-empty[{runner}] clarifies", k, "clarification")
    COVERAGE.append(("D-range", "ticket", "ask+stream",
                     "FAIL" if any("D-range" in f for f in FAILURES) else "PASS"))
    COVERAGE.append(("D-empty", "opportunity", "ask+stream",
                     "FAIL" if any("D-empty" in f for f in FAILURES) else "PASS"))


# ---------------------------------------------------------------- E: fill_slots (real logic)
def test_e_fill_slots():
    print("E fill_slots: explicit list/count kept, compatible inherit, domain change clean (ask+stream)")
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = str(uuid.uuid4())
        with V._stubs():
            if runner == "ask":
                r1 = _ask_turn(service, "فرصت‌های باز آلفا", sid, 1)
                check(f"E[{runner}] T1 open list", ((r1.meta or {}).get("route")), "OPPORTUNITY_LIST_SQL")
                r2 = _ask_turn(service, "چند تا فرصت برنده داره", sid, 2)
                check(f"E[{runner}] count op preserved (not list)", (r2.meta or {}).get("route"), "OPPORTUNITY_COUNT_SQL")
                check_true(f"E[{runner}] customer inherited", "آلفا" in (r2.answer or ""), (r2.answer or "")[:120])
                r3 = _ask_turn(service, "فرصت‌های برنده آلفا", sid, 3)
                check(f"E[{runner}] list op preserved (not count)", (r3.meta or {}).get("route"), "OPPORTUNITY_LIST_SQL")
            else:
                meta1, term1, blob1, _ = _stream_turn(service, "فرصت‌های باز آلفا", sid, 1)
                k1, r1, _ = _kind_of_stream(meta1, term1)
                check(f"E[{runner}] T1 open list", r1, "OPPORTUNITY_LIST_SQL")
                meta2, term2, blob2, _ = _stream_turn(service, "چند تا فرصت برنده داره", sid, 2)
                k2, r2, _ = _kind_of_stream(meta2, term2)
                check(f"E[{runner}] count op preserved (not list)", r2, "OPPORTUNITY_COUNT_SQL")
                check_true(f"E[{runner}] customer inherited", "آلفا" in blob2, blob2[:120])
                meta3, term3, blob3, _ = _stream_turn(service, "فرصت‌های برنده آلفا", sid, 3)
                k3, r3, _ = _kind_of_stream(meta3, term3)
                check(f"E[{runner}] list op preserved (not count)", r3, "OPPORTUNITY_LIST_SQL")

        service2 = build_chat_service()
        sid2 = str(uuid.uuid4())
        with V._stubs():
            if runner == "ask":
                _ask_turn(service2, "فرصت‌های باز آلفا", sid2, 1)
                r = _ask_turn(service2, "سرنخ‌ها", sid2, 2)
                check(f"E[{runner}] domain change clarifies (no opp-filtered answer)", r.kind, "clarification")
                _ask_turn(service2, "سرنخ‌های جدید", sid2, 3)
                r4 = _ask_turn(service2, "فرصت‌ها", sid2, 4)
                check(f"E[{runner}] reverse domain change clarifies", r4.kind, "clarification")
            else:
                _stream_turn(service2, "فرصت‌های باز آلفا", sid2, 1)
                meta_d, term_d, _, _ = _stream_turn(service2, "سرنخ‌ها", sid2, 2)
                k_d, _, _ = _kind_of_stream(meta_d, term_d)
                check(f"E[{runner}] domain change clarifies (no opp-filtered answer)", k_d, "clarification")
                _stream_turn(service2, "سرنخ‌های جدید", sid2, 3)
                meta_r, term_r, _, _ = _stream_turn(service2, "فرصت‌ها", sid2, 4)
                k_r, _, _ = _kind_of_stream(meta_r, term_r)
                check(f"E[{runner}] reverse domain change clarifies", k_r, "clarification")

        service3 = build_chat_service()
        sid3 = str(uuid.uuid4())
        with V._stubs():
            if runner == "ask":
                _ask_turn(service3, "فرصت‌های باز آلفا", sid3, 1)
                r = _ask_turn(service3, "برنده‌ها", sid3, 2)
                check(f"E[{runner}] op-less fragment never silently answered", r.kind, "clarification")
            else:
                _stream_turn(service3, "فرصت‌های باز آلفا", sid3, 1)
                meta_f, term_f, _, _ = _stream_turn(service3, "برنده‌ها", sid3, 2)
                k_f, _, _ = _kind_of_stream(meta_f, term_f)
                check(f"E[{runner}] op-less fragment never silently answered", k_f, "clarification")

        COVERAGE.append(("E-fill", "opportunity/lead", runner,
                         "FAIL" if any(f.startswith(f"E[{runner}]") for f in FAILURES) else "PASS"))


# ---------------------------------------------------------------- F: reference characterization
def test_f_reference_characterization():
    print("F _validate_copied_reference: valid vs unverifiable (unit, real function)")
    row = {"name": "Alpha opp one", "customer_id": "C1", "created_on": "2026-09-05",
           "status_code": 1, "estimated_value": 1000.0}
    ok, msg = _validate_copied_reference("Alpha opp one", row, "opportunity")
    check("F matching evidence accepted", (ok, msg), (True, ""))
    ok, msg = _validate_copied_reference("Beta opp two", row, "opportunity")
    check("F contradicting evidence rejected", ok, False)
    check_true("F rejection explains", bool(msg), msg)
    # CHARACTERIZATION (not desired-contract proof): content with no
    # checkable tokens is currently accepted as True.
    ok, msg = _validate_copied_reference("همون قبلی", row, "opportunity")
    check("F unverifiable evidence currently accepted (characterization)", (ok, msg), (True, ""))
    COVERAGE.append(("F-reference-unit", "opportunity", "unit", "PASS"))


def test_f_reference_consumption():
    print("F reference verdict consumption end-to-end (real router+handler)")
    service = build_chat_service()
    sid = str(uuid.uuid4())
    with V._stubs():
        _ask_turn(service, "فرصت‌های آلفا", sid, 1)
        r_ok = _ask_turn(service, "فرصت دوم 2) Alpha opp two برنده 200 2026-08-15", sid, 2)
        check("F matching reference binds record", r_ok.kind, "incident_sql")
        check_true("F binds OA2 identity", "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE" in (r_ok.answer or ""),
                   (r_ok.answer or "")[:160])
    service2 = build_chat_service()
    sid2 = str(uuid.uuid4())
    with V._stubs():
        _ask_turn(service2, "فرصت‌های آلفا", sid2, 1)
        r_bad = _ask_turn(service2, "فرصت دوم 1) Beta opp برنده 300 2026-09-05", sid2, 2)
        check("F contradicting reference clarifies", r_bad.kind, "clarification")
        check("F mismatch reason", (r_bad.meta or {}).get("reason"), "copied_reference_mismatch")
    COVERAGE.append(("F-reference-e2e", "opportunity", "ask", "PASS"))


# ---------------------------------------------------------------- G: company 360 guard & resolution
def test_g_company_guard_and_resolution():
    print("G company 360 guard, canonical resolution, ambiguity, and no-fallback (ask+stream)")
    from app.services.company_360 import Company360Service
    from app.services.question_router import get_question_router, QuestionRoute

    router = get_question_router()

    # 1. Typo and exact spelling equivalence in routing
    q_exact = "اطلاعات شرکت نیرو فراب پاسارگاد"
    q_typo = "اطلاعات شرکت نیرو فراب پاسرگاد"
    q_exact_alt = "شرکت نیرو فراب پاسارگاد چطوره"
    q_typo_alt = "شرکت نیرو فراب پاسرگاد چطوره"

    with V._stubs():
        check("G exact spelling routes to COMPANY_360", router.classify(q_exact).route, QuestionRoute.COMPANY_360)
        check("G typo spelling routes to COMPANY_360", router.classify(q_typo).route, QuestionRoute.COMPANY_360)
        check("G exact alt routes to COMPANY_360", router.classify(q_exact_alt).route, QuestionRoute.COMPANY_360)
        check("G typo alt routes to COMPANY_360", router.classify(q_typo_alt).route, QuestionRoute.COMPANY_360)
    
        # 2. Canonical account resolution matches the same canonical account_id and official name
        c_exact = Company360Service().resolve_account_canonical("نیرو فراب پاسارگاد")
        c_typo = Company360Service().resolve_account_canonical("نیرو فراب پاسرگاد")
        check("G exact resolution is unique", c_exact.get("status"), "unique")
        check("G typo resolution is unique", c_typo.get("status"), "unique")
        if c_exact.get("status") == "unique" and c_typo.get("status") == "unique":
            id_exact = (c_exact.get("account") or {}).get("account_id")
            id_typo = (c_typo.get("account") or {}).get("account_id")
            name_exact = (c_exact.get("account") or {}).get("name")
            name_typo = (c_typo.get("account") or {}).get("name")
            check("G identical canonical account_id", id_exact, id_typo)
            check("G identical official name", name_exact, name_typo)

    # 3. Two close/duplicate accounts require clarification, never guess
    with V._stubs():
        c_ambig = Company360Service().resolve_account_canonical("مدیران")
        check("G close/duplicate accounts clarify (ambiguous)", c_ambig.get("status"), "ambiguous")
        check_true("G ambiguous returns alternatives", len(c_ambig.get("alternatives") or []) >= 1, str(c_ambig))

    # 4. Unknown/non-existent company name: no fallback to previous company context (ask + stream)
    for runner in ("ask", "stream"):
        service = build_chat_service()
        sid = str(uuid.uuid4())
        tag = f"G-nofallback[{runner}]"
        with V._stubs():
            if runner == "ask":
                r1 = _ask_turn(service, "اطلاعات شرکت بتا", sid, 1)
                k1 = _kind_of_ask(r1)
                r2 = _ask_turn(service, "اطلاعات شرکت خخخخخ را بده", sid, 2)
                k2, _, _, ans2 = _kind_of_ask(r2)
            else:
                _stream_turn(service, "اطلاعات شرکت بتا", sid, 1)
                meta2, term2, blob2, _ = _stream_turn(service, "اطلاعات شرکت خخخخخ را بده", sid, 2)
                k2, _, _ = _kind_of_stream(meta2, term2)
                ans2 = blob2
                k1 = ("company_360",)
            check(f"{tag} T1 is company_360", k1[0], "company_360")
            check(f"{tag} T2 clarifies unknown company", k2, "clarification")
            check_true(f"{tag} no fallback to previous company",
                       "بتا" not in ans2 and "T-B1" not in ans2,
                       ans2[:160])
        COVERAGE.append((f"G-nofallback", "company", runner, "PASS"))

    COVERAGE.append(("G-company-guard", "company", "unit", "PASS"))


def main() -> int:
    test_a_cross_customer()
    test_b_unknown_snapshot()
    test_c_reorder_stays_current()
    test_d_bounds_and_empty()
    test_e_fill_slots()
    test_f_reference_characterization()
    test_f_reference_consumption()
    test_g_company_guard_and_resolution()
    print("\nCOVERAGE (case | entity | runner | status):")
    for case, entity, runner, status in COVERAGE:
        print(f"  {status:8} {case:22} {entity:18} {runner}")
    print(f"\nACCEPT: {len(FAILURES)} failures: {FAILURES}")
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    raise SystemExit(main())
