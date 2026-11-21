"""Fast unit checks for question routing and read-only SQL validation.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_routing_safety.py
"""

from __future__ import annotations

import sys
from datetime import date

sys.path.insert(0, "backend")

from app.services.question_router import QuestionRoute, get_question_router
from app.sql.safety import UnsafeSqlError, validate_select


ROUTE_CASES = (
    ("سلام", QuestionRoute.GENERAL),
    ("راهنمای ifd", QuestionRoute.DOCUMENT_RAG),
    ("CAS-12345-ABCDEF را پیدا کن", QuestionRoute.INCIDENT_TICKET_SQL),
    ("تعداد رکوردهای incident", QuestionRoute.INCIDENT_COUNT_SQL),
    ("آخرین تیکت را نشان بده", QuestionRoute.INCIDENT_LATEST_SQL),
    ("بیشترین تیکت کدام مشتری است", QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL),
    ("تعداد تیکت‌های سال 2025", QuestionRoute.INCIDENT_YEAR_COUNT_SQL),
    # Average per customer is a deterministic tool now (total / distinct
    # customers), not an LLM-generated query.
    ("میانگین تیکت هر مشتری", QuestionRoute.INCIDENT_AVG_CUSTOMER_SQL),
    ("آمار کل دیتابیس را بده", QuestionRoute.GLOBAL_SQL_ANALYTICS),
    ("وضعیت پروژه چیست؟", QuestionRoute.SQL_AGENT),
)

RELATIVE_DATE_CASES = (
    "این هفته چند تیکت ثبت شده است؟",
    "هفته جاری چند تیکت داشتیم؟",
    "هفته گذشته چند تیکت ثبت شد؟",
    "هفته قبل چند تیکت داشتیم؟",
    "این ماه چند تیکت ثبت شد؟",
    "ماه جاری چند تیکت داشتیم؟",
    "ماه گذشته چند تیکت ثبت شد؟",
    "ماه قبل چند تیکت داشتیم؟",
    "امروز چند تیکت ثبت شد؟",
    "دیروز چند تیکت ثبت شد؟",
    "۷ روز اخیر چند تیکت داشتیم؟",
)


def main() -> int:
    router = get_question_router()
    failures = 0
    for question, expected in ROUTE_CASES:
        actual = router.classify(question).route
        ok = actual is expected
        print(f"{'PASS' if ok else 'FAIL'} route expected={expected.value} actual={actual.value}")
        failures += not ok

    for question in RELATIVE_DATE_CASES:
        decision = router.classify(question, today=date(2026, 9, 2))
        ok = decision.route is QuestionRoute.INCIDENT_DATE_COUNT_SQL
        params_ok = bool(decision.params and decision.params.get("start_date") and decision.params.get("end_date"))
        print(
            f"{'PASS' if ok and params_ok else 'FAIL'} relative-date route={decision.route.value} "
            f"params={decision.params}"
        )
        failures += not (ok and params_ok)

    # Iranian week starts Saturday: Wed 2026-09-02 -> Sat 2026-08-29.
    this_week = router.classify("این هفته چند تیکت ثبت شده است؟", today=date(2026, 9, 2))
    assert this_week.params == {
        "start_date": "2026-08-29", "end_date": "2026-09-03", "date_kind": "this_week",
    }
    this_month = router.classify("این ماه چند تیکت ثبت شده است؟", today=date(2026, 9, 2))
    assert this_month.params == {
        "start_date": "2026-08-23", "end_date": "2026-09-03", "date_kind": "this_month",
    }

    for sql in ("SELECT COUNT(*) FROM [dbo].[incident]", "SELECT REPLACE('x', 'x', 'y') AS normalized", "WITH x AS (SELECT 1 AS n) SELECT n FROM x"):
        validate_select(sql)
        print("PASS allowed SQL")

    for sql in ("SELECT 1; SELECT 2", "DELETE FROM incident", "SELECT * INTO #x FROM incident", "EXEC sp_help"):
        try:
            validate_select(sql)
        except UnsafeSqlError:
            print("PASS blocked unsafe SQL")
        else:
            print("FAIL unsafe SQL was accepted")
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
