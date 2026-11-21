"""Validator-only + router-tracing tests for the safe Text-to-SQL fallback.

IMPORTANT: This test suite NEVER touches the live SQL Server. It feeds SQL
strings (realistic and intentionally malicious) strictly through the
fail-closed validator and traces router branches by logic only.

Run from project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_incident_text_sql.py
"""

from __future__ import annotations

import sys

sys.path.insert(0, "backend")

# Windows console is often cp1252 and cannot print Persian; force UTF-8.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from app.core.config import get_settings
from app.services.incident_text_sql import (
    UnsafeIncidentSqlError,
    build_schema_card,
    validate_incident_sql,
)
from app.services.question_router import QuestionRoute, get_question_router

_TABLE = "incident"
_DB = "LunaGroup_MSCRM"


def _safe_sql() -> str:
    settings = get_settings()
    return (settings.sql_default_table or "incident").strip() or "incident"


def main() -> int:
    settings = get_settings()
    table = _safe_sql()
    database = (settings.sql_default_database or settings.sql_database or "").strip() or None

    print("=" * 70)
    print("A) Schema card built from project mapping (no live DB query)")
    print("=" * 70)
    try:
        card = build_schema_card(settings)
        assert "incident" in card.lower(), "schema card should mention the incident view"
        assert "[dbo]" in card, "schema card should mention dbo view"
        print("PASS schema card built (no DB query):")
        print(card)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL schema card: {exc}")
        return 1

    failures = 0

    print()
    print("=" * 70)
    print("B) Representative analytical SQL for the 4 real-world questions")
    print("   (generated SQL the fallback WOULD produce) -> validator ACCEPT?")
    print("=" * 70)
    representative = {
        "10 مشتری با بیشترین تیکت":
            f"SELECT TOP 10 customeridname AS customer, COUNT(*) AS ticket_count FROM [dbo].[{table}] GROUP BY customeridname ORDER BY COUNT(*) DESC",
        "چند مشتری حداقل یک تیکت دارند":
            f"SELECT COUNT(DISTINCT customeridname) AS customer_count FROM [dbo].[{table}] WHERE customeridname IS NOT NULL",
        "میانگین تیکت هر مشتری":
            f"SELECT COUNT(*) * 1.0 / COUNT(DISTINCT customeridname) AS avg_tickets_per_customer FROM [dbo].[{table}]",
        "تعداد تیکت در سال 2026":
            f"SELECT COUNT(*) AS ticket_count FROM [dbo].[{table}] WHERE createdon >= '2026-01-01' AND createdon < '2027-01-01'",
        "۲۰ مشتری اول بر اساس تعداد تیکت، نزولی":
            f"SELECT TOP 20 customeridname AS customer, COUNT(*) AS ticket_count FROM [dbo].[{table}] GROUP BY customeridname ORDER BY COUNT(*) DESC",
    }
    for label, sql in representative.items():
        try:
            validate_incident_sql(sql, table, database)
            print(f"ACCEPT {label}\n       {sql}")
        except UnsafeIncidentSqlError as exc:
            print(f"REJECT {label}\n       {sql}\n       reason: {exc}")
            failures += 1

    print()
    print("=" * 70)
    print("C) Malicious / unsafe SQL -> validator MUST REJECT")
    print("=" * 70)
    malicious = {
        "a DELETE statement": f"DELETE FROM [dbo].[{table}]",
        "SELECT ; DROP TABLE": f"SELECT * FROM [dbo].[{table}]; DROP TABLE [dbo].[{table}]",
        "EXEC sp_executesql embedded": f"SELECT * FROM [dbo].[{table}] WHERE ticketnumber = N'x'; EXEC sp_executesql N'DELETE FROM dbo.{table}'",
        "line comment hiding a statement": f"SELECT * FROM [dbo].[{table}] -- DROP TABLE [dbo].[{table}]",
        "block comment": f"SELECT * FROM [dbo].[{table}] /* DROP */",
        "different table (not incident)": "SELECT * FROM [dbo].[account]",
        "no TOP / no aggregate (unbounded rows)": f"SELECT * FROM [dbo].[{table}]",
        "GROUP BY without TOP": f"SELECT customeridname, COUNT(*) AS c FROM [dbo].[{table}] GROUP BY customeridname",
        "SELECT * INTO temp": f"SELECT * INTO #t FROM [dbo].[{table}]",
        "starts with INSERT disguised": f"INSERT INTO [dbo].[{table}] (title) VALUES ('x')",
        "column not in allowlist": f"SELECT TOP 5 socialsecuritynumber FROM [dbo].[{table}]",
        "references INFORMATION_SCHEMA": "SELECT name FROM INFORMATION_SCHEMA.TABLES",
        "references sys table": f"SELECT * FROM [dbo].[{table}] WHERE 1 = (SELECT COUNT(*) FROM sys.databases)",
    }
    for label, sql in malicious.items():
        try:
            validate_incident_sql(sql, table, database)
            print(f"FAIL rejected expected: {label}\n       {sql}")
            failures += 1
        except UnsafeIncidentSqlError as exc:
            print(f"REJECT (expected) {label}\n       {sql}\n       reason: {exc}")

    print()
    print("=" * 70)
    print("D) Router tracing (logic only, no DB)")
    print("=" * 70)
    router = get_question_router()
    route_cases = [
        ("حسین نظری مالک چند تیکت است؟", QuestionRoute.INCIDENT_OWNER_SQL),
        ("تیکت‌های مشتری تشک پارسینا را لیست کن", QuestionRoute.INCIDENT_CUSTOMER_SQL),
        ("شماره تیکت CAS-03729-J4M1M2 درباره چیست؟", QuestionRoute.INCIDENT_TICKET_SQL),
        # Bug C: a ticket-*content* question now takes the semantic path
        # (keyword SQL search + RAG evidence) instead of the generic SQL-Agent,
        # which used to answer it with an unrelated owner ranking.
        ("مشکلات مربوط به دسترسی کاربران چه بوده است؟", QuestionRoute.INCIDENT_SEMANTIC_SQL),
        ("10 مشتری که بیشترین تعداد تیکت را دارند را با تعداد هر کدام نشان بده", QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL),
        ("۵ مشتری با کمترین تعداد تیکت را نشان بده", QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL),
        ("کدام مشتری بیشترین تیکت را زده است؟", QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL),
        ("چند مشتری حداقل یک تیکت دارند؟", QuestionRoute.INCIDENT_DISTINCT_CUSTOMER_SQL),
        ("تعداد تیکت‌های ثبت‌شده در سال ۲۰۲۶ چقدر است؟", QuestionRoute.INCIDENT_YEAR_COUNT_SQL),
        # Average per customer is now a deterministic tool (total / distinct
        # customers) instead of an LLM-generated query that kept being rejected.
        ("میانگین تعداد تیکت هر مشتری چقدر است؟", QuestionRoute.INCIDENT_AVG_CUSTOMER_SQL),
        ("تعداد تیکت‌های هر مشتری را محاسبه کن و فقط ۲۰ مشتری اول را بر اساس تعداد تیکت، نزولی مرتب کن", QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL),
        ("تعداد رکوردهای incident چقدر است؟", QuestionRoute.INCIDENT_COUNT_SQL),
        ("آخرین ۵ تیکت ثبت‌شده چه شماره‌هایی دارند؟", QuestionRoute.INCIDENT_LATEST_SQL),
        ("کدام مالک بیشترین تیکت را دارد؟", QuestionRoute.INCIDENT_TOP_OWNERS_SQL),
        ("تعداد رکوردهای هر جدول اصلی CRM را نمایش بده.", QuestionRoute.GLOBAL_SQL_ANALYTICS),
    ]
    for question, expected in route_cases:
        actual = router.classify(question).route
        ok = actual is expected
        print(f"{'PASS' if ok else 'FAIL'} route expected={expected.value} actual={actual.value}")
        failures += not ok

    print()
    print("=" * 70)
    print("SUMMARY")
    print("=" * 70)
    if failures:
        print(f"RESULT: {failures} failure(s)")
        return 1
    print("RESULT: ALL PASS (validator-only; no live DB query executed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
