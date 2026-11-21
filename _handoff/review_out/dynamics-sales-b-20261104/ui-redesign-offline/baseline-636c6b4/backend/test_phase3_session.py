"""Phase 3 session/request identity contract (synthetic, isolated).

Run: backend\\.venv\\Scripts\\python.exe backend\\test_phase3_session.py

Covers mission §4/§10.1: server-minted ids, stable 422 validation, no
shared "default" session, single generation per request, id echo in
ChatResponse + stream_started, ask/stream parity, independence of id-less
requests. No real SQL/model/network (fail-closed stubs); no fixture DDL.

Explicit non-goal (open defect, see W1 in test_phase3_verify.py): a random
id is not ownership; presenting another session id still grants access
until trusted-principal enforcement lands.
"""

from __future__ import annotations

import re
import sys
import uuid
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, "backend")

import test_phase3_verify as V  # noqa: E402
from app.services.session_ids import (  # noqa: E402
    REQUEST_INVALID_CODE,
    SESSION_INVALID_CODE,
    classify_request_id,
    classify_session_id,
    new_request_id,
    new_session_id,
    resolve_service_session_id,
)
from test_golden import build_chat_service  # noqa: E402

FAILURES: list[str] = []


def check(label, actual, expected):
    if actual == expected:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def check_true(label, cond, detail=""):
    if cond:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {str(detail)[:240]}")
        FAILURES.append(label)


UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _app(service):
    from fastapi import FastAPI
    from app.api import chat as chat_api
    from app.core.container import get_container

    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    return app


def test_helpers():
    print("S0) helper units")
    check("session ok", classify_session_id(str(uuid.uuid4()))[0], "ok")
    check("session upper ok", classify_session_id("AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE")[0], "ok")
    for bad in ["", "   ", "default", "abc", "x" * 36, "{12345678-1234-1234-1234-123456789012}",
                "12345678-1234-1234-1234-12345678901", "  \u200c "]:
        check(f"session invalid {bad!r:.12}", classify_session_id(bad)[0], "invalid")
    check("session missing", classify_session_id(None)[0], "missing")
    check("request ok uuid", classify_request_id(str(uuid.uuid4()))[0], "ok")
    check("request ok short", classify_request_id("abc123_X-9")[0], "ok")
    for bad in ["", "   ", "a" * 65, "has space", "semi;colon", "uni\u200cX" * 30]:
        check(f"request invalid {bad!r:.12}", classify_request_id(bad)[0], "invalid")
    check("request missing", classify_request_id(None)[0], "missing")
    check_true("mint session shape", bool(UUID_RE.match(new_session_id())), new_session_id())
    check_true("mint request shape", bool(re.fullmatch(r"[0-9a-f]{12}", new_request_id())), "")
    check_true("mint unique", new_session_id() != new_session_id(), "")
    check("service none mints", bool(UUID_RE.match(resolve_service_session_id(None))), True)
    check("service passthrough", resolve_service_session_id("keep-me"), "keep-me")


def test_service_no_default():
    print("S1) service never shares a default session")
    with V._stubs():
        s1 = build_chat_service()
        r1 = s1.ask("آخرین تیکت آلفا", session_id=None)
        r2 = s1.ask("آخرین تیکت آلفا", session_id=None)
        check_true("minted uuid", bool(UUID_RE.match(r1.session_id)), r1.session_id)
        check_true("independent", r1.session_id != r2.session_id, (r1.session_id, r2.session_id))
        check_true("no default leak", "default" not in (r1.session_id, r2.session_id), "")
        # Follow-up with the RETURNED id continues the same session.
        r3 = s1.ask("مالکش کیه؟", session_id=r1.session_id)
        check_true("returned id continues", "Owner Alpha" in (r3.answer or ""), (r3.answer or "")[:160])
        # ask/stream interpret an id identically.
        s2 = build_chat_service()
        base = s2.ask("آخرین تیکت بتا", session_id=None)
        sid = base.session_id
        a_ask = s2.ask("وضعیتش چیه؟", session_id=sid)
        s3 = build_chat_service()
        base = s3.ask("آخرین تیکت بتا", session_id=None)
        _m, _a, _e = V.T._run_stream(s3, "وضعیتش چیه؟", base.session_id)
        check_true("ask/stream parity",
                   "T-B1" in (a_ask.answer or "") and "T-B1" in _a, ((a_ask.answer or "")[:120], _a[:120]))


def _fake_full_provider(text="متن مصنوعی."):
    """Provider double with chat() + stream_chat() (no model/network)."""
    from types import SimpleNamespace
    from app.providers.base import ModelResponse, StreamChunk

    def _chat(messages, system=None, max_tokens=None, **kwargs):
        return ModelResponse(content=text, usage=None, provider="synthetic-test",
                             model="synthetic-test")

    def _stream(messages, system=None, max_tokens=None, **kwargs):
        yield StreamChunk(content=text, usage=None)

    return SimpleNamespace(name="synthetic-test", model="synthetic-test",
                           chat=_chat, stream_chat=_stream)


def test_api_validation():
    print("S2) API validation + echo")
    from fastapi import FastAPI
    from starlette.testclient import TestClient
    from app.api import chat as chat_api
    from app.core.container import get_container

    service = build_chat_service()
    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    client = TestClient(app, raise_server_exceptions=False)
    with V._stubs(), patch.object(service._router, "get_selected_provider",
                                  return_value=_fake_full_provider()):
        # Absent session id -> minted + echoed; follow-up continues it.
        r1 = client.post("/api/chat", json={"question": "آخرین تیکت آلفا"})
        check("minted 200", r1.status_code, 200)
        minted = r1.json().get("session_id") or ""
        check_true("minted shape", bool(UUID_RE.match(minted)), minted)
        check_true("request echoed", bool(r1.json().get("request_id")), r1.json())
        r2 = client.post("/api/chat", json={"question": "مالکش کیه؟", "session_id": minted})
        check_true("echoed id continues", "Owner Alpha" in (r2.json().get("answer") or ""), "")
        # Explicit valid id passes through verbatim (single generation).
        mine = str(uuid.uuid4())
        r3 = client.post("/api/chat", json={"question": "سلام", "session_id": mine})
        check("passthrough", r3.json().get("session_id"), mine)
        # Invalid ids -> stable 422 without reflecting the input.
        for payload in [{"question": "سلام", "session_id": ""},
                        {"question": "سلام", "session_id": "   "},
                        {"question": "سلام", "session_id": "default"},
                        {"question": "سلام", "session_id": "x" * 200},
                        {"question": "سلام", "request_id": "has space"}]:
            r = client.post("/api/chat", json=payload)
            check(f"422 {str(payload.get('session_id', payload.get('request_id')))!r:.14}", r.status_code, 422)
            body = r.text
            check_true("no reflection", all(str(v or "") not in body for v in payload.values() if v), body[:200])
            check_true("stable code", SESSION_INVALID_CODE in body or REQUEST_INVALID_CODE in body, body[:200])
        # Stream without request id -> minted; stream_started carries both ids.
        import json as _json
        events = []
        with client.stream("POST", "/api/chat/stream",
                           json={"question": "سلام", "session_id": mine}) as resp:
            check("stream minted 200", resp.status_code, 200)
            for line in resp.iter_lines():
                if line.startswith("data:"):
                    events.append(_json.loads(line[len("data:"):].strip()))
        first = next((e for e in events if e.get("type") == "stream_started"), {})
        check_true("started has session", first.get("session_id") == mine, first)
        check_true("started has request", bool(first.get("request_id")), first)
        # Malformed session on stream -> 422 before any SSE frame.
        r = client.post("/api/chat/stream", json={"question": "سلام", "session_id": "bogus!!",
                                                  "request_id": str(uuid.uuid4())})
        check("stream 422", r.status_code, 422)
        check_true("no sse body", "text/event-stream" not in r.headers.get("content-type", ""), r.headers)


def test_registry_guards():
    print("S3) duplicate/cancel/slot guards")
    from app.api import chat as chat_api
    from app.core.config import get_settings
    from app.services.gates import stream_gate

    check("unknown cancel", chat_api.cancel_chat_stream("no-such-id"),
          {"cancelled": False, "request_id": "no-such-id"})
    # Lease roundtrip on the real gate: acquire, release, re-acquire, and a
    # repeated release that stays a counted no-op instead of corrupting.
    gate = stream_gate()
    first = gate.acquire(2, 2, 1.0, kind="s3")
    check_true("acquire", first is not None, "")
    check("release once", first.release(), "released")
    check("release twice counted", first.release(), "duplicate")
    second = gate.acquire(2, 2, 1.0, kind="s3")
    check_true("re-acquire", second is not None, "")
    second.release()
    snap = gate.stats()
    check_true("balanced", snap["acquired"] >= snap["released"] and snap["released"] >= 2, snap)
    # Exhaustion through the real HTTP gate: shrink capacity to one held
    # unit, then a new stream id must fail closed with 503 (duplicate ids
    # still get 409 even when full — covered in test_phase3_stream.py).
    settings = get_settings()
    saved_cap = settings.stream_max_concurrent
    saved_slot_timeout = settings.stream_slot_timeout_seconds
    settings.stream_max_concurrent = 1
    settings.stream_slot_timeout_seconds = 0.5
    try:
        held = gate.acquire(1, 0, 0.1, kind="s3-fill")
        check_true("prefill one unit", held is not None, "")
        try:
            from fastapi import FastAPI
            from starlette.testclient import TestClient
            from app.core.container import get_container
            service = build_chat_service()
            app = FastAPI()
            app.include_router(chat_api.router, prefix="/api")
            app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
            client = TestClient(app, raise_server_exceptions=False)
            r = client.post("/api/chat/stream", json={"question": "سلام", "session_id": str(uuid.uuid4()),
                                                      "request_id": str(uuid.uuid4())})
            check("exhausted 503", r.status_code, 503)
        finally:
            if held is not None:
                held.release()
    finally:
        settings.stream_max_concurrent = saved_cap
        settings.stream_slot_timeout_seconds = saved_slot_timeout


def main():
    test_helpers()
    test_service_no_default()
    test_api_validation()
    test_registry_guards()
    print(f"SESSION: {len(FAILURES)} failures")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
