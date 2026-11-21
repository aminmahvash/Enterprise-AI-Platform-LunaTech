"""Explicit operator action: refresh existing allowed sources, never CRM rows.

Uses the configured CRM connection once; DB identity and timeouts are checked.
No discovery expands tables/columns, approves relationships, or grants access.
Run with --apply to atomically update the existing catalog after verification.
Without --apply only the sanitized diagnostic summary is printed.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
TARGET = "LunaGroup_MSCRM"


def verified_catalog(base, columns, primary_keys, foreign_keys, checked_at):
    """Pure merge: retain the allowlist and keep SQL/CRM evidence distinct."""
    result = deepcopy(base)
    for logical, spec in result["tables"].items():
        matches = [r for r in columns if r["object_name"] == spec["physical_name"]]
        schemas = {r["schema_name"] for r in matches}
        if len(schemas) != 1:
            raise ValueError("metadata_source_missing_or_ambiguous")
        by_column = {r["column_name"].lower(): r for r in matches}
        if len(by_column) != len(matches):
            raise ValueError("metadata_duplicate_column")
        if any(c.lower() not in by_column for c in spec["columns"]):
            raise ValueError("catalog_column_not_observed")
        schema = next(iter(schemas))
        spec["schema"] = schema
        spec["sql_object_kind"] = matches[0]["object_kind"]
        spec["metadata_status"] = "verified_visible_metadata"
        spec["metadata_verified_at"] = checked_at
        spec["enabled"] = spec.get("enabled", True)
        spec["column_metadata"] = {
            c: {k: by_column[c.lower()][k] for k in
                ("data_type", "max_length", "precision", "scale", "is_nullable")}
            for c in spec["columns"]
        }
        pk = sorted([r for r in primary_keys if r["schema_name"] == schema
                     and r["object_name"] == spec["physical_name"]], key=lambda r: r["key_ordinal"])
        spec["primary_key"] = {"status": "verified_sql_constraint" if pk else "unconfirmed",
                               "columns": [r["column_name"] for r in pk]}
        spec["sql_foreign_keys"] = [r for r in foreign_keys if
            r["schema_name"] == schema and r["object_name"] == spec["physical_name"]]
        # A SQL type/constraint supplies no Dynamics OptionSet/security/time semantics.
        spec["crm_semantics"] = {k: "unconfirmed" for k in
            ("record_permissions", "field_permissions", "optionsets", "timezone", "currency")}
    result["catalog_version"] = "sha256:" + hashlib.sha256(
        json.dumps(result["tables"], sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    result["metadata_checked_at"] = checked_at
    return result


def connection_settings():
    from dotenv import dotenv_values
    from dotenv.parser import parse_stream
    from app.core.config import Settings
    names = ("sql_host", "sql_port", "sql_database", "sql_default_database", "sql_username",
             "sql_password", "sql_auth_mode", "sql_driver", "sql_encrypt", "sql_trust_server_certificate",
             "sql_connect_timeout", "sql_query_timeout")
    values = {k.lower(): v for k, v in dotenv_values(ROOT / ".env").items() if k.lower() in names}
    seen = {}
    with (ROOT / ".env").open(encoding="utf-8") as stream:
        for item in parse_stream(stream):
            if item.error:
                raise ValueError("configuration_parse_failed")
            if item.key and item.key.lower() in names:
                key = item.key.lower()
                if key in seen and seen[key] != item.value:
                    raise ValueError("ambiguous_sql_configuration")
                seen[key] = item.value
    for key, value in os.environ.items():
        if key.lower() in names:
            if key.lower() in values and value != values[key.lower()]:
                raise ValueError("ambiguous_sql_environment")
            values[key.lower()] = value
    cfg = {n: values.get(n, Settings.model_fields[n].default) for n in names}
    for name in ("sql_port", "sql_connect_timeout", "sql_query_timeout"):
        value = cfg[name]
        if isinstance(value, str) and value.isdigit():
            value = int(value)
        if type(value) is not int or value <= 0:
            raise ValueError("invalid_sql_bounds")
        cfg[name] = value
    if cfg["sql_database"] != TARGET or cfg["sql_default_database"] not in ("", TARGET):
        raise ValueError("configured_database_mismatch")
    if cfg["sql_auth_mode"] != "sql" or not all(cfg[k] for k in ("sql_host", "sql_username", "sql_password")):
        raise ValueError("prior_sql_account_unconfirmed")
    cfg["sql_server_address"] = cfg["sql_host"] + ("," + str(cfg["sql_port"]) if cfg["sql_port"] != 1433 else "")
    return SimpleNamespace(**cfg)


def save_catalog(path, original, result):
    if path.read_bytes() != original:
        raise ValueError("catalog_changed_during_refresh")
    temporary = path.with_name(path.name + '.refresh.tmp')
    created = False
    try:
        with temporary.open('x',encoding='utf-8',newline='\n') as f:
            created = True
            json.dump(result,f,ensure_ascii=False,indent=2)
            f.write('\n')
        if path.read_bytes() != original:
            raise ValueError('catalog_changed_during_refresh')
        temporary.replace(path)
    finally:
        if created:
            temporary.unlink(missing_ok=True)


def run(apply=False):
    logging.disable(logging.CRITICAL)  # Never emit driver/settings details.
    from app.sql.client import SqlClient, _build_connection_string
    from app.sql_agent.catalog import get_active_sources
    import pyodbc
    path = ROOT / "backend/app/schema_catalog.json"
    original = path.read_bytes()
    base = json.loads(original)
    if base.get("database") != TARGET:
        raise ValueError("catalog_database_mismatch")
    selection = get_active_sources()
    names = tuple(spec["physical_name"] for spec in selection.sources.values())
    if not names or len(set(names)) != len(names):
        raise ValueError("catalog_source_names_invalid")
    # Selection can narrow the catalog; no unselected source gets a read probe.
    marks = ",".join("?" for _ in names)
    sql_from = (" FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id "
                "JOIN sys.columns c ON c.object_id=o.object_id "
                "JOIN sys.types t ON t.user_type_id=c.user_type_id "
                f"WHERE o.type IN ('U','V') AND o.name IN ({marks})")
    conn = cursor = None
    cleanup_failed = False
    try:
        settings = connection_settings()
        parts = SqlClient(settings)._build_conn_kwargs()
        if any(any(ch in str(v) for ch in ';\r\n') for v in parts.values()):
            raise ValueError("ambiguous_connection_serialization")
        parts["timeout"] = "10"
        conn = pyodbc.connect(_build_connection_string(parts), timeout=10, readonly=True, autocommit=False)
        conn.timeout = 30
        if conn.timeout != 30:
            raise ValueError("query_timeout_unconfirmed")
        cursor = conn.cursor()
        def rows(sql, params=()):
            cursor.execute(sql, params)
            columns = [c[0] for c in cursor.description]
            return [dict(zip(columns, tuple(r))) for r in cursor.fetchall()]
        if rows("SELECT DB_NAME() AS current_database")[0]["current_database"] != TARGET:
            raise ValueError("connected_database_mismatch")
        permissions = rows("SELECT IS_SRVROLEMEMBER('sysadmin') AS sysadmin, "
            "IS_MEMBER('db_owner') AS db_owner, HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','CONTROL') AS db_control, "
            "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','INSERT') AS db_insert, "
            "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','UPDATE') AS db_update, "
            "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','DELETE') AS db_delete")[0]
        columns, total = [], None
        for page in range(5):
            batch = rows("SELECT s.name AS schema_name,o.name AS object_name,o.type_desc AS object_kind, "
                "c.column_id,c.name AS column_name,t.name AS data_type,c.max_length,c.precision,c.scale,c.is_nullable, "
                "COUNT_BIG(*) OVER() AS total_columns" + sql_from +
                " ORDER BY s.name,o.name,c.column_id OFFSET ? ROWS FETCH NEXT 1000 ROWS ONLY", (*names,page*1000))
            totals = {r["total_columns"] for r in batch}
            if batch and (len(totals) != 1 or (total is not None and totals != {total})):
                raise ValueError("metadata_changed_during_refresh")
            if batch and total is None:
                total = batch[0]["total_columns"]
            columns.extend(batch)
            if len(batch) < 1000:
                break
        if total != len(columns) or len({(r['schema_name'],r['object_name'],r['column_id']) for r in columns}) != total:
            raise ValueError("metadata_incomplete_or_duplicated")
        pk = rows("SELECT TOP (1000) s.name AS schema_name,o.name AS object_name,c.name AS column_name,ic.key_ordinal "
            "FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id "
            "JOIN sys.indexes i ON i.object_id=o.object_id AND i.is_primary_key=1 "
            "JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id "
            "JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id "
            f"WHERE o.type IN ('U','V') AND o.name IN ({marks}) ORDER BY s.name,o.name,ic.key_ordinal", names)
        fk = rows("SELECT TOP (1000) s.name AS schema_name,o.name AS object_name,k.name AS constraint_name, "
            "c.name AS column_name,rs.name AS target_schema,ro.name AS target_object,rc.name AS target_column, "
            "k.is_disabled,k.is_not_trusted FROM sys.foreign_keys k "
            "JOIN sys.foreign_key_columns kc ON kc.constraint_object_id=k.object_id "
            "JOIN sys.objects o ON o.object_id=k.parent_object_id JOIN sys.schemas s ON s.schema_id=o.schema_id "
            "JOIN sys.columns c ON c.object_id=o.object_id AND c.column_id=kc.parent_column_id "
            "JOIN sys.objects ro ON ro.object_id=k.referenced_object_id JOIN sys.schemas rs ON rs.schema_id=ro.schema_id "
            "JOIN sys.columns rc ON rc.object_id=ro.object_id AND rc.column_id=kc.referenced_column_id "
            f"WHERE o.type IN ('U','V') AND o.name IN ({marks}) ORDER BY s.name,o.name,k.name,kc.constraint_column_id", names)
        if len(pk) >= 1000 or len(fk) >= 1000:
            raise ValueError("constraint_metadata_may_be_truncated")
        checked_at = datetime.now(timezone.utc).isoformat()
        selected_base = dict(base, tables={name:base['tables'][name] for name in selection.sources})
        refreshed = verified_catalog(selected_base, columns, pk, fk, checked_at)
        result = deepcopy(base)
        result['tables'].update(refreshed['tables'])
        result['metadata_checked_at'] = checked_at
        result['catalog_version'] = "sha256:" + hashlib.sha256(
            json.dumps(result['tables'],sort_keys=True,ensure_ascii=False).encode('utf-8')).hexdigest()
        probes = []
        for logical, active in selection.sources.items():
            spec = result['tables'][logical]
            def qi(name):
                return '[' + name.replace(']', ']]') + ']'
            obj = qi(spec['schema']) + '.' + qi(spec['physical_name'])
            allowed = active['columns']
            projection = ','.join(qi(c) for c in allowed) if allowed else '1 AS readable'
            rows('SELECT TOP (0) ' + projection + ' FROM ' + obj)
            field = active.get('id_column') or (allowed[0] if allowed else None)
            sample = rows('SELECT TOP (1) ' + (qi(field) if field else '1 AS readable') + ' FROM ' + obj)
            probes.append({'source':spec['physical_name'],'projection_readable':True,
                           'allowed_column_count':len(allowed),'bounded_probe_rows':len(sample)})
    finally:
        for resource in (cursor, conn):
            if resource is not None:
                try:
                    resource.close()
                except Exception:
                    cleanup_failed = True
    if cleanup_failed:
        raise ValueError("sql_cleanup_failed")
    if apply:
        save_catalog(path,original,result)
    return {'database':TARGET,'success':True,'catalog_updated':apply,'metadata_columns':total,
            'catalog_version':result['catalog_version'],'permissions':permissions,'read_probes':probes,
            'record_security_verified':False,'metadata_shared_snapshot':'not_established'}


if __name__ == '__main__':
    sys.path[:0] = [str(ROOT/'backend'),str(ROOT/'backend/.venv/Lib/site-packages')]
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.apply),ensure_ascii=True))
    except Exception as exc:
        # Only fixed operator codes; raw pyodbc/pydantic exceptions are private.
        code = str(exc) if type(exc) is ValueError and str(exc).isascii() and str(exc).replace('_','').isalnum() else 'metadata_refresh_failed'
        print(json.dumps({'success':False,'error':code,'error_type':type(exc).__name__}))
        raise SystemExit(1)
