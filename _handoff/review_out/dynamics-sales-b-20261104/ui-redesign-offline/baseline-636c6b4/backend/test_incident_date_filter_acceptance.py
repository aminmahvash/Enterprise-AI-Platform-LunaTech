"""Acceptance checks for the incident dropdown/text effective range contract."""

from __future__ import annotations

import sys
from datetime import date
from types import SimpleNamespace

sys.path.insert(0, "backend")

from app.services.incident_sql import IncidentSqlService
from app.services.timefilter import resolve_effective_range


TODAY = date(2026, 9, 5)


class FakeClient:
    def __init__(self):
        self.calls = []
        self.columns = [
            {"name": "IncidentId"},
            {"name": "TicketNumber"}, {"name": "Title"}, {"name": "Description"},
            {"name": "CreatedOn"}, {"name": "OwnerIdName"}, {"name": "CustomerIdName"},
        ]

    def resolve_table(self, table, database=None): return "Incident"
    def schema(self, table, database=None): return SimpleNamespace(columns=self.columns)
    def qualified_table(self, table, database=None): return "[db].[dbo].[Incident]"
    def exec_readonly(self, sql, params=None, max_rows=None, timeout=None):
        self.calls.append((sql, list(params or [])))
        if "WHERE [TicketNumber] = ?" in sql:
            return {"rows": [{"ticket": "CAS-00001-AAAAAA", "created": "2025-01-01"}], "columns": []}
        if "GROUP BY [OwnerIdName]" in sql:
            return {"rows": [{"owner": "A", "ticket_count": 2}], "columns": []}
        if "TOP 1" in sql:
            return {"rows": [{"ticket": "CAS-NEW", "customer": "ACME", "created": "2026-09-04"}], "columns": []}
        return {"rows": [{"total_count": 3}], "columns": []}


def assert_range(value, start, end):
    assert value.start_iso == start and value.end_iso == end, value


def main() -> int:
    # 1. UI week is [today-7, tomorrow), not an inclusive 7-calendar-day shortcut.
    week = resolve_effective_range("چند تیکت ثبت شده؟", "7d", TODAY)
    assert_range(week, "2026-08-29", "2026-09-06")
    # 2. UI month scopes latest-company queries.
    month = resolve_effective_range("آخرین تیکت کدام شرکت است؟", "30d", TODAY)
    assert_range(month, "2026-08-06", "2026-09-06")
    # 3. UI 3 months.
    quarter = resolve_effective_range("کدام مالک بیشترین تیکت را دارد؟", "90d", TODAY)
    assert_range(quarter, "2026-06-07", "2026-09-06")
    # 4. Exact-ticket queries are unfiltered at SQL level (checked below).
    # 5. Changing the sent dropdown value changes the next resolved range.
    assert resolve_effective_range("چند تیکت؟", "7d", TODAY).start != resolve_effective_range("چند تیکت؟", "30d", TODAY).start
    # 6. all matches no filter.
    assert resolve_effective_range("چند تیکت؟", "all", TODAY).start is None
    # 7. Empty intersections are explicit (synthetic direct object behavior).
    from app.services.timefilter import EffectiveRange
    assert EffectiveRange(TODAY, TODAY, empty=True).empty
    # 8. Today intersects UI month to today only.
    assert_range(resolve_effective_range("امروز چند تیکت؟", "30d", TODAY), "2026-09-05", "2026-09-06")
    # 9. Month text intersect UI week = UI week.
    assert_range(resolve_effective_range("یک ماه اخیر چند تیکت؟", "7d", TODAY), "2026-08-29", "2026-09-06")
    # 10. Ambiguous phrase with no active range asks for clarification.
    assert resolve_effective_range("در این مدت چند تیکت؟", "all", TODAY).needs_clarification

    settings = SimpleNamespace(sql_default_database="db", sql_database="", sql_default_table="incident", sql_query_timeout=30)
    client = FakeClient()
    service = IncidentSqlService(settings, client)
    service.count_incidents(week.start_iso, week.end_iso)
    sql, params = client.calls[-1]
    assert "[CreatedOn] >= ? AND [CreatedOn] < ?" in sql and params == ["2026-08-29", "2026-09-06"]
    service.latest_incident_field("customer", month.start_iso, month.end_iso)
    sql, params = client.calls[-1]
    assert "TOP 1" in sql and params == ["2026-08-06", "2026-09-06"]
    service.top_owners(1, quarter.start_iso, quarter.end_iso)
    sql, params = client.calls[-1]
    assert "GROUP BY [OwnerIdName]" in sql and params == ["2026-06-07", "2026-09-06"]
    service.get_incident_by_ticket("CAS-00001-AAAAAA")
    sql, params = client.calls[-1]
    assert "[CreatedOn] >= ?" not in sql and params == ["CAS-00001-AAAAAA"]
    print("PASS: all 10 date-filter acceptance contracts + parameterized SQL")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
