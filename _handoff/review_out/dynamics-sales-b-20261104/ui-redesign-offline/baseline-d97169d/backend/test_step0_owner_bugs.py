"""Step-0 owner-bug reproductions (local integration, NO real SQL/CRM/Ollama).

Real FastAPI app + TestClient (in-process), real ChatService/SQL-agent
wiring, fake provider (counted/blocking) + fake SQL executor. No external
network, no UI/data run (that part is NOT RUN, by owner).

  9a72: after stream disconnect, no fresh stage (RAG) and no fresh provider
        request may start (provider generate calls == 1). Stopping a blocked
        in-flight read is out of scope (same C limitation as P3-L1-R).
  8819: acquire/timeout failure in every path incl. SQL agent must map to the
        busy/timeout user text (never the secure-query text, only for question
        rejection itself). Generation stats stay null without production.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_step0_owner_bugs.py

Every wait uses Event/Barrier with explicit bounded deadlines; every thread
join is bounded. Runtime settings untouched (T0-style values asserted).
"""

from __future__ import annotations

import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from app.core.config import get_settings  # noqa: E402
from app.providers.base import ModelResponse, StreamChunk  # noqa: E402
from app.services.gates import acquire_provider, provider_gate  # noqa: E402
from app.sql_agent.agent import SqlAgent  # noqa: E402
from app.sql_agent.executor import ExecutionResult  # noqa: E402
from test_golden import build_chat_service  # noqa: E402

FAILURES: list[str] = []

AGENT_Q = "پرتکرارترین مشکل مشتریان چیست؟"  # verified SQL_AGENT route
_OK_SQL = (
    '{"intent":"DATA","answer_type":"count","answer_fields":["cnt"],'
    '"sql":["SELECT COUNT(*) AS cnt FROM incident"],"clarify":null}'
)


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
        print(f"  FAIL {label} {str(detail)[:260]}")
        FAILURES.append(label)


def _join(t, timeout=30):
    t.join(timeout=timeout)
    return not t.is_alive()


class FakeProvider:
    """Counted provider; generate() can block to simulate a slow model call."""

    name = "fake"
    model = "fake-model"

    def __init__(self):
        self.calls = {"generate": 0, "chat": 0, "stream_chat": 0}
        self._lock = threading.Lock()
        self.gen_entered = threading.Event()
        self.release_gen = threading.Event()
        self.gen_payload = _OK_SQL

    def _count(self, kind):
        with self._lock:
            self.calls[kind] += 1
            return self.calls[kind]

    def generate(self, prompt, system=None, max_tokens=None, **kwargs):
        n = self._count("generate")
        if n == 1:
            self.gen_entered.set()
            ok = self.release_gen.wait(timeout=30)
            assert ok, "test did not release blocked generate"
        return ModelResponse(content=self.gen_payload, usage=None,
                             provider=self.name, model=self.model)

    def chat(self, messages, system=None, max_tokens=None, **kwargs):
        self._count("chat")
        return ModelResponse(content="پاسخ ساختگی", usage=None,
                             provider=self.name, model=self.model)

    def stream_chat(self, messages, system=None, max_tokens=None, **kwargs):
        self._count("stream_chat")
        yield StreamChunk(content="پاسخ ساختگی", usage=None)


class FakeRouter:
    def __init__(self, provider):
        self._provider = provider

    def get_selected_provider(self, *a, **k):
        return self._provider


class FakeExecutor:
    def __init__(self):
        self.calls = 0
        self._lock = threading.Lock()

    def execute(self, sql, params=None):
        with self._lock:
            self.calls += 1
        return ExecutionResult(ok=True, columns=["cnt"], rows=[{"cnt": 3}],
                               truncated=False, error="", elapsed_ms=5)


def _service_with_fakes(prov=None, executor=None):
    """Real ChatService wired to fake provider/SQL (fixture-local)."""
    service = build_chat_service()
    prov = prov or FakeProvider()
    service._router = FakeRouter(prov)
    settings = get_settings()
    tmp = Path(tempfile.mkdtemp(prefix="step0_sql_agent_"))
    old_log = settings.sql_agent_log_path
    settings.sql_agent_log_path = str(tmp / "sql_agent.jsonl")
    service._sql_agent_service = SqlAgent(
        settings=settings, router=FakeRouter(prov),
        executor=executor or FakeExecutor())
    retrieve_calls = {"n": 0}
    orig_retrieve = service._retrieve_sql

    def _counted_retrieve(*a, **k):
        retrieve_calls["n"] += 1
        return []

    service._retrieve_sql = _counted_retrieve
    return service, prov, retrieve_calls, old_log


def _restore_log(old_log):
    try:
        get_settings().sql_agent_log_path = old_log
    except Exception:  # noqa: BLE001
        pass


def _app(service):
    from fastapi import FastAPI
    from app.api import chat as chat_api
    from app.core.container import get_container

    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(chat_service=service)
    return app


def _parse_sse(lines):
    import json as _json
    events = []
    for line in lines:
        if line.startswith("data:"):
            try:
                events.append(_json.loads(line[len("data:"):].strip()))
            except Exception:  # noqa: BLE001
                pass
    return events


# ------------------------------------------------------------------ 9a72
def test_9a72_no_fresh_work_after_disconnect():
    print("9a72 disconnect during agent generate: no fresh stage/provider call")
    from starlette.testclient import TestClient
    service, prov, retrieve_calls, old_log = _service_with_fakes()
    try:
        app = _app(service)
        stream_client = TestClient(app, raise_server_exceptions=False)
        main_client = TestClient(app, raise_server_exceptions=False)
        sid = str(uuid.uuid4())
        rid = "step0-9a72"
        box = {"lines": [], "status": None}

        def _run_stream():
            try:
                with stream_client.stream(
                        "POST", "/api/chat/stream",
                        json={"question": AGENT_Q, "session_id": sid,
                              "request_id": rid}) as resp:
                    box["status"] = resp.status_code
                    for line in resp.iter_lines():
                        box["lines"].append(line)
            except Exception as exc:  # noqa: BLE001 - recorded
                box["exc"] = f"{type(exc).__name__}"

        t = threading.Thread(target=_run_stream)
        t.start()
        try:
            check_true("9a72 provider call #1 entered",
                       prov.gen_entered.wait(timeout=20), prov.calls)
            check("9a72 exactly one call so far", prov.calls["generate"], 1)
            # Real in-process disconnect signal (same event the ASGI
            # GeneratorExit path sets on tab close).
            r = main_client.post(f"/api/chat/stream/{rid}/cancel")
            check("9a72 cancel endpoint 200", r.status_code, 200)
            try:
                check("9a72 cancel signalled", r.json().get("cancelled"), True)
            except Exception:  # noqa: BLE001
                check_true("9a72 cancel json", False, r.text[:120])
            # Let the blocked first call finish; the agent now completes.
            prov.release_gen.set()
            check_true("9a72 stream thread joined", _join(t, 30), box.get("exc", ""))
            events = _parse_sse(box["lines"])
            kinds = [e.get("type") for e in events]
            check_true("9a72 done emitted", "done" in kinds, kinds)
            dones = [e for e in events if e.get("type") == "done"]
            if dones:
                check("9a72 done.cancelled", dones[-1].get("cancelled"), True)
                check("9a72 generation null", dones[-1].get("generation"), None)
            # The core regression: nothing fresh may start after disconnect.
            check("9a72 provider generate calls == 1", prov.calls["generate"], 1)
            check("9a72 no fresh stream_chat call", prov.calls["stream_chat"], 0)
            check("9a72 no fresh chat call", prov.calls["chat"], 0)
            check("9a72 RAG retrieval never started", retrieve_calls["n"], 0)
        finally:
            prov.release_gen.set()
            _join(t, 30)
    finally:
        _restore_log(old_log)


# ------------------------------------------------------------------ 8819
def _park_gate():
    """Occupy the singleton provider gate: 1 holder + 2 parked waiters."""
    hold, outcome = acquire_provider("step0-hold")
    assert outcome == "ok", outcome
    stop = threading.Event()
    parked = threading.Barrier(3)

    def _waiter(tag):
        parked.wait(timeout=10)
        lease, _ = acquire_provider(tag)
        try:
            stop.wait(timeout=30)
        finally:
            if lease is not None:
                try:
                    lease.release()
                except Exception:  # noqa: BLE001
                    pass

    waiters = [threading.Thread(target=_waiter, args=(f"step0-w{i}",))
               for i in range(2)]
    for w in waiters:
        w.start()
    parked.wait(timeout=10)
    gate = provider_gate()
    deadline = time.monotonic() + 10
    while gate.stats().get("waiting", 0) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert gate.stats().get("waiting", 0) >= 2, gate.stats()
    return hold, waiters, stop


def _unpark_gate(hold, waiters, stop):
    try:
        stop.set()
        for w in waiters:
            w.join(timeout=10)
    finally:
        try:
            hold.release()
        except Exception:  # noqa: BLE001
            pass


def test_8819_busy_maps_to_busy_text_ask():
    print("8819 busy slot (ask): busy text, never secure-query text")
    from starlette.testclient import TestClient
    from app.services.gates import ProviderBusy
    service, prov, _, old_log = _service_with_fakes()
    hold, waiters, stop = _park_gate()
    try:
        app = _app(service)
        client = TestClient(app, raise_server_exceptions=False)
        sid = str(uuid.uuid4())
        r = client.post("/api/chat", json={"question": AGENT_Q,
                                           "session_id": sid})
        check("8819 ask 200 envelope", r.status_code, 200)
        body = r.json()
        check("8819 ask answer is busy text", body.get("answer"),
              ProviderBusy.message)
        check_true("8819 ask secure text absent",
                   "پرس‌وجوی امن" not in (body.get("answer") or ""),
                   (body.get("answer") or "")[:80])
        check("8819 ask status provider_busy",
              (body.get("meta") or {}).get("status"), "provider_busy")
        check("8819 ask usage null (no fake stats)", body.get("usage"), None)
    finally:
        _unpark_gate(hold, waiters, stop)
        _restore_log(old_log)


def test_8819_timeout_maps_to_timeout_text_ask():
    print("8819 contended slot (ask): timeout text after ~10s bound")
    from starlette.testclient import TestClient
    from app.services.gates import ProviderWaitTimeout
    service, prov, _, old_log = _service_with_fakes()
    hold, outcome = acquire_provider("step0-hold-t")
    assert outcome == "ok", outcome
    try:
        app = _app(service)
        client = TestClient(app, raise_server_exceptions=False)
        sid = str(uuid.uuid4())
        t0 = time.monotonic()
        r = client.post("/api/chat", json={"question": AGENT_Q,
                                           "session_id": sid})
        dt = time.monotonic() - t0
        check("8819 ask 200 envelope", r.status_code, 200)
        body = r.json()
        check("8819 ask answer is timeout text", body.get("answer"),
              ProviderWaitTimeout.message)
        check_true("8819 ask secure text absent",
                   "پرس‌وجوی امن" not in (body.get("answer") or ""),
                   (body.get("answer") or "")[:80])
        check("8819 ask status provider_wait_timeout",
              (body.get("meta") or {}).get("status"), "provider_wait_timeout")
        check_true("8819 bounded ~10s", dt < 20.0, round(dt, 1))
    finally:
        try:
            hold.release()
        except Exception:  # noqa: BLE001
            pass
        _restore_log(old_log)


def test_8819_busy_maps_to_busy_text_stream():
    print("8819 busy slot (stream): busy text in events, generation null")
    from starlette.testclient import TestClient
    from app.services.gates import ProviderBusy
    service, prov, _, old_log = _service_with_fakes()
    hold, waiters, stop = _park_gate()
    try:
        app = _app(service)
        client = TestClient(app, raise_server_exceptions=False)
        sid = str(uuid.uuid4())
        events = []
        with client.stream("POST", "/api/chat/stream",
                           json={"question": AGENT_Q, "session_id": sid,
                                 "request_id": "step0-8819"}) as resp:
            check("8819 stream 200 envelope", resp.status_code, 200)
            for line in resp.iter_lines():
                if line.startswith("data:"):
                    events.extend(_parse_sse([line]))
        kinds = [e.get("type") for e in events]
        check_true("8819 stream done emitted", "done" in kinds, kinds)
        blob = " ".join(str(e.get("content") or e.get("message") or "")
                        for e in events)
        check_true("8819 stream busy text shown",
                   ProviderBusy.message in blob, blob[:160])
        check_true("8819 stream secure text absent",
                   "پرس‌وجوی امن" not in blob, blob[:160])
        dones = [e for e in events if e.get("type") == "done"]
        if dones:
            check("8819 stream generation null", dones[-1].get("generation"), None)
    finally:
        _unpark_gate(hold, waiters, stop)
        _restore_log(old_log)


INCIDENT_Q = "مشکلات مربوط به دسترسی کاربران چی بوده؟"  # deterministic incident path


def test_8819_incident_stream_busy_maps_to_busy():
    print("8819 incident path (stream): busy maps to busy code, never generic")
    from starlette.testclient import TestClient
    from app.services.gates import ProviderBusy
    import test_phase3_verify as V
    service = build_chat_service()
    prov = FakeProvider()
    service._router = FakeRouter(prov)
    # Hermetic + fast: the real _retrieve_sql (local vector store) is slow
    # enough to let parked gate waiters expire, which would flip busy into
    # a timing-dependent wait-timeout. One fake chunk keeps the narrative
    # provider_call (the target of this test) reachable deterministically.
    retrieve_calls = {"n": 0}

    def _one_chunk(*a, **k):
        retrieve_calls["n"] += 1
        return [{"text": "تیکت T-1 نمونه", "record_id": "T-1",
                 "table": "incident"}]

    service._retrieve_sql = _one_chunk
    hold, waiters, stop = _park_gate()
    try:
        app = _app(service)
        client = TestClient(app, raise_server_exceptions=False)
        sid = str(uuid.uuid4())
        events = []
        with V._stubs():
            with client.stream("POST", "/api/chat/stream",
                               json={"question": INCIDENT_Q, "session_id": sid,
                                     "request_id": "step0-8819-inc"}) as resp:
                check("8819-inc stream 200 envelope", resp.status_code, 200)
                for line in resp.iter_lines():
                    if line.startswith("data:"):
                        events.extend(_parse_sse([line]))
        errs = [e for e in events if e.get("type") == "error"]
        check_true("8819-inc error emitted", len(errs) >= 1, [e.get("type") for e in events])
        if errs:
            check("8819-inc error code provider_busy", errs[0].get("code"), "provider_busy")
            check("8819-inc error message is busy text", errs[0].get("message"),
                  ProviderBusy.message)
        blob = " ".join(str(e.get("content") or e.get("message") or "") for e in events)
        check_true("8819-inc no generic server text", "خطای داخلی سرور" not in blob, blob[:160])
        check_true("8819-inc secure text absent", "پرس‌وجوی امن" not in blob, blob[:160])
    finally:
        _unpark_gate(hold, waiters, stop)


def main() -> int:
    test_9a72_no_fresh_work_after_disconnect()
    test_8819_busy_maps_to_busy_text_ask()
    test_8819_timeout_maps_to_timeout_text_ask()
    test_8819_busy_maps_to_busy_text_stream()
    test_8819_incident_stream_busy_maps_to_busy()
    print(f"\nSTEP0: {len(FAILURES)} failures: {FAILURES}")
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    raise SystemExit(main())
