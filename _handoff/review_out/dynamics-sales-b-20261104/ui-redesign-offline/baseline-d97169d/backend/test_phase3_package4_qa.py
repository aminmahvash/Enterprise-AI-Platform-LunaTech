"""Phase 3 Package 4 QA (synthetic, offline, no pytest dependency).

Run from the repository root with the required interpreter:
    backend\\.venv\\Scripts\\python.exe backend\\test_phase3_package4_qa.py

Covers the four Package-4 acceptance checks: incident topic search, the
problem-extraction fast path, the general-knowledge route, and customer
structure never hijacking an incident list.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).parent))

from app.services.question_router import get_question_router, QuestionRoute
from test_golden import build_chat_service
import test_phase3_verify as V

FAILURES: list[str] = []


def check(label: str, actual: Any, expected: Any) -> None:
    if actual == expected:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def check_true(label: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {str(detail)[:240]}")
        FAILURES.append(label)


def test_topic_search_route():
    print("1) incident topic search")
    service = build_chat_service()
    question = "تیکت‌های مربوط به خطا را لیست کن"
    decision = get_question_router().classify(question, [])
    check("topic route", decision.route, QuestionRoute.INCIDENT_TOPIC_SEARCH_SQL)

    with V._stubs():
        res = service.ask(question, session_id="test_topic_1")
        check_true(
            "topic answer rendered",
            res is not None and (
                "هیچ تیکتی با موضوع یا حاوی کلمه" in res.answer
                or "تیکت‌های مرتبط با موضوع" in res.answer
            ),
            "None" if res is None else res.answer[:240],
        )


def test_problem_extraction_fast_path():
    print("2) problem extraction fast path")
    service = build_chat_service()

    service._sessions.append("test_session_1", "user", "تیکت اولی")
    service._sessions.commit_context("test_session_1", {
        "last_record": {
            "ticket": "T-C2",
            "title": "Title C two",
            "description": "Body C two",
        }
    }, 0)

    question = "مشکل تیکت اول چی بوده"
    decision = get_question_router().classify(question, [])
    check("problem route", decision.route, QuestionRoute.INCIDENT_FOLLOWUP_SQL)

    with V._stubs():
        from unittest.mock import patch
        with patch.object(service._incident_sql(), 'get_ticket_annotations',
                          return_value=(["یک یادداشت راهگشا"], {"annotation_count": 1})):
            res = service.ask(question, session_id="test_session_1")
            check_true(
                "problem answer rendered",
                res is not None and ("شرح مشکل" in res.answer or "جزئیات" in res.answer),
                "None" if res is None else res.answer[:240],
            )


def test_general_knowledge_route():
    print("3) general knowledge route")
    service = build_chat_service()
    question = "داینامیکس را به طور کامل توضیح بده"
    decision = get_question_router().classify(question, [])
    check("general route", decision.route, QuestionRoute.GENERAL)

    with V._stubs():
        res = service.ask(question, session_id="test_gen_1")
        check_true("answer produced", res is not None,
                   "None" if res is None else "")
        if res is not None:
            check_true("not a closed refusal", "پرس‌وجوی امن قابل پاسخ‌گویی نبود" not in res.answer,
                       res.answer[:240])
            check_true(
                "general answer content",
                any(w in res.answer for w in ("تخصصی", "دسترسی", "اطلاعات")),
                res.answer[:240],
            )


def test_no_interference_with_customer():
    print("4) customer structure does not hijack incident list")
    question = "تیکت‌های شرکت ساتین را لیست کن"
    decision = get_question_router().classify(question, [])
    check("customer route", decision.route, QuestionRoute.INCIDENT_CUSTOMER_SQL)


def run_all():
    test_topic_search_route()
    test_problem_extraction_fast_path()
    test_general_knowledge_route()
    test_no_interference_with_customer()

    print("\n==================================================")
    if FAILURES:
        print(f"FAILED ({len(FAILURES)} failures):")
        for f in FAILURES:
            print(f"  - {f}")
        sys.exit(1)
    else:
        print("ALL PACKAGE-4 QA CHECKS PASSED!")
        sys.exit(0)


if __name__ == "__main__":
    run_all()
