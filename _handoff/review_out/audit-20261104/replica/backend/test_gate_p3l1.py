"""P3-L1 Gate regression: handoff/cancel/timeout atomicity + lease ownership.

Run: backend\\.venv\\Scripts\\python.exe backend\\test_gate_p3l1.py
Fixture-local settings only; runtime defaults untouched.
Determinism comes from the `_pre_consume_hook` seam (pause the granted-
but-not-consumed window with Event witnesses, lock never held while
paused) plus Event/Barrier parking witnesses. No test assumes two
back-to-back calls in one thread block another thread (no GIL reliance);
sleeps only bound holding durations or let a real deadline expire while a
waiter is provably paused. All threads joined boundedly.
T5 covers deadline-vs-release only via end-state invariants (winner varies).
"""
from __future__ import annotations
import sys
import threading
import time

sys.path.insert(0, "backend")

from app.services import gates as gates_mod
from app.services.gates import (
    LeaseGate,
    ProviderBusy,
    ProviderCancelled,
    ProviderWaitTimeout,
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

# T1
def t1_precancel_free():
    print("T1 pre-set cancel, free capacity: no lease, no body")
    g = LeaseGate("t1")
    ev = threading.Event()
    ev.set()
    before = g.stats()
    lease = g.acquire(1, 5, 2.0, kind="x", cancel_event=ev)
    check("T1 lease none", lease, None)
    check("T1 reason cancelled", g.last_reject_reason(), "cancelled")
    check("T1 active 0", g.stats()["active"], 0)
    # cancelled counted separately, not as timeout
    after = g.stats()
    cancelled = after.get("rejected_cancelled", 0) - before.get("rejected_cancelled", 0)
    timeouts = after.get("rejected_timeout", 0) - before.get("rejected_timeout", 0)
    check_true("T1 cancelled stat +1", cancelled == 1, after)
    check_true("T1 timeout stat +0", timeouts == 0, after)
    # provider_call boundary: body must not start
    entered = {"on": False}
    try:
        with provider_call("t1-body", cancel_event=ev):
            entered["on"] = True
        check("T1 provider_call raises", "no-raise", "ProviderCancelled")
    except ProviderCancelled as exc:
        check("T1 code", exc.code, "provider_cancelled")
    except (ProviderBusy, ProviderWaitTimeout) as exc:
        check("T1 wrong mapping", type(exc).__name__, "ProviderCancelled")
    check("T1 body not entered", entered["on"], False)

# T2
def t2_nested_precancel():
    print("T2 nested pre-set cancel: inner body skipped, outer healthy")
    g = provider_gate()
    ev = threading.Event()
    ev.set()
    before = g.stats()
    inner_entered = {"on": False}
    try:
        with provider_call("t2-outer"):
            check_true("T2 outer active 1", g.stats()["active"] >= 1, g.stats())
            try:
                with provider_call("t2-inner", cancel_event=ev):
                    inner_entered["on"] = True
                check("T2 inner raises", "no-raise", "ProviderCancelled")
            except ProviderCancelled:
                check_true("T2 inner cancelled", True, "")
            except (ProviderBusy, ProviderWaitTimeout) as exc:
                check("T2 inner wrong mapping", type(exc).__name__, "ProviderCancelled")
            check("T2 inner body skipped", inner_entered["on"], False)
            # outer still owns lease: can still do work (no extra capacity)
            check_true("T2 outer still held", g.stats()["active"] >= 1, g.stats())
    except Exception as exc:
        check("T2 outer unexpected", type(exc).__name__, "no-exc")
    check("T2 inner body never", inner_entered["on"], False)
    after = g.stats()
    check_true("T2 balanced", after["acquired"] - before["acquired"] == after["released"] - before["released"], (before, after))

# T3: determinism via the pre-consume seam, NOT via scheduling.
# The old waiter thread pauses inside `_finish_granted` (lock NOT held,
# reservation held) and signals `pre_consume`. Every main-thread step below
# runs while the waiter is provably paused there (witness), so no assumption
# about GIL/thread-switch timing is needed.
def t3_fifo_steal():
    print("T3 old waiter + new caller race release: FIFO, no steal")
    g = LeaseGate("t3")
    hold = g.acquire(1, 5, 2.0, kind="hold")
    check_true("T3 hold", hold is not None, "")
    order: list[str] = []
    order_lock = threading.Lock()
    old_box: dict = {}
    pre_consume = threading.Event()
    proceed = threading.Event()
    def _hook(waiter):
        pre_consume.set()
        proceed.wait(timeout=10)
    g._pre_consume_hook = _hook
    try:
        def _old():
            l = g.acquire(1, 5, 10.0, kind="old")
            old_box["lease"] = l
            if l is not None:
                with order_lock:
                    order.append("old")
                l.release()
        t_old = threading.Thread(target=_old)
        t_old.start()
        check_true("T3 old parked", _wait_parked(g, 1), g.stats())
        hold.release()  # handoff marks old granted; old pauses in hook
        check_true("T3 old paused pre-consume (witness)", pre_consume.wait(timeout=10), "")
        # Reservation window, waiter provably paused: newcomer must queue.
        snap = g.stats()
        check("T3 reserved active==1", snap["active"], 1)
        check("T3 granted waiter removed", snap["waiting"], 0)
        check("T3 window invariant G==1",
              snap["active"] - (snap["acquired"] - snap["released"]), 1)
        new_box: dict = {}
        def _new():
            l = g.acquire(1, 5, 10.0, kind="new")
            new_box["lease"] = l
            if l is not None:
                with order_lock:
                    order.append("new")
                l.release()
        t_new = threading.Thread(target=_new)
        t_new.start()
        # Newcomer queues behind the reservation (deterministic by capacity:
        # active==cap), it cannot have stolen the grant.
        check_true("T3 newcomer queued (witness)", _wait_parked(g, 1), g.stats())
        proceed.set()  # let old consume first
        check_true("T3 old joined", _join(t_old, 12), "")
        check_true("T3 new joined", _join(t_new, 12), "")
        check_true("T3 old granted", old_box.get("lease") is not None, old_box)
        check_true("T3 new granted", new_box.get("lease") is not None, new_box)
        with order_lock:
            snap_order = list(order)
        check("T3 fifo order", snap_order, ["old", "new"])
        check("T3 final active 0", g.stats()["active"], 0)
        check_true("T3 balanced", g.stats()["acquired"] == g.stats()["released"], g.stats())
    finally:
        g._pre_consume_hook = None

# T4: determinism via the pre-consume seam. W1 pauses after its grant is
# marked (witness); cancel is then registered provably inside that window,
# so no GIL/scheduling assumption is needed.
def t4_first_cancelled_handoff():
    print("T4 two waiters, first cancelled at handoff: no loss, second proceeds")
    g = LeaseGate("t4")
    hold = g.acquire(1, 5, 2.0, kind="hold")
    ev1 = threading.Event()
    b1: dict = {}
    b2: dict = {}
    pre_consume = threading.Event()
    proceed = threading.Event()
    def _hook(waiter):
        if getattr(waiter, "kind", "") == "w1":
            pre_consume.set()
            proceed.wait(timeout=10)
    g._pre_consume_hook = _hook
    try:
        def _w1():
            l = g.acquire(1, 5, 10.0, kind="w1", cancel_event=ev1)
            b1["lease"] = l
            b1["reason"] = g.last_reject_reason() if l is None else "ok"
        def _w2():
            t0 = time.monotonic()
            l = g.acquire(1, 5, 10.0, kind="w2")
            b2["lease"] = l
            b2["dt"] = time.monotonic() - t0
            if l is not None:
                l.release()
        t1 = threading.Thread(target=_w1)
        t2 = threading.Thread(target=_w2)
        t1.start(); t2.start()
        check_true("T4 both parked", _wait_parked(g, 2), g.stats())
        hold.release()  # handoff marks w1 granted; w1 pauses in hook
        check_true("T4 w1 paused pre-consume (witness)", pre_consume.wait(timeout=10), "")
        ev1.set()  # cancel registered provably inside w1's granted window
        proceed.set()
        check_true("T4 w1 joined", _join(t1, 12), b1)
        check_true("T4 w2 joined", _join(t2, 12), b2)
        check("T4 w1 none", b1.get("lease"), None)
        check("T4 w1 cancelled", b1.get("reason"), "cancelled")
        check_true("T4 w2 granted", b2.get("lease") is not None, b2)
        check_true("T4 w2 no timeout-wait", b2.get("dt", 99) < 9.0, b2)
        check("T4 active 0", g.stats()["active"], 0)
        check_true("T4 balanced", g.stats()["acquired"] == g.stats()["released"], g.stats())
        # cancelled not counted as timeout
        check_true("T4 waiting 0", g.stats()["waiting"] == 0, g.stats())
    finally:
        g._pre_consume_hook = None

# T5
def t5_deadline_release_race():
    print("T5 deadline+release: no double, no active>cap, no lost waiter")
    for trial in range(5):
        g = LeaseGate(f"t5-{trial}")
        hold = g.acquire(1, 5, 2.0, kind="hold")
        box: dict = {}
        def _waiter():
            # short deadline races with main's release (parked first, no barrier)
            l = g.acquire(1, 5, 0.6, kind="w")
            box["lease"] = l
            box["reason"] = g.last_reject_reason() if l is None else "ok"
            if l is not None:
                l.release()
        t = threading.Thread(target=_waiter)
        t.start()
        # ensure waiter parks first
        parked = _wait_parked(g, 1, timeout=5)
        check_true(f"T5 trial {trial} parked", parked, g.stats())
        # release close to deadline expiry (bounded, winner may vary; invariants must hold)
        time.sleep(0.55)
        # release holder (if waiter already timed out, this just decrements; else handoff)
        try:
            hold.release()
        except Exception:
            pass
        check_true(f"T5 trial {trial} joined", _join(t, 12), box)
        snap = g.stats()
        check_true(f"T5 trial {trial} active<=1", snap["active"] <= 1, snap)
        check_true(f"T5 trial {trial} active>=0", snap["active"] >= 0, snap)
        check_true(f"T5 trial {trial} waiting 0", snap["waiting"] == 0, snap)
        check_true(f"T5 trial {trial} balanced", snap["acquired"] == snap["released"] + snap["active"], snap)
        # no double grant: acquired in this trial <=2 (hold + at most one waiter grant)
        check_true(f"T5 trial {trial} acquired<=2", snap["acquired"] <= 2, snap)
        if box.get("lease") is not None:
            # granted path: active must be 0 after its release above (released in thread)
            pass
        else:
            check_true(f"T5 trial {trial} reason timeout", box.get("reason") == "timeout", box)

# T6: two separately-covered orderings, both deterministic (no Barrier race):
#  A) grant marked, THEN cancel registered inside the granted window
#     (waiter paused in the pre-consume hook, witness) -> aborted, no orphan;
#  B) cancel registered BEFORE any grant is marked (waiter provably gone
#     before the holder releases) -> release just decrements, no grant.
def t6_cancel_release_race():
    print("T6 cancel+release: atomic, no orphaned grant")
    for trial in range(3):
        # Phase A: cancel inside the granted window.
        g = LeaseGate(f"t6a-{trial}")
        hold = g.acquire(1, 5, 2.0, kind="hold")
        ev = threading.Event()
        box: dict = {}
        pre_consume = threading.Event()
        proceed = threading.Event()
        def _hook(waiter):
            pre_consume.set()
            proceed.wait(timeout=10)
        g._pre_consume_hook = _hook
        try:
            def _waiter():
                l = g.acquire(1, 5, 10.0, kind="w", cancel_event=ev)
                box["lease"] = l
                box["reason"] = g.last_reject_reason() if l is None else "ok"
                if l is not None:
                    l.release()
            t = threading.Thread(target=_waiter)
            t.start()
            check_true(f"T6A trial {trial} parked", _wait_parked(g, 1, timeout=5), g.stats())
            hold.release()
            check_true(f"T6A trial {trial} paused pre-consume (witness)",
                       pre_consume.wait(timeout=10), "")
            ev.set()  # provably inside the granted window
            proceed.set()
            check_true(f"T6A trial {trial} waiter joined", _join(t, 12), box)
            snap = g.stats()
            check("T6A lease none (aborted)", box.get("lease"), None)
            check("T6A reason cancelled", box.get("reason"), "cancelled")
            check_true(f"T6A trial {trial} active 0", snap["active"] == 0, snap)
            check_true(f"T6A trial {trial} waiting 0", snap["waiting"] == 0, snap)
            check_true(f"T6A trial {trial} balanced",
                       snap["acquired"] == snap["released"], snap)
        finally:
            g._pre_consume_hook = None
        # Phase B: cancel before grant marking (sequential, no race at all).
        g2 = LeaseGate(f"t6b-{trial}")
        hold2 = g2.acquire(1, 5, 2.0, kind="hold")
        ev2 = threading.Event()
        box2: dict = {}
        def _waiter2():
            l = g2.acquire(1, 5, 10.0, kind="w", cancel_event=ev2)
            box2["lease"] = l
            box2["reason"] = g2.last_reject_reason() if l is None else "ok"
        t2 = threading.Thread(target=_waiter2)
        t2.start()
        check_true(f"T6B trial {trial} parked", _wait_parked(g2, 1, timeout=5), g2.stats())
        ev2.set()
        check_true(f"T6B trial {trial} waiter joined", _join(t2, 12), box2)
        check("T6B lease none", box2.get("lease"), None)
        check("T6B reason cancelled", box2.get("reason"), "cancelled")
        check_true(f"T6B trial {trial} queue empty", g2.stats()["waiting"] == 0, g2.stats())
        hold2.release()  # nobody waits: plain decrement, no grant possible
        snap2 = g2.stats()
        check_true(f"T6B trial {trial} active 0", snap2["active"] == 0, snap2)
        check_true(f"T6B trial {trial} balanced",
                   snap2["acquired"] == snap2["released"], snap2)

# T7
def t7_spurious_wake_no_spin():
    print("T7 woken event: no busy loop / unbounded requeue")
    g = LeaseGate("t7")
    hold = g.acquire(1, 5, 2.0, kind="hold")
    # capture waiter events via factory patch (limited, explainable seam)
    created: list = []
    orig_event = gates_mod.threading.Event
    class CountingEvent(orig_event):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.wait_calls = 0
        def wait(self, timeout=None):
            self.wait_calls += 1
            return super().wait(timeout)
    # patch only during waiter parking
    gates_mod.threading.Event = CountingEvent
    box: dict = {}
    waiter_ev_holder: dict = {}
    try:
        def _w():
            l = g.acquire(1, 5, 5.0, kind="w")
            box["lease"] = l
            if l is not None:
                l.release()
        t = threading.Thread(target=_w)
        t.start()
        check_true("T7 parked", _wait_parked(g, 1), g.stats())
        # find waiter event object inside gate
        with g._lock:
            # copy current waiter(s)
            ws = list(g._waiters)
        # new impl uses _Waiter objects with .event; old uses raw Event
        target = ws[0] if ws else None
        if target is not None and hasattr(target, "event"):
            waiter_ev_holder["ev"] = target.event
            waiter_ev_holder["is_new"] = True
        else:
            waiter_ev_holder["ev"] = target
            waiter_ev_holder["is_new"] = False
    finally:
        gates_mod.threading.Event = orig_event
    # spurious wake without grant: set event directly (no release)
    ev_obj = waiter_ev_holder.get("ev")
    if ev_obj is not None:
        try:
            ev_obj.set()
        except Exception:
            pass
        # let waiter spin briefly if buggy (bounded observation, not ordering)
        time.sleep(0.4)
        # waiter must still be waiting (not granted, not returned)
        check_true("T7 still waiting after spurious", t.is_alive(), box)
        # wait_calls must be bounded (no tight spin). Old impl requeues SET event -> thousands.
        calls = getattr(ev_obj, "wait_calls", None)
        if calls is not None:
            check_true("T7 no spin (calls bounded)", calls < 20, calls)
        else:
            # old raw Event path: check via gate state that waiter still queued (not lost)
            check_true("T7 waiter still queued", g.stats()["waiting"] == 1, g.stats())
    else:
        check_true("T7 captured waiter", False, "no waiter")
    hold.release()
    check_true("T7 joined", _join(t, 10), box)
    check_true("T7 granted after real handoff", box.get("lease") is not None, box)
    check("T7 active 0", g.stats()["active"], 0)

# T8
def t8_double_and_concurrent_release():
    print("T8 duplicate + two-thread release: exactly one free")
    g = LeaseGate("t8")
    l = g.acquire(1, 5, 2.0, kind="x")
    check_true("T8 acquired", l is not None, "")
    before = g.stats()
    r1 = l.release()
    r2 = l.release()
    check("T8 first released", r1, "released")
    check("T8 second duplicate", r2, "duplicate")
    after = g.stats()
    check("T8 released +1 only", after["released"] - before["released"], 1)
    check("T8 active 0", after["active"], 0)
    # concurrent release from two threads on fresh lease
    g2 = LeaseGate("t8c")
    l2 = g2.acquire(1, 5, 2.0, kind="y")
    results: list[str] = []
    barrier = threading.Barrier(2)
    def _rel():
        barrier.wait(timeout=10)
        results.append(l2.release())
    ta = threading.Thread(target=_rel)
    tb = threading.Thread(target=_rel)
    ta.start(); tb.start()
    check_true("T8c joined a", _join(ta, 8), "")
    check_true("T8c joined b", _join(tb, 8), "")
    check_true("T8c one released one duplicate", sorted(results) == ["duplicate", "released"], results)
    check("T8c active 0", g2.stats()["active"], 0)
    check("T8c released 1", g2.stats()["released"], 1)

# T9
def t9_foreign():
    print("T9 foreign lease never corrupts counters")
    a = LeaseGate("a")
    b = LeaseGate("b")
    la = a.acquire(1, 5, 2.0, kind="la")
    lb = b.acquire(1, 5, 2.0, kind="lb")
    sa_before = a.stats()
    sb_before = b.stats()
    r = a.release(lb)
    check("T9 foreign label", r, "foreign")
    check("T9 a active unchanged", a.stats()["active"], sa_before["active"])
    check("T9 b active unchanged", b.stats()["active"], sb_before["active"])
    check("T9 a released unchanged", a.stats()["released"], sa_before["released"])
    check("T9 b released unchanged", b.stats()["released"], sb_before["released"])
    check_true("T9 a misuse +1", a.stats()["misuse"] == sa_before["misuse"] + 1, a.stats())
    # real releases still balanced
    la.release()
    lb.release()
    check_true("T9 a balanced", a.stats()["acquired"] == a.stats()["released"], a.stats())
    check_true("T9 b balanced", b.stats()["acquired"] == b.stats()["released"], b.stats())

# T10
def t10_nested():
    print("T10 nested: no deadlock, no extra capacity, exc safe")
    g = provider_gate()
    before = g.stats()
    try:
        with provider_call("t10-outer"):
            mid_active = g.stats()["active"]
            with provider_call("t10-inner"):
                inner_active = g.stats()["active"]
                check("T10 no extra capacity", inner_active, mid_active)
            # exception in nested scope must not corrupt outer
            try:
                with provider_call("t10-inner2"):
                    raise RuntimeError("synthetic nested failure")
            except RuntimeError:
                pass
            check_true("T10 outer still held after nested exc", g.stats()["active"] >= 1, g.stats())
    except Exception as exc:
        check("T10 unexpected", type(exc).__name__, "no-exc")
    after = g.stats()
    check("T10 balanced delta", after["acquired"] - before["acquired"], after["released"] - before["released"])
    check("T10 active restored", after["active"], before["active"])

# T11
def t11_transfer():
    print("T11 explicit cross-thread transfer: designated owner releases once")
    g = LeaseGate("t11")
    lease = g.acquire(1, 5, 2.0, kind="owner-main")
    check_true("T11 acquired", lease is not None, "")
    # explicit transfer API must exist (not raw Event as proof)
    check_true("T11 transfer API", hasattr(lease, "transfer_to"), "missing transfer_to")
    if not hasattr(lease, "transfer_to"):
        # old code path: still verify thread-local does not grant free cross-thread
        lease.release()
        return
    pumped = threading.Event()
    done = threading.Event()
    box: dict = {}
    def _pump():
        # designated new owner claims explicitly
        lease.transfer_to()
        # thread-local depth must not grant free capacity here
        check_true("T11 pump depth 0", getattr(g._local, "depth", 0) == 0, "")
        # acquiring again must consume real capacity (blocked while transferred lease held)
        # Instead verify direct: pump releases exactly once
        r = lease.release()
        box["release"] = r
        pumped.set()
        # second release is misuse, not second free
        box["dup"] = lease.release()
        done.set()
    # main thread-local depth must be 0 (no provider_call active), else nested would be free
    check_true("T11 main depth 0", getattr(g._local, "depth", 0) == 0, "")
    t = threading.Thread(target=_pump)
    t.start()
    check_true("T11 pump done", done.wait(timeout=10), "")
    check_true("T11 joined", _join(t, 8), "")
    check("T11 release once", box.get("release"), "released")
    check("T11 dup", box.get("dup"), "duplicate")
    check("T11 active 0", g.stats()["active"], 0)
    check_true("T11 balanced", g.stats()["acquired"] == g.stats()["released"], g.stats())
    # leftover thread-local in either thread must not create free grant
    l2 = g.acquire(1, 5, 2.0, kind="after")
    check_true("T11 after needs real capacity", l2 is not None, g.stats())
    if l2 is not None:
        l2.release()

# T12
def t12_cancel_boundary():
    print("T12 cancel during wait + just-after-grant: boundary rechecked, no leak")
    # during wait
    g = LeaseGate("t12a")
    hold = g.acquire(1, 5, 2.0, kind="hold")
    ev = threading.Event()
    box: dict = {}
    def _w():
        l = g.acquire(1, 5, 10.0, kind="w", cancel_event=ev)
        box["lease"] = l
        box["reason"] = g.last_reject_reason() if l is None else "ok"
    t = threading.Thread(target=_w)
    t.start()
    check_true("T12a parked", _wait_parked(g, 1), g.stats())
    ev.set()
    check_true("T12a joined", _join(t, 10), box)
    check("T12a lease none", box.get("lease"), None)
    check("T12a cancelled", box.get("reason"), "cancelled")
    hold.release()
    check("T12a active 0", g.stats()["active"], 0)
    # just-after-grant: cancel registered provably inside the granted window
    # (waiter paused in the pre-consume hook, witness) -> aborted, no body.
    g2 = LeaseGate("t12b")
    hold2 = g2.acquire(1, 5, 2.0, kind="hold")
    ev2 = threading.Event()
    box2: dict = {}
    entered = {"on": False}
    pre2 = threading.Event()
    proceed2 = threading.Event()
    def _hook2(waiter):
        pre2.set()
        proceed2.wait(timeout=10)
    g2._pre_consume_hook = _hook2
    try:
        def _w2():
            l = g2.acquire(1, 5, 10.0, kind="w", cancel_event=ev2)
            box2["lease"] = l
            box2["reason"] = g2.last_reject_reason() if l is None else "ok"
            if l is not None:
                # A returned lease here would mean provider body starts.
                entered["on"] = True
                l.release()
        t2 = threading.Thread(target=_w2)
        t2.start()
        check_true("T12b parked", _wait_parked(g2, 1), g2.stats())
        hold2.release()
        check_true("T12b paused pre-consume (witness)", pre2.wait(timeout=10), "")
        ev2.set()  # provably inside the granted window
        proceed2.set()
        check_true("T12b joined", _join(t2, 10), box2)
        check("T12b lease none (aborted grant)", box2.get("lease"), None)
        check("T12b cancelled", box2.get("reason"), "cancelled")
        check("T12b body never", entered["on"], False)
        check("T12b active 0 (no leak)", g2.stats()["active"], 0)
        check_true("T12b balanced", g2.stats()["acquired"] == g2.stats()["released"] + g2.stats()["active"], g2.stats())
    finally:
        g2._pre_consume_hook = None
    # T12c: deadline-before-grant vs grant-before-deadline, separately covered.
    # (c1) waiter deadline expires provably BEFORE any release: sequential,
    # no race -> timeout, then the late release just decrements.
    g3 = LeaseGate("t12c1")
    h3 = g3.acquire(1, 5, 2.0, kind="hold")
    box3: dict = {}
    def _w3():
        l = g3.acquire(1, 5, 0.4, kind="w")
        box3["lease"] = l
        box3["reason"] = g3.last_reject_reason() if l is None else "ok"
        if l is not None:
            l.release()
    t3 = threading.Thread(target=_w3)
    t3.start()
    check_true("T12c1 parked", _wait_parked(g3, 1), g3.stats())
    check_true("T12c1 waiter joined (timed out first)", _join(t3, 10), box3)
    check("T12c1 timeout", box3.get("reason"), "timeout")
    h3.release()  # nobody waits: plain decrement, no grant possible
    check("T12c1 no leak active 0", g3.stats()["active"], 0)
    check_true("T12c1 balanced", g3.stats()["acquired"] == g3.stats()["released"], g3.stats())
    # (c2) grant marked BEFORE the deadline passes: waiter pauses in the
    # pre-consume hook (witness) while its short deadline expires, then is
    # released -> grant wins over timeout, lease consumed.
    g4 = LeaseGate("t12c2")
    h4 = g4.acquire(1, 5, 2.0, kind="hold")
    box4: dict = {}
    pre4 = threading.Event()
    proceed4 = threading.Event()
    def _hook4(waiter):
        pre4.set()
        proceed4.wait(timeout=10)
    g4._pre_consume_hook = _hook4
    try:
        def _w4():
            l = g4.acquire(1, 5, 0.6, kind="w")
            box4["lease"] = l
            box4["reason"] = g4.last_reject_reason() if l is None else "ok"
            if l is not None:
                l.release()
        t4 = threading.Thread(target=_w4)
        t4.start()
        check_true("T12c2 parked", _wait_parked(g4, 1), g4.stats())
        h4.release()
        check_true("T12c2 paused pre-consume (witness)", pre4.wait(timeout=10), "")
        time.sleep(0.8)  # deadline (0.6s) provably expires inside the granted window
        proceed4.set()
        check_true("T12c2 joined", _join(t4, 10), box4)
        check("T12c2 grant wins over timeout", box4.get("reason"), "ok")
        check_true("T12c2 consumed", box4.get("lease") is not None, box4)
        check("T12c2 no leak active 0", g4.stats()["active"], 0)
    finally:
        g4._pre_consume_hook = None

def t_stats_separation():
    print("T13 stats: busy/timeout/cancelled distinct, no clamp hiding")
    import pathlib
    text = pathlib.Path("backend/app/services/gates.py").read_text(encoding="utf-8")
    check_true("cancelled stat exists", "rejected_cancelled" in text, "")
    check_true("no active clamp", "max(0, self._active" not in text and "max(0,self._active" not in text, "")
    # behavioural: timeout then cancel produce distinct reasons and stats
    g = LeaseGate("t13")
    h = g.acquire(1, 0, 2.0, kind="h")
    # busy
    b = g.acquire(1, 0, 0.2, kind="b")
    check("busy none", b, None)
    check("busy reason", g.last_reject_reason(), "busy")
    h.release()
    # timeout
    h2 = g.acquire(1, 0, 2.0, kind="h2")
    t0 = time.monotonic()
    w = g.acquire(1, 1, 0.4, kind="w")
    dt = time.monotonic() - t0
    check("timeout none", w, None)
    check("timeout reason", g.last_reject_reason(), "timeout")
    check_true("timeout bounded", dt < 3.0, dt)
    h2.release()

def main():
    t1_precancel_free()
    t2_nested_precancel()
    t3_fifo_steal()
    t4_first_cancelled_handoff()
    t5_deadline_release_race()
    t6_cancel_release_race()
    t7_spurious_wake_no_spin()
    t8_double_and_concurrent_release()
    t9_foreign()
    t10_nested()
    t11_transfer()
    t12_cancel_boundary()
    t_stats_separation()
    print(f"\nP3L1: {len(FAILURES)} failures: {FAILURES}")
    return 1 if FAILURES else 0

if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
