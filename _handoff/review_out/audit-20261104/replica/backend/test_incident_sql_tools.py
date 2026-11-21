"""Laptop unit tests for deterministic Incident SQL tools using a fake client.

No SQL Server, Ollama, ChromaDB, or provider is contacted.
Run from project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_incident_sql_tools.py
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

sys.path.insert(0, "backend")

from app.services.incident_sql import (
    IncidentSqlService,
    format_count_answer,
    format_customer_answer,
    format_date_count_answer,
    format_latest_answer,
    format_owner_count_answer,
    format_ticket_answer,
    format_top_owners_answer,
)
from app.sql.safety import validate_select


class FakeClient:
    def __init__(self) -> None:
        self.calls = []
        self.columns = [
            {"name": "IncidentId"}, {"name": "TicketNumber"}, {"name": "Title"}, {"name": "Description"},
            {"name": "CreatedOn"}, {"name": "OwnerIdName"}, {"name": "CustomerIdName"},
            {"name": "CustomerId"}, {"name": "CustomerIdType"},
        ]

    def resolve_table(self, table, database=None):
        return "Incident"

    def schema(self, table, database=None):
        return SimpleNamespace(columns=self.columns)

    def qualified_table(self, table, database=None):
        return "[LunaGroup_MSCRM].[dbo].[Incident]"

    def exec_readonly(self, sql, params=None, max_rows=None, timeout=None):
        self.calls.append((sql, list(params or []), max_rows, timeout))
        if "GROUP BY [OwnerIdName]" in sql:
            return {"columns": [], "rows": [
                {"owner": "حسین نظری", "ticket_count": 123},
                {"owner": "مائده خراسانی", "ticket_count": 100},
            ], "truncated": False}
        if "LOWER(REPLACE(REPLACE([OwnerIdName]" in sql:
            return {"columns": ["total_count"], "rows": [{"total_count": 123}], "truncated": False}
        if "WHERE [CustomerId] = ?" in sql:
            return {"columns": [], "rows": [{
                "ticket": "CAS-00001-TEST01", "title": "تیکت مصنوعی مشتری",
                "customer_id": params[0], "created": "2026-08-11T10:00:00",
            }], "truncated": False}
        if "LOWER(REPLACE(REPLACE([CustomerIdName]" in sql:
            return {"columns": [], "rows": [{
                "ticket": "CAS-04001-CCCCCC", "title": "تشک", "created": "2026-08-11T10:00:00",
            }], "truncated": False}
        if "[CreatedOn] >= ? AND [CreatedOn] < ?" in sql:
            return {"columns": ["total_count"], "rows": [{"total_count": 9}], "truncated": False}
        if "COUNT_BIG([IncidentId])" in sql:
            return {"columns": ["total_count"], "rows": [{"total_count": 1728}], "truncated": False}
        if "WHERE [TicketNumber] = ?" in sql:
            return {"columns": [], "rows": [{
                "ticket": "CAS-03672-K9C5T0", "title": "نمونه", "description": "شرح نمونه",
                "created": "2026-08-01T10:00:00", "owner": "کارشناس", "customer": "مشتری نمونه",
            }], "truncated": False}
        return {"columns": [], "rows": [
            {"ticket": "CAS-04000-AAAAAA", "title": "جدید", "created": "2026-08-10T10:00:00"},
            {"ticket": "CAS-03999-BBBBBB", "title": "قدیمی‌تر", "created": "2026-08-09T10:00:00"},
        ], "truncated": False}


def main() -> int:
    settings = SimpleNamespace(
        sql_default_database="LunaGroup_MSCRM", sql_database="", sql_default_table="incident", sql_query_timeout=30,
    )
    client = FakeClient()
    service = IncidentSqlService(settings=settings, client=client)

    ticket, _meta = service.get_incident_by_ticket("CAS-03672-K9C5T0")
    assert ticket and ticket["ticket"] == "CAS-03672-K9C5T0"
    sql, params, *_ = client.calls[-1]
    assert "WHERE [TicketNumber] = ?" in sql and params == ["CAS-03672-K9C5T0"]
    assert "تیکت CAS-03672-K9C5T0 پیدا شد." in format_ticket_answer("CAS-03672-K9C5T0", ticket)
    assert "پیدا نشد" in format_ticket_answer("CAS-00000-AAAAAA", None)
    print("PASS exact ticket tool is parameterized and formatted")

    count, _meta = service.count_incidents()
    assert count == 1728 and "COUNT_BIG([IncidentId]) AS [total_count]" in client.calls[-1][0]
    assert "1728" in format_count_answer(count)
    print("PASS count tool uses SQL COUNT_BIG on IncidentId")

    rows, _meta = service.latest_incidents(5)
    sql, params, *_ = client.calls[-1]
    assert "TOP 5" in sql and "ORDER BY [CreatedOn] DESC" in sql and not params
    # Wording changed to "N تیکت آخر" (a single latest row renders as one
    # record instead of a one-item list -- see bug A).
    assert "تیکت آخر" in format_latest_answer(rows)
    print("PASS latest tool uses ORDER BY CreatedOn DESC")

    assert service.extract_ticket("CAS-03729-J4M1M2 درباره چیست؟") == "CAS-03729-J4M1M2"
    assert service.extract_limit("آخرین 12 تیکت") == 12

    # Bug A: a "latest" request without a number must be exactly TOP 1, and a
    # single row must not be rendered as a numbered list.
    assert service.extract_latest_limit("آخرین تیکت ثبت‌شده چیست؟") == 1
    assert service.extract_latest_limit("آخرین ۵ تیکت ثبت‌شده") == 5
    single = format_latest_answer([{"ticket": "CAS-1", "title": "t", "created": "2026-09-02"}])
    assert "آخرین تیکت ثبت‌شده:" in single and "1)" not in single
    print("PASS singular latest request is TOP 1 and renders as one record")

    owner_count, field, proxy, _meta = service.count_by_owner("آقای حسین نظری")
    sql, params, *_ = client.calls[-1]
    assert owner_count == 123 and field == "owner" and not proxy
    # Phase 3 Gate 2: exact identity binding (no % wildcards) + LIKE escape.
    assert "LIKE ?" in sql and "ESCAPE" in sql and params == ["حسین نظری"]
    validate_select(sql)
    assert "مالک 123 تیکت" in format_owner_count_answer("حسین نظری", owner_count, proxy)
    print("PASS owner count uses parameterized normalized LIKE")

    short_owner_count, field, proxy, _meta = service.count_by_owner("آقای نظری")
    assert short_owner_count == 123 and field == "owner" and not proxy
    assert client.calls[-1][1] == ["نظری"]
    assert "CAS-" not in format_owner_count_answer("نظری", short_owner_count, proxy)
    print("PASS abbreviated owner name returns numeric count, never ticket number")

    owners, _meta = service.top_owners(10)
    assert "GROUP BY [OwnerIdName]" in client.calls[-1][0] and owners[0]["ticket_count"] == 123
    assert "حسین نظری" in format_top_owners_answer(owners)
    print("PASS top owners uses GROUP BY owner")

    # C3 follows the current GUID contract. A name cannot replace identity.
    missing_mapping = FakeClient()
    missing_mapping.columns = [c for c in missing_mapping.columns if c['name'] != 'CustomerId']
    try:
        IncidentSqlService(settings, missing_mapping).list_by_customer('نمونه مشتری', limit=3)
    except ValueError as exc:
        assert 'customer_id' in str(exc)
    else:
        raise AssertionError('Missing customer_id mapping must fail')
    assert missing_mapping.calls == []
    print('PASS customer list rejects missing customer_id mapping before SQL')

    for guid, label in ((None, 'missing'), ('not-a-guid', 'invalid')):
        before = len(client.calls)
        try:
            service.list_by_customer('نمونه مشتری', limit=3, customer_id=guid)
        except ValueError as exc:
            assert 'GUID' in str(exc)
        else:
            raise AssertionError(f'{label} customer GUID must fail')
        assert len(client.calls) == before
        print(f'PASS customer list rejects {label} GUID before SQL')

    customer_guid = '00000000-0000-0000-0000-000000000065'
    customer_rows, _meta = service.list_by_customer(
        'نمونه مشتری', limit=3, customer_id=customer_guid, customer_type=1)
    sql, params, *_ = client.calls[-1]
    assert '[CustomerId] = ?' in sql and '[CustomerIdType] = ?' in sql
    assert 'LIKE' not in sql and 'CustomerIdName' not in sql
    assert params == [customer_guid, 1]
    assert 'نمونه مشتری' not in sql and customer_guid not in sql
    assert customer_rows[0]['customer_id'] == customer_guid
    validate_select(sql)
    assert 'نمونه مشتری' in format_customer_answer('نمونه مشتری', customer_rows)
    print('PASS customer list binds GUID and type without name LIKE')

    daily_count, day, _meta = service.count_by_date("2026-08-11")
    sql, params, *_ = client.calls[-1]
    assert daily_count == 9 and str(day) == "2026-08-11"
    assert "[CreatedOn] >= ? AND [CreatedOn] < ?" in sql and params == ["2026-08-11", "2026-08-12"]
    assert "2026-08-11" in format_date_count_answer(day, daily_count)
    print("PASS date count uses index-friendly parameterized range")

    range_count, start, end, _meta = service.get_incident_count_by_date_range("2026-08-29", "2026-09-03")
    sql, params, *_ = client.calls[-1]
    assert range_count == 9 and str(start) == "2026-08-29" and str(end) == "2026-09-03"
    assert "[CreatedOn] >= ? AND [CreatedOn] < ?" in sql
    assert params == ["2026-08-29", "2026-09-03"]
    assert "2026-08-29" not in sql and "2026-09-03" not in sql
    print("PASS date-range count is parameterized (no user dates interpolated into SQL)")

    assert service.extract_owner_name("حسین نظری مالک چند تیکت است؟") == "حسین نظری"
    assert service.extract_owner_name("آقای نظری مالک چند تیکت دارد؟") == "نظری"
    assert service.extract_owner_name("آقای نظری چند تیکت دارد؟") == "نظری"
    assert service.extract_customer_name("تیکت‌های مشتری تشک پارسینا را لیست کن") == "تشک پارسینا"

    # Ensure the ChatService method exists and delegates the non-deterministic
    # path rather than raising the old AttributeError in stream_ask.
    from app.services.chat_service import ChatService

    assert hasattr(ChatService, "_maybe_answer_incident_sql")
    print("PASS ChatService exposes deterministic incident SQL helper")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
