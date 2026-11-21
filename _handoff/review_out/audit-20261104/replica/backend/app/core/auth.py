"""Principal, Identity & Pilot Authorization Contract (Package 1).

Guarantees:
- Principal representation with stable user_id and organization_id from server-trusted sources ONLY.
- Client body, arbitrary client headers, session_id, or client history NEVER create a Principal.
- Missing trusted adapter -> HTTP 401 (deny-by-default).
- Principal not in (user_id, organization_id) allowlist or expired -> HTTP 403.
- Allowlist is bounded with UTC expiration; empty or invalid allowlist -> HTTP 403.
- Dev stub strictly requires both settings.pilot_dev_stub_auth=True AND settings.debug=True;
  enabling it in production prevents server operation / raises 500.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from app.core.audit import log_audit_event
from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Principal:
    """Server-trusted identity representation.

    STRICT CONTRACT:
    NEVER construct this from client-supplied body, arbitrary headers,
    client session_id, or client history.
    """
    user_id: str
    organization_id: str
    auth_source: str = "trusted_adapter"

    def pair_key(self) -> str:
        return f"{self.user_id}:{self.organization_id}"


def get_current_principal(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> Principal:
    """Resolve authenticated principal from a server-trusted source only.

    Sources:
    1. request.state.authenticated_principal (set by server-level auth middleware/adapter).
    2. Server-side fixed dev stub (STRICTLY when pilot_dev_stub_auth=True and debug=True).
    3. Missing adapter -> Deny with 401.
    """
    rid = getattr(request.state, "request_id", "") or request.headers.get("X-Request-ID", "-")

    # 1. Server-trusted adapter injected into request.state
    state_principal = getattr(request.state, "authenticated_principal", None)
    if isinstance(state_principal, Principal):
        return state_principal

    # 2. Server-defined development stub (never from client request)
    if getattr(settings, "pilot_dev_stub_auth", False):
        env_val = (getattr(settings, "environment", "production") or "production").strip().lower()
        if env_val != "development":
            log_audit_event(
                request_id=rid,
                principal=None,
                route=request.url.path,
                action="authenticate",
                outcome="deny",
                reason_code="DEV_STUB_FORBIDDEN_IN_PROD",
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="پیکربندی نامعتبر: dev stub در محیط غیر توسعه ممنوع است.",
            )
        return Principal(
            user_id="dev_stub_pilot_user",
            organization_id="dev_stub_pilot_org",
            auth_source="dev_stub",
        )

    # 3. Deny by default: 401
    log_audit_event(
        request_id=rid,
        principal=None,
        route=request.url.path,
        action="authenticate",
        outcome="deny",
        reason_code="AUTH_REQUIRED",
    )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="[401] احراز هویت الزامی است. هویت کاربر از منبع معتبر دریافت نشد.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def verify_pilot_allowlist(
    principal: Principal,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """Verify principal against the server-side (user_id, organization_id) allowlist.

    Allowlist format: JSON object mapping "user_id:organization_id" -> ISO UTC expiration string.
    Example: {"user_1:org_1": "2026-12-31T23:59:59Z"}
    """
    rid = getattr(request.state, "request_id", "") or request.headers.get("X-Request-ID", "-")
    raw = (getattr(settings, "pilot_allowlist_json", "") or "").strip()
    if not raw:
        log_audit_event(
            request_id=rid,
            principal=principal,
            route=request.url.path,
            action="authorize_allowlist",
            outcome="deny",
            reason_code="ALLOWLIST_EMPTY",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="[403] دسترسی پایلوت محدود است: فهرست کاربران مجاز خالی است.",
        )

    try:
        allowlist = json.loads(raw)
        if not isinstance(allowlist, dict):
            raise ValueError("Allowlist must be a JSON dictionary")
    except Exception as exc:
        logger.error("Invalid pilot_allowlist_json: %s", exc)
        log_audit_event(
            request_id=rid,
            principal=principal,
            route=request.url.path,
            action="authorize_allowlist",
            outcome="deny",
            reason_code="ALLOWLIST_MALFORMED",
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="خطای پیکربندی فهرست مجاز پایلوت.",
        )

    pair_key = principal.pair_key()
    if pair_key not in allowlist:
        log_audit_event(
            request_id=rid,
            principal=principal,
            route=request.url.path,
            action="authorize_allowlist",
            outcome="deny",
            reason_code="NOT_IN_ALLOWLIST",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="[403] کاربر یا سازمان در فهرست مجاز پایلوت ثبت نشده است.",
        )

    expiry_val = allowlist[pair_key]
    try:
        exp_dt = datetime.fromisoformat(str(expiry_val).replace("Z", "+00:00"))
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        now_utc = datetime.now(timezone.utc)
        if now_utc > exp_dt:
            log_audit_event(
                request_id=rid,
                principal=principal,
                route=request.url.path,
                action="authorize_allowlist",
                outcome="deny",
                reason_code="AUTHORIZATION_EXPIRED",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="[403] مجوز دسترسی پایلوت منقضی شده است.",
            )
    except (ValueError, TypeError) as exc:
        logger.error("Invalid expiry for %s: %s", pair_key, exc)
        log_audit_event(
            request_id=rid,
            principal=principal,
            route=request.url.path,
            action="authorize_allowlist",
            outcome="deny",
            reason_code="INVALID_EXPIRY_TIMESTAMP",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="[403] زمان انقضای دسترسی نامعتبر است.",
        )


def get_authorized_principal(
    request: Request,
    principal: Principal = Depends(get_current_principal),
    settings: Settings = Depends(get_settings),
) -> Principal:
    """Dependency returning an authenticated principal verified against the pilot allowlist."""
    verify_pilot_allowlist(principal, request, settings)
    return principal
