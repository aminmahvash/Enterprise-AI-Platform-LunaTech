"""Minimal structured security audit logger (Package 1).

Guarantees:
- Structured event logging (JSON/key-value) for authorization decisions.
- Fields: timestamp_utc, request_id, principal, organization, route,
  action/intent, outcome (allow/deny), reason_code.
- Strictly NEVER logs: question text, answer text, customer names,
  credentials, tokens, connection strings, or raw file content.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

audit_logger = logging.getLogger("security.audit")


def log_audit_event(
    request_id: str,
    principal: Any | None,
    route: str,
    action: str,
    outcome: str,  # "allow" | "deny"
    reason_code: str,
    organization_id: str | None = None,
    user_id: str | None = None,
    extra_safe_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Emit a structured security audit event."""
    ts = datetime.now(timezone.utc).isoformat()
    
    # Resolve principal identifiers
    u_id = user_id
    o_id = organization_id
    if principal is not None:
        u_id = getattr(principal, "user_id", u_id)
        o_id = getattr(principal, "organization_id", o_id)

    event = {
        "timestamp_utc": ts,
        "request_id": str(request_id or "-"),
        "user_id": str(u_id or "anonymous"),
        "organization_id": str(o_id or "-"),
        "route": str(route or "-"),
        "action": str(action or "-"),
        "outcome": str(outcome or "-"),
        "reason_code": str(reason_code or "-"),
    }
    if extra_safe_meta:
        # Only allow explicitly safe non-sensitive keys
        safe_keys = {"status_code", "elapsed_ms", "provider", "model", "record_count"}
        for k, v in extra_safe_meta.items():
            if k in safe_keys:
                event[k] = v

    audit_logger.info(
        "[AUDIT] %s",
        json.dumps(event, ensure_ascii=False),
    )
    return event
