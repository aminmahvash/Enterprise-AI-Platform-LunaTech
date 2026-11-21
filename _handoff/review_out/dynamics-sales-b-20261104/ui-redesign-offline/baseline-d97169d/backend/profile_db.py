"""Database profile for speed optimization (metadata ONLY, NOT run by default).

Reads ONLY catalog metadata for the 9 catalog tables through the existing
shared SqlClient (same settings, same read-only guard):
  - approximate record counts from sys.dm_db_partition_stats (never COUNT(*));
  - index names, types and key columns from sys.indexes/sys.index_columns;
  - DATABASEPROPERTYEX(DB_NAME(), 'Updateability') (read-only replica?) and
    sys.databases.is_read_committed_snapshot_on.

It NEVER reads or prints record data (no row contents, no customer names,
no literals from tables). Every query is a single SELECT that passes the
shared validate_select guard; any item that fails (e.g. missing permission)
is reported as unknown instead of aborting the script.

Run (owner, needs the real database):
    backend\\.venv\\Scripts\\python.exe backend\\profile_db.py
"""

from __future__ import annotations

import sys

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


def _run(client, sql: str, timeout: float):
    """Single metadata SELECT; returns rows list or None on any failure."""
    try:
        result = client.exec_readonly(sql, params=None, max_rows=500, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - report unknown, keep going
        print(f"  unknown ({type(exc).__name__})")
        return None
    return result.get("rows", []) if isinstance(result, dict) else None


def main() -> int:
    from app.core.config import get_settings
    from app.sql.client import SqlClient
    from app.sql_agent import catalog

    settings = get_settings()
    timeout = float(getattr(settings, "sql_query_timeout", 30) or 30)
    client = SqlClient(settings)
    print(f"tables={len(catalog.table_names())} timeout={timeout}s (metadata only)")

    for key in catalog.table_names():
        physical = catalog.physical_name(key)
        print(f"\n[{key}] physical={physical}")
        # Approximate heap/clustered row count (no COUNT(*) scan).
        rows = _run(
            client,
            "SELECT SUM(p.row_count) AS n FROM sys.dm_db_partition_stats AS p "
            f"WHERE p.object_id = OBJECT_ID(N'dbo.{physical}') AND p.index_id IN (0, 1)",
            timeout,
        )
        if rows is None:
            continue
        try:
            print(f"  rows~={(rows[0] or {}).get('n')}")
        except Exception:  # noqa: BLE001
            print("  rows~=?")
        # Indexes + key columns (schema metadata, never record data).
        idx = _run(
            client,
            "SELECT i.name AS index_name, i.type_desc AS index_type, "
            "COL_NAME(ic.object_id, ic.column_id) AS column_name, "
            "ic.key_ordinal AS key_position FROM sys.indexes AS i "
            "JOIN sys.index_columns AS ic ON i.object_id = ic.object_id "
            "AND i.index_id = ic.index_id "
            f"WHERE i.object_id = OBJECT_ID(N'dbo.{physical}') "
            "ORDER BY i.index_id, ic.key_ordinal",
            timeout,
        )
        if idx is None:
            continue
        if not idx:
            print("  indexes: (none visible)")
        for entry in idx:
            print(f"  index={entry.get('index_name')} type={entry.get('index_type')} "
                  f"key={entry.get('column_name')} pos={entry.get('key_position')}")

    print("\n[database]")
    rows = _run(client, "SELECT DATABASEPROPERTYEX(DB_NAME(), 'Updateability') AS updateability", timeout)
    if rows is not None:
        print(f"  updateability={(rows[0] or {}).get('updateability') if rows else '?'}")
    rows = _run(client, "SELECT is_read_committed_snapshot_on AS rcs FROM sys.databases WHERE name = DB_NAME()", timeout)
    if rows is not None:
        print(f"  is_read_committed_snapshot_on={(rows[0] or {}).get('rcs') if rows else '?'}")
    print("\nDONE (metadata only; no record data read or printed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
