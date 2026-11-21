"""Test harness for the Global SQL Analytics feature (no streaming).

Read-only. Exercises the question router for all 7 canonical cases and then
runs the full SQL-analytics pipeline for the GLOBAL cases against the real
SQL Server. Run from the project root:

    backend\\.venv\\Scripts\\python.exe backend\\test_global_sql.py
"""

from __future__ import annotations

import logging
import sys
import time

sys.path.insert(0, "backend")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

from app.core.logging_setup import setup_logging

setup_logging()
# Print generated SQL (debug-level) for the acceptance report.
logging.getLogger("app.services.sql_analytics").setLevel(logging.DEBUG)

from app.core.config import get_settings
from app.services.question_router import get_question_router, QuestionRoute
from app.services.sql_analytics import SqlAnalyticsService

CASES = [
    ("چند Case در کل دیتابیس داریم؟", QuestionRoute.GLOBAL_SQL_ANALYTICS),
    ("در سال 2025 چند Case ثبت شده؟", QuestionRoute.GLOBAL_SQL_ANALYTICS),
    ("کدام مشتری بیشترین Case را دارد؟", QuestionRoute.GLOBAL_SQL_ANALYTICS),
    ("10 مشتری اول از نظر تعداد Case را نشان بده.", QuestionRoute.GLOBAL_SQL_ANALYTICS),
    ("آخرین تیکت شرکت نیرو فراب پاسارگاد چیست؟", QuestionRoute.ENTITY_SQL_RAG),
    ("مشکل کاراکتر توضیحات را پیدا کن.", QuestionRoute.ENTITY_SQL_RAG),
    ("در قرارداد این مشتری چه شرایطی درباره جریمه وجود دارد؟", QuestionRoute.DOCUMENT_RAG),
]


def main() -> int:
    router = get_question_router()
    settings = get_settings()
    svc = SqlAnalyticsService(settings)

    print("\n=== 1) ROUTER CLASSIFICATION ===")
    for question, expected in CASES:
        decision = router.classify(question)
        ok = "OK " if decision.route == expected else "FAIL"
        print(f"[{ok}] expected={expected.value:22} got={decision.route.value:22} conf={decision.confidence:.2f} | {question}")

    print("\n=== 2) GLOBAL SQL ANALYTICS PIPELINE ===")
    for question, expected in CASES:
        if expected is not QuestionRoute.GLOBAL_SQL_ANALYTICS:
            continue
        t0 = time.perf_counter()
        result = svc.handle(question, provider_mode="auto", request_id=question[:8] or "t")
        elapsed = time.perf_counter() - t0
        print("\n" + "-" * 70)
        print(f"Q: {question}")
        if result is None:
            print("  -> None (fell back / could not handle)")
            continue
        print(f"  kind      = {result.get('kind')}")
        print(f"  source    = {result.get('meta', {}).get('source_type')}")
        print(f"  tables    = {result.get('meta', {}).get('tables')}")
        print(f"  rows      = {result.get('retrieved_count')}")
        print(f"  elapsed   = {elapsed:.2f}s")
        print(f"  answer    = {result.get('answer')}")
    print("\nDone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
