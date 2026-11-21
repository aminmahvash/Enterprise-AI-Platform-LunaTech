"""Server-side session/request identity helpers (single responsibility).

Contract (see mission §4 / §10.1):
- A missing (absent/``None``) session/request id means "mint one server-side".
- An empty, whitespace-only or malformed id is rejected with stable
  validation — never silently converted into a new or shared session.
- The wire format matches the current frontend: ``crypto.randomUUID()``
  (36-char hyphenated hex) for sessions; request ids are short tokens.
- Generation happens exactly once per request: the HTTP layer resolves ids
  and the service layer reuses them verbatim (it mints only when it receives
  ``None`` from a direct caller). No shared ``"default"`` session exists.

A random id is NOT ownership: access by a presented session id stays open
until trusted-principal enforcement lands. This module only fixes identity
shape/uniqueness, never authorization.
"""

from __future__ import annotations

import re
import uuid

# 8-4-4-4-12 hex, any version/variant, no braces. Matches frontend UUIDs.
SESSION_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

# Short opaque tokens: frontend UUIDs, legacy 12-hex server ids.
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

SESSION_INVALID_MESSAGE = "شناسه نشست نامعتبر است."
SESSION_INVALID_CODE = "invalid_session_id"
REQUEST_INVALID_MESSAGE = "شناسه درخواست نامعتبر است."
REQUEST_INVALID_CODE = "invalid_request_id"


def new_session_id() -> str:
    """Mint a fresh server-side session id (frontend-compatible UUID)."""
    return str(uuid.uuid4())


def new_request_id() -> str:
    """Mint a fresh server-side request id (legacy 12-hex shape)."""
    return uuid.uuid4().hex[:12]


def classify_session_id(value: object) -> tuple[str, str | None]:
    """Return ``(status, normalized)`` for a session id candidate.

    ``missing`` for absent/``None`` (caller mints); ``ok`` with the stripped
    value when it matches the wire format; otherwise ``invalid``.
    """
    if value is None:
        return "missing", None
    text = str(value).strip()
    if not text:
        return "invalid", None
    if SESSION_ID_RE.match(text):
        return "ok", text
    return "invalid", None


def classify_request_id(value: object) -> tuple[str, str | None]:
    """Return ``(status, normalized)`` for a request id candidate."""
    if value is None:
        return "missing", None
    text = str(value).strip()
    if not text:
        return "invalid", None
    if REQUEST_ID_RE.match(text):
        return "ok", text
    return "invalid", None


def resolve_service_session_id(session_id: str | None) -> str:
    """Service-layer session resolution (exactly-once generation).

    ``None`` (direct caller without a session) mints one fresh id. Any
    provided value passes through verbatim: the HTTP layer validates shape
    first, so the service never silently rewrites or shares sessions.
    """
    if session_id is None:
        return new_session_id()
    return session_id
