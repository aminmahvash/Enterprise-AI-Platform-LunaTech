"""Bounded live dependency checks; never reads CRM business records."""
from __future__ import annotations

import argparse
import json
import logging
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))


def check(model=None):
    # No exception text, connection strings or raw settings may reach stdout.
    logging.disable(logging.CRITICAL)
    from app.core.config import get_settings
    from app.core.provider_policy import validate_provider_request
    from app.sql.client import SqlAgentReadOnlyClient
    from app.sql_agent.catalog import get_active_sources
    settings = get_settings()
    selected_model = model or settings.ollama_model
    if settings.sql_database != 'LunaGroup_MSCRM':
        print('DEPENDENCY_BLOCKED reason=UNAPPROVED_DATABASE')
        return 2
    validate_provider_request('local', selected_model, settings)
    snapshot = get_active_sources()
    if not snapshot.sources:
        print('DEPENDENCY_BLOCKED reason=EMPTY_CATALOG_SELECTION')
        return 2
    conn = cursor = None
    try:
        if not settings.sql_agent_readonly_dsn.strip():
            print('DEPENDENCY_BLOCKED reason=SQL_AGENT_READONLY_DSN_REQUIRED')
            return 2
        conn = SqlAgentReadOnlyClient(settings)._connect()
        if type(settings.sql_agent_timeout) is not int or settings.sql_agent_timeout <= 0:
            raise ValueError('Invalid timeout')
        conn.timeout = settings.sql_agent_timeout
        cursor = conn.cursor()
        cursor.execute('SELECT DB_NAME()')
        if cursor.fetchone()[0] != 'LunaGroup_MSCRM':
            raise ValueError('Unexpected database')
        print('SQL_CONNECTION_OK database=LunaGroup_MSCRM')
        cursor.execute("SELECT IS_SRVROLEMEMBER('sysadmin'), "
                       "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','CONTROL'), "
                       "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','INSERT'), "
                       "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','UPDATE'), "
                       "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','DELETE'), "
                       "HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','ALTER')")
        flags = tuple(cursor.fetchone())
        # All-zero database flags still do not prove object-level read-only rights.
        if any(v != 0 for v in flags):
            print('DEPENDENCY_BLOCKED reason=EXECUTION_ACCOUNT_HAS_WRITE_PERMISSIONS')
            return 2
        print('SQL_ACCOUNT_READONLY=YES identity=lunatech_local_reader')
        checked = 0
        for source in snapshot.sources.values():
            cursor.execute(
                'SELECT c.name FROM sys.objects o '
                'JOIN sys.schemas s ON s.schema_id=o.schema_id '
                'JOIN sys.columns c ON c.object_id=o.object_id '
                'WHERE s.name=? AND o.name=? ORDER BY c.column_id',
                (source.get('schema'), source['physical_name']))
            rows = cursor.fetchmany(1001)
            if len(rows) > 1000:
                raise ValueError('Metadata limit exceeded')
            names = {row[0].lower() for row in rows}
            if not rows or any(col.lower() not in names for col in source['columns']):
                print('DEPENDENCY_BLOCKED reason=CATALOG_METADATA_MISMATCH')
                return 2
            checked += len(source['columns'])
        print(f'CATALOG_METADATA_OK sources={len(snapshot.sources)} columns={checked}')
    finally:
        for resource in (cursor, conn):
            if resource is not None:
                try:
                    resource.close()
                except Exception:
                    print('SQL_CLEANUP_FAILED')
    url = settings.ollama_base_url.rstrip('/')
    parts = urlsplit(url)
    if (parts.scheme != 'http' or parts.hostname not in ('127.0.0.1', 'localhost')
            or parts.port != 11434 or parts.username or parts.password
            or parts.query or parts.fragment):
        print('DEPENDENCY_BLOCKED reason=OLLAMA_NOT_APPROVED_LOOPBACK')
        return 2
    with urllib.request.urlopen(url + '/api/tags', timeout=10) as response:
        installed = {item.get('name') for item in json.load(response).get('models', [])}
    print('OLLAMA_HTTP_OK')
    if selected_model not in installed:
        print('DEPENDENCY_BLOCKED reason=SELECTED_MODEL_NOT_INSTALLED')
        return 2
    print('SELECTED_MODEL_INSTALLED=true')
    print('DATA_SCOPE_VERIFIED=approved_catalog_columns_all_rows owner_approved=true')
    print('DEPENDENCY_CHECKS_OK business_records_read=0 inference_calls=0')
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--model')
    args = parser.parse_args()
    try:
        exit_code = check(args.model)
    except Exception as exc:
        # The class is useful for diagnosis; the driver/body/setting text is not.
        print('DEPENDENCY_CHECK_FAILED type=' + type(exc).__name__ + ' detail=WITHHELD')
        exit_code = 2
    raise SystemExit(exit_code)
