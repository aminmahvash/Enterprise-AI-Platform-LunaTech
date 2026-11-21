"""Batch 4.1 regression tests: the five coverage bugs.

Offline (no DB) except where a fake client is used:

  1. semantic-filter questions -> sql_agent (never raw top-customers 506)
  2. trailing interrogative/connective words stripped from entity candidates
  3. «شرکت‌هایی که ... ثبت کرده‌اند» -> distinct-company list, not count
  4. «آخرین تیکت X و جوابش چی بود؟» -> latest + thread (LATEST_THREAD)
  5. free text capped at ~300 chars + «…»

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_batch41.py
"""

from __future__ import annotations

import sys

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from app.services.question_router import QuestionRoute, get_question_router  # noqa: E402
from app.services.incident_sql import IncidentSqlService, normalize_customer_name  # noqa: E402
from app.services.company_360 import truncate_text  # noqa: E402
from app.sql_agent.validator import validate_and_bound  # noqa: E402


FAILURES: list[str] = []


def check(label: str, actual, expected) -> None:
    if actual == expected:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def route(q: str) -> QuestionRoute:
    return get_question_router().classify(q).route


def test_bug1_semantic_filter() -> None:
    """Semantic-filter questions must go to sql_agent, never top-customers/count."""
    print("Bug 1: semantic-filter -> sql_agent (no silent filter drop)")
    check("'بیشترین تیکت بی‌جواب'", route("کدام مشتری‌ها بیشترین تیکت بی‌جواب را دارند؟"), QuestionRoute.SQL_AGENT)
    check("'بیشترین یادداشت گذاشته'", route("چه کسی بیشترین یادداشت روی تیکت‌ها گذاشته؟"), QuestionRoute.SQL_AGENT)
    check("'بی‌پاسخ'", route("کدام مشتری بیشترین تیکت بی‌پاسخ را دارد؟"), QuestionRoute.SQL_AGENT)


def test_bug2_trailing_words() -> None:
    """Trailing interrogative/connective words stripped from candidates."""
    print("Bug 2: trailing question words stripped")
    check("'مدیران صنعت چطور؟'", IncidentSqlService.extract_entity_candidate("وضعیت مشتری مدیران صنعت چطور؟")[1], "مدیران صنعت")
    check("'خانه سرمایه و جوابش چی بود؟'", IncidentSqlService.extract_entity_candidate("آخرین تیکت خانه سرمایه و جوابش چی بود؟")[1], "خانه سرمایه")
    check("'نیرو فراب چطور؟' (regression)", IncidentSqlService.extract_entity_candidate("وضعیت مشتری نیرو فراب چطور؟")[1], "نیرو فراب")
    check("normalize_customer_name trailing", normalize_customer_name("مدیران صنعت چطور"), "مدیران صنعت")


def test_bug3_company_list() -> None:
    """«شرکت‌هایی که ... ثبت کرده‌اند» -> list, not count."""
    print("Bug 3: company list intent")
    check("'شرکت‌هایی که این ماه تیکت ثبت کرده‌اند'", route("شرکت‌هایی که این ماه تیکت ثبت کرده‌اند"), QuestionRoute.COMPANY_LIST_SQL)
    check("'شرکت هایی که این ماه ثبت شده'", route("شرکت هایی که این ماه تیکت ثبت شدن"), QuestionRoute.COMPANY_LIST_SQL)
    # regression: plain today list stays date-list
    check("'تیکت‌های امروز را لیست کن'", route("تیکت‌های امروز را لیست کن"), QuestionRoute.INCIDENT_DATE_LIST_SQL)


def test_bug4_latest_thread() -> None:
    """latest + thread combined."""
    print("Bug 4: latest + thread")
    check("'آخرین تیکت خانه سرمایه و جوابش چی بود؟'", route("آخرین تیکت خانه سرمایه و جوابش چی بود؟"), QuestionRoute.LATEST_THREAD)
    # regression: latest entity without thread wording stays latest-entity
    check("'آخرین تیکت خانه سرمایه چیست؟'", route("آخرین تیکت خانه سرمایه چیست؟"), QuestionRoute.INCIDENT_LATEST_ENTITY_SQL)


def test_bug5_text_cap() -> None:
    """Free text capped ~300 chars + ellipsis."""
    print("Bug 5: free text cap")
    short = truncate_text("کوتاه")
    check("short unchanged", short, "کوتاه")
    long = truncate_text("ا" * 500)
    check("long capped", len(long), 301)
    check("long ends with ellipsis", long.endswith("…"), True)


def test_validator_semantic_sql() -> None:
    """The two few-shot SQL shapes must pass the fail-closed validator."""
    print("validator accepts semantic-filter SQL")
    bi_javab = (
        "SELECT TOP 10 i.CustomerIdName, COUNT(*) AS cnt FROM incident i "
        "WHERE NOT EXISTS (SELECT 1 FROM annotation a WHERE a.ObjectId = i.IncidentId AND a.ObjectTypeCode = 112) "
        "AND NOT EXISTS (SELECT 1 FROM activitypointer ap WHERE ap.RegardingObjectId = i.IncidentId AND ap.RegardingObjectTypeCode = 112 AND ap.ActivityTypeCode IN (10011,4202,4206)) "
        "GROUP BY i.CustomerIdName ORDER BY cnt DESC"
    )
    yaddasht = (
        "SELECT TOP 10 i.OwnerIdName AS owner, COUNT(*) AS cnt FROM annotation a "
        "JOIN incident i ON a.ObjectId = i.IncidentId WHERE a.ObjectTypeCode = 112 "
        "GROUP BY i.OwnerIdName ORDER BY cnt DESC"
    )
    ok1 = True
    ok2 = True
    try:
        validate_and_bound(bi_javab)
    except Exception as exc:  # noqa: BLE001
        ok1 = False
        print("     bi-javab rejected:", exc)
    try:
        validate_and_bound(yaddasht)
    except Exception as exc:  # noqa: BLE001
        ok2 = False
        print("     yaddasht rejected:", exc)
    check("NOT EXISTS bi-javab accepted", ok1, True)
    check("annotation author group-by accepted", ok2, True)


def test_regressions() -> None:
    print("regressions")
    check("'وضعیت مشتری نیرو فراب چطور؟'", route("وضعیت مشتری نیرو فراب چطور؟"), QuestionRoute.COMPANY_360)
    check("'چند تیکت نیرو فراب دارد؟'", route("چند تیکت نیرو فراب دارد؟"), QuestionRoute.INCIDENT_OWNER_SQL)
    check("'اطلاعات شرکت پارس فریم'", route("اطلاعات شرکت پارس فریم"), QuestionRoute.COMPANY_360)


def main() -> int:
    test_bug1_semantic_filter()
    test_bug2_trailing_words()
    test_bug3_company_list()
    test_bug4_latest_thread()
    test_bug5_text_cap()
    test_validator_semantic_sql()
    test_regressions()
    if FAILURES:
        print(f"RESULT: {len(FAILURES)} failure(s)")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("RESULT: ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
