"""Post-transfer acceptance checks. Run only on the target Server.

This script deliberately performs live SQL, provider, and API checks, so it
must not be used as a laptop unit test. It never writes to SQL Server.

Usage on the Server, from the project root:
    backend\\.venv\\Scripts\\python.exe scripts\\server_acceptance.py --direct-sql
    backend\\.venv\\Scripts\\python.exe scripts\\server_acceptance.py --api
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

BACKEND = str(Path(__file__).resolve().parent.parent / "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)


def direct_sql() -> int:
    from app.core.config import get_settings
    from app.sql.client import SqlClient

    settings = get_settings()
    client = SqlClient(settings)
    ping = client.ping()
    if ping.get("status") != "ok":
        print(f"FAIL SQL connection: {ping.get('detail', ping.get('status'))}")
        return 1
    database = settings.sql_default_database or settings.sql_database or None
    incident = client.resolve_table("incident", database=database)
    tables = {name.lower() for name in client.list_tables(database=database)}
    if incident.lower() not in tables:
        print("FAIL incident table is not visible to the read-only login")
        return 1
    sql = f"SELECT COUNT(*) AS total_count FROM {client.qualified_table(incident, database=database)}"
    started = time.perf_counter()
    result = client.exec_readonly(sql, max_rows=1, timeout=settings.sql_query_timeout)
    count = result["rows"][0].get("total_count") if result.get("rows") else None
    print("Route: SQL")
    print(f"SQL: {sql}")
    print(f"Actual DB Result: {count}")
    print(f"sql_execution_time_ms: {int((time.perf_counter() - started) * 1000)}")
    print(f"Final Answer: The actual {incident} record count is {count}.")
    return 0


def api_check() -> int:
    body = json.dumps({
        "question": "چند رکورد در جدول incident وجود دارد؟",
        "provider_mode": "local",
    }).encode("utf-8")
    request = urllib.request.Request(
        "http://127.0.0.1:8000/api/chat",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL API database-wide query: {type(exc).__name__}: {exc}")
        return 1
    meta = payload.get("meta") or {}
    ok = payload.get("kind") == "sql_global" and meta.get("query_executed") is True
    print(f"Route: {payload.get('kind')}")
    print(f"SQL: {meta.get('generated_sql')}")
    print(f"Actual DB Result: {(payload.get('table') or {}).get('rows')}")
    print(f"Final Answer: {payload.get('answer')}")
    print("PASS API database-wide query" if ok else "FAIL API did not execute global SQL")
    return 0 if ok else 1


def incident_tools_check() -> int:
    """Run deterministic ticket/count/latest tools against Server SQL only."""
    from app.services.incident_sql import IncidentSqlService

    service = IncidentSqlService()
    count, _meta = service.count_incidents()
    latest, latest_meta = service.latest_incidents(5)
    print(f"Count: {count}")
    print(f"Latest SQL: {latest_meta.get('generated_sql')}")
    print(f"Latest rows: {len(latest)}")
    print("PASS incident deterministic SQL tools" if len(latest) <= 5 else "FAIL latest tool row limit")
    return 0 if len(latest) <= 5 else 1


def incident_analytics_check() -> int:
    """Live read-only checks for owner and date deterministic tools."""
    from datetime import date

    from app.services.incident_sql import IncidentSqlService

    service = IncidentSqlService()
    owners, owners_meta = service.top_owners(10)
    today_count, today, today_meta = service.count_by_date(date.today())
    print(f"Top owners SQL: {owners_meta.get('generated_sql')}")
    print(f"Top owners rows: {len(owners)}")
    print(f"Today ({today.isoformat()}) count: {today_count}")
    print(f"Today SQL: {today_meta.get('generated_sql')}")
    print("PASS deterministic owner/date analytics tools")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run live deployment acceptance checks on the target Server only")
    parser.add_argument("--direct-sql", action="store_true", help="execute the required direct COUNT through SqlClient")
    parser.add_argument("--api", action="store_true", help="call /api/chat with the incident count question")
    parser.add_argument("--incident-tools", action="store_true", help="execute deterministic incident count/latest SQL tools")
    parser.add_argument("--incident-analytics", action="store_true", help="execute deterministic owner/date SQL tools")
    args = parser.parse_args()
    if not args.direct_sql and not args.api and not args.incident_tools and not args.incident_analytics:
        parser.error("select a Server acceptance check")
    status = 0
    if args.direct_sql:
        status |= direct_sql()
    if args.api:
        status |= api_check()
    if args.incident_tools:
        status |= incident_tools_check()
    if args.incident_analytics:
        status |= incident_analytics_check()
    return status


if __name__ == "__main__":
    raise SystemExit(main())
