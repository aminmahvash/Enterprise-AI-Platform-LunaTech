"""Cross-customer ordinal contract (local integration, NO real SQL/CRM/Ollama).

Contract under test (no guessing):
  An ordinal reference resolves ONLY from a valid server-side snapshot of a
  displayed result, in a compatible context (domain + customer scope +
  effective filters), with 1 <= n <= len. Otherwise clarification.

Red-first: turn 1 commits customer-A's 2-item set; turn 2 switches to
customer B without replacing the set; turn 3's explicit ordinal must
clarify, never bind A's stale set.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_cross_customer_ordinal.py

Bounded waits only; no network; runtime settings untouched.
"""

from __future__ import annotations

import sys
import uuid

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from test_golden import build_chat_service  # noqa: E402
import test_phase3_verify as V  # noqa: E402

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
        print(f"  FAIL {label} {str(detail)[:260]}")
        FAILURES.append(label)


def test_ticket_stale_cross_customer_ordinal():
    print("X1 ticket: A-list, B-turn, ordinal must clarify (never A's record)")
    service = build_chat_service()
    sid = str(uuid.uuid4())
    with V._stubs():
        r1 = service.ask("دو تیکت آخر آلفا", session_id=sid, request_id="x1-1")
        check("X1 T1 list ok", r1.kind, "incident_sql")
        ctx1 = service._sessions.get_conversation_context(sid) or {}
        check_true("X1 T1 set has 2 tickets",
                   len(((ctx1.get("last_result_set") or {}).get("tickets") or [])) == 2,
                   ctx1.get("last_result_set"))
        r2 = service.ask("چند تیکت بتا هست؟", session_id=sid, request_id="x1-2")
        check("X1 T2 beta count ok", r2.kind, "incident_sql")
        ctx2 = service._sessions.get_conversation_context(sid) or {}
        check_true("X1 T2 set untouched (still v1)",
                   (ctx2.get("last_result_set") or {}).get("version") == 1,
                   ctx2.get("last_result_set"))
        r3 = service.ask("تیکت دوم", session_id=sid, request_id="x1-3")
        check("X1 T3 clarifies (no stale bind)", r3.kind, "clarification")
        check_true("X1 T3 answer binds no Alpha record",
                   "T-A1" not in (r3.answer or "") and "T-A2" not in (r3.answer or ""),
                   (r3.answer or "")[:160])


def test_opp_stale_cross_customer_ordinal():
    print("X2 opportunity: A-list(2), B-count, ordinal must clarify")
    service = build_chat_service()
    sid = str(uuid.uuid4())
    with V._stubs():
        r1 = service.ask("فرصت‌های آلفا", session_id=sid, request_id="x2-1")
        check("X2 T1 list ok", r1.kind, "incident_sql")
        ctx1 = service._sessions.get_conversation_context(sid) or {}
        check_true("X2 T1 set has 2 ids",
                   len(((ctx1.get("opp_last_set") or {}).get("ids") or [])) == 2,
                   ctx1.get("opp_last_set"))
        check("X2 T1 set customer alpha",
              (ctx1.get("opp_last_set") or {}).get("customer"), "آلفا")
        r2 = service.ask("دومین فرصت بتا", session_id=sid, request_id="x2-2")
        check("X2 T2 beta count ok", r2.kind, "incident_sql")
        ctx2 = service._sessions.get_conversation_context(sid) or {}
        check_true("X2 T2 opp set untouched (still v1)",
                   (ctx2.get("opp_last_set") or {}).get("version") == 1,
                   ctx2.get("opp_last_set"))
        r3 = service.ask("فرصت دوم", session_id=sid, request_id="x2-3")
        check("X2 T3 clarifies (no stale bind)", r3.kind, "clarification")
        check_true("X2 T3 answer not about Alpha record",
                   "Alpha opp two" not in (r3.answer or ""),
                   (r3.answer or "")[:160])


def main() -> int:
    test_ticket_stale_cross_customer_ordinal()
    test_opp_stale_cross_customer_ordinal()
    print(f"\nXORD: {len(FAILURES)} failures: {FAILURES}")
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    raise SystemExit(main())
