"""Direct, read-only SQL Server smoke test for deployment verification.

This intentionally bypasses the LLM and the RAG pipeline.  It proves whether
the project's own ``SqlClient`` can execute the exact Incident count required
by the deployment acceptance test.

Run from project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_sql_client.py
"""

from __future__ import annotations

import sys
import time

sys.path.insert(0, "backend")

from app.core.config import get_settings
from app.sql.client import SqlClient


def main() -> int:
    settings = get_settings()
    client = SqlClient(settings)
    ping = client.ping()
    print(f"SQL connection: {ping.get('status')}")
    if ping.get("status") != "ok":
        print(f"NOT VERIFIED: {ping.get('detail', 'SQL Server unavailable')}")
        return 2

    database = settings.sql_default_database or settings.sql_database or None
    incident = client.resolve_table("incident", database=database)
    if incident.lower() not in {name.lower() for name in client.list_tables(database=database)}:
        print("NOT VERIFIED: table 'incident' is not visible to the read-only SQL login.")
        return 2

    sql = f"SELECT COUNT(*) AS total_count FROM {client.qualified_table(incident, database=database)}"
    started = time.perf_counter()
    result = client.exec_readonly(sql, max_rows=1, timeout=settings.sql_query_timeout)
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    count = result["rows"][0].get("total_count") if result.get("rows") else None
    print("Route: SQL")
    print(f"SQL: {sql}")
    print(f"Actual DB Result: {count}")
    print(f"sql_execution_time_ms: {elapsed_ms}")
    print(f"row_count: {len(result.get('rows', []))}")
    print(f"Final Answer: The actual {incident} record count is {count}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
