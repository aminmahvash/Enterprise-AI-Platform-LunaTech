"""Explicit loopback test identity, with data authorization denied by default.

This serves the actual panel and API contract. It provides no synthetic data,
SQL grant, Dynamics impersonation or alternate execution pipeline.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path


def build_id():
    root = Path(__file__).resolve().parents[3]
    paths = [root / 'backend/run_sql_pilot.py', Path(__file__).resolve()]
    paths += [root / ('backend/app/' + p) for p in (
        'api/chat.py', 'core/auth.py', 'sql/client.py', 'sql/safety.py',
        'services/chat_service.py', 'sql_agent/agent.py', 'sql_agent/catalog.py',
        'sql_agent/prompts.py', 'sql_agent/validator.py', 'schema_catalog.json')]
    paths += sorted((root / 'frontend/dist').rglob('*'))
    digest = hashlib.sha256()
    for path in paths:
        if path.is_file():
            digest.update(str(path.relative_to(root)).replace('\\', '/').encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def create_local_test_app(model, port):
    from fastapi import Depends, FastAPI, Request
    from fastapi.responses import JSONResponse
    from fastapi.staticfiles import StaticFiles
    from app.core.config import get_settings
    from app.core.auth import Principal, get_authorized_principal
    from app.core.provider_policy import validate_provider_request
    from app.api import chat
    settings = get_settings()
    validate_provider_request('local', model, settings)
    if type(port) is not int or not 18001 <= port <= 18010:
        raise ValueError('Local panel port is outside the dedicated range')
    origin = f'http://127.0.0.1:{port}'
    principal = Principal('local_sql_test_operator', 'LunaGroup_MSCRM', 'explicit_loopback_entrypoint')
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    # Settings mutations are confined to this explicitly launched process.
    import json
    settings.pilot_mode = True
    settings.pilot_dev_stub_auth = False
    settings.pilot_allowlist_json = json.dumps({principal.pair_key(): expires.isoformat()})
    settings.default_provider = 'local'
    settings.ollama_model = model
    app = FastAPI(title='LunaTech explicit local SQL test')
    app.include_router(chat.router, prefix='/api')
    startup_build = build_id()

    @app.middleware('http')
    async def local_boundary(request: Request, call_next):
        if (request.client is None or request.client.host != '127.0.0.1'
                or request.headers.get('host') != f'127.0.0.1:{port}'
                or any(h in request.headers for h in ('forwarded', 'x-forwarded-for', 'x-forwarded-host'))
                or (request.method not in ('GET', 'HEAD') and request.headers.get('origin') != origin)):
            return JSONResponse(status_code=403, content={'detail': 'Direct loopback local-test access only'})
        request.state.authenticated_principal = principal
        if request.url.path.startswith('/api/') and request.url.path != '/api/local-pilot':
            if datetime.now(timezone.utc) >= expires:
                return JSONResponse(status_code=403, content={'detail': 'Local test authorization expired'})
            # Principal identification does not grant CRM record/field access.
            # Stop before route dependencies, CRM lookup, LLM or executor.
            if request.url.path != '/api/local-identity':
                return JSONResponse(status_code=403, content={
                    'detail': 'مجوز رکوردی و فیلدی هویت تست پیاده‌سازی نشده است؛ اجرای SQL واقعی مسدود است.',
                    'code': 'LOCAL_DATA_AUTHORIZATION_REQUIRED'})
        return await call_next(request)

    @app.get('/api/local-identity')
    def identity(current=Depends(get_authorized_principal)):
        return {'user_id': current.user_id, 'organization_id': current.organization_id,
                'auth_source': current.auth_source, 'data_access_ready': False}

    @app.get('/api/local-pilot')
    def info():
        return {'local_test': True, 'mock_mode': False, 'identity': principal.user_id,
                'model': model, 'build_id': startup_build, 'expires_at': expires.isoformat(),
                'data_access_ready': False, 'blockers': ['RECORD_FIELD_AUTHORIZATION_NOT_IMPLEMENTED']}

    dist = Path(__file__).resolve().parents[3] / 'frontend/dist'
    if not (dist / 'index.html').is_file():
        raise ValueError('Existing frontend build is missing')
    app.mount('/', StaticFiles(directory=dist, html=True), name='explicit_local_panel')
    return app
