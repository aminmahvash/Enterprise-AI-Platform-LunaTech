"""Admission leases with explicit ownership (single responsibility).

One shared primitive for every bounded resource in the streaming path:

- the SSE admission slots (HTTP layer),
- the provider in-flight slots (model inference capacity),
- per-run registry lifetime (handled by the caller with owner tokens).

Contract P3-L1 (handoff / cancel / timeout / ownership):

- Waiter states (explicit, testable): ``waiting`` (queued) -> ``granted``
  (removed from queue, capacity reserved, event set, awaiting consumption)
  -> consumed (lease returned) | ``cancelled`` / ``timeout`` (removed,
  counted separately). Only the transition taken under ``_lock`` is
  decisive; a raw Event is never the sole proof of ownership.
- ``active`` counts live leases PLUS ``granted``-but-not-yet-consumed
  reservations (transfer, never a decrement-then-increment window). A new
  arriver can never steal a reserved unit: after ``release`` hands off,
  ``active`` stays at cap and the newcomer queues behind.
- Racing grant/cancel/timeout is decided atomically under ``_lock`` by
  checking ``waiter.state``: whichever of grant-marking, cancel-removal or
  timeout-removal finds ``waiting`` first wins. A ``granted`` waiter that
  observes ``cancel_event`` before consumption aborts the reservation
  (frees/transfers it, counts ``cancelled``) instead of starting provider
  work. A ``granted`` waiter whose deadline already passed still consumes
  (grant wins over timeout); an ungranted waiter whose deadline passed
  times out.
- Admission boundary is two-layered polling, NOT atomic with the
  cancel registration: (1) ``acquire`` re-checks ``cancel_event`` under
  lock before fast-path grant and before consuming a ``granted``
  reservation (these re-checks ARE atomic w.r.t. grant marking); (2)
  ``provider_call`` re-checks ``cancel_event`` after ``acquire`` returns
  and before the provider body starts, releasing the just-acquired lease
  and raising ``Cancelled`` instead of running the body. Limits
  (no shared token/state with the canceller, by design in this pass):
  "observed cancelled" (!=) "cancel registered" — a ``.set()`` landing
  (a) between the second check and the ``yield``, or (b) between the
  ``yield`` and the caller's first provider invocation, or (c) after an
  explicit lease is acquired but before the pump's first provider step,
  is only cooperatively observed (polling slices / ``internal_cancel``),
  never atomically blocked. Adding another ``is_set`` check only narrows
  these windows; it does not close them. The logical start of provider
  work is the ``yield`` inside ``provider_call`` (or the first provider
  iterator step for explicit leases).
- Ownership: each real lease has exactly one designated holder: the thread
  that consumed it, or the thread that explicitly claimed it via
  ``transfer_to()`` for cross-thread handoff (collector -> pump). The
  ``owner`` field is observability; ``release`` stays idempotent and
  thread-safe (exactly one ``released``, repeats are ``duplicate`` misuse)
  and never enforces thread identity, but callers MUST pass the object
  explicitly and the new owner MUST claim it. Thread-local ``depth`` only
  tracks same-thread reentrancy for free nesting and never confers
  cross-thread permission.
- Nesting: same-thread ``depth>0`` is free (no capacity, no release). A
  nested acquire with a set ``cancel_event`` returns ``cancelled``
  (no marker, outer untouched) so a cancelled inner body never runs.
- Outcomes stay distinct: ``busy`` / ``timeout`` / ``cancelled`` have
  separate stats (``rejected_busy`` / ``rejected_timeout`` /
  ``rejected_cancelled``) and separate ``last_reject`` values; cancel is
  never reported as timeout. No counter is clamped: ``active`` only moves
  on proven transitions, so underflow would surface as misuse instead of
  being hidden.
- ``_lock`` is held only for queue/grant/release transitions, never across
  provider work or ``Event.wait`` slices.

Design rules (see the phase report for rationale):

- Capacity numbers are read fresh from settings on every acquire; no live
  primitive is ever replaced, so a config change cannot orphan holders.
- Every acquire yields a lease object bound to (gate, generation). Release
  is idempotent and thread-safe: a repeated release is recorded as misuse
  (warning log + counter) instead of corrupting counters.
- Same-thread nested acquisition is free (thread-local depth): internal
  retries and fallbacks never deadlock on their own outer slot and never
  consume extra capacity. Cross-thread handoff uses explicit lease passing
  plus ``transfer_to()``.
- Waiters queue FIFO on explicit waiter objects with an absolute deadline;
  grant/cancel/timeout transitions happen under the same lock, so release
  can never grant to a departed waiter and a newcomer can never steal a
  reservation.
- Stats (acquired/released/rejected_busy/rejected_timeout/
  rejected_cancelled/misuse/active/waiting) are observable for tests
  without touching internals.
"""

from __future__ import annotations

import collections
import logging
import threading
import time
from contextlib import contextmanager

logger = logging.getLogger(__name__)


# Test-only seam (default None; production never sets it). When set by a
# test to a callable, `provider_call` invokes it after its post-acquire
# cancel re-check passes and before the provider body is dispatched
# (`yield`). It runs in the admitting thread with no gate lock held, so a
# test can register a REAL cancel Event inside this exact window with
# witnesses on both sides. Must be bounded and must not raise.
_test_admission_hook = None


class Lease:
    """Ownership handle for one acquired capacity unit."""

    __slots__ = ("gate", "generation", "kind", "owner", "released")

    def __init__(self, gate: "LeaseGate", generation: int, kind: str) -> None:
        self.gate = gate
        self.generation = generation
        self.kind = kind
        self.owner = threading.current_thread().name
        self.released = False

    def release(self) -> str:
        """Idempotent, thread-safe release. Returns an outcome label."""
        return self.gate.release(self)

    def transfer_to(self, owner: str | None = None) -> "Lease":
        """Claim designated ownership for an explicit cross-thread handoff.

        Must be called by (or for) the thread that will own the lease next
        (collector -> pump). ``owner`` defaults to the calling thread name.
        Returns ``self`` for chaining. This only updates observability;
        ``release`` remains idempotent for any holder, but the contract
        requires exactly one designated owner to release exactly once, and
        thread-local ``depth`` never confers permission across threads.
        """
        self.owner = owner if owner is not None else threading.current_thread().name
        return self


class _Waiter:
    """Explicit FIFO waiter: state is the proof of grant, not the Event."""

    __slots__ = ("event", "state", "kind")

    def __init__(self, kind: str) -> None:
        self.event = threading.Event()
        self.state = "waiting"  # waiting | granted | cancelled | timeout
        self.kind = kind


class LeaseGate:
    """Counting admission gate with FIFO waiters and observable stats."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._lock = threading.Lock()
        self._waiters: collections.deque[_Waiter] = collections.deque()
        self._active = 0
        self._generation = 0
        self._stats = {
            "acquired": 0,
            "released": 0,
            "rejected_busy": 0,
            "rejected_timeout": 0,
            "rejected_cancelled": 0,
            "misuse": 0,
        }
        self._local = threading.local()
        # Test-only seam (default None; production never sets it). When a
        # test assigns a callable, the waiter thread that owns a `granted`
        # reservation invokes it via `_finish_granted` with NO lock held,
        # after observing its own grant and before consuming/aborting it.
        # Lets tests pause this exact window (Event/Barrier with witnesses)
        # while newcomers/cancels proceed. Must be bounded, must not raise.
        self._pre_consume_hook = None

    def stats(self) -> dict:
        """Snapshot of counters plus live active/waiting depth."""
        with self._lock:
            snap = dict(self._stats)
            snap["active"] = self._active
            snap["waiting"] = len(self._waiters)
            return snap

    def last_reject_reason(self) -> str:
        """Reason recorded by this thread's most recent rejection."""
        return getattr(self._local, "last_reject", "timeout")

    def _reject_locked(self, reason: str) -> None:
        # Caller holds _lock for stats; last_reject is thread-local.
        if reason == "busy":
            self._stats["rejected_busy"] += 1
        elif reason == "cancelled":
            self._stats["rejected_cancelled"] += 1
        else:
            self._stats["rejected_timeout"] += 1
        self._local.last_reject = reason

    def _try_transfer_to_next_locked(self) -> bool:
        """Grant the reservation to the next live waiter (caller holds lock).

        Pops non-waiting heads, marks the first live waiter granted and
        sets its event. ``active`` is unchanged (transfer) and ``acquired``
        is NOT counted yet: it is counted at consumption, so an aborted
        (granted-then-cancelled) reservation never inflates ``acquired``
        and final ``acquired == released + active`` holds. Returns True
        when a waiter was granted.
        """
        while self._waiters:
            nxt = self._waiters.popleft()
            if nxt.state != "waiting":
                continue
            nxt.state = "granted"
            nxt.event.set()
            return True
        return False

    def acquire(self, max_inflight: int, max_waiters: int,
                timeout_seconds: float, kind: str = "",
                cancel_event=None) -> "Lease | None":
        """Take one unit, wait boundedly, or return None (fast reject).

        Returns ``None`` when no waiter slot is free (busy), the wait
        deadline passes (timeout), or ``cancel_event`` is set before or
        while waiting (cancelled, counted separately from timeout). Never
        blocks indefinitely. A nested call on a thread that already holds
        a lease of this gate returns a free child marker instead of
        consuming capacity, unless cancelled (then None/cancelled and the
        outer lease is untouched). Wait slices are short so cancellation
        is observed promptly. A granted-but-cancelled-before-consumption
        reservation is aborted (freed/transferred, counted cancelled) and
        never yields a lease.
        """
        if getattr(self._local, "depth", 0) > 0:
            if cancel_event is not None and cancel_event.is_set():
                with self._lock:
                    self._reject_locked("cancelled")
                return None
            lease = Lease(self, -1, kind or "nested")
            lease.released = True  # no capacity consumed; nothing to release
            return lease
        # Pre-check: a pre-set cancel never admits, even with free capacity.
        if cancel_event is not None and cancel_event.is_set():
            with self._lock:
                self._reject_locked("cancelled")
            return None
        cap = max(1, int(max_inflight))
        max_q = max(0, int(max_waiters))
        deadline = time.monotonic() + max(0.0, float(timeout_seconds))
        waiter: _Waiter | None = None
        with self._lock:
            # Re-check cancel atomically: cancel set between entry check and
            # lock acquisition must not grant.
            if cancel_event is not None and cancel_event.is_set():
                self._reject_locked("cancelled")
                return None
            if self._active < cap and not self._waiters:
                return self._grant_locked(kind)
            if len(self._waiters) >= max_q:
                self._reject_locked("busy")
                return None
            waiter = _Waiter(kind or self.name)
            self._waiters.append(waiter)
        assert waiter is not None
        while True:
            if cancel_event is not None and cancel_event.is_set():
                with self._lock:
                    if waiter.state == "waiting":
                        waiter.state = "cancelled"
                        try:
                            self._waiters.remove(waiter)
                        except ValueError:
                            pass
                        self._reject_locked("cancelled")
                        return None
                    if waiter.state == "granted":
                        # Admission abort: free the reservation instead of
                        # starting provider work.
                        return self._finish_granted(waiter, cancel_event, timeout_expired=False)
                    # Already terminal (timeout): report consistently.
                    self._reject_locked("cancelled" if waiter.state == "cancelled" else "timeout")
                    return None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                with self._lock:
                    if waiter.state == "waiting":
                        waiter.state = "timeout"
                        try:
                            self._waiters.remove(waiter)
                        except ValueError:
                            pass
                        self._reject_locked("timeout")
                        return None
                    if waiter.state == "granted":
                        # Grant wins over timeout: consume (cancel already
                        # handled above, so no cancel pending here).
                        return self._finish_granted(waiter, cancel_event, timeout_expired=True)
                    self._reject_locked("timeout")
                    return None
            waiter.event.wait(timeout=min(remaining, 0.5))
            with self._lock:
                if waiter.state == "granted":
                    granted = True
                elif waiter.state == "waiting":
                    # Slice timeout or spurious wake without grant: clear any
                    # stale set (only grant sets, and grant removes first, so
                    # clearing here under lock cannot lose a grant) and
                    # re-loop to re-check cancel/deadline without spinning.
                    waiter.event.clear()
                    continue
                elif waiter.state == "cancelled":
                    self._reject_locked("cancelled")
                    return None
                else:
                    self._reject_locked("timeout")
                    return None
            if granted:
                return self._finish_granted(waiter, cancel_event, timeout_expired=False)

    def _grant_locked(self, kind: str) -> "Lease":
        self._generation += 1
        self._active += 1
        self._stats["acquired"] += 1
        return Lease(self, self._generation, kind or self.name)

    def _consume_granted_locked(self, waiter: _Waiter) -> "Lease":
        # Caller holds lock; waiter.state == "granted" (already removed,
        # active already reserved at handoff). Count the acquisition here
        # so aborted reservations never inflate acquired.
        self._generation += 1
        self._stats["acquired"] += 1
        return Lease(self, self._generation, waiter.kind or self.name)

    def _finish_granted(self, waiter: _Waiter, cancel_event,
                        timeout_expired: bool) -> "Lease | None":
        """Consume-or-abort this thread's granted reservation.

        Called only by the waiter thread that owns the reservation: a
        `granted` waiter has left the queue at marking time, so no other
        thread can transition it (grant/cancel/timeout paths only touch
        `waiting` waiters still queued). The test-only `_pre_consume_hook`,
        when set, runs here with NO lock held — after observing the grant,
        before the consume/abort decision — so tests can pause this exact
        window with witnesses while newcomers and cancels proceed. The
        post-hook decision re-checks cancel under the lock. Production
        leaves the hook None (zero behavior change).
        """
        hook = self._pre_consume_hook
        if hook is not None:
            try:
                hook(waiter)
            except Exception:  # noqa: BLE001 - a test seam must never corrupt accounting
                logger.warning("[GATE] %s pre-consume hook failed", self.name)
        with self._lock:
            # Still `granted` by the exclusivity above.
            if waiter.state != "granted":
                self._reject_locked("timeout")
                return None
            if not timeout_expired and cancel_event is not None and cancel_event.is_set():
                self._abort_granted_locked(waiter)
                self._reject_locked("cancelled")
                return None
            return self._consume_granted_locked(waiter)

    def _abort_granted_locked(self, waiter: _Waiter) -> None:
        # Caller holds lock; waiter.state == "granted" (removed, reserved).
        # Free the reservation: transfer to the next live waiter (active
        # unchanged) or decrement when nobody waits. No released++ here:
        # the aborted waiter never consumed, so acquired/released stay
        # balanced; the holder's release was already counted at handoff.
        waiter.state = "cancelled"
        if not self._try_transfer_to_next_locked():
            if self._active <= 0:
                self._stats["misuse"] += 1
                logger.warning("[GATE] %s abort underflow (owner=?)", self.name)
                return
            self._active -= 1

    def release(self, lease: "Lease") -> str:
        """Release exactly the unit a live lease owns (idempotent)."""
        if lease is None:
            with self._lock:
                self._stats["misuse"] += 1
            logger.warning("[GATE] %s invalid release (owner=?)", self.name)
            return "duplicate"
        if lease.gate is self and lease.generation == -1:
            # Nested no-op marker from same-thread reentrancy: no capacity
            # was consumed, so there is nothing to release (not misuse).
            return "nested-noop"
        if getattr(lease, "released", True):
            with self._lock:
                self._stats["misuse"] += 1
            logger.warning("[GATE] %s double/invalid release (owner=%s)",
                           self.name, getattr(lease, "owner", "?"))
            return "duplicate"
        if lease.gate is not self:
            with self._lock:
                self._stats["misuse"] += 1
            logger.warning("[GATE] %s foreign-lease release (owner=%s)",
                           self.name, lease.owner)
            return "foreign"
        with self._lock:
            if lease.released:
                self._stats["misuse"] += 1
                logger.warning("[GATE] %s double release (owner=%s)",
                               self.name, lease.owner)
                return "duplicate"
            lease.released = True
            self._stats["released"] += 1
            # Handoff with reservation: keep active for the next live
            # waiter (transfer) so a newcomer cannot steal it. Only when
            # nobody waits does active actually drop.
            if self._try_transfer_to_next_locked():
                return "released"
            if self._active <= 0:
                self._stats["misuse"] += 1
                logger.warning("[GATE] %s release underflow (owner=%s)",
                               self.name, lease.owner)
                return "released"
            self._active -= 1
            return "released"


_PROVIDER_GATE = LeaseGate("provider")
_STREAM_GATE = LeaseGate("stream")


def provider_gate() -> LeaseGate:
    """Process-wide provider capacity gate (singleton, no settings inside)."""
    return _PROVIDER_GATE


def stream_gate() -> LeaseGate:
    """Process-wide SSE admission gate (singleton, no settings inside)."""
    return _STREAM_GATE


def provider_caps() -> tuple[int, int, float]:
    """Fresh (inflight, waiters, timeout) from settings on every call.

    Caps are plain numbers, never live primitives, so a config change
    cannot orphan holders: the next acquire simply uses new numbers.
    """
    from app.core.config import get_settings

    settings = get_settings()
    return (
        max(1, int(getattr(settings, "provider_max_inflight", 1) or 1)),
        max(0, int(getattr(settings, "provider_max_waiters", 2) or 0)),
        max(0.0, float(getattr(settings, "provider_acquire_timeout_seconds", 10.0) or 0.0)),
    )


def acquire_provider(kind: str = "", cancel_event=None) -> tuple["Lease | None", str]:
    """Take one provider unit for model work. Returns (lease, outcome).

    Outcome is ``"ok"`` (lease holds one unit, same-thread nesting is
    free), ``"busy"`` (no waiter slot: fail fast), ``"timeout"`` (wait
    deadline passed) or ``"cancelled"`` (cancel observed before or while
    waiting, including a pre-set cancel on the nested path). The caller
    maps non-ok outcomes to stable errors; acquisition itself never raises
    for capacity reasons.
    """
    gate = provider_gate()
    if getattr(gate._local, "depth", 0) > 0:
        if cancel_event is not None and cancel_event.is_set():
            gate._local.last_reject = "cancelled"
            with gate._lock:
                gate._stats["rejected_cancelled"] += 1
            return None, "cancelled"
        lease = Lease(gate, -1, kind or "nested")
        lease.released = True
        return lease, "ok"
    inflight, waiters, timeout = provider_caps()
    lease = gate.acquire(inflight, waiters, timeout, kind or "provider",
                         cancel_event=cancel_event)
    if lease is None:
        return None, gate.last_reject_reason()
    return lease, "ok"


class ProviderBusy(Exception):
    """No provider unit and no waiter slot: fail fast (stable code)."""

    code = "provider_busy"
    message = "ظرفیت تولید مدل تکمیل است. لطفاً لحظاتی بعد دوباره تلاش کنید."


class ProviderWaitTimeout(Exception):
    """Wait deadline passed without a provider unit (stable code)."""

    code = "provider_wait_timeout"
    message = "نوبت تولید مدل در مهلت مقرر آزاد نشد. لطفاً دوباره تلاش کنید."


class ProviderCancelled(Exception):
    """Acquisition observed cancellation while waiting (stable code).

    Distinct from busy/timeout: the caller asked to stop (disconnect,
    Stop, deadline propagation), so no retry or silent fallback may
    follow. Raised only from :func:`provider_call` /
    :func:`acquire_provider` paths that were given a cancel event.
    """

    code = "provider_cancelled"
    message = "درخواست لغو شد؛ تولید جدیدی آغاز نشد."


def provider_call(kind: str = "", cancel_event=None):
    """Context manager holding one provider unit for model work.

    Same-thread nesting is free (internal retries/fallbacks never deadlock
    on their own outer slot and consume no extra capacity). A nested call
    with a set ``cancel_event`` raises ``Cancelled`` without running its
    body and without touching the outer lease. Cross-thread handoff
    (collector -> pump) must NOT use this manager: acquire explicitly with
    :func:`acquire_provider`, pass the object, and let the new owner claim
    it via ``lease.transfer_to()``.

    ``cancel_event`` (optional threading.Event) is forwarded to the gate
    wait: a cancelled wait raises :class:`ProviderCancelled` (distinct
    from busy/timeout) instead of granting a unit. After ``acquire``
    returns, cancel is re-checked before the provider body starts (second
    admission boundary): a just-acquired lease is released and
    ``Cancelled`` raised so no not-yet-started operation is admitted after
    cancel. The logical start of provider work is this ``yield``.
    """
    @contextmanager
    def _scope():
        gate = provider_gate()
        if getattr(gate._local, "depth", 0) > 0:
            if cancel_event is not None and cancel_event.is_set():
                raise ProviderCancelled()
            yield None  # nested: free, consumes nothing, releases nothing
            return
        lease, outcome = acquire_provider(kind or "provider", cancel_event=cancel_event)
        if outcome == "busy":
            raise ProviderBusy()
        if outcome == "timeout":
            raise ProviderWaitTimeout()
        if outcome == "cancelled":
            raise ProviderCancelled()
        # Second admission boundary: cancel landed between grant and body
        # start must not admit the body; free the unused lease without leak.
        # Best-effort polling (see contract): a `.set()` landing between
        # this check and the `yield` below (or between the `yield` and the
        # caller's first provider call) is only observed cooperatively.
        if cancel_event is not None and cancel_event.is_set():
            try:
                lease.release()
            finally:
                raise ProviderCancelled()
        _hook = _test_admission_hook
        if _hook is not None:
            try:
                _hook(kind or "provider")
            except Exception:  # noqa: BLE001 - a test seam must never break admission
                logger.warning("[GATE] admission hook failed")
        gate._local.depth = 1
        try:
            yield lease
        finally:
            gate._local.depth = 0
            lease.release()

    return _scope()
