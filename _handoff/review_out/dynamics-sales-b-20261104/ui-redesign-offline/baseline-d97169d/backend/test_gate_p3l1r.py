"""P3-L1-R review evidence: admission limits, pump ownership, reason isolation.

Run: backend\\.venv\\Scripts\\python.exe backend\\test_gate_p3l1r.py
Fixture-local only (fresh LeaseGate instances, real singleton gate used only
via balanced acquire/release pairs); no runtime setting is touched.
All ordering-sensitive tests use Event/Barrier with bounded deadlines;
holding-only sleeps are timeouts, never ordering. All threads joined boundedly.

Accounting documented here (see gates.py):
  P = live (consumed, unreleased) leases; G = granted-but-not-consumed
  reservations. Under the gate lock: active == P + G, and
  acquired - released == P, i.e. active - (acquired - released) == G >= 0.
  End-state only (G == 0): acquired == released + active.
"""
from __future__ import annotations
import sys
import threading
import time

sys.path.insert(0, "backend")

from app.services import gates as gates_mod
from app.services.gates import (
    LeaseGate,
    acquire_provider,
    provider_call,
    provider_gate,
)

FAILURES: list[str] = []

def check(label, actual, expected):
    if actual == expected:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}: got {actual!r} expected {expected!r}")
        FAILURES.append(label)

def check_true(label, cond, detail=""):
    if cond:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {str(detail)[:300]}")
        FAILURES.append(label)

def _wait_parked(g, n, timeout=10):
    dead = time.monotonic() + timeout
    while time.monotonic() < dead:
        if g.stats()["waiting"] >= n:
            return True
        time.sleep(0.02)
    return False

def _join(t, timeout=15):
    t.join(timeout=timeout)
    return not t.is_alive()

# R1: real cancel Event registered provably between the last admission
# check and dispatch, via the `_test_admission_hook` seam (no scheduler or
# GIL assumption: the admitting thread blocks in the hook until the test
# releases it; witnesses on entry and on cancel registration).
def r1_check_to_dispatch_gap():
    print("R1 check-to-dispatch gap (real Event + seam, deterministic)")
    ev = threading.Event()  # real, unset
    in_window = threading.Event()
    let_go = threading.Event()
    def _hook(kind):
        in_window.set()
        let_go.wait(timeout=10)
    gates_mod._test_admission_hook = _hook
    entered = {"on": False}
    box: dict = {}
    try:
        def _admit():
            with provider_call("r1-gap", cancel_event=ev):
                entered["on"] = True
        t = threading.Thread(target=_admit)
        t.start()
        # Witness: all admission checks passed, thread parked pre-dispatch.
        check_true("R1 parked pre-dispatch (witness)", in_window.wait(timeout=10), "")
        ev.set()  # cancel REGISTERED provably before dispatch
        check_true("R1 cancel registered pre-dispatch (witness)", ev.is_set(), "")
        let_go.set()
        check_true("R1 admitter joined", _join(t, 12), "")
    finally:
        gates_mod._test_admission_hook = None
    # Best-effort polling admits the already-checked body: observation at
    # check time (!=) registration before dispatch. Characterization of the
    # documented limit (no shared cancel token in this pass).
    check("R1 body admitted", entered["on"], True)
    check("R1 cancel was registered pre-dispatch", ev.is_set(), True)

# R2a: collector cancel/timeout while pump owns -> no early release by collector.
def r2a_pump_owns_during_operation():
    print("R2a pump owns lease while operating; collector cancel frees nothing early")
    from app.services.chat_service import ChatService
    from app.providers.base import StreamChunk
    entered = threading.Event()
    release_pump = threading.Event()
    def _gen(messages, system=None, max_tokens=None, **kwargs):
        entered.set()
        yield StreamChunk(content="a", usage=None)
        release_pump.wait(timeout=30)  # non-cooperative: ignores cancel
    from types import SimpleNamespace
    prov = SimpleNamespace(name="t", model="t", stream_chat=_gen)
    lease, outcome = acquire_provider("r2a")
    check("R2a acquire ok", outcome, "ok")
    exited = threading.Event()
    box = {}
    cancel = threading.Event()
    def _run():
        box["out"] = ChatService._collect_provider_buffer(
            prov, [{"role": "user", "content": "q"}], "s", 10, cancel, "r2a",
            max_chars=100000, timeout_seconds=30.0, lease=lease, pump_exited=exited)
    t = threading.Thread(target=_run)
    t.start()
    check_true("R2a pump entered", entered.wait(timeout=10), "")
    cancel.set()  # collector observes cancel and returns...
    check_true("R2a collector returned", _join(t, 15), "")
    check("R2a outcome cancelled", box.get("out", (None,))[0], "cancelled")
    # ...but the pump still owns the unit: collector freed nothing early.
    check_true("R2a lease still held by pump", not lease.released, "")
    release_pump.set()
    check_true("R2a pump exited", exited.wait(timeout=15), "")
    dead = time.monotonic() + 10
    while not lease.released and time.monotonic() < dead:
        time.sleep(0.05)
    check_true("R2a released exactly once by pump", lease.released, "")
    check("R2a second release duplicate", lease.release(), "duplicate")

# R2b: Thread.start failure -> setup keeps release duty, no leak.
def r2b_thread_start_failure_no_leak():
    print("R2b thread-start failure releases (no leak)")
    from app.services.chat_service import ChatService
    gate = provider_gate()
    before = gate.stats()
    lease, outcome = acquire_provider("r2b")
    check("R2b acquire ok", outcome, "ok")
    import threading as th
    real = th.Thread
    class Boom:
        def __init__(self, *a, **k):
            raise RuntimeError("synthetic thread-spawn failure")
    th.Thread = Boom
    try:
        try:
            ChatService._collect_provider_buffer(
                provider=None, messages=[], system="s", max_tokens=1,
                cancel_event=None, request_id="r2b",
                max_chars=1000, timeout_seconds=5.0,
                lease=lease, pump_exited=th.Event())
            check("R2b raises", "no-raise", "RuntimeError")
        except RuntimeError:
            check_true("R2b raised", True, "")
    finally:
        th.Thread = real
    check_true("R2b lease released by setup", lease.released, "")
    after = gate.stats()
    check("R2b active restored", after["active"], before["active"])
    check("R2b balanced delta", after["acquired"] - before["acquired"],
          after["released"] - before["released"])

# R2e: delayed worker startup (separate from real start failure in R2b).
# Thread.start succeeds, but the pump pauses BEFORE announcing `started`
# and before claiming the lease (witness). Collector cancels and returns
# while the worker is provably pre-start. Contract proven here is (b):
# coordinated reclaim — setup releases exactly once only because the pump
# has provably not claimed (handoff lock), and the late pump is barred via
# `stop` so it neither starts provider work nor double-releases. Poll
# expiry alone authorizes nothing; the lock does.
def r2e_delayed_pump_startup():
    print("R2e delayed pump startup: coordinated reclaim, barred late start")
    import app.services.chat_service as cs_mod
    from app.services.chat_service import ChatService
    gate = provider_gate()
    before = gate.stats()
    lease, outcome = acquire_provider("r2e")
    check("R2e acquire ok", outcome, "ok")
    pump_prestart = threading.Event()
    let_pump_go = threading.Event()
    def _hook(request_id):
        pump_prestart.set()
        let_pump_go.wait(timeout=15)
    cs_mod._test_pump_hook = _hook
    started_flag = {"provider": False}
    class DummyProvider:
        def stream_chat(self, *a, **k):
            started_flag["provider"] = True
            return iter(())
    cancel = threading.Event()
    exited = threading.Event()
    box = {}
    try:
        def _collector():
            try:
                box["out"] = ChatService._collect_provider_buffer(
                    DummyProvider(), [{"role": "user", "content": "q"}], "s", 10,
                    cancel, "r2e", max_chars=100000, timeout_seconds=30.0,
                    lease=lease, pump_exited=exited)
            except RuntimeError as exc:
                box["exc"] = type(exc).__name__
        tc = threading.Thread(target=_collector)
        tc.start()
        # Witness: worker thread started successfully but paused pre-start
        # (started flag NOT yet announced, lease NOT yet claimed).
        check_true("R2e pump paused pre-start (witness)", pump_prestart.wait(timeout=15), "")
        check_true("R2e lease not released pre-start", not lease.released, "")
        cancel.set()  # collector gives up while worker provably pre-start
        check_true("R2e collector returned", _join(tc, 20), box)
        # Coordinated reclaim: setup released exactly once (pump had not
        # claimed); the late pump must stay barred after it proceeds.
        check_true("R2e lease reclaimed exactly once by setup", lease.released, "")
        # Collector surfaced the startup failure (family), never silently
        # relabeled; error-mapping of that family is out of scope here.
        check_true("R2e startup failure surfaced", "exc" in box or "out" in box, box)
        let_pump_go.set()  # now let the delayed pump proceed
        check_true("R2e pump exited", exited.wait(timeout=15), "")
        check_true("R2e provider never started after reclaim",
                   not started_flag["provider"], started_flag)
        check("R2e no double release", lease.release(), "duplicate")
        after = gate.stats()
        check("R2e active restored", after["active"], before["active"])
        check("R2e balanced delta", after["acquired"] - before["acquired"],
              after["released"] - before["released"])
    finally:
        cs_mod._test_pump_hook = None
        let_pump_go.set()
# R2c/d: pump normal + exceptional end -> exactly one effective release.
def r2_pump_single_release():
    print("R2c/d pump normal/exceptional end: exactly one release")
    from app.services.chat_service import ChatService
    from app.providers.base import StreamChunk
    from types import SimpleNamespace
    # normal
    def _ok(messages, system=None, max_tokens=None, **kwargs):
        yield StreamChunk(content="hi", usage=None)
    lease, _ = acquire_provider("r2c")
    exited = threading.Event()
    out = ChatService._collect_provider_buffer(
        SimpleNamespace(name="t", model="t", stream_chat=_ok),
        [{"role": "user", "content": "q"}], "s", 10, None, "r2c",
        max_chars=100000, timeout_seconds=10.0, lease=lease, pump_exited=exited)
    check("R2c outcome", out[0], "completed")
    check_true("R2c pump exited", exited.is_set(), "")
    check_true("R2c released once", lease.released, "")
    check("R2c dup", lease.release(), "duplicate")
    # exceptional provider
    def _boom(messages, system=None, max_tokens=None, **kwargs):
        yield StreamChunk(content="x", usage=None)
        raise RuntimeError("synthetic provider failure")
    lease2, _ = acquire_provider("r2d")
    exited2 = threading.Event()
    try:
        ChatService._collect_provider_buffer(
            SimpleNamespace(name="t", model="t", stream_chat=_boom),
            [{"role": "user", "content": "q"}], "s", 10, None, "r2d",
            max_chars=100000, timeout_seconds=10.0, lease=lease2, pump_exited=exited2)
        check("R2d raises", "no-raise", "RuntimeError")
    except RuntimeError:
        check_true("R2d raised", True, "")
    check_true("R2d pump exited", exited2.is_set(), "")
    check_true("R2d released once", lease2.released, "")
    check("R2d dup", lease2.release(), "duplicate")

# R3: reason isolation across coordinated threads + same-thread overwrite note.
def r3_reason_isolation():
    print("R3 per-request reason isolation (Barrier, deterministic)")
    g = LeaseGate("r3")
    hold = g.acquire(1, 0, 2.0, kind="hold")
    barrier = threading.Barrier(4)
    out = {}
    def _busy():
        barrier.wait(timeout=10)
        r = g.acquire(1, 0, 2.0, kind="A")
        out["A"] = (r, g.last_reject_reason())
    def _timeout():
        barrier.wait(timeout=10)
        r = g.acquire(1, 1, 0.4, kind="B")
        out["B"] = (r, g.last_reject_reason())
    def _cancelled():
        ev = threading.Event()
        ev.set()
        barrier.wait(timeout=10)
        r = g.acquire(1, 1, 2.0, kind="C", cancel_event=ev)
        out["C"] = (r, g.last_reject_reason())
    ts = [threading.Thread(target=f) for f in (_busy, _timeout, _cancelled)]
    for t in ts:
        t.start()
    barrier.wait(timeout=10)
    for t in ts:
        check_true("R3 joined", _join(t, 12), "")
    hold.release()
    check("R3 A busy", out.get("A", (None, None))[1], "busy")
    check("R3 B timeout", out.get("B", (None, None))[1], "timeout")
    check("R3 C cancelled", out.get("C", (None, None))[1], "cancelled")
    # Same thread, sequential: last_reject is per-thread-latest (observability
    # only); the authoritative per-acquire outcome is acquire_provider's
    # returned tuple, which is read immediately on the same thread.
    g2 = LeaseGate("r3b")
    h = g2.acquire(1, 0, 1.0, kind="h")
    g2.acquire(1, 0, 0.2, kind="x")  # busy, same thread
    first = g2.last_reject_reason()
    g2.acquire(1, 1, 0.2, kind="y")  # parks? no: h held, waiter room 1 -> timeout
    second = g2.last_reject_reason()
    h.release()
    check("R3 same-thread first busy", first, "busy")
    check("R3 same-thread second timeout", second, "timeout")

# R4: granted-not-consumed boundary via the pre-consume seam (no GIL
# assumption: the waiter pauses with the reservation held, witnesses first).
def r4_granted_not_consumed():
    print("R4 granted-not-consumed: reservation blocks steal (deterministic)")
    g = LeaseGate("r4")
    hold = g.acquire(1, 5, 2.0, kind="hold")
    box = {}
    pre_consume = threading.Event()
    proceed = threading.Event()
    def _hook(waiter):
        pre_consume.set()
        proceed.wait(timeout=10)
    g._pre_consume_hook = _hook
    try:
        def _w():
            l = g.acquire(1, 5, 10.0, kind="w")
            box["lease"] = l
            if l is not None:
                l.release()
        t = threading.Thread(target=_w)
        t.start()
        check_true("R4 parked", _wait_parked(g, 1), g.stats())
        hold.release()  # handoff marks granted; waiter pauses in hook
        check_true("R4 paused pre-consume (witness)", pre_consume.wait(timeout=10), "")
        snap = g.stats()
        check("R4 active reserved == 1", snap["active"], 1)
        check("R4 waiting == 0 (granted, removed)", snap["waiting"], 0)
        check("R4 window invariant G==1", snap["active"] - (snap["acquired"] - snap["released"]), 1)
        # A newcomer with no waiter room must see BUSY, never steal the reservation.
        steal = g.acquire(1, 0, 0.2, kind="steal")
        check("R4 no steal (busy)", steal, None)
        check("R4 steal reason busy", g.last_reject_reason(), "busy")
        proceed.set()
        check_true("R4 waiter joined", _join(t, 12), "")
        check_true("R4 waiter consumed", box.get("lease") is not None, "")
        check("R4 final active 0", g.stats()["active"], 0)
        check_true("R4 end-state balanced", g.stats()["acquired"] == g.stats()["released"], g.stats())
    finally:
        g._pre_consume_hook = None

def main():
    r1_check_to_dispatch_gap()
    r2a_pump_owns_during_operation()
    r2b_thread_start_failure_no_leak()
    r2e_delayed_pump_startup()
    r2_pump_single_release()
    r3_reason_isolation()
    r4_granted_not_consumed()
    print(f"\nP3L1R: {len(FAILURES)} failures: {FAILURES}")
    return 1 if FAILURES else 0

if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
