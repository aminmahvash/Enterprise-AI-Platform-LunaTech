"""Phase 3 provider-stream sanitized delivery + registry lifecycle (synthetic).

Run: backend\\.venv\\Scripts\\python.exe backend\\test_phase3_stream.py

Contract under test (mission §5/§6/§10.1):
- Raw provider text is NEVER emitted: bounded buffer -> whole-buffer mask
  -> single sanitized chunk. No chunk, history entry, meta, source, log or
  error carries unreviewed provider bytes.
- Caps live in config (interim conservative defaults, documented there):
  stream_buffer_max_chars (chars), stream_buffer_timeout_seconds (s),
  stream_queue_maxsize (events), stream_queue_timeout_seconds (s),
  stream_max_concurrent + stream_slot_timeout_seconds.
- Overflow/timeout fail closed with a generic Persian message + stable code
  + request id; the raw buffer is discarded; nothing is committed.
- Duplicate active request_id -> 409 before SSE; cleanup removes only the
  run's own entry; exhaustion -> 503; client abort propagates as cancel.

No real SQL/model/network (fail-closed stubs + synthetic providers).
HTTP disconnect is exercised in-process (early close); real-browser timing
remains deployment-unknown and is reported as such.
"""

from __future__ import annotations

import sys
import threading
import time
import uuid
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, "backend")

import test_phase3_verify as V  # noqa: E402
from app.providers.base import ModelResponse, StreamChunk  # noqa: E402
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


def _provider(chunks, block_on=None, observe=None, entered=None):
    """Synthetic provider: fixed chunks, optional gate, no model/network."""
    def _gen(messages, system=None, max_tokens=None, **kwargs):
        if entered is not None:
            entered.set()
        for i, text in enumerate(chunks):
            if observe is not None:
                observe.append(("chunk", i))
            yield StreamChunk(content=text, usage=None)
            if block_on is not None and i == 0:
                block_on.wait(timeout=30)

    def _chat(messages, system=None, max_tokens=None, **kwargs):
        return ModelResponse(content="".join(chunks), usage=None,
                             provider="synthetic-test", model="synthetic-test")

    return SimpleNamespace(name="synthetic-test", model="synthetic-test",
                           chat=_chat, stream_chat=_gen)


def _collect(service, provider, **kw):
    from app.services.chat_service import ChatService
    args = dict(messages=[{"role": "user", "content": "q"}], system="s",
                max_tokens=10, cancel_event=None, request_id="t",
                max_chars=20000, timeout_seconds=5.0)
    args.update(kw)
    return ChatService._collect_provider_buffer(provider, **args)


def test_collect_units():
    print("B0) collector units")
    svc = build_chat_service()
    out, text, usage, tokens = _collect(svc, _provider(["hello ", "world"]))
    check("completed", (out, text, tokens), ("completed", "hello world", 2))
    ev = threading.Event()
    ev.set()
    out, text, _u, _t = _collect(svc, _provider(["x"]), cancel_event=ev)
    check("preset cancel", (out, text), ("cancelled", ""))
    rel = threading.Event()
    out, text, _u, _t = _collect(svc, _provider(["a", "b"], block_on=rel),
                                 timeout_seconds=1.2)
    rel.set()
    check("timeout", (out, text), ("timeout", ""))
    out, text, _u, _t = _collect(svc, _provider(["0123456789ABCDEF"]), max_chars=10)
    check("overflow", (out, text), ("overflow", ""))

    def _boom(messages, system=None, max_tokens=None, **kwargs):
        yield StreamChunk(content="x", usage=None)
        raise RuntimeError("synthetic provider failure")

    prov = SimpleNamespace(name="synthetic-test", model="synthetic-test",
                           chat=lambda *a, **k: None, stream_chat=_boom)
    try:
        _collect(svc, prov)
        check_true("error propagates", False, "")
    except RuntimeError:
        check_true("error propagates", True, "")


def test_split_battery():
    print("B1) split-secret battery through stream_ask")
    syn = "SyntheticPass123!"
    cases = [
        # (chunks, must_absent, must_present)
        (["رمز عبور Synth", "eticPass123! تمام"], [syn, "SyntheticPass123"], ["رمز عبور", "تمام"]),
        (["رمز عبور ", "SyntheticPass123!"], [syn], ["رمز عبور"]),
        (["user: synthetic_user_9 pass: AB", "C12 و token: ZZ", "99!! پایان"],
         [syn, "ABC12", "ZZ99", "synthetic_user_9"], ["user:", "پایان"]),
        (["a", "b", f"password: {syn}", "c"], [syn], ["password:"]),
    ]
    for i, (chunks, absent, present) in enumerate(cases):
        service = build_chat_service()
        sid = f"b1-{i}-{uuid.uuid4().hex[:6]}"
        with V._stubs():
            with patch.object(service._router, "get_selected_provider",
                              return_value=_provider(chunks)):
                events = list(service.stream_ask("سلام", session_id=sid, request_id=f"b1-{i}"))
        emitted = [e.get("content", "") for e in events if e.get("type") == "chunk"]
        joined = "".join(emitted)
        check_true(f"case {i} redacted", all(s not in joined for s in absent), joined[:200])
        check_true(f"case {i} preserved", all(s in joined for s in present), joined[:200])
        history = service._sessions.get(sid)
        check_true(f"case {i} history clean", all(s not in str(history) for s in absent), "")


def _app(service):
    from fastapi import FastAPI
    from app.api import chat as chat_api
    from app.core.container import get_container

    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    return app


def _settings_patch(**kw):
    """Temporarily override cached-settings attributes (restored after)."""
    from app.core.config import get_settings

    settings = get_settings()
    saved = {k: getattr(settings, k) for k in kw}
    for k, v in kw.items():
        setattr(settings, k, v)
    return settings, saved


def _restore_settings(saved):
    from app.core.config import get_settings

    settings = get_settings()
    for k, v in saved.items():
        setattr(settings, k, v)


def test_http_overflow_timeout():
    print("B2) HTTP overflow/timeout fail closed")
    import json as _json
    from starlette.testclient import TestClient
    service = build_chat_service()
    client = TestClient(_app(service), raise_server_exceptions=False)
    sid = str(uuid.uuid4())
    with V._stubs():
        with patch.object(service._router, "get_selected_provider",
                          return_value=_provider(["z" * 500])):
            _, saved = _settings_patch(stream_buffer_max_chars=100)
            try:
                events = []
                with client.stream("POST", "/api/chat/stream",
                                   json={"question": "سلام", "session_id": sid,
                                         "request_id": "b2-overflow"}) as resp:
                    check("overflow http 200 (sse started)", resp.status_code, 200)
                    for line in resp.iter_lines():
                        if line.startswith("data:"):
                            events.append(_json.loads(line[len("data:"):].strip()))
            finally:
                _restore_settings(saved)
        err = next((e for e in events if e.get("type") == "error"), {})
        check("overflow code", err.get("code"), "output_limit_exceeded")
        check_true("overflow generic fa", "سقف مجاز" in (err.get("message") or ""), err)
        check_true("overflow no raw", "z" * 20 not in str(events), "")
        rel = threading.Event()
        with patch.object(service._router, "get_selected_provider",
                          return_value=_provider(["x"], block_on=rel)):
            _, saved = _settings_patch(stream_buffer_timeout_seconds=1.2)
            try:
                events = []
                with client.stream("POST", "/api/chat/stream",
                                   json={"question": "سلام", "session_id": sid,
                                         "request_id": "b2-timeout"}) as resp:
                    for line in resp.iter_lines():
                        if line.startswith("data:"):
                            events.append(_json.loads(line[len("data:"):].strip()))
            finally:
                _restore_settings(saved)
                rel.set()
        err = next((e for e in events if e.get("type") == "error"), {})
        check("timeout code", err.get("code"), "generation_timeout")
        check_true("timeout has rid", err.get("request_id") == "b2-timeout", err)


def test_http_cancel_and_reuse():
    print("B3) HTTP cancel mid-stream + id reuse")
    import json as _json
    from starlette.testclient import TestClient
    service = build_chat_service()
    holder_client = TestClient(_app(service), raise_server_exceptions=False)
    main_client = TestClient(_app(service), raise_server_exceptions=False)
    sid = str(uuid.uuid4())
    rel = threading.Event()
    entered = threading.Event()
    with V._stubs():
        with patch.object(service._router, "get_selected_provider",
                          return_value=_provider(["part one. ", "part two."],
                                                 block_on=rel, entered=entered)):
            got = {}

            def _consume():
                events = []
                with holder_client.stream("POST", "/api/chat/stream",
                                          json={"question": "سلام", "session_id": sid,
                                                "request_id": "b3-cancel"}) as resp:
                    for line in resp.iter_lines():
                        if line.startswith("data:"):
                            events.append(_json.loads(line[len("data:"):].strip()))
                got["events"] = events

            t = threading.Thread(target=_consume)
            t.start()
            check_true("producer entered", entered.wait(timeout=15), "")
            r = main_client.post("/api/chat/stream/b3-cancel/cancel")
            check("cancel accepted", r.json().get("cancelled"), True)
            rel.set()
            t.join(timeout=30)
            check_true("consumer joined", not t.is_alive(), "")
            events = got.get("events", [])
            done = next((e for e in events if e.get("type") == "done"), {})
            check("done cancelled", done.get("cancelled"), True)
            check_true("no chunk delivered", not [e for e in events if e.get("type") in ("chunk", "token")], events)
            # History holds no unreviewed text.
            history = service._sessions.get(sid)
            check_true("history clean", not [m for m in history if m.get("role") == "assistant"], history)
            # Id reusable afterwards.
            r2 = main_client.post("/api/chat", json={"question": "آخرین تیکت آلفا",
                                                     "session_id": sid, "request_id": "b3-reuse"})
            check("reuse 200", r2.status_code, 200)


def test_duplicate_409():
    print("B4) duplicate active request_id -> 409, no overwrite")
    import json as _json
    from starlette.testclient import TestClient
    # Method note: this in-process TestClient delivers response frames only
    # at completion, so mid-flight choreography keys off server-side
    # signals (registry entry, provider-entered) instead of client reads.
    # Incremental browser delivery stays deployment-unknown.
    service = build_chat_service()
    holder_client = TestClient(_app(service), raise_server_exceptions=False)
    main_client = TestClient(_app(service), raise_server_exceptions=False)
    sid = str(uuid.uuid4())
    rel = threading.Event()
    entered = threading.Event()
    with V._stubs():
        with patch.object(service._router, "get_selected_provider",
                          return_value=_provider(["slow. "], block_on=rel, entered=entered)):
            holder = {}
            holder_errs = []

            def _hold():
                try:
                    events = []
                    with holder_client.stream("POST", "/api/chat/stream",
                                              json={"question": "سلام", "session_id": sid,
                                                    "request_id": "b4-dup"}) as resp:
                        for line in resp.iter_lines():
                            if line.startswith("data:"):
                                events.append(_json.loads(line[len("data:"):].strip()))
                    holder["events"] = events
                except Exception as exc:  # noqa: BLE001 - surfaced, never hidden
                    holder_errs.append(f"{type(exc).__name__}: {exc}")

            t = threading.Thread(target=_hold)
            t.start()
            check_true("provider entered", entered.wait(timeout=15), "")
            from app.api import chat as chat_api
            deadline = time.monotonic() + 15
            live = False
            while time.monotonic() < deadline:
                if "b4-dup" in chat_api._ACTIVE_STREAMS:
                    live = True
                    break
                time.sleep(0.05)
            check_true("first run registered", live, "")
            check_true("holder thread clean", not holder_errs, holder_errs)
            r = main_client.post("/api/chat/stream", json={"question": "سلام", "session_id": sid,
                                                           "request_id": "b4-dup"})
            check("duplicate 409", r.status_code, 409)
            check_true("duplicate fixed detail", "شناسه" in r.text or "در حال اجرا" in r.text, r.text[:200])
            # Original run was never overwritten: releasing the gate lets it
            # finish normally afterwards.
            rel.set()
            t.join(timeout=30)
            check_true("holder joined", not t.is_alive(), "")
            check_true("holder completed", any(e.get("type") == "done" for e in holder.get("events", [])), holder.get("events"))
            check_true("registry cleaned", "b4-dup" not in chat_api._ACTIVE_STREAMS, "")


def test_disconnect_propagates():
    """B5) abandoned stream terminates bounded + cleans up.

    Topology finding (Starlette 0.41.3, sync generator served via the
    threadpool): an early client close does NOT promptly cancel the run —
    cancellation propagates only through the explicit cancel endpoint or
    generator teardown. The abandoned run therefore finishes bounded
    (queue slices, provider caps) and then cleans up. This test proves the
    bounded termination and cleanup; prompt cancel-on-disconnect stays
    deployment-unknown and is reported as such.
    """
    from starlette.testclient import TestClient
    service = build_chat_service()
    holder_client = TestClient(_app(service), raise_server_exceptions=False)
    main_client = TestClient(_app(service), raise_server_exceptions=False)
    sid = str(uuid.uuid4())
    rel = threading.Event()
    entered = threading.Event()
    abandoned = threading.Event()
    holder_errs = []
    with V._stubs():
        with patch.object(service._router, "get_selected_provider",
                          return_value=_provider(["part one. "], block_on=rel, entered=entered)):
            def _hold():
                try:
                    with holder_client.stream("POST", "/api/chat/stream",
                                              json={"question": "سلام", "session_id": sid,
                                                    "request_id": "b5-disc"}) as resp:
                        # Wait until told to abandon: do NOT read to the end
                        # (this client buffers frames until completion, so
                        # reads cannot choreograph mid-flight).
                        abandoned.wait(timeout=60)
                except Exception as exc:  # noqa: BLE001 - surfaced, never hidden
                    holder_errs.append(f"{type(exc).__name__}: {exc}")

            t = threading.Thread(target=_hold)
            t.start()
            # In-flight proof is server-side (entered + registry).
            check_true("provider entered", entered.wait(timeout=15), "")
            from app.api import chat as chat_api
            deadline = time.monotonic() + 15
            live = False
            while time.monotonic() < deadline:
                if "b5-disc" in chat_api._ACTIVE_STREAMS:
                    live = True
                    break
                time.sleep(0.05)
            check_true("run registered", live, "")
            # Abandon while the provider is still blocked (rel unset).
            abandoned.set()
            t.join(timeout=60)
            check_true("holder thread clean", not holder_errs, holder_errs)
            check_true("holder joined", not t.is_alive(), "")
            # The orphaned run must still terminate and clean up bounded
            # (provider gate expiry + queue slices), then free the id.
            deadline = time.monotonic() + 60
            cleaned = False
            while time.monotonic() < deadline:
                if "b5-disc" not in chat_api._ACTIVE_STREAMS:
                    cleaned = True
                    break
                time.sleep(0.2)
            check_true("registry cleaned", cleaned, "")
            r = main_client.post("/api/chat", json={"question": "آخرین تیکت آلفا",
                                                    "session_id": sid, "request_id": "b5-reuse"})
            check("reuse 200", r.status_code, 200)


def main():
    test_collect_units()
    test_split_battery()
    test_http_overflow_timeout()
    test_http_cancel_and_reuse()
    test_duplicate_409()
    test_disconnect_propagates()
    print(f"STREAM: {len(FAILURES)} failures")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
