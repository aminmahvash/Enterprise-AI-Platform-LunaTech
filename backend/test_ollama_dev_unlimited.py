"""Dev-only unlimited wait for local Ollama (synthetic, no real model/network).

Run: backend\\.venv\\Scripts\\python.exe backend\\test_ollama_dev_unlimited.py

Covers the OLLAMA_DEV_UNLIMITED_WAIT contract (default OFF):
- T0 config: flag defaults False; 0 is still rejected for ollama_read_timeout
  and stream_buffer_timeout_seconds (startup ValidationError, reproduced).
- T1 default collector still enforces its deadline (timeout, empty text).
- T2 dev + local Ollama passes the old deadline (None deadline completes).
- T3 flag ON has no effect on cloud providers (deadline still enforced).
- T4 Ollama timeouts: dev forces read=None on ask + stream paths while
  connect is preserved; default keeps finite read.
- T5 cancellation works while waiting for the first chunk and between
  chunks, including with a None deadline (bounded polling, no unbounded
  queue.get/join).
- T6 output caps (overflow) still enforced with a None deadline.
- T7 whole-buffer masking preserved; timeout/overflow commit nothing.
- T8 pump + lease cleanup after completion, error and cancel (released
  exactly once, pump_exited set, no thread leak).

NOTE: the shipped .env sets OLLAMA_READ_TIMEOUT=0 which fails config
validation at startup (see T0). This harness sets the process env override
OLLAMA_READ_TIMEOUT=90 before the first get_settings() call; fix the .env
the same way (or unset it) to boot the backend.

No real SQL/model/network. Short sleeps only (no 60/90s waits).
Failure exits nonzero.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import uuid
from types import SimpleNamespace
from unittest.mock import patch

# Must precede the first get_settings() call: env overrides .env file values.
os.environ["OLLAMA_READ_TIMEOUT"] = os.environ.get("OLLAMA_READ_TIMEOUT") or "90"

sys.path.insert(0, "backend")

from app.providers.base import StreamChunk  # noqa: E402
from app.services.gates import acquire_provider, provider_gate  # noqa: E402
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


def _settings_patch(**kw):
    from app.core.config import get_settings

    settings = get_settings()
    saved = {k: getattr(settings, k) for k in kw}
    for k, v in kw.items():
        setattr(settings, k, v)
    return saved


def _settings_restore(saved):
    from app.core.config import get_settings

    settings = get_settings()
    for k, v in saved.items():
        setattr(settings, k, v)


def _fake_provider(name, chunks=None, first_delay=0.0, block_on=None,
                   entered=None, fail=None):
    """Synthetic stream_chat: optional first-chunk delay, optional block."""
    chunks = list(chunks or [])

    def _gen(messages, system=None, max_tokens=None, **kwargs):
        if entered is not None:
            entered.set()
        if fail is not None:
            yield StreamChunk(content="partial", usage=None)
            raise fail
        if first_delay:
            time.sleep(first_delay)
        for i, text in enumerate(chunks):
            yield StreamChunk(content=text, usage=None)
            if block_on is not None and i == 0:
                block_on.wait(timeout=30)
        yield StreamChunk(content="", usage=None, done=True)

    def _chat(messages, system=None, max_tokens=None, **kwargs):
        from app.providers.base import ModelResponse

        return ModelResponse(content="".join(chunks), usage=None,
                             provider=name, model=name)

    return SimpleNamespace(name=name, model=name, chat=_chat,
                           stream_chat=_gen)


def _collect(provider, **kw):
    from app.services.chat_service import ChatService

    args = dict(messages=[{"role": "user", "content": "q"}], system="s",
                max_tokens=10, cancel_event=None, request_id="dev",
                max_chars=20000, timeout_seconds=5.0)
    args.update(kw)
    return ChatService._collect_provider_buffer(provider, **args)


# --------------------------------------------------------------------------
def test_config_defaults_and_zero_rejected():
    print("T0) flag default OFF; zero still rejected (startup failure cause)")
    from app.core.config import Settings

    s = Settings(_env_file=None)
    check("flag default", s.ollama_dev_unlimited_wait, False)
    for field, value in (("ollama_read_timeout", 0),
                         ("ollama_read_timeout", 0.0),
                         ("stream_buffer_timeout_seconds", 0),
                         ("stream_buffer_timeout_seconds", 0.0)):
        try:
            Settings(_env_file=None, **{field: value})
            check_true(f"{field}={value!r} rejected", False, "accepted")
        except Exception as exc:
            check_true(f"{field}={value!r} rejected",
                       "positive" in str(exc), str(exc)[:120])
    # The shipped .env value that crashes boot (env override aside).
    try:
        Settings(_env_file=None, ollama_read_timeout=0)
        check_true("env OLLAMA_READ_TIMEOUT=0 boots", False, "accepted")
    except Exception:
        check_true("env OLLAMA_READ_TIMEOUT=0 boots (rejected)", True, "")


def test_default_deadline_enforced():
    print("T1) default collector still times out")
    rel = threading.Event()
    prov = _fake_provider("local", chunks=["late"], first_delay=0.0,
                          block_on=None)
    # Provider that yields nothing until released: patch to block first.
    gate = threading.Event()

    def _silent(messages, system=None, max_tokens=None, **kwargs):
        gate.wait(timeout=30)
        yield StreamChunk(content="x", usage=None)

    prov2 = SimpleNamespace(name="local", model="local",
                            chat=lambda *a, **k: None, stream_chat=_silent)
    out, text, _u, _t = _collect(prov2, timeout_seconds=0.6)
    gate.set()
    check("timeout outcome", (out, text), ("timeout", ""))
    _ = rel  # silence linters about the spare event


def test_dev_local_passes_old_deadline():
    print("T2) dev + local passes the old deadline")
    # first chunk arrives AFTER the 0.6s deadline used in T1; with an
    # explicit None deadline (dev mode) it must still complete.
    prov = _fake_provider("local", chunks=["dev-ok"], first_delay=1.2)
    out, text, _u, _t = _collect(prov, timeout_seconds=None)
    check("dev completed", (out, text), ("completed", "dev-ok"))


def test_dev_flag_ignored_for_cloud():
    print("T3) flag ON has no effect on cloud providers (stream_ask)")
    service = build_chat_service()
    sid = f"t3-{uuid.uuid4().hex[:8]}"
    gate = threading.Event()

    def _silent(messages, system=None, max_tokens=None, **kwargs):
        gate.wait(timeout=30)
        yield StreamChunk(content="x", usage=None)

    cloud = SimpleNamespace(name="openai", model="openai",
                            chat=lambda *a, **k: None, stream_chat=_silent)
    saved = _settings_patch(ollama_dev_unlimited_wait=True,
                            stream_buffer_timeout_seconds=0.6)
    try:
        with patch.object(service._router, "get_selected_provider",
                          return_value=cloud):
            events = list(service.stream_ask("سلام", session_id=sid,
                                             request_id="t3-cloud"))
    finally:
        _settings_restore(saved)
        gate.set()
    err = next((e for e in events if e.get("type") == "error"), {})
    check("cloud still times out", err.get("code"), "generation_timeout")
    history = service._sessions.get(sid)
    check_true("cloud timeout commits nothing",
               not [m for m in history if m.get("role") == "assistant"],
               history)


def test_dev_local_stream_ask_passes_deadline():
    print("T2b) dev + local stream_ask passes the old deadline end-to-end")
    service = build_chat_service()
    sid = f"t2b-{uuid.uuid4().hex[:8]}"
    prov = _fake_provider("local", chunks=["hello dev"], first_delay=1.2)
    saved = _settings_patch(ollama_dev_unlimited_wait=True,
                            stream_buffer_timeout_seconds=0.6)
    try:
        with patch.object(service._router, "get_selected_provider",
                          return_value=prov):
            events = list(service.stream_ask("سلام", session_id=sid,
                                             request_id="t2b-local"))
    finally:
        _settings_restore(saved)
    chunks = [e.get("content", "") for e in events if e.get("type") == "chunk"]
    check_true("dev local answered", any("hello dev" in c for c in chunks),
               events)
    done = next((e for e in events if e.get("type") == "done"), {})
    check("not cancelled", done.get("cancelled"), False)


def test_ollama_timeout_shapes():
    print("T4) dev read=None on ask+stream, connect preserved")
    import httpx

    from app.core.config import Settings
    from app.providers.ollama import OllamaProvider

    base = dict(_env_file=None, ollama_connect_timeout=15,
                ollama_read_timeout=90, ollama_timeout=0)
    dev = OllamaProvider(settings=Settings(**base,
                                           ollama_dev_unlimited_wait=True))
    default = OllamaProvider(settings=Settings(**base,
                                               ollama_dev_unlimited_wait=False))
    st = dev._stream_timeout()
    check_true("dev stream read None", st.read is None, st)
    check("dev stream connect kept", st.connect, 15)
    ask_t = dev._timeout()
    check_true("dev ask timeout is httpx.Timeout",
               isinstance(ask_t, httpx.Timeout), ask_t)
    check_true("dev ask read None", ask_t.read is None, ask_t)
    check("dev ask connect kept", ask_t.connect, 15)
    st0 = default._stream_timeout()
    check("default stream read finite", st0.read, 90)
    check("default stream connect", st0.connect, 15)
    check("default ask unlimited (legacy 0)", default._timeout(), None)


def test_cancel_first_chunk_and_between_chunks():
    print("T5) cancel during first-chunk wait and between chunks (None deadline)")
    # (a) pre-cancelled with None deadline.
    ev = threading.Event()
    ev.set()
    out, text, _u, _t = _collect(_fake_provider("local", ["x"]),
                                 timeout_seconds=None, cancel_event=ev)
    check("preset cancel", (out, text), ("cancelled", ""))

    # (b) cancel while waiting for the first chunk.
    rel = threading.Event()
    entered = threading.Event()
    pump_exited = threading.Event()

    def _blocking(messages, system=None, max_tokens=None, **kwargs):
        entered.set()
        rel.wait(timeout=30)
        yield StreamChunk(content="too-late", usage=None)
        yield StreamChunk(content="", usage=None, done=True)

    prov = SimpleNamespace(name="local", model="local",
                           chat=lambda *a, **k: None, stream_chat=_blocking)
    lease, outcome = acquire_provider("t5-cancel")
    check("lease ok", outcome, "ok")
    cancel = threading.Event()
    box = {}

    def _run():
        box["res"] = _collect(prov, timeout_seconds=None,
                              cancel_event=cancel, request_id="t5b",
                              lease=lease, pump_exited=pump_exited)

    t = threading.Thread(target=_run)
    t0 = time.monotonic()
    t.start()
    check_true("pump entered", entered.wait(timeout=15), "")
    time.sleep(0.3)
    cancel.set()
    t.join(timeout=15)
    dt = time.monotonic() - t0
    check_true("consumer returned promptly", not t.is_alive(), dt)
    out, text, _u, _t = box.get("res", (None, None, None, None))
    check("cancel outcome", (out, text), ("cancelled", ""))
    # Pump still blocked upstream: lease held until the pump really exits.
    check_true("lease held until pump exit", not lease.released, "")
    rel.set()
    check_true("pump exited after unblock", pump_exited.wait(timeout=15), "")
    deadline = time.monotonic() + 15
    while not lease.released and time.monotonic() < deadline:
        time.sleep(0.05)
    check_true("lease released on pump exit", lease.released, "")

    # (c) cancel between chunks.
    rel2 = threading.Event()

    def _two(messages, system=None, max_tokens=None, **kwargs):
        yield StreamChunk(content="one", usage=None)
        rel2.wait(timeout=30)
        yield StreamChunk(content="two", usage=None)
        yield StreamChunk(content="", usage=None, done=True)

    prov2 = SimpleNamespace(name="local", model="local",
                            chat=lambda *a, **k: None, stream_chat=_two)
    cancel2 = threading.Event()
    box2 = {}

    def _run2():
        box2["res"] = _collect(prov2, timeout_seconds=None,
                               cancel_event=cancel2, request_id="t5c")

    t2 = threading.Thread(target=_run2)
    t2.start()
    time.sleep(1.0)  # first chunk lands, pump now waits between chunks
    cancel2.set()
    t2.join(timeout=15)
    rel2.set()
    out2, text2, _u2, _t2 = box2.get("res", (None, None, None, None))
    check("between-chunks cancel", (out2, text2), ("cancelled", ""))


def test_overflow_still_enforced():
    print("T6) overflow still enforced with None deadline")
    prov = _fake_provider("local", chunks=["z" * 500])
    out, text, _u, _t = _collect(prov, timeout_seconds=None, max_chars=100)
    check("overflow", (out, text), ("overflow", ""))


def test_masking_and_no_partial_commit():
    print("T7) whole-buffer masking; timeout commits nothing")
    service = build_chat_service()
    sid = f"t7-{uuid.uuid4().hex[:8]}"
    secret = "SyntheticPass123!"
    prov = _fake_provider("local", chunks=[f"password: {secret} done"])
    saved = _settings_patch(ollama_dev_unlimited_wait=True)
    try:
        with patch.object(service._router, "get_selected_provider",
                          return_value=prov):
            events = list(service.stream_ask("سلام", session_id=sid,
                                             request_id="t7-mask"))
    finally:
        _settings_restore(saved)
    emitted = "".join(e.get("content", "") for e in events
                      if e.get("type") == "chunk")
    check_true("raw secret never emitted", secret not in emitted, emitted)
    check_true("label preserved", "password:" in emitted, emitted)
    history = service._sessions.get(sid)
    check_true("history masked", secret not in str(history), str(history)[:200])
    meta_text = str([e for e in events if e.get("type") == "meta"])
    check_true("meta clean", secret not in meta_text, meta_text[:200])


def test_pump_lease_cleanup():
    print("T8) pump + lease cleanup after done/error/cancel")
    from app.services.chat_service import ChatService

    gate = provider_gate()
    misuse_before = gate.stats()["misuse"]
    threads_before = len([t for t in threading.enumerate()
                          if t.name.startswith("provider-collect")])

    # Completed path.
    lease, _ = acquire_provider("t8-ok")
    exited = threading.Event()
    out, _text, _u, _t = _collect(_fake_provider("local", ["a", "b"]),
                                  timeout_seconds=None, lease=lease,
                                  pump_exited=exited)
    check("completed", out, "completed")
    check_true("exited set", exited.is_set(), "")
    check_true("lease released", lease.released, "")

    # Error path: provider failure propagates, lease still released once.
    lease2, _ = acquire_provider("t8-err")
    exited2 = threading.Event()
    boom = _fake_provider("local", fail=RuntimeError("synthetic boom"))
    try:
        _collect(boom, timeout_seconds=None, lease=lease2,
                 pump_exited=exited2, request_id="t8e")
        check_true("error propagates", False, "")
    except RuntimeError:
        check_true("error propagates", True, "")
    check_true("err exited set", exited2.wait(timeout=15), "")
    deadline = time.monotonic() + 15
    while not lease2.released and time.monotonic() < deadline:
        time.sleep(0.05)
    check_true("err lease released", lease2.released, "")

    check("no double-release misuse",
          gate.stats()["misuse"], misuse_before)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        left = [t for t in threading.enumerate()
                if t.name.startswith("provider-collect")]
        if len(left) <= threads_before:
            break
        time.sleep(0.1)
    left = [t for t in threading.enumerate()
            if t.name.startswith("provider-collect")]
    check_true("threads back to baseline", len(left) <= threads_before,
               [t.name for t in left])
    _ = ChatService  # keep import referenced


def test_no_unbounded_waits_static():
    print("T9) no unbounded queue.get/join in collector; heartbeat control-only")
    import pathlib

    src = pathlib.Path("backend/app/services/chat_service.py").read_text(
        encoding="utf-8")
    start = src.find("def _collect_provider_buffer")
    body = src[start:src.find("def stream_ask", start)]
    check_true("no bare get()", "pending.get()" not in body, "")
    check_true("no thread join", "worker.join" not in body
               and ".join(timeout" not in body, "")
    check_true("bounded poll kept", "pending.get(timeout=wait)" in body, "")
    api = pathlib.Path("backend/app/api/chat.py").read_text(encoding="utf-8")
    check_true("heartbeat control-only", '": keepalive\\n\\n"' in api or
               '": keepalive' in api, "")


def test_no_real_ollama():
    print("T10) real Ollama reachability (informational, no generation)")
    import socket

    sock = socket.socket()
    sock.settimeout(2)
    try:
        sock.connect(("127.0.0.1", 11434))
        print("  info Ollama port OPEN at 127.0.0.1:11434")
    except OSError as exc:
        print(f"  info no real Ollama ({exc}); synthetic tests only")
        return
    finally:
        sock.close()
    try:
        import httpx

        with httpx.Client(timeout=5.0) as client:
            resp = client.get("http://127.0.0.1:11434/api/tags")
            names = [m.get("name") for m in resp.json().get("models", [])]
        print(f"  info Ollama /api/tags OK models={names}")
        print("  info live generation NOT attempted (CPU 14b takes minutes); "
              "dev-unlimited path covered synthetically")
    except Exception as exc:  # noqa: BLE001 - informational only
        print(f"  info /api/tags failed ({type(exc).__name__}); "
              "synthetic tests only")


def main():
    test_config_defaults_and_zero_rejected()
    test_default_deadline_enforced()
    test_dev_local_passes_old_deadline()
    test_dev_flag_ignored_for_cloud()
    test_dev_local_stream_ask_passes_deadline()
    test_ollama_timeout_shapes()
    test_cancel_first_chunk_and_between_chunks()
    test_overflow_still_enforced()
    test_masking_and_no_partial_commit()
    test_pump_lease_cleanup()
    test_no_unbounded_waits_static()
    test_no_real_ollama()
    print(f"FAILURES: {len(FAILURES)} {FAILURES}")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
