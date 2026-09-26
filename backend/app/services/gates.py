"""Admission leases with explicit ownership (single responsibility).

One shared primitive for every bounded resource in the streaming path:

- the SSE admission slots (HTTP layer),
- the provider in-flight slots (model inference capacity),
- per-run registry lifetime (handled by the caller with owner tokens).

Design rules (see the phase report for rationale):

- Capacity numbers are read fresh from settings on every acquire; no live
  primitive is ever replaced, so a config change cannot orphan holders.
- Every acquire yields a lease object bound to (gate, generation). Release
  is idempotent and thread-safe: a repeated release is recorded as misuse
  (warning log + counter) instead of corrupting counters.
- Same-thread nested acquisition is free (thread-local depth): internal
  retries and fallbacks never deadlock on their own outer slot and never
  consume extra capacity. Cross-thread handoff uses explicit lease passing.
- Waiters queue FIFO on per-waiter events with an absolute deadline; a
  waiter that times out removes itself under the same lock, so release can
  never grant to a departed waiter.
- Stats (acquired/released/rejected/timeouts/misuse/active/waiting) are
  observable for tests without touching internals.
"""

from __future__ import annotations

import collections
import logging
import threading
import time
from contextlib import contextmanager

logger = logging.getLogger(__name__)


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


class LeaseGate:
    """Counting admission gate with FIFO waiters and observable stats."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._lock = threading.Lock()
        self._waiters: collections.deque[threading.Event] = collections.deque()
        self._active = 0
        self._generation = 0
        self._stats = {
            "acquired": 0,
            "released": 0,
            "rejected_busy": 0,
            "rejected_timeout": 0,
            "misuse": 0,
        }
        self._local = threading.local()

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

    def acquire(self, max_inflight: int, max_waiters: int,
                timeout_seconds: float, kind: str = "",
                cancel_event=None) -> "Lease | None":
        """Take one unit, wait boundedly, or return None (fast reject).

        Returns ``None`` when no waiter slot is free (busy), the wait
        deadline passes (timeout), or ``cancel_event`` is set while
        waiting (cancelled, recorded as a timeout rejection). Never blocks
        indefinitely. A nested call on a thread that already holds a lease
        of this gate returns a free child marker instead of consuming
        capacity. Wait slices are short so cancellation is observed
        promptly.
        """
        if getattr(self._local, "depth", 0) > 0:
            lease = Lease(self, -1, kind or "nested")
            lease.released = True  # no capacity consumed; nothing to release
            return lease
        deadline = time.monotonic() + max(0.0, float(timeout_seconds))
        waiter: threading.Event | None = None
        with self._lock:
            if self._active < max(1, int(max_inflight)) and not self._waiters:
                return self._grant_locked(kind)
            if len(self._waiters) >= max(0, int(max_waiters)):
                self._stats["rejected_busy"] += 1
                self._local.last_reject = "busy"
                return None
            waiter = threading.Event()
            self._waiters.append(waiter)
        while True:
            if cancel_event is not None and cancel_event.is_set():
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            hit = waiter.wait(timeout=min(remaining, 0.5))
            with self._lock:
                if waiter not in self._waiters:
                    # Granted (event set by release) or swept; re-check.
                    if hit and self._active < max(1, int(max_inflight)):
                        return self._grant_locked(kind)
                    if hit:
                        # Spurious grant while full: requeue at head.
                        self._waiters.appendleft(waiter)
                        continue
                    self._stats["rejected_timeout"] += 1
                    self._local.last_reject = "timeout"
                    return None
                if hit:
                    # Woken without grant (e.g. reaper sweep): keep waiting.
                    continue
        with self._lock:
            try:
                self._waiters.remove(waiter)
            except ValueError:
                pass
            if cancel_event is not None and cancel_event.is_set():
                self._stats["rejected_timeout"] += 1
                self._local.last_reject = "cancelled"
            else:
                self._stats["rejected_timeout"] += 1
                self._local.last_reject = "timeout"
            return None

    def _grant_locked(self, kind: str) -> "Lease":
        self._generation += 1
        self._active += 1
        self._stats["acquired"] += 1
        return Lease(self, self._generation, kind or self.name)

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
            self._active = max(0, self._active - 1)
            self._stats["released"] += 1
            # Hand off to the head waiter atomically: remove it here so the
            # woken waiter cannot race a timeout-sweep of the same entry.
            head = None
            while self._waiters:
                head = self._waiters.popleft()
                break
            if head is not None:
                head.set()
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
    deadline passed) or ``"cancelled"`` (cancel observed while waiting).
    The caller maps non-ok outcomes to stable errors; acquisition itself
    never raises for capacity reasons.
    """
    gate = provider_gate()
    if getattr(gate._local, "depth", 0) > 0:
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
    on their own outer slot and consume no extra capacity). Cross-thread
    handoff (collector -> pump) must NOT use this manager: acquire
    explicitly with :func:`acquire_provider` and transfer ownership.

    ``cancel_event`` (optional threading.Event) is forwarded to the gate
    wait: a cancelled wait raises :class:`ProviderCancelled` (distinct
    from busy/timeout) instead of granting a unit.
    """
    @contextmanager
    def _scope():
        gate = provider_gate()
        if getattr(gate._local, "depth", 0) > 0:
            yield None  # nested: free, consumes nothing, releases nothing
            return
        lease, outcome = acquire_provider(kind or "provider", cancel_event=cancel_event)
        if outcome == "busy":
            raise ProviderBusy()
        if outcome == "timeout":
            raise ProviderWaitTimeout()
        if outcome == "cancelled":
            raise ProviderCancelled()
        gate._local.depth = 1
        try:
            yield lease
        finally:
            gate._local.depth = 0
            lease.release()

    return _scope()
