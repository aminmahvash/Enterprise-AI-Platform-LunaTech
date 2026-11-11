"""Cancellation and a shared deadline for one live owner request."""
import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event, Thread
from time import monotonic

import httpx


TURN_SECONDS = 90
POLL_SECONDS = 0.05
_active = ContextVar("live_owner_request", default=None)


class TurnEnded(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Lifetime:
    def __init__(self, is_current=None, *, deadline=None, local=False):
        self.is_current = is_current
        self.deadline = float('inf') if local else (monotonic() + TURN_SECONDS if deadline is None else deadline)

    def reason(self):
        if monotonic() >= self.deadline:
            return "model_timeout"
        if self.is_current is not None and not self.is_current():
            return "cancelled"
        return None

    def check(self):
        if reason := self.reason():
            raise TurnEnded(reason)

    def remaining(self):
        self.check()
        return max(0.001, self.deadline - monotonic())

    def wait(self, delay):
        event = Event()
        end = min(self.deadline, monotonic() + delay)
        while monotonic() < end:
            self.check()
            event.wait(min(POLL_SECONDS, max(0, end - monotonic())))
        self.check()


def current():
    return _active.get()


@contextmanager
def active_lifetime(lifetime):
    token = _active.set(lifetime)
    try:
        yield
    finally:
        _active.reset(token)


def model_request(client, method, url, *, trust_env=True, **kwargs):
    """Close a live provider exchange when its owner request is cancelled."""
    lifetime = current()
    if lifetime is None:
        return client.request(method, url, **kwargs)

    async def send():
        lifetime.check()
        async with httpx.AsyncClient(timeout=client.timeout, follow_redirects=False, trust_env=trust_env) as transport:
            task = asyncio.create_task(transport.request(method, url, **kwargs))
            try:
                while not task.done():
                    await asyncio.wait({task}, timeout=min(POLL_SECONDS, lifetime.remaining()))
                lifetime.check()
                return task.result()
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    return asyncio.run(send())


@contextmanager
def cancel_cursor(cursor):
    lifetime = current()
    if lifetime is None:
        yield
        return
    lifetime.check()
    finished = Event()

    def watch():
        while not finished.wait(POLL_SECONDS):
            if lifetime.reason():
                try:
                    cursor.cancel()
                except Exception:
                    # The query thread still closes its own cursor and reports
                    # the original cancellation or deadline.
                    pass
                return

    thread = Thread(target=watch, name="owner-sql-cancel", daemon=True)
    thread.start()
    try:
        yield
        lifetime.check()
    finally:
        finished.set()
        thread.join(timeout=POLL_SECONDS)
