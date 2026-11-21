"""Explicit personal-admin pilot, loopback only; normal application auth is unchanged.

Run with an explicitly selected installed/approved local model. Approval expires
after one hour; restart is an explicit renewal. No settings file is changed.
This mode does NOT implement Dynamics per-user record or field permissions.
"""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path


def require_operator_record_authorization():
    # The existing PersonalSqlGrant only approves catalog names; it does not
    # enforce Dynamics record/field permissions. The current real-data test
    # requires that enforcement and a verified read-only SQL account. Do not
    # create the former blanket operator grant as a substitute for either.
    raise PermissionError(
        "Real-data local panel is blocked: Dynamics record/field authorization "
        "is not implemented and a read-only SQL account must be verified."
    )


def create_operator_app(model: str, week_start: int = 5):
    if type(week_start) is not int or week_start not in range(7):
        raise ValueError("Invalid week start")
    require_operator_record_authorization()
    from app.core.config import get_settings
    from app.core.provider_policy import validate_provider_request
    settings = get_settings()
    validate_provider_request("local", model, settings)
    if settings.sql_database != "LunaGroup_MSCRM":
        raise ValueError("Personal pilot requires the approved database")
    from app.sql_agent.catalog import PersonalSqlGrant, get_active_sources, require_pilot_data_access
    snapshot = get_active_sources()
    if not snapshot.sources:
        raise ValueError("No active catalog sources")
    expiry = datetime.now(timezone.utc) + timedelta(hours=1)
    grant = PersonalSqlGrant("LunaGroup_MSCRM", snapshot.catalog_version,
        tuple((f"{s['schema']}.{s['physical_name']}", tuple(s['columns'])) for s in snapshot.sources.values()), expiry)
    from dataclasses import replace
    require_pilot_data_access(replace(snapshot, access_grant=grant))
    from app.core.auth import Principal, get_current_principal

    @dataclass(frozen=True)
    class Operator(Principal):
        sql_grant: PersonalSqlGrant | None = None
        week_start: int = 5

    principal = Operator("personal_sql_operator", "LunaGroup_MSCRM", "local_operator", grant, week_start)
    # Runtime-only, bounded allowlist; get_authorized_principal still checks it.
    settings.pilot_allowlist_json = json.dumps({principal.pair_key(): expiry.isoformat()})
    settings.default_provider = "local"
    settings.ollama_model = model
    settings.sql_agent_provider_mode = "local"
    settings.sql_agent_max_rows = min(settings.sql_agent_max_rows, 20)
    settings.pilot_mode = True
    settings.pilot_allowed_providers = "local"
    settings.ollama_dev_unlimited_wait = False
    settings.ollama_timeout = min(settings.ollama_timeout, 180) if settings.ollama_timeout > 0 else 180
    settings.pilot_allow_files = False
    settings.cors_origins = "http://127.0.0.1:18000"
    from app.main import create_app
    import logging
    logging.getLogger("app.sql.client").setLevel(logging.WARNING)
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from fastapi.staticfiles import StaticFiles
    app = create_app()
    app.dependency_overrides[get_current_principal] = lambda: principal

    @app.middleware("http")
    async def personal_boundary(request: Request, call_next):
        if (request.client is None or request.client.host not in {"127.0.0.1", "::1"}
                or request.headers.get("host") != "127.0.0.1:18000"
                or any(h in request.headers for h in ("forwarded", "x-forwarded-for", "x-forwarded-host"))):
            return JSONResponse(status_code=403, content={"detail": "Local operator only"})
        if request.method not in {"GET", "HEAD"} and request.headers.get("origin") != "http://127.0.0.1:18000":
            return JSONResponse(status_code=403, content={"detail": "Local panel origin required"})
        # No files, RAG, dashboard queries or background jobs in this entrypoint.
        allowed = {"/api/chat", "/api/chat/stream", "/api/chat/cancel", "/api/chat/models",
                   "/api/health", "/api/llm/health"}
        if request.url.path.startswith("/api/") and request.url.path not in allowed:
            return JSONResponse(status_code=403, content={"detail": "Outside personal SQL pilot"})
        return await call_next(request)

    dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise ValueError("Build the existing frontend first")
    app.mount("/", StaticFiles(directory=dist, html=True), name="personal_panel")
    # The normal API root is registered before StaticFiles.
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) != "/" or getattr(r, "name", "") == "personal_panel"]
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--model")
    mode.add_argument("--mock", action="store_true", help="Synthetic data/model; no .env, CRM or LLM connection")
    parser.add_argument("--week-start", type=int, choices=range(7), default=5,
                        help="Python weekday: Monday=0, Saturday=5")
    args = parser.parse_args()
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    import uvicorn
    if args.mock:
        from app.sql_agent.mock_pilot import create_mock_app
        pilot_app = create_mock_app()
    else:
        pilot_app = create_operator_app(args.model, args.week_start)
    uvicorn.run(pilot_app, host="127.0.0.1", port=18000,
                workers=1, reload=False, proxy_headers=False, access_log=False)
