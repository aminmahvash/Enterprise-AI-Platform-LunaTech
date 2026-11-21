"""Regression test suite for Incident Total Count fix (COUNT_BIG on mapped IncidentId).

Verifies requirements:
  الف) SQL uses COUNT_BIG on mapped IncidentId, exact shape.
  ب) Output alias 'total_count' and count value preserved.
  ج) Date range filter and parameters preserved.
  د) Missing incident_id mapping raises ValueError BEFORE database execution.
  هـ) Database error (permission/timeout) raises exception, NEVER converts to 0 or success.
  و) Legitimate count of 0 is returned as valid 0 with query_executed=True.
  ز) CatalogIncidentSqlService uses corrected SQL with a mock executor (not chat).
  ح) "تعداد تیکتهای باز" does NOT match the unfiltered prepared count template.

All fixed counts and records are fixtures, not live database references.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from decimal import Decimal
from dataclasses import replace
import unittest
from unittest.mock import patch

# Ensure utf-8 output on Windows console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# Add backend to path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.services.incident_sql import IncidentSqlService, format_count_answer
from app.services.question_router import get_question_router, QuestionRoute
from app.sql_agent.catalog import get_active_sources
from app.sql_agent.executor import CatalogIncidentSqlService, ExecutionResult, SqlExecutor


class MockClient:
    def __init__(self, columns=None, error=None, return_rows=None):
        self.calls = []
        self.columns = columns if columns is not None else [
            {"name": "IncidentId"},
            {"name": "TicketNumber"},
            {"name": "Title"},
            {"name": "Description"},
            {"name": "CreatedOn"},
            {"name": "OwnerIdName"},
            {"name": "CustomerIdName"},
        ]
        self.error = error
        self.return_rows = return_rows if return_rows is not None else [{"total_count": 1834}]

    def resolve_table(self, table, database=None):
        return "Incident"

    def schema(self, table, database=None):
        return SimpleNamespace(columns=self.columns)

    def qualified_table(self, table, database=None):
        return "[dbo].[Incident]"

    def exec_readonly(self, sql, params=None, max_rows=None, timeout=None):
        self.calls.append((sql, list(params or []), max_rows, timeout))
        if self.error:
            raise self.error
        return {"columns": ["total_count"], "rows": self.return_rows, "truncated": False}


class MockExecutor:
    def __init__(self, ok=True, rows=None, error=None):
        self.executed_sql = []
        self.executed_params = []
        self.ok = ok
        self.rows = rows if rows is not None else [{"total_count": 1834}]
        self.error = error or ""

    def execute(self, sql, params=None):
        self.executed_sql.append(sql)
        self.executed_params.append(list(params or []))
        return ExecutionResult(ok=self.ok, columns=["total_count"], rows=self.rows, truncated=False, error=self.error, elapsed_ms=10)


def test_part_a_and_b_count_big_shape_and_alias():
    """الف & ب: SQL uses COUNT_BIG([IncidentId]) AS [total_count] and preserves alias & count."""
    settings = SimpleNamespace(
        sql_default_database="LunaGroup_MSCRM",
        sql_database="",
        sql_default_table="incident",
        sql_query_timeout=30,
    )
    client = MockClient(return_rows=[{"total_count": 1834}])
    service = IncidentSqlService(settings, client)

    count, meta = service.count_incidents()
    assert len(client.calls) == 1, f"Expected 1 call, got {len(client.calls)}"
    sql, params, max_rows, timeout = client.calls[0]

    # Strict check: COUNT_BIG on mapped IncidentId with alias [total_count]
    expected_select = "SELECT COUNT_BIG([IncidentId]) AS [total_count] FROM [dbo].[Incident]"
    assert sql == expected_select, f"Unexpected SQL:\nExpected: {expected_select}\nActual:   {sql}"
    assert "COUNT(*)" not in sql, f"COUNT(*) must not be present: {sql}"
    assert params == [], f"Params must be empty without date filter, got {params}"
    assert max_rows == 1, f"max_rows must be 1, got {max_rows}"
    assert count == 1834, f"Expected count 1834, got {count}"
    assert meta.get("query_executed") is True
    assert "1834" in format_count_answer(count)
    print("PASS: [A & B] COUNT_BIG([IncidentId]) shape, total_count alias, and count value verified.")


def test_part_c_date_filter_and_params():
    """ج: Date range filter and parameter ordering are preserved."""
    settings = SimpleNamespace(
        sql_default_database="LunaGroup_MSCRM",
        sql_database="",
        sql_default_table="incident",
        sql_query_timeout=30,
    )
    client = MockClient(return_rows=[{"total_count": 42}])
    service = IncidentSqlService(settings, client)

    count, meta = service.count_incidents("2026-01-01", "2026-10-01")
    assert len(client.calls) == 1
    sql, params, max_rows, _ = client.calls[0]

    assert "SELECT COUNT_BIG([IncidentId]) AS [total_count] FROM [dbo].[Incident]" in sql
    assert "[CreatedOn] >= ? AND [CreatedOn] < ?" in sql
    assert "WHERE" in sql
    assert params == ["2026-01-01", "2026-10-01"]
    assert max_rows == 1
    assert count == 42
    print("PASS: [C] Date range filter and parameters preserved.")


def test_part_d_missing_incident_id_fails_before_db():
    """د: Missing incident_id mapping raises ValueError BEFORE database execution."""
    settings = SimpleNamespace(
        sql_default_database="LunaGroup_MSCRM",
        sql_database="",
        sql_default_table="incident",
        sql_query_timeout=30,
    )
    # Schema without IncidentId
    columns_without_id = [
        {"name": "TicketNumber"},
        {"name": "Title"},
        {"name": "Description"},
        {"name": "CreatedOn"},
    ]
    client = MockClient(columns=columns_without_id)
    service = IncidentSqlService(settings, client)

    raised = False
    try:
        service.count_incidents()
    except ValueError as exc:
        raised = True
        assert "incident_id" in str(exc), f"Error message should mention incident_id, got: {exc}"
    assert raised, "Expected ValueError when incident_id is missing from schema"
    assert len(client.calls) == 0, f"DB must NOT be called when mapping fails; calls={client.calls}"
    print("PASS: [D] Missing incident_id mapping raises ValueError before DB call.")


def test_part_e_db_error_does_not_convert_to_zero():
    """هـ: DB error (permission/timeout) raises exception, NEVER converts to 0 or success."""
    settings = SimpleNamespace(
        sql_default_database="LunaGroup_MSCRM",
        sql_database="",
        sql_default_table="incident",
        sql_query_timeout=30,
    )
    # Simulate DB permission error 230
    perm_err = RuntimeError("The SELECT permission was denied on the column 'CreatedByName' (230)")
    client = MockClient(error=perm_err)
    service = IncidentSqlService(settings, client)

    raised = False
    try:
        service.count_incidents()
    except RuntimeError as exc:
        raised = True
        assert "230" in str(exc)
    assert raised, "DB error must raise and NOT be silenced into count=0"
    print("PASS: [E] Database error raises exception and is not converted to 0.")


def test_part_f_legitimate_zero_count():
    """و: Legitimate count of 0 is returned as valid 0 with query_executed=True."""
    settings = SimpleNamespace(
        sql_default_database="LunaGroup_MSCRM",
        sql_database="",
        sql_default_table="incident",
        sql_query_timeout=30,
    )
    # Synthetic fixture: exactly one count record with the legitimate value 0.
    client = MockClient(return_rows=[{"total_count": 0}])
    service = IncidentSqlService(settings, client)

    count, meta = service.count_incidents()
    assert count == 0, f"Expected 0, got {count}"
    assert meta.get("query_executed") is True
    print("PASS: [F] Legitimate count of 0 returns valid answer with query_executed=True.")


def test_part_z_catalog_service_mock_pipeline():
    """ز: Service SQL reaches a mock executor; this is not a chat/DB test."""
    settings = SimpleNamespace(
        sql_agent_max_rows=100,
        sql_agent_max_sql_length=4000,
        sql_query_timeout=30,
    )
    from datetime import datetime, timezone, timedelta
    from app.sql_agent.catalog import ActiveSourcesSnapshot, PersonalSqlGrant
    raw_snap = get_active_sources()
    sources = tuple((f"{spec.get('schema', '')}.{spec['physical_name']}", tuple(spec['columns'])) for spec in raw_snap.sources.values())
    grant = PersonalSqlGrant(
        database="LunaGroup_MSCRM",
        catalog_version=raw_snap.catalog_version,
        sources=sources,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    snapshot = ActiveSourcesSnapshot(raw_snap.sources, raw_snap.relationships, raw_snap.catalog_version, grant)
    executor = MockExecutor(ok=True, rows=[{"total_count": 1834}])
    service = CatalogIncidentSqlService(settings, snapshot, executor, "req-test-1")

    count, meta = service.count_incidents()
    assert len(executor.executed_sql) == 1
    exec_sql = executor.executed_sql[0]

    assert "COUNT_BIG([IncidentId])" in exec_sql
    assert "COUNT(*)" not in exec_sql
    assert "[total_count]" in exec_sql
    assert count == 1834
    assert meta.get("query_executed") is True
    print("PASS: [G] CatalogIncidentSqlService sends COUNT_BIG([IncidentId]) to mock executor; not chat/live DB.")


def test_part_h_open_tickets_does_not_route_to_unfiltered_template():
    """ح: 'تعداد تیکتهای باز' does NOT match the unfiltered prepared count template."""
    router = get_question_router()
    questions = [
        "تعداد تیکتهای باز",
        "تعداد تیکت‌های باز",
    ]
    for q in questions:
        decision = router.classify(q)
        prepared = router.match_prepared(q, decision)
        # Prepared template MUST be None so it does not bypass the status filter
        assert prepared is None, (
            f"Question {q!r} must NOT match prepared template without status filter, but got: {prepared}"
        )
    print("PASS: [H] 'تعداد تیکتهای باز' is correctly excluded from the unfiltered count template.")


class PayloadClient(MockClient):
    """Synthetic client payloads, including malformed data, without defaults."""
    def __init__(self, payload, error=None):
        super().__init__(error=error)
        self.payload = payload

    def exec_readonly(self, sql, params=None, max_rows=None, timeout=None):
        self.calls.append((sql, list(params or []), max_rows, timeout))
        if self.error:
            raise self.error
        return self.payload


class CountResultContract(unittest.TestCase):
    """Fixtures only; none of these numbers is a live database reference."""
    def setUp(self):
        self.settings = SimpleNamespace(
            sql_default_database="LunaGroup_MSCRM", sql_database="",
            sql_default_table="incident", sql_query_timeout=30,
            sql_agent_timeout=15, sql_agent_max_rows=100,
            sql_agent_max_sql_length=4000,
        )
        from datetime import datetime, timezone, timedelta
        raw = get_active_sources()
        from app.sql_agent.catalog import PersonalSqlGrant
        grant = PersonalSqlGrant("LunaGroup_MSCRM", raw.catalog_version,
            tuple((f"{s['schema']}.{s['physical_name']}", tuple(s['columns']))
                  for s in raw.sources.values()),
            datetime.now(timezone.utc) + timedelta(minutes=5))
        self.snapshot = replace(raw, access_grant=grant)

    def service(self, path, payload, error=None):
        client = PayloadClient(payload, error)
        if path == "legacy":
            service = IncidentSqlService(self.settings, client)
        else:
            executor = SqlExecutor(self.settings, client=client)
            service = CatalogIncidentSqlService(
                self.settings, self.snapshot, executor, "count-result-fixture")
        return service, client

    def test_positive_zero_and_bigint_both_paths(self):
        for path in ("legacy", "catalog"):
            for number in (1834, 0, 2147483648):
                for bounds in ((None, None), ("2026-01-01", "2026-10-01")):
                    with self.subTest(path=path, number=number, bounds=bounds):
                        service, client = self.service(path, {"rows": [{"total_count": number}]})
                        with patch.object(service, "_execute", wraps=service._execute) as execute:
                            count, meta = service.count_incidents(*bounds)
                        self.assertIs(type(count), int)
                        self.assertEqual(count, number)
                        self.assertIs(meta["query_executed"], True)
                        self.assertEqual(execute.call_args.kwargs["max_rows"], 1)
                        sql, params, max_rows, timeout = client.calls[0]
                        expected = "SELECT COUNT_BIG([IncidentId]) AS [total_count] FROM [dbo].[Incident]"
                        if bounds[0]:
                            # Preserve the existing _where_range sentinel too.
                            expected += " WHERE 1 = 1 AND [CreatedOn] >= ? AND [CreatedOn] < ?"
                        self.assertEqual(sql, expected)
                        self.assertEqual(params, list(bounds) if bounds[0] else [])
                        self.assertEqual(max_rows, 1 if path == "legacy" else 100)
                        self.assertEqual(timeout, 30 if path == "legacy" else 15)

    def test_invalid_count_values_both_paths(self):
        for path in ("legacy", "catalog"):
            for value in (None, -1, True, False, 1.0, Decimal("1"), "1"):
                with self.subTest(path=path, value=repr(value)):
                    service, _ = self.service(path, {"rows": [{"total_count": value}]})
                    with self.assertRaisesRegex(ValueError, "مقدار شمارش معتبر دریافت نشد"):
                        service.count_incidents()

    def test_invalid_rows_both_paths(self):
        for path in ("legacy", "catalog"):
            for rows in ([], [{}], [{"total_count": 0}, {"total_count": 1}],
                         None, {}, "PRIVATE_PAYLOAD", 0, False, (), [None], [1], [[]]):
                with self.subTest(path=path, rows=repr(rows)):
                    service, _ = self.service(path, {"rows": rows})
                    with self.assertRaises(ValueError) as caught:
                        service.count_incidents()
                    self.assertIn("شمارش معتبر دریافت نشد", str(caught.exception))
                    self.assertNotIn("PRIVATE_PAYLOAD", str(caught.exception))

    def test_invalid_payload_both_paths(self):
        for path in ("legacy", "catalog"):
            for payload in (None, 0, "PRIVATE_PAYLOAD", [], {}):
                with self.subTest(path=path, payload=repr(payload)):
                    service, _ = self.service(path, payload)
                    with self.assertRaises(ValueError) as caught:
                        service.count_incidents()
                    self.assertIn("شمارش معتبر دریافت نشد", str(caught.exception))

    def test_query_executed_metadata_contract(self):
        for path in ("legacy", "catalog"):
            for meta in (None, {}, {"query_executed": False}, {"query_executed": 1}):
                with self.subTest(path=path, meta=meta):
                    service, _ = self.service(path, {"rows": [{"total_count": 0}]})
                    # Isolate only the count-result contract here; other tests
                    # traverse the real shared adapter and validator.
                    with patch.object(service, "_execute", return_value=([{"total_count": 0}], meta)):
                        with self.assertRaises(ValueError):
                            service.count_incidents()

    def check_error(self, error):
        for path in ("legacy", "catalog"):
            with self.subTest(path=path):
                service, client = self.service(path, {"rows": [{"total_count": 0}]}, error)
                with self.assertRaises(type(error) if path == "legacy" else RuntimeError) as caught:
                    service.count_incidents()
                self.assertEqual(len(client.calls), 1)
                if path == "legacy":
                    self.assertIs(caught.exception, error)
                else:
                    self.assertNotIn("PRIVATE_DRIVER", str(caught.exception))

    def test_permission_error_both_paths(self):
        self.check_error(PermissionError("PRIVATE_DRIVER_PERMISSION_230"))

    def test_timeout_both_paths(self):
        self.check_error(TimeoutError("PRIVATE_DRIVER_TIMEOUT"))

    def test_executor_ok_false_is_not_zero(self):
        executor = MockExecutor(ok=False, rows=[{"total_count": 0}], error="PRIVATE_DRIVER")
        service = CatalogIncidentSqlService(self.settings, self.snapshot, executor, "count-failure")
        with self.assertRaises(RuntimeError) as caught:
            service.count_incidents()
        self.assertNotIn("PRIVATE_DRIVER", str(caught.exception))
        self.assertEqual(len(executor.executed_sql), 1)

    def test_missing_id_both_paths_stops_before_execution(self):
        for path in ("legacy", "catalog"):
            with self.subTest(path=path):
                service, client = self.service(path, {"rows": [{"total_count": 0}]})
                if path == "legacy":
                    client.columns = [c for c in client.columns if c["name"] != "IncidentId"]
                else:
                    sources = {key: dict(spec) for key, spec in self.snapshot.sources.items()}
                    sources["incident"]["columns"] = tuple(
                        c for c in sources["incident"]["columns"] if c != "IncidentId")
                    service._snapshot = replace(self.snapshot, sources=sources)
                with self.assertRaisesRegex(ValueError, "incident_id"):
                    service.count_incidents()
                self.assertEqual(client.calls, [])

    def test_client_integer_coercion_preserves_bigint(self):
        from app.sql.client import _coerce
        for number in (0, 2147483648):
            self.assertIs(_coerce(number), number)


def main() -> int:
    functions = [
        test_part_a_and_b_count_big_shape_and_alias,
        test_part_c_date_filter_and_params,
        test_part_d_missing_incident_id_fails_before_db,
        test_part_e_db_error_does_not_convert_to_zero,
        test_part_f_legitimate_zero_count,
        test_part_z_catalog_service_mock_pipeline,
        test_part_h_open_tickets_does_not_route_to_unfiltered_template,
    ]
    suite = unittest.TestSuite(unittest.FunctionTestCase(test) for test in functions)
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(CountResultContract))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
