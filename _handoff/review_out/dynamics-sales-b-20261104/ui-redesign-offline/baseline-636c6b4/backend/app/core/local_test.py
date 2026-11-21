"""Opt-in adapter for the existing API, reachable only through local Vite.

The browser cannot supply an identity. A per-launch capability stays between
the two loopback servers; IIS requests continue through normal authentication.
"""
import hashlib
import hmac
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path


def build_id():
    root = Path(__file__).resolve().parents[3]
    paths = [root / 'backend/run_production.py', root / 'frontend/vite.config.js']
    for directory in ('backend/app', 'frontend/src'):
        paths.extend(sorted((root / directory).rglob('*.py' if directory.startswith('backend') else '*')))
    digest = hashlib.sha256()
    for path in paths:
        if path.is_file() and '__pycache__' not in path.parts:
            digest.update(str(path.relative_to(root)).replace('\\', '/').encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def install_local_test(app, settings):
    if os.environ.get('LUNATECH_LOCAL_TEST') != '1':
        return
    capability = os.environ.get('LUNATECH_LOCAL_CAPABILITY', '')
    if len(capability) < 40 or settings.backend_host != '127.0.0.1' or settings.backend_port != 8000:
        raise RuntimeError('Invalid explicit local test configuration.')
    from fastapi import HTTPException, Request
    from fastapi.responses import JSONResponse
    from app.core.auth import Principal
    from app.sql.client import SqlAgentReadOnlyClient
    from app.sql_agent.catalog import PersonalSqlGrant, get_active_sources, require_pilot_data_access
    from dataclasses import replace
    connection = SqlAgentReadOnlyClient(settings)._connect()
    connection.close()
    snapshot = get_active_sources()
    if not snapshot.sources:
        raise RuntimeError('No approved SQL sources.')
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    grant = PersonalSqlGrant('LunaGroup_MSCRM', snapshot.catalog_version,
        tuple((f"{spec['schema']}.{spec['physical_name']}", tuple(spec['columns']))
              for spec in snapshot.sources.values()), expires)
    require_pilot_data_access(replace(snapshot, access_grant=grant))

    @dataclass(frozen=True)
    class LocalOperator(Principal):
        sql_grant: PersonalSqlGrant | None = None
        week_start: int = 5

    principal = LocalOperator('local_sql_test_operator', 'LunaGroup_MSCRM', 'local_vite_capability', grant)
    settings.pilot_mode = True
    settings.pilot_dynamic_local_models = True
    settings.pilot_incident_status_templates = True
    settings.pilot_dev_stub_auth = False
    settings.pilot_allow_files = False
    settings.pilot_allowed_providers = 'local'
    settings.pilot_allowlist_json = json.dumps({principal.pair_key(): expires.isoformat()})
    settings.sql_agent_max_rows = min(settings.sql_agent_max_rows, 20)
    startup_build = build_id()

    @app.middleware('http')
    async def local_identity(request: Request, call_next):
        supplied = request.headers.get('x-lunatech-local-test', '')
        if supplied and supplied.isascii() and hmac.compare_digest(supplied, capability):
            if (request.client is None or request.client.host != '127.0.0.1'
                    or request.headers.get('host') != '127.0.0.1:8000'
                    or any(h in request.headers for h in ('forwarded', 'x-forwarded-for', 'x-forwarded-host'))
                    or (request.headers.get('origin') not in (None, 'http://127.0.0.1:5173'))
                    or (request.method not in ('GET', 'HEAD') and request.headers.get('origin') != 'http://127.0.0.1:5173')):
                return JSONResponse(status_code=403, content={'detail': 'Local Vite boundary rejected'})
            if datetime.now(timezone.utc) >= expires:
                return JSONResponse(status_code=403, content={'detail': 'Local test authorization expired; rerun start_local.bat'})
            request.state.authenticated_principal = principal
            request.state.local_test_authorized = True
            if request.url.path == '/api/files' and request.method == 'GET':
                # This identity has no file permissions; its authorized list is empty.
                return JSONResponse(content={'files': []})
            if request.url.path.startswith('/api/') and not (
                    request.url.path.startswith('/api/chat')
                    or request.url.path.startswith('/api/llm/connection')
                    or request.url.path in ('/api/local-pilot', '/api/local-identity', '/api/llm/health')):
                return JSONResponse(status_code=403, content={'detail': 'Outside the approved local SQL scope'})
        return await call_next(request)

    def require_local(request):
        if not getattr(request.state, 'local_test_authorized', False):
            raise HTTPException(status_code=401, detail='Local test capability required')

    @app.get('/api/local-pilot')
    def info(request: Request):
        require_local(request)
        return {'local_test': True, 'mock_mode': False, 'identity': principal.user_id,
                'model': settings.ollama_model, 'build_id': startup_build, 'expires_at': expires.isoformat(),
                'data_access_ready': True, 'files_enabled': False, 'sql_account_readonly': True,
                'scope': 'all rows of approved catalog sources; approved columns only',
                'dynamics_user_permissions': False}

    @app.get('/api/local-identity')
    def identity(request: Request):
        require_local(request)
        return {'user_id': principal.user_id, 'organization_id': principal.organization_id,
                'auth_source': principal.auth_source, 'data_access_ready': True}
