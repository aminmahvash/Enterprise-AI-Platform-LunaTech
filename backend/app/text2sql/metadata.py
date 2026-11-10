"""Selected-source technical inventory. Outputs are never execution grants."""
from __future__ import annotations

import json
from contextlib import closing
from uuid import uuid4

from app.text2sql.catalog import ident, load_installation
from app.text2sql.fixture import connection
from app.text2sql.reader import ReadError
from app.text2sql.validation import Query

COLUMNS = """SELECT o.type AS Kind, c.column_id, c.name, t.name AS DataType,
    c.max_length, c.precision, c.scale, c.is_nullable, c.is_computed
    FROM sys.objects o
    JOIN sys.schemas s ON o.schema_id = s.schema_id
    JOIN sys.columns c ON o.object_id = c.object_id
    JOIN sys.types t ON c.user_type_id = t.user_type_id
    WHERE s.name = ? AND o.name = ? AND o.type IN ('U', 'V')
    ORDER BY c.column_id"""

KEYS = """SELECT ix.name, ix.is_primary_key, ix.is_unique_constraint, ic.key_ordinal, c.name
    FROM sys.objects o
    JOIN sys.schemas s ON o.schema_id = s.schema_id
    JOIN sys.indexes ix ON o.object_id = ix.object_id
    JOIN sys.index_columns ic ON ix.object_id = ic.object_id AND ix.index_id = ic.index_id
    JOIN sys.columns c ON ic.object_id = c.object_id AND ic.column_id = c.column_id
    WHERE s.name = ? AND o.name = ? AND o.type IN ('U', 'V')
      AND ix.is_unique = 1 AND ix.is_disabled = 0 AND ix.has_filter = 0
      AND ix.is_hypothetical = 0 AND ic.key_ordinal > 0
    ORDER BY ix.name, ic.key_ordinal"""

RELATIONSHIPS = """SELECT f.name, fs.name AS FromSchema, fo.name AS FromTable, fc.name AS FromColumn,
    ts.name AS ToSchema, too.name AS ToTable, tc.name AS ToColumn, m.constraint_column_id
    FROM sys.foreign_keys f
    JOIN sys.foreign_key_columns m ON f.object_id = m.constraint_object_id
    JOIN sys.objects fo ON m.parent_object_id = fo.object_id
    JOIN sys.objects too ON m.referenced_object_id = too.object_id
    JOIN sys.schemas fs ON fo.schema_id = fs.schema_id
    JOIN sys.schemas ts ON too.schema_id = ts.schema_id
    JOIN sys.columns fc ON fc.object_id = fo.object_id AND fc.column_id = m.parent_column_id
    JOIN sys.columns tc ON tc.object_id = too.object_id AND tc.column_id = m.referenced_column_id
    WHERE fs.name = ? AND fo.name = ? AND ts.name = ? AND too.name = ?
      AND f.is_disabled = 0 AND f.is_not_trusted = 0
    ORDER BY f.name, m.constraint_column_id"""


def _inventory(rows):
    return [dict(zip(rows.columns, row)) for row in rows.rows]


def extract_sqlserver(reader, selected, *, authorization_check):
    """For an existing approved metadata operator; no new grants or row data."""
    if not reader.live or authorization_check() is not True:
        raise ReadError("permission")
    requested = [tuple(ident(part) for part in name.split(".")) for name in selected]
    if not 1 <= len(requested) <= 10 or len(set(requested)) != len(requested):
        raise ValueError("Select 1–10 unique metadata sources")
    if any(len(name) != 2 for name in requested):
        raise ValueError("Use schema.object")
    request_id = str(uuid4())

    def read(sql, values):
        if authorization_check() is not True:
            raise ReadError("permission")
        result = reader.execute(Query(sql, values, ()), request_id, stage="technical_metadata")
        if result.capped:
            raise ValueError("Technical inventory exceeded the bounded query; review selected scope")
        return _inventory(result)

    sources = {}
    for schema, table in requested:
        columns = read(COLUMNS, (schema, table))
        sources[f"{schema}.{table}"] = {
            "object_kind": columns[0]["Kind"] if columns else "unconfirmed",
            "columns": columns,
            "keys": read(KEYS, (schema, table)) if columns else [],
        }
    relations = [edge for source in requested for target in requested
                 for edge in read(RELATIONSHIPS, source + target)]
    return {"engine": "sqlserver", "execution_approved": False,
            "request_id": request_id, "sources": sources, "foreign_keys": relations}


def write_fixture_inventory(catalog_path, output):
    installation = load_installation(catalog_path, environment="fixture")
    inventory = {}
    with closing(connection(installation)) as conn:
        for spec in installation.sources.values():
            table = ident(spec["table"])
            columns = conn.execute(f"PRAGMA dbo.table_info([{table}])").fetchall()
            inventory[f"dbo.{table}"] = {
                "object_kind": "table",
                "columns": [{"column": name, "type": sql_type, "nullable": not bool(required)}
                            for _, name, sql_type, required, _, _ in columns],
                "keys": [{"column": name, "ordinal": ordinal} for _, name, _, _, _, ordinal in columns if ordinal],
                "foreign_keys": [list(row) for row in conn.execute(f"PRAGMA dbo.foreign_key_list([{table}])")],
            }
    data = {"engine": "sqlite_fixture", "execution_approved": False, "sources": inventory}
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
