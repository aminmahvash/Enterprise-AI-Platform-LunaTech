"""Deterministic tests for the restored IncidentSqlService.list_by_date_range (H1).

Standalone runner, same style as the other backend test_*.py files (no
pytest dependency). A stub client records every executor call, so no live
SQL Server is required.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_incident_date_range.py

Exit code 0 only if all checks pass.
"""

from __future__ import annotations

import sys
from datetime import date

sys.path.insert(0, "backend")

from app.services.incident_sql import IncidentSqlService  # noqa: E402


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


class _FakeSchema:
    def __init__(self, columns: list[str]) -> None:
        self.columns = [{"name": name} for name in columns]


class _StubClient:
    """Records executor calls; canned incident mapping (no SQL Server)."""

    COLUMNS = ("TicketNumber", "Title", "CreatedOn", "OwnerIdName", "CustomerIdName")

    def __init__(self) -> None:
        self.exec_calls: list[dict] = []
        self.rows = [
            {
                "ticket": "CAS-1",
                "title": "t1",
                "created": "2026-09-01",
                "owner": "o1",
                "customer": "c1",
            }
        ]

    def resolve_table(self, spec, database=None) -> str:
        return "Incident"

    def schema(self, table, database=None) -> _FakeSchema:
        return _FakeSchema(list(self.COLUMNS))

    def qualified_table(self, table, database=None) -> str:
        return "[dbo].[Incident]"

    def exec_readonly(self, sql, params=None, max_rows=50, timeout=None) -> dict:
        self.exec_calls.append({"sql": sql, "params": params, "max_rows": max_rows})
        return {"rows": [dict(r) for r in self.rows]}


def _service() -> tuple[IncidentSqlService, _StubClient]:
    client = _StubClient()
    return IncidentSqlService(client=client), client


def test_list_by_date_range_contract() -> None:
    """H1: executor called once, ISO params, half-open SQL, bounded limit."""
    print("H1) list_by_date_range deterministic contract")
    service, client = _service()
    rows, meta = service.list_by_date_range(date(2026, 9, 1), date(2026, 9, 2), limit=10)

    check("executor calls", len(client.exec_calls), 1)
    call = client.exec_calls[0]
    check("params", call["params"], ["2026-09-01", "2026-09-02"])
    check_true("half-open start >=", ">= ?" in call["sql"], call["sql"][:120])
    check_true("half-open end <", "< ?" in call["sql"] and "=<" not in call["sql"].replace(">= ?", ""), call["sql"][:160])
    check_true("TOP 10", "SELECT TOP 10 " in call["sql"], call["sql"][:60])
    check("max_rows", call["max_rows"], 10)
    check("rows passthrough", rows, client.rows)
    check_true("meta executed", meta.get("query_executed") is True, str(meta))

    # Default limit + upper bound.
    service2, client2 = _service()
    service2.list_by_date_range("2026-09-01", "2026-09-02")
    check("default TOP 50", "SELECT TOP 50 " in client2.exec_calls[0]["sql"], True)
    service3, client3 = _service()
    service3.list_by_date_range(date(2026, 9, 1), date(2026, 9, 2), limit=500)
    check_true("limit capped at 50", "SELECT TOP 50 " in client3.exec_calls[0]["sql"], client3.exec_calls[0]["sql"][:60])
    check("capped max_rows", client3.exec_calls[0]["max_rows"], 50)

    # Lower bound.
    service4, client4 = _service()
    service4.list_by_date_range(date(2026, 9, 1), date(2026, 9, 2), limit=0)
    check_true("limit floored at 1", "SELECT TOP 1 " in client4.exec_calls[0]["sql"], client4.exec_calls[0]["sql"][:60])

    # Invalid range raises before any executor call.
    service5, client5 = _service()
    for bad_start, bad_end in (
        (date(2026, 9, 2), date(2026, 9, 2)),
        (date(2026, 9, 3), date(2026, 9, 2)),
    ):
        try:
            service5.list_by_date_range(bad_start, bad_end)
            check_true(f"ValueError for {bad_start}/{bad_end}", False, "no error raised")
        except ValueError:
            print(f"  ok   ValueError for {bad_start}/{bad_end}")
    check("no executor call on invalid range", len(client5.exec_calls), 0)


def main() -> int:
    test_list_by_date_range_contract()
    if FAILURES:
        print(f"DATE_RANGE: {len(FAILURES)} FAILURES: {FAILURES}")
        return 1
    print("DATE_RANGE: all checks passed")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    raise SystemExit(main())
