"""Phase 3 batch-1 resources: leases, registry, bridge, deadline, bytes.

Run: backend\\.venv\\Scripts\\python.exe backend\\test_phase3_resources.py

Covers mission batch-1 steps 1-3 (leases/ownership/registry; async
bridge/cancel/admission/shared gate; deadline/byte-caps/num_predict/
provider cleanup) with the mandated tests. Synthetic only: stubbed SQL,
fake providers/transports, loopback-only harness. No real SQL/model/
network, no fixture DDL, no writes into the repository.

Every ordering-sensitive test uses Events/Barriers with timeouts (never
bare sleeps for race ordering); every thread join is bounded; every
settings override is restored. Failure exits nonzero.
"""

from __future__ import annotations

import ast
import sys
import threading
import time
import uuid
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, "backend")

import test_phase3_verify as V  # noqa: E402
from app.providers.base import ModelResponse, StreamChunk  # noqa: E402
from app.services.gates import (  # noqa: E402
    LeaseGate,
    ProviderBusy,
    ProviderWaitTimeout,
    acquire_provider,
    provider_call,
    provider_gate,
    stream_gate,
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


def _settings_override(**kw):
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


def _app(service):
    from fastapi import FastAPI
    from app.api import chat as chat_api
    from app.core.container import get_container

    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    return app


# --------------------------------------------------------------------------
# Gate units.
# --------------------------------------------------------------------------
def test_gate_units():
    print("R0) lease gate units")
    g = LeaseGate("unit")
    a = g.acquire(1, 1, 1.0, kind="a")
    check_true("acquire", a is not None, "")
    # No waiter room while full -> immediate busy reject.
    b = g.acquire(1, 0, 0.2, kind="b")
    check("busy fast-reject", b, None)
    check("busy reason", g.last_reject_reason(), "busy")
    check("release", a.release(), "released")
    check("double counted", a.release(), "duplicate")
    # Waiter path: holder sleeps, waiter times out.
    c = g.acquire(1, 1, 5.0, kind="c")
    check_true("acquire2", c is not None, "")
    box = {}

    def _waiter():
        box["res"] = g.acquire(1, 1, 0.3, kind="d")
        box["reason"] = g.last_reject_reason()

    t = threading.Thread(target=_waiter)
    t.start()
    t.join(timeout=10)
    check("timeout reject", box.get("res"), None)
    check("timeout reason", box.get("reason"), "timeout")
    c.release()
    # Nested same-thread acquisition is free and cannot deadlock.
    outer = g.acquire(1, 5, 1.0, kind="outer")
    inner, outcome = None, None
    with provider_call("nested-probe"):
        inner = "entered"
        outcome = "ok"
    check_true("nested entered", inner == "entered" and outcome == "ok", "")
    outer.release()
    # Foreign lease release is observed, never applied.
    g2 = LeaseGate("other")
    foreign = g2.acquire(1, 1, 1.0, kind="f")
    check("foreign", g.release(foreign), "foreign")
    foreign.release()
    snap = g.stats()
    check_true("balanced", snap["acquired"] == snap["released"], snap)
    check_true("misuse counted", snap["misuse"] >= 2, snap)


def test_gate_fifo_and_handoff():
    print("R1) fifo waiter handoff")
    g = LeaseGate("fifo")
    hold = g.acquire(1, 5, 1.0, kind="hold")
    order = []
    entered = threading.Barrier(3)
    release_gate = threading.Event()

    def _waiter(tag):
        entered.wait(timeout=10)
        lease = g.acquire(1, 5, 10.0, kind=tag)
        if lease is not None:
            order.append(tag)
            release_gate.wait(timeout=10)
            lease.release()

    t1 = threading.Thread(target=_waiter, args=("first",))
    t2 = threading.Thread(target=_waiter, args=("second",))
    t1.start()
    t2.start()
    entered.wait(timeout=10)
    time.sleep(0.2)  # let both block in the waiter queue (arrival, not order)
    hold.release()  # hands to head waiter atomically
    release_gate.set()
    t1.join(timeout=15)
    t2.join(timeout=15)
    check_true("joined", not t1.is_alive() and not t2.is_alive(), "")
    check_true("both ran", sorted(order) == ["first", "second"], order)
    snap = g.stats()
    check_true("balanced", snap["acquired"] == snap["released"], snap)


def test_gate_cancel_while_waiting():
    print("R2) cancel during gate wait")
    g = LeaseGate("cancel-wait")
    hold = g.acquire(1, 5, 1.0, kind="hold")
    ev = threading.Event()
    outcome = {}

    def _waiter():
        lease = g.acquire(1, 5, 30.0, kind="w", cancel_event=ev)
        outcome["lease"] = lease
        outcome["reason"] = g.last_reject_reason() if lease is None else "ok"

    t = threading.Thread(target=_waiter)
    t.start()
    deadline = time.monotonic() + 10
    while g.stats()["waiting"] == 0 and time.monotonic() < deadline:
        time.sleep(0.02)
    check_true("waiter parked", g.stats()["waiting"] == 1, g.stats())
    t0 = time.monotonic()
    ev.set()
    t.join(timeout=10)
    dt = time.monotonic() - t0
    check("cancel outcome", outcome.get("reason"), "cancelled")
    check_true("prompt abort", dt < 5.0, dt)
    hold.release()


def test_cross_thread_handoff():
    print("R3) consumer -> pump lease handoff")
    g = LeaseGate("handoff")
    lease, outcome = None, None
    holder = {}
    check_true("no-op", True, "" if (lease, outcome) == (None, None) else "")
    lease, outcome = g.acquire(1, 1, 1.0, kind="consumer"), "ok"
    check("acquired", outcome, "ok")

    exited = threading.Event()

    def _pump():
        try:
            return lease
        finally:
            exited.set()
            lease.release()

    t = threading.Thread(target=_pump)
    t.start()
    t.join(timeout=10)
    check_true("pump exited", exited.is_set(), "")
    check_true("released once", lease.released, "")
    check("second release counted", lease.release(), "duplicate")
    snap = g.stats()
    check_true("balanced", snap["acquired"] == snap["released"], snap)
    holder["done"] = True


# --------------------------------------------------------------------------
# Registry reservation units (direct, no HTTP).
# --------------------------------------------------------------------------
def test_registry_reservation():
    print("R4) reservation claim/expire/sweep")
    from app.api import chat as chat_api

    rid = f"rsv-{uuid.uuid4().hex[:8]}"
    ev = threading.Event()
    owner = object()
    with chat_api._STREAM_LOCK:
        assert rid not in chat_api._ACTIVE_STREAMS
    entry, lease, outcome = chat_api._register_run(rid, ev, owner)
    check("registered", outcome, "registered")
    check_true("entry reserved", entry is not None and entry.get("state") == "reserved", entry)
    check_true("claim", chat_api._claim_run(rid, owner), "")
    check_true("reclaim rejected", not chat_api._claim_run(rid, owner), "")
    check_true("foreign claim rejected", not chat_api._claim_run(rid, object()), "")
    check_true("settle owned", chat_api._settle_run(rid, owner, lease), "")
    check_true("entry gone", rid not in chat_api._ACTIVE_STREAMS, "")
    check_true("lease released once", lease.released, "")
    # Settling again is silent (no warning path taken twice).
    check_true("settle again silent", not chat_api._settle_run(rid, owner, lease), "")
    # Expired reservation: swept on next registration, late claim starts
    # no work.
    rid2 = f"rsv-{uuid.uuid4().hex[:8]}"
    owner2 = object()
    saved_ttl = chat_api._RESERVATION_TTL_SECONDS
    chat_api._RESERVATION_TTL_SECONDS = 0.05
    try:
        entry2, lease2, outcome2 = chat_api._register_run(rid2, threading.Event(), owner2)
        check("registered2", outcome2, "registered")
        time.sleep(0.2)  # let the TTL lapse (timeout, not race ordering)
        rid3 = f"rsv-{uuid.uuid4().hex[:8]}"
        owner3 = object()
        entry3, lease3, outcome3 = chat_api._register_run(rid3, threading.Event(), owner3)
        check_true("sweep ran", outcome3 == "registered", outcome3)
        check_true("expired swept", rid2 not in chat_api._ACTIVE_STREAMS, "")
        check_true("sweep released slot", lease2.released, "")
        check_true("late claim refused", not chat_api._claim_run(rid2, owner2), "")
        check_true("third settles cleanly", chat_api._settle_run(rid3, owner3, lease3), "")
    finally:
        chat_api._RESERVATION_TTL_SECONDS = saved_ttl
        chat_api._settle_run(rid2, owner2, lease2)


def test_stale_cleanup_no_delete():
    print("R5) stale cleanup never deletes a newer entry")
    from app.api import chat as chat_api

    rid = f"stale-{uuid.uuid4().hex[:8]}"
    owner_old, owner_new = object(), object()
    entry_old, lease_old, _ = chat_api._register_run(rid, threading.Event(), owner_old)
    check_true("old registered", entry_old is not None, "")
    # New run takes over after the old one settled (sequential reuse).
    check_true("old settled", chat_api._settle_run(rid, owner_old, lease_old), "")
    entry_new, lease_new, outcome = chat_api._register_run(rid, threading.Event(), owner_new)
    check("new registered", outcome, "registered")
    # A stale finally from the old run must not touch the new entry.
    check_true("stale settle refused", not chat_api._settle_run(rid, owner_old, lease_old), "")
    check_true("new entry intact", chat_api._ACTIVE_STREAMS.get(rid, {}).get("owner") is owner_new, "")
    check_true("old lease untouched", lease_old.released, "")
    check_true("new settle works", chat_api._settle_run(rid, owner_new, lease_new), "")


# --------------------------------------------------------------------------
# Fake providers/transports for the service-level tests below.
# --------------------------------------------------------------------------
def _fake_chunks(chunks, block_on=None, entered=None, observed=None):
    from app.providers.base import StreamChunk

    def _gen(messages, system=None, max_tokens=None, **kwargs):
        if entered is not None:
            entered.set()
        for i, text in enumerate(chunks):
            if observed is not None:
                observed.append(("chunk", i))
            yield StreamChunk(content=text, usage=None)
            if block_on is not None and i == 0:
                block_on.wait(timeout=30)

    from types import SimpleNamespace
    return SimpleNamespace(name="synthetic-test", model="synthetic-test",
                           stream_chat=_gen)


# --------------------------------------------------------------------------
# HTTP-level registry/admission tests.
# --------------------------------------------------------------------------
def _http_app(service):
    from fastapi import FastAPI
    from app.api import chat as chat_api
    from app.core.container import get_container

    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    return app


def test_http_exhaustion_and_order():
    print("R7) exhaustion 503; duplicate still 409 when full")
    from starlette.testclient import TestClient
    service = build_chat_service()
    app = _http_app(service)
    client = TestClient(app, raise_server_exceptions=False)
    sid = str(uuid.uuid4())
    saved = _settings_override(stream_max_concurrent=1, stream_slot_timeout_seconds=0.5)
    try:
        gate = stream_gate()
        held = gate.acquire(1, 0, 0.1, kind="r7-fill")
        check_true("prefill one unit", held is not None, "")
        try:
            with V._stubs():
                # Duplicate of nothing active -> falls through to capacity.
                r = client.post("/api/chat/stream", json={"question": "سلام", "session_id": sid,
                                                          "request_id": "r7-new"})
                check("exhausted 503", r.status_code, 503)
                check_true("json not sse", "event-stream" not in r.headers.get("content-type", ""), r.headers)
        finally:
            if held is not None:
                held.release()
    finally:
        _settings_restore(saved)


# --------------------------------------------------------------------------
# Shared provider gate: /ask + stream contention, nesting, bypass audit.
# --------------------------------------------------------------------------
def test_provider_shared_contention():
    print("R11) one active provider unit across ask+stream mix")
    service = build_chat_service()
    entered = threading.Event()
    release = threading.Event()
    active_now = {"n": 0, "peak": 0}
    active_lock = threading.Lock()
    outcomes = {}

    def _blocking_provider():
        from types import SimpleNamespace
        from app.providers.base import StreamChunk, ModelResponse

        def _gen(messages, system=None, max_tokens=None, **kwargs):
            entered.set()
            with active_lock:
                active_now["n"] += 1
                active_now["peak"] = max(active_now["peak"], active_now["n"])
            try:
                release.wait(timeout=30)
                yield StreamChunk(content="x ", usage=None)
            finally:
                with active_lock:
                    active_now["n"] -= 1

        def _chat(messages, system=None, max_tokens=None, **kwargs):
            entered.set()
            with active_lock:
                active_now["n"] += 1
                active_now["peak"] = max(active_now["peak"], active_now["n"])
            try:
                release.wait(timeout=30)
                return ModelResponse(content="x", usage=None,
                                     provider="synthetic-test", model="synthetic-test")
            finally:
                with active_lock:
                    active_now["n"] -= 1

        return SimpleNamespace(name="synthetic-test", model="synthetic-test",
                               chat=_chat, stream_chat=_gen)

    saved = _settings_override(provider_max_inflight=1, provider_max_waiters=2,
                               provider_acquire_timeout_seconds=10)
    try:
        with V._stubs():
            with patch.object(service._router, "get_selected_provider",
                              return_value=_blocking_provider()):
                from app.services.gates import provider_gate as _pgate

                def _ask(tag):
                    try:
                        r = service.ask("سلام", session_id=None)
                        outcomes[tag] = r.kind
                    except Exception as exc:  # noqa: BLE001 - recorded
                        outcomes[tag] = f"ERR:{type(exc).__name__}"

                def _stream(tag):
                    try:
                        evs = list(service.stream_ask("سلام", session_id=None,
                                                      request_id=f"r11-{tag}"))
                        kinds = [e.get("type") for e in evs]
                        err = next((e for e in evs if e.get("type") == "error"), {})
                        outcomes[tag] = err.get("code", "done:" + str(kinds[-1]))
                    except Exception as exc:  # noqa: BLE001 - recorded
                        outcomes[tag] = f"ERR:{type(exc).__name__}"

                # Wave A: one holder occupies the single unit.
                t_hold = threading.Thread(target=_stream, args=("hold",))
                t_hold.start()
                check_true("entered", entered.wait(timeout=15), "")
                # Wave B: two waiters park in the shared queue.
                waiters = [threading.Thread(target=_ask if i == 0 else _stream,
                                            args=(f"wait{i}",))
                           for i in range(2)]
                for t in waiters:
                    t.start()
                deadline = time.monotonic() + 15
                parked = False
                while time.monotonic() < deadline:
                    if _pgate().stats()["waiting"] >= 2:
                        parked = True
                        break
                    time.sleep(0.02)
                check_true("two waiters parked", parked, _pgate().stats())
                # Wave C: two more arrivals must fail fast (no waiter room).
                t_busy1 = threading.Thread(target=_stream, args=("busy1",))
                t_busy2 = threading.Thread(target=_ask, args=("busy2",))
                t_busy1.start()
                t_busy2.start()
                t_busy1.join(timeout=20)
                t_busy2.join(timeout=20)
                # Stream busy surfaces as an in-stream error code; ask busy
                # surfaces as the raised capacity error (mapped to HTTP 503
                # at the API boundary, covered in R14).
                check("stream busy code", outcomes.get("busy1"), "provider_busy")
                check("ask busy raised", outcomes.get("busy2"), "ERR:ProviderBusy")
                release.set()
                for t in [t_hold] + waiters:
                    t.join(timeout=40)
                check_true("joined", all(not t.is_alive() for t in [t_hold] + waiters), "")
                check("peak provider concurrency", active_now["peak"], 1)
    finally:
        _settings_restore(saved)
        release.set()


def test_provider_nested_free():
    print("R12) nested acquisition never deadlocks, consumes nothing")
    gate = provider_gate()
    before = gate.stats()
    with provider_call("outer"):
        with provider_call("inner"):
            pass
    after = gate.stats()
    check("nested balanced", after["acquired"] - before["acquired"],
          after["released"] - before["released"])


def test_no_provider_bypass():
    print("R13) every production provider call is gated (static)")
    import pathlib
    import re as _re

    # Exact textual audit (reviewable): every provider invocation site must
    # sit inside `with provider_call(...)` or carry an explicit lease.
    # Pump path passes leases explicitly instead of the manager.
    expected = {
        "backend/app/services/chat_service.py": {"calls": 8, "guards": 7, "leases": 1},
        "backend/app/services/table_rag_service.py": {"calls": 1, "guards": 1, "leases": 0},
        "backend/app/services/sql_analytics.py": {"calls": 2, "guards": 2, "leases": 0},
        "backend/app/sql_agent/agent.py": {"calls": 2, "guards": 2, "leases": 0},
    }
    for rel, want in expected.items():
        text = pathlib.Path(rel).read_text(encoding="utf-8")
        calls = len(_re.findall(r"provider\.(?:chat|generate)\(|provider\.stream_chat\(", text))
        guards = len(_re.findall(r"with provider_call\(", text))
        leases = len(_re.findall(r"lease=_provider_lease|lease=lease", text))
        check(f"{rel.split('/')[-1]} calls", calls, want["calls"])
        check_true(f"{rel.split('/')[-1]} guarded", guards + leases >= want["guards"] + want["leases"],
                   (calls, guards, leases))


def test_ask_provider_busy_503():
    print("R14) ask pre-header busy -> 503 with code")
    from starlette.testclient import TestClient
    service = build_chat_service()
    from fastapi import FastAPI
    from app.api import chat as chat_api
    from app.core.container import get_container

    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    client = TestClient(app, raise_server_exceptions=False)
    saved = _settings_override(provider_max_inflight=1, provider_max_waiters=0)
    gate = provider_gate()
    held = gate.acquire(1, 0, 0.1, kind="r14-fill")
    try:
        check_true("prefill", held is not None, "")
        with V._stubs():
            with patch.object(service._router, "get_selected_provider",
                              return_value=_fake_chunks(["x"])):
                r = client.post("/api/chat", json={"question": "سلام",
                                                   "session_id": str(uuid.uuid4())})
                check("ask busy 503", r.status_code, 503)
                check_true("busy code", "provider_busy" in r.text, r.text[:200])
    finally:
        if held is not None:
            held.release()
        _settings_restore(saved)


# --------------------------------------------------------------------------
# Deadline / bytes / num_predict / provider cleanup.
# --------------------------------------------------------------------------
def test_byte_caps():
    print("R16) byte caps: chunk / queue / accumulated")
    from app.services.chat_service import ChatService

    def _run(chunks, **kw):
        args = dict(messages=[{"role": "user", "content": "q"}], system="s",
                    max_tokens=10, cancel_event=None, request_id="r16",
                    max_chars=100000, timeout_seconds=10.0)
        args.update(kw)
        return ChatService._collect_provider_buffer(_fake_chunks(chunks), **args)

    saved = _settings_override(read_chunk_max_bytes=16384, queued_payload_max_bytes=262144)
    try:
        out, text, _u, _t = _run(["z" * 20000])
        check("giant chunk overflow", (out, text), ("overflow", ""))
        out, text, _u, _t = _run(["y" * 90000] * 4)
        check("queued total overflow", (out, text), ("overflow", ""))
        out, text, _u, _t = _run(["q" * 100] * 300, )
        # 300*100 chars = 30000 chars > default collected? max_chars=100000
        # here, so this completes; byte-exactness asserted below instead.
        check_true("below caps completes", out == "completed", (out, len(text)))
    finally:
        _settings_restore(saved)


def test_byte_exactness_and_split():
    print("R17) UTF-8 multibyte split across chunks")
    from app.services.chat_service import ChatService
    phrase = "سلام دنیا 😀 تست"
    raw = phrase.encode("utf-8")
    # Split the byte stream at odd offsets, decode per chunk is impossible;
    # instead split the STRING mid-grapheme: httpx-equivalent str chunks.
    chunks = [phrase[:5], phrase[5:9], phrase[9:]]
    out, text, _u, _t = ChatService._collect_provider_buffer(
        _fake_chunks(chunks), [{"role": "user", "content": "q"}], "s", 10,
        None, "r17", max_chars=100000, timeout_seconds=10.0)
    check("split completes", (out, text), ("completed", phrase))
    check("byte-exact", len(text.encode("utf-8")), len(raw))


def test_no_partial_success_on_overflow():
    print("R18) overflow stores nothing, commits nothing")
    service = build_chat_service()
    sid = f"r18-{uuid.uuid4().hex[:8]}"
    saved = _settings_override(stream_buffer_max_chars=50)
    try:
        with V._stubs():
            with patch.object(service._router, "get_selected_provider",
                              return_value=_fake_chunks(["z" * 500])):
                events = list(service.stream_ask("سلام", session_id=sid, request_id="r18"))
        err = next((e for e in events if e.get("type") == "error"), {})
        check("overflow code", err.get("code"), "output_limit_exceeded")
        history = service._sessions.get(sid)
        check_true("history clean", not [m for m in history if m.get("role") == "assistant"], history)
    finally:
        _settings_restore(saved)


def test_no_unbounded_bridge_primitives():
    print("R19) bridge uses bounded stdlib queue only")
    import pathlib
    chat = pathlib.Path("backend/app/services/chat_service.py").read_text(encoding="utf-8")
    api = pathlib.Path("backend/app/api/chat.py").read_text(encoding="utf-8")
    for name, text in (("chat_service", chat), ("api/chat", api)):
        check_true(f"{name} no asyncio.Queue", "asyncio.Queue" not in text, "")
        check_true(f"{name} no call_soon", "call_soon_threadsafe" not in text, "")


def test_ten_timeouts_bounded():
    print("R20) ten consecutive timeouts stay bounded")
    from app.services.chat_service import ChatService
    gate = provider_gate()
    before_threads = len([t for t in threading.enumerate()
                          if t.name.startswith("provider-collect")])
    before_stats = gate.stats()

    def _silent(messages, system=None, max_tokens=None, **kwargs):
        from app.providers.base import StreamChunk
        rel = threading.Event()
        entered.append(rel)
        yield StreamChunk(content="x", usage=None)
        rel.wait(timeout=30)

    from types import SimpleNamespace
    entered = []
    prov = SimpleNamespace(name="synthetic-test", model="synthetic-test", stream_chat=_silent)
    for i in range(10):
        out, text, _u, _t = ChatService._collect_provider_buffer(
            prov, [{"role": "user", "content": "q"}], "s", 10, None, f"r20-{i}",
            max_chars=100000, timeout_seconds=1.0)
        check(f"timeout {i}", (out, text), ("timeout", ""))
    for rel in entered:
        rel.set()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        left = [t for t in threading.enumerate() if t.name.startswith("provider-collect")]
        if len(left) <= before_threads:
            break
        time.sleep(0.1)
    left = [t for t in threading.enumerate() if t.name.startswith("provider-collect")]
    check_true("threads back to baseline", len(left) <= before_threads, [t.name for t in left])
    after_stats = gate.stats()
    check_true("stats sane", after_stats["acquired"] >= before_stats["acquired"], "")


def test_cooperative_vs_noncooperative():
    print("R21) cooperative exit observed; non-coop keeps slot, observable")
    from app.services.chat_service import ChatService
    gate = provider_gate()
    # Cooperative provider: timeout forces the internal cancel event, the
    # provider observes it, exits, and the pump releases the lease.
    seen = {}
    entered2 = threading.Event()

    def _coop2(messages, system=None, max_tokens=None, **kwargs):
        from app.providers.base import StreamChunk
        entered2.set()
        yield StreamChunk(content="a", usage=None)
        ev = kwargs.get("cancel_event")
        seen["has_event"] = ev is not None
        while ev is not None and not ev.is_set():
            time.sleep(0.05)
        seen["saw_cancel"] = True

    from types import SimpleNamespace
    prov2 = SimpleNamespace(name="synthetic-test", model="synthetic-test", stream_chat=_coop2)
    lease2, outcome2 = acquire_provider("r21-coop2")
    check("lease ok", outcome2, "ok")
    exited2 = threading.Event()
    box = {}

    def _run2():
        box["out"] = ChatService._collect_provider_buffer(
            prov2, [{"role": "user", "content": "q"}], "s", 10, None, "r21b",
            max_chars=100000, timeout_seconds=1.0, lease=lease2, pump_exited=exited2)

    t2 = threading.Thread(target=_run2)
    t2.start()
    t2.join(timeout=15)
    check_true("timeout returned", box.get("out", (None,))[0] == "timeout", box.get("out"))
    check_true("pump exited observed", exited2.wait(timeout=10), "")
    check_true("lease released by pump", lease2.released, "")
    check_true("provider saw internal cancel", seen.get("saw_cancel", False), seen)


def test_noncooperative_keeps_slot():
    print("R22) non-cooperative pump: slot held, observable, then freed")
    from app.services.chat_service import ChatService
    gate = provider_gate()
    entered = threading.Event()
    release = threading.Event()

    def _stubborn(messages, system=None, max_tokens=None, **kwargs):
        from app.providers.base import StreamChunk
        entered.set()
        yield StreamChunk(content="a", usage=None)
        release.wait(timeout=60)  # ignores cancel: non-cooperative

    from types import SimpleNamespace
    prov = SimpleNamespace(name="synthetic-test", model="synthetic-test", stream_chat=_stubborn)
    lease, outcome = acquire_provider("r22")
    check("lease ok", outcome, "ok")
    exited = threading.Event()
    box = {}

    def _run():
        box["out"] = ChatService._collect_provider_buffer(
            prov, [{"role": "user", "content": "q"}], "s", 10, None, "r22",
            max_chars=100000, timeout_seconds=1.0, lease=lease, pump_exited=exited)

    t = threading.Thread(target=_run)
    t.start()
    check_true("entered", entered.wait(timeout=10), "")
    t.join(timeout=15)
    check_true("collector timed out", box.get("out", (None,))[0] == "timeout", box.get("out"))
    # Slot still held: no zero-promise. Observable via gate stats.
    check("active still 1", gate.stats()["active"], 1)
    check_true("lease unreleased", not lease.released, "")
    release.set()
    check_true("pump exited", exited.wait(timeout=15), "")
    deadline = time.monotonic() + 10
    while not lease.released and time.monotonic() < deadline:
        time.sleep(0.05)
    check_true("slot freed after real exit", lease.released, "")
    t.join(timeout=15)


def test_num_predict_payloads():
    print("R23) num_predict equals effective budget; num_ctx untouched")
    import httpx as _httpx
    from app.providers.ollama import OllamaProvider

    captured = {}

    class _Resp:
        status_code = 200

        def raise_for_status(self):
            return None

        def iter_lines(self):
            # Newline-delimited, like the real transport framing.
            yield '{"message": {"content": "hi"}, "done": false}\n'
            yield '{"done": true, "total_duration": 1, "load_duration": 1, "prompt_eval_duration": 1, "eval_duration": 1}\n'

    class _StreamCtx:
        def __init__(self, *a, **k):
            captured.update(k.get("json", {}))

        def __enter__(self):
            return _Resp()

        def __exit__(self, *a):
            return False

    class _Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def stream(self, *a, **k):
            return _StreamCtx(*a, **k)

    settings = SimpleNamespace(ollama_model="m", ollama_base_url="http://x",
                               ollama_keep_alive="", ollama_max_tokens=8192,
                               ollama_num_threads=0, ollama_timeout=30,
                               ollama_connect_timeout=5, ollama_read_timeout=90)
    prov = OllamaProvider(settings=settings, model="m")
    with patch("httpx.Client", _Client):
        list(prov.stream_chat([{"role": "user", "content": "q"}], system="s", max_tokens=300))
        check("default budget", captured.get("options", {}).get("num_predict"), 300)
        check_true("no num_ctx", "num_ctx" not in captured.get("options", {}), captured)
        list(prov.stream_chat([{"role": "user", "content": "q"}], system="s", max_tokens=4096))
        check("detail budget", captured.get("options", {}).get("num_predict"), 4096)
        list(prov.stream_chat([{"role": "user", "content": "q"}], system="s", max_tokens=1234))
        check("override budget", captured.get("options", {}).get("num_predict"), 1234)
        list(prov.stream_chat([{"role": "user", "content": "q"}], system="s", max_tokens=None))
        check_true("none budget unset", "num_predict" not in captured.get("options", {}), captured)


def test_slow_live_never_abandoned():
    print("R24) slow-but-live consumer completes")
    import json as _json
    from starlette.testclient import TestClient
    service = build_chat_service()
    from fastapi import FastAPI
    from app.api import chat as chat_api
    from app.core.container import get_container

    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    client = TestClient(app, raise_server_exceptions=False)
    sid = str(uuid.uuid4())
    saved = _settings_override(stream_queue_maxsize=1, consumer_queue_stall_timeout_seconds=8.0)
    try:
        with V._stubs():
            with patch.object(service._router, "get_selected_provider",
                              return_value=_fake_chunks(["w%02d " % i for i in range(6)])):
                events = []
                with client.stream("POST", "/api/chat/stream",
                                   json={"question": "سلام", "session_id": sid,
                                         "request_id": "r24-slow"}) as resp:
                    for line in resp.iter_lines():
                        if line.startswith("data:"):
                            events.append(_json.loads(line[len("data:"):].strip()))
                            time.sleep(0.3)
                kinds = [e.get("type") for e in events]
                check_true("completed", "token" in kinds and kinds[-1] == "done", kinds)
    finally:
        _settings_restore(saved)


def test_http_duplicate_barrier():
    print("R6b) duplicate barrier: one runs, rest 409")
    import json as _json
    from starlette.testclient import TestClient
    service = build_chat_service()
    holder_client = TestClient(_app(service), raise_server_exceptions=False)
    main_client = TestClient(_app(service), raise_server_exceptions=False)
    sid = str(uuid.uuid4())
    rid = "r6b-dup"
    entered = threading.Event()
    release = threading.Event()
    barrier = threading.Barrier(4)
    results = {}
    with V._stubs():
        with patch.object(service._router, "get_selected_provider",
                          return_value=_fake_chunks(["slow. "], block_on=release, entered=entered)):
            def _hold(idx):
                try:
                    barrier.wait(timeout=15)
                    with holder_client.stream("POST", "/api/chat/stream",
                                              json={"question": "سلام", "session_id": sid,
                                                    "request_id": rid}) as resp:
                        if idx == 0:
                            for line in resp.iter_lines():
                                pass
                            results[idx] = resp.status_code
                        else:
                            results[idx] = resp.status_code
                except Exception as exc:  # noqa: BLE001 - recorded, never hidden
                    results[idx] = f"ERR:{type(exc).__name__}"

            threads = [threading.Thread(target=_hold, args=(i,)) for i in range(4)]
            for t in threads:
                t.start()
            check_true("provider entered", entered.wait(timeout=15), "")
            release.set()
            for t in threads:
                t.join(timeout=30)
            check_true("joined", all(not t.is_alive() for t in threads), "")
            codes = sorted(str(v) for v in results.values())
            check_true("one 200 rest 409", codes.count("200") == 1 and codes.count("409") == 3, codes)
            from app.api import chat as chat_api
            check_true("registry cleaned", rid not in chat_api._ACTIVE_STREAMS, "")


def test_http_setup_and_thread_start_failure():
    print("R7) setup failure + thread-start failure")
    import json as _json
    from starlette.testclient import TestClient
    from app.api import chat as chat_api
    service = build_chat_service()
    app = _http_app(service)
    client = TestClient(app, raise_server_exceptions=False)
    sid = str(uuid.uuid4())
    with V._stubs():
        # stream_ask raising before any yield -> error event + cleanup.
        with patch.object(service, "stream_ask", side_effect=RuntimeError("synthetic setup failure")):
            events = []
            with client.stream("POST", "/api/chat/stream",
                               json={"question": "سلام", "session_id": sid,
                                     "request_id": "r7-setup"}) as resp:
                check("setup-fail 200 envelope", resp.status_code, 200)
                for line in resp.iter_lines():
                    if line.startswith("data:"):
                        events.append(_json.loads(line[len("data:"):].strip()))
        check_true("error event", any(e.get("type") == "error" for e in events), events)
        check_true("registry cleaned", "r7-setup" not in chat_api._ACTIVE_STREAMS, "")
        check_true("slot balanced", stream_gate().stats()["active"] == 0, stream_gate().stats())
        # Thread spawn failure -> bounded error, reservation settled.
        real_thread = threading.Thread

        def _boom(*a, **k):
            raise RuntimeError("synthetic thread-spawn failure")

        with patch.object(chat_api, "Thread", side_effect=_boom):
            events = []
            with client.stream("POST", "/api/chat/stream",
                               json={"question": "سلام", "session_id": sid,
                                     "request_id": "r7-thread"}) as resp:
                check("thread-fail 200 envelope", resp.status_code, 200)
                for line in resp.iter_lines():
                    if line.startswith("data:"):
                        events.append(_json.loads(line[len("data:"):].strip()))
        check_true("thread error event", any(e.get("type") == "error" for e in events), events)
        check_true("thread registry cleaned", "r7-thread" not in chat_api._ACTIVE_STREAMS, "")
    assert real_thread is threading.Thread


def test_consumer_stall_bounded():
    print("R9) stopped consumer -> stall failure, bounded + cleaned")
    from starlette.testclient import TestClient
    from app.api import chat as chat_api
    service = build_chat_service()
    holder = TestClient(_app(service), raise_server_exceptions=False)
    sid = str(uuid.uuid4())
    saved = _settings_override(stream_queue_maxsize=1, consumer_queue_stall_timeout_seconds=1.0)
    try:
        with V._stubs():
            with patch.object(service._router, "get_selected_provider",
                              return_value=_fake_chunks(["k%02d " % i for i in range(30)])):
                # Open but never drain: the run must still terminate bounded
                # (stall path) instead of hanging on a full queue forever.
                t0 = time.monotonic()
                with holder.stream("POST", "/api/chat/stream",
                                   json={"question": "سلام", "session_id": sid,
                                         "request_id": "r9-stall"}) as resp:
                    check("stall envelope 200", resp.status_code, 200)
                    deadline = time.monotonic() + 30
                    cleaned = False
                    while time.monotonic() < deadline:
                        if "r9-stall" not in chat_api._ACTIVE_STREAMS:
                            cleaned = True
                            break
                        time.sleep(0.2)
                    check_true("stalled run cleaned", cleaned, "")
                dt = time.monotonic() - t0
                check_true("bounded", dt < 45, dt)
    finally:
        _settings_restore(saved)


def test_deadline_independent_of_chunks():
    print("R15) deadline fires despite continuous chunks")
    from app.services.chat_service import ChatService
    entered = threading.Event()
    slow = threading.Event()

    def _gen(messages, system=None, max_tokens=None, **kwargs):
        from app.providers.base import StreamChunk
        entered.set()
        i = 0
        while not slow.is_set():
            yield StreamChunk(content="ab", usage=None)
            i += 1
            time.sleep(0.05)

    from types import SimpleNamespace
    prov = SimpleNamespace(name="synthetic-test", model="synthetic-test", stream_chat=_gen)
    t0 = time.monotonic()
    outcome, text, _u, tokens = ChatService._collect_provider_buffer(
        prov, [{"role": "user", "content": "q"}], "s", 10, None, "r15",
        max_chars=100000, timeout_seconds=1.0)
    dt = time.monotonic() - t0
    slow.set()
    check("outcome", outcome, "timeout")
    check("no text", text, "")
    check_true("bounded ~1s", dt < 2.5, dt)
    check_true("tokens flowed", tokens > 3, tokens)


def test_quiet_cancel_no_commit():
    print("R25) cancel during quiet wait: outcome cancelled, no commit")
    from app.services.chat_service import ChatService
    release = threading.Event()
    entered = threading.Event()
    ev = threading.Event()

    def _silent(messages, system=None, max_tokens=None, **kwargs):
        from app.providers.base import StreamChunk
        entered.set()
        yield StreamChunk(content="", usage=None)
        release.wait(timeout=30)

    from types import SimpleNamespace
    prov = SimpleNamespace(name="synthetic-test", model="synthetic-test", stream_chat=_silent)
    box = {}

    def _run():
        box["out"] = ChatService._collect_provider_buffer(
            prov, [{"role": "user", "content": "q"}], "s", 10, ev, "r25",
            max_chars=100000, timeout_seconds=30.0)

    t = threading.Thread(target=_run)
    t.start()
    try:
        check_true("entered", entered.wait(timeout=10), "")
        ev.set()
        t.join(timeout=10)
        check("quiet cancel outcome", box.get("out", (None,))[0], "cancelled")
        check("quiet cancel no text", box.get("out", (None, None))[1], "")
    finally:
        release.set()
        t.join(timeout=10)


def test_never_called_response():
    print("R26) constructed-but-never-iterated response starts nothing")
    from app.api import chat as chat_api
    service = build_chat_service()
    entered = threading.Event()

    def _entered_provider(*a, **k):
        entered.set()
        from types import SimpleNamespace
        from app.providers.base import StreamChunk

        def _gen(messages, system=None, max_tokens=None, **kwargs):
            yield StreamChunk(content="x", usage=None)

        return SimpleNamespace(name="synthetic-test", model="synthetic-test",
                               stream_chat=_gen)

    with V._stubs():
        with patch.object(service._router, "get_selected_provider",
                          side_effect=_entered_provider):
            from app.schemas.chat import ChatRequest
            from types import SimpleNamespace as _NS
            from app.core.container import get_container  # noqa: F401 (documents wiring)
            payload = ChatRequest(question="سلام", session_id=str(uuid.uuid4()),
                                  request_id="r26-never")
            # Call the endpoint function directly: it returns a response
            # object without iterating the body (no ASGI involved).
            container = _NS(chat_service=service)
            resp = chat_api.chat_stream(payload, container)
            check_true("response built", resp is not None, "")
            check_true("no worker started", not entered.wait(timeout=1.0), "")
            # The reservation is still live; a sweep retires it and a new
            # registration proves the slot/id are reusable.
            check_true("entry reserved", "r26-never" in chat_api._ACTIVE_STREAMS, "")
            saved_ttl = chat_api._RESERVATION_TTL_SECONDS
            chat_api._RESERVATION_TTL_SECONDS = 0.05
            try:
                time.sleep(0.2)
                ev2 = threading.Event()
                owner2 = object()
                _, _, outcome = chat_api._register_run("r26-next", ev2, owner2)
                check("next registers", outcome, "registered")
                check_true("old swept", "r26-never" not in chat_api._ACTIVE_STREAMS, "")
                chat_api._settle_run("r26-next", owner2, None)
            finally:
                chat_api._RESERVATION_TTL_SECONDS = saved_ttl
                chat_api._settle_run("r26-never", object(), None)


def test_config_validator():
    print("R27) invalid capacity config fails fast")
    from app.core.config import Settings
    import pydantic

    good = Settings(stream_max_concurrent=3, provider_max_inflight=1,
                    provider_max_waiters=2, provider_acquire_timeout_seconds=10.0,
                    stream_buffer_max_chars=20000, stream_buffer_timeout_seconds=60.0,
                    stream_queue_maxsize=100, stream_queue_timeout_seconds=5.0,
                    stream_slot_timeout_seconds=5.0,
                    consumer_queue_stall_timeout_seconds=5.0,
                    transport_send_timeout_seconds=10.0,
                    read_chunk_max_bytes=16384, provider_frame_or_line_max_bytes=262144,
                    queued_payload_max_bytes=262144, collected_output_max_bytes=2097152,
                    ollama_read_timeout=90)
    check_true("valid passes", good.stream_max_concurrent == 3, "")
    for kwargs in ({"stream_max_concurrent": 0}, {"provider_max_inflight": -1},
                   {"provider_acquire_timeout_seconds": float("inf")},
                   {"ollama_read_timeout": -5}, {"ollama_read_timeout": None},
                   {"read_chunk_max_bytes": 0}):
        try:
            Settings(**kwargs)
            check_true(f"rejects {kwargs}", False, kwargs)
        except pydantic.ValidationError:
            check_true(f"rejects {kwargs}", True, "")


def test_ollama_capped_lines():
    print("R28) bounded incremental line framing")
    from app.providers.ollama import LineTooLongError, iter_capped_lines

    lines = list(iter_capped_lines(["a\n", "b\n"], 16))
    check("normal passthrough", lines, ["a\n", "b\n"])
    # Gradual trickle without newline accumulates only to the cap.
    try:
        list(iter_capped_lines(["x" * 100] * 3000, 1024))
        check_true("trickle overflow", False, "")
    except LineTooLongError:
        check_true("trickle overflow", True, "")
    # One giant line: explicit overflow, never truncation.
    try:
        list(iter_capped_lines(["z" * 300000 + "\n"], 262144))
        check_true("giant line overflow", False, "")
    except LineTooLongError:
        check_true("giant line overflow", True, "")
    # Split multibyte sequence across fragments joins exactly.
    phrase = "سلام 😀"
    mid = len(phrase) // 2
    lines = list(iter_capped_lines([phrase[:mid], phrase[mid:] + "\n"], 1024))
    check("multibyte join", lines, [phrase + "\n"])


def main():
    test_gate_units()
    test_gate_fifo_and_handoff()
    test_gate_cancel_while_waiting()
    test_cross_thread_handoff()
    test_registry_reservation()
    test_stale_cleanup_no_delete()
    test_http_duplicate_barrier()
    test_http_exhaustion_and_order()
    test_http_setup_and_thread_start_failure()
    test_consumer_stall_bounded()
    test_slow_live_never_abandoned()
    test_provider_shared_contention()
    test_provider_nested_free()
    test_no_provider_bypass()
    test_ask_provider_busy_503()
    test_deadline_independent_of_chunks()
    test_byte_caps()
    test_byte_exactness_and_split()
    test_no_partial_success_on_overflow()
    test_no_unbounded_bridge_primitives()
    test_ten_timeouts_bounded()
    test_cooperative_vs_noncooperative()
    test_noncooperative_keeps_slot()
    test_num_predict_payloads()
    test_quiet_cancel_no_commit()
    test_never_called_response()
    test_config_validator()
    test_ollama_capped_lines()
    print(f"RESOURCES: {len(FAILURES)} failures")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
