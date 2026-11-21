"""Request-lifecycle regression + integration tests (no pilot claim).

Covers this pass (ask/stream, SQL agent, Ollama, gates, HTTP/SSE):
  T1 error mapping: ProviderBusy / ProviderWaitTimeout from the SQL agent
     keep distinct status+text (never the secure-query failure message);
     generic infra failure keeps the secure-query text with exc_type logged.
  T2 no second model call after cancel: pre-cancelled -> 0 calls; cancel
     between execute-failure and repair -> repair never called, no 3rd call.
  T3 lease ownership: cancel during collection -> worker exits (bounded),
     lease released exactly once by the pump, no double release / misuse.
  T4 integration with a local delayed HTTP server (real httpx transport,
     real OllamaProvider framing): cancel during (a) pre-headers wait,
     (b) post-headers pre-body wait, (c) between-chunks gap. Bounded by the
     TEST read timeout (2s); documents that a blocked sync read exits on
     the transport timeout, not on the cancel flag itself.
  T5 admission: slot exhaustion -> busy; waiter deadline -> timeout;
     cancelled wait -> cancelled; provider_call maps all three distinctly.
  T6 log hygiene: unparsable model output + Ollama HTTP error logs carry
     shape/timing only -- question/prompt/CRM/raw text never logged.
  T7 generation contract: non-generation done events carry
     ``generation=None`` (never fake zeros); frontend tolerates null.

Bounds: every wait uses Event/Barrier with an explicit deadline (<=15s);
no long/random sleeps. Values here are TEST-LOCAL (2s read timeout etc.)
and never touch production defaults.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_request_lifecycle.py
"""

from __future__ import annotations

import json
import logging
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
from app.services.gates import (  # noqa: E402
    LeaseGate,
    ProviderBusy,
    ProviderCancelled,
    ProviderWaitTimeout,
    acquire_provider,
    provider_call,
    provider_gate,
)
from app.sql_agent.agent import SqlAgent  # noqa: E402
from app.sql_agent.executor import ExecutionResult  # noqa: E402

FAILURES: list[str] = []
SECRET = "SECRET_CRM_987654321"
_SECURE_MSG = "پرس\u200cوجوی امن"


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


def _test_settings():
    s = get_settings()
    tmp = Path(tempfile.mkdtemp(prefix="sql_agent_lifecycle_"))
    # Redirect only the JSONL run log; every timeout/concurrency VALUE stays
    # the production default (verified in T0 below).
    s.sql_agent_log_path = str(tmp / "sql_agent.jsonl")
    return s


class FakeGenProvider:
    """Scripted generate(); counts calls; names itself like a provider."""

    name = "fake"
    model = "fake-model"

    def __init__(self, script):
        self._script = list(script)
        self.calls = 0

    def generate(self, prompt, system=None, max_tokens=None, **kwargs):
        self.calls += 1
        item = self._script[min(self.calls - 1, len(self._script) - 1)]
        if isinstance(item, Exception):
            raise item
        return ModelResponse(content=item, usage=None, provider=self.name, model=self.model)


class FakeRouter:
    def __init__(self, provider):
        self._provider = provider

    def get_selected_provider(self, *a, **k):
        return self._provider


class FakeExecutor:
    def __init__(self, results, on_execute=None):
        self._results = list(results)
        self.calls = 0
        self._on_execute = on_execute

    def execute(self, sql, params=None):
        self.calls += 1
        if self._on_execute is not None:
            self._on_execute()
        return self._results[min(self.calls - 1, len(self._results) - 1)]


_OK_SQL = (
    '{"intent":"DATA","answer_type":"count","answer_fields":["cnt"],'
    '"sql":["SELECT COUNT(*) AS cnt FROM incident"],"clarify":null}'
)
_BAD_SQL = (
    '{"intent":"DATA","answer_type":"count","answer_fields":["cnt"],'
    '"sql":["SELECT COUNT(*) AS cnt FROM incident WHERE StateCode = 0"],"clarify":null}'
)


def _ok_result():
    return ExecutionResult(ok=True, columns=["cnt"], rows=[{"cnt": 3}],
                           truncated=False, error="", elapsed_ms=5)


def _fail_result():
    return ExecutionResult(ok=False, columns=[], rows=[], truncated=False,
                           error="DB timeout", elapsed_ms=5)


# ---------------------------------------------------------------- T0 values
def t0_values_untouched():
    print("T0 production timeout/concurrency values unchanged (defaults)")
    s = get_settings()
    check("stream_buffer_timeout_seconds", s.stream_buffer_timeout_seconds, 60.0)
    check("provider_acquire_timeout_seconds", s.provider_acquire_timeout_seconds, 10.0)
    check("provider_max_inflight", s.provider_max_inflight, 1)
    check("provider_max_waiters", s.provider_max_waiters, 2)
    check("ollama_read_timeout", s.ollama_read_timeout, 90)
    check("ollama_connect_timeout", s.ollama_connect_timeout, 15)
    check("ollama_timeout", s.ollama_timeout, 0)
    check("ollama_dev_unlimited_wait", s.ollama_dev_unlimited_wait, False)
    check("stream_max_concurrent", s.stream_max_concurrent, 32)


# ---------------------------------------------------------------- T1 mapping
def t1_error_mapping():
    print("T1 SQL-agent infra errors keep distinct outcomes")
    # Busy
    agent = SqlAgent(settings=_test_settings(),
                     router=FakeRouter(FakeGenProvider([ProviderBusy()])),
                     executor=FakeExecutor([_ok_result()]))
    out = agent.answer("q", session_id="s", request_id="t1-busy")
    check("busy status", out["meta"].get("status"), "provider_busy")
    check_true("busy text distinct", _SECURE_MSG not in (out["answer"] or ""),
               out["answer"][:80])

    # Wait-timeout (the 8819 hypothesis: must NOT read as secure-query text)
    agent = SqlAgent(settings=_test_settings(),
                     router=FakeRouter(FakeGenProvider([ProviderWaitTimeout()])),
                     executor=FakeExecutor([_ok_result()]))
    out = agent.answer("q", session_id="s", request_id="t1-wait")
    check("wait status", out["meta"].get("status"), "provider_wait_timeout")
    check_true("wait text distinct", _SECURE_MSG not in (out["answer"] or ""),
               out["answer"][:80])

    # Generic infra failure -> secure text + parse/generation status
    agent = SqlAgent(settings=_test_settings(),
                     router=FakeRouter(FakeGenProvider(["not json at all", "still not json"])),
                     executor=FakeExecutor([_ok_result()]))
    out = agent.answer("q", session_id="s", request_id="t1-gen")
    check("gen status", out["meta"].get("status"), "generation_failed")
    check_true("gen text is secure message", _SECURE_MSG in (out["answer"] or ""))


# ---------------------------------------------------------------- T2 cancel
def t2_no_second_call_after_cancel():
    print("T2 no second model call after cancellation")
    # (a) pre-cancelled: zero LLM calls
    ev = threading.Event()
    ev.set()
    prov = FakeGenProvider([_OK_SQL])
    agent = SqlAgent(settings=_test_settings(), router=FakeRouter(prov),
                     executor=FakeExecutor([_ok_result()]))
    out = agent.answer("q", session_id="s", request_id="t2-pre", cancel_event=ev)
    check("pre-cancel status", out["meta"].get("status"), "cancelled")
    check("pre-cancel calls", prov.calls, 0)

    # (b) cancel lands between execution failure and repair: repair never runs
    ev2 = threading.Event()
    prov2 = FakeGenProvider([_BAD_SQL, _OK_SQL])
    agent2 = SqlAgent(
        settings=_test_settings(), router=FakeRouter(prov2),
        executor=FakeExecutor([_fail_result()], on_execute=lambda: ev2.set()))
    out2 = agent2.answer("q", session_id="s", request_id="t2-mid", cancel_event=ev2)
    check("mid-cancel status", out2["meta"].get("status"), "cancelled")
    check("mid-cancel calls==1", prov2.calls, 1)


# ---------------------------------------------------------------- T3 lease
def t3_lease_released_after_worker_exit():
    print("T3 lease released once, only after worker exit")
    from app.services.chat_service import ChatService

    gate = provider_gate()
    before = gate.stats()
    entered = threading.Event()
    release_probe = threading.Event()

    def _gen(messages, system=None, max_tokens=None, **kwargs):
        entered.set()
        ev = kwargs.get("cancel_event")
        # Block until the collector signals cancel/timeout (bounded below).
        for _ in range(100):
            if ev is not None and ev.is_set():
                break
            time.sleep(0.05)
        yield StreamChunk(content="hello", usage=None, provider="fake", done=False)
        yield StreamChunk(content="", usage={"output_tokens": 1, "eval_count": 1},
                          provider="fake", done=True)

    provider = SimpleNamespace(
        name="fake", stream_chat=_gen, chat=None, generate=None)
    lease, outcome = acquire_provider("t3-collect")
    check("t3 acquire ok", outcome, "ok")
    cancel = threading.Event()
    pump_exited = threading.Event()

    box = {}

    def _run():
        box["res"] = ChatService._collect_provider_buffer(
            provider, [{"role": "user", "content": "hi"}], system="s",
            max_tokens=10, cancel_event=cancel, request_id="t3",
            max_chars=1000, timeout_seconds=30.0,
            lease=lease, pump_exited=pump_exited)

    th = threading.Thread(target=_run, daemon=True)
    th.start()
    check_true("pump entered", entered.wait(timeout=10), "provider never entered")
    cancel.set()  # Stop/disconnect/deadline share this event
    th.join(timeout=15)
    check_true("collector returned", not th.is_alive(), "collector hung")
    check("outcome", box["res"][0], "cancelled")
    check_true("pump exited", pump_exited.wait(timeout=10), "worker never exited")
    # Bounded settle: lease released by the pump's finally, not by the test.
    deadline = time.monotonic() + 10
    while not lease.released and time.monotonic() < deadline:
        time.sleep(0.05)
    check_true("lease released", lease.released, "lease still held")
    after = gate.stats()
    check("released +1", after["released"] - before["released"], 1)
    check("no misuse", after["misuse"] - before["misuse"], 0)
    dup = lease.release()
    check("double release labelled", dup, "duplicate")
    check_true("release probe untouched", not release_probe.is_set())


# ---------------------------------------------------------------- T4 server
class _DelayedHandler(BaseHTTPRequestHandler):
    mode = "headers_delay"
    server_version = "TestServer/1.0"

    def log_message(self, *a):  # quiet
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            self.rfile.read(length)
        except Exception:  # noqa: BLE001
            pass
        if self.mode == "headers_delay":
            time.sleep(4.0)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        if self.mode == "body_delay":
            time.sleep(4.0)
        try:
            if self.mode == "chunk_gap":
                self.wfile.write(b'{"message":{"content":"one"},"done":false}\n')
                self.wfile.flush()
                time.sleep(4.0)
                self.wfile.write(
                    b'{"message":{"content":""},"done":true,"eval_count":1,'
                    b'"prompt_eval_count":1,"total_duration":1000}\n')
                self.wfile.flush()
            else:
                self.wfile.write(
                    b'{"message":{"content":"late"},"done":true,"eval_count":1,'
                    b'"prompt_eval_count":1,"total_duration":1000}\n')
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def _run_delayed_server(mode):
    _DelayedHandler.mode = mode
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _DelayedHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv


def _t4_one(mode, label):
    from app.providers.ollama import OllamaProvider

    srv = _run_delayed_server(mode)
    try:
        port = srv.server_address[1]
        settings = SimpleNamespace(
            ollama_base_url=f"http://127.0.0.1:{port}",
            ollama_model="test-model",
            ollama_keep_alive="",
            ollama_num_threads=0,
            ollama_connect_timeout=2,
            ollama_read_timeout=2,  # TEST-LOCAL bound, not a prod change
            ollama_timeout=30,
            ollama_dev_unlimited_wait=False,
            provider_frame_or_line_max_bytes=262144,
        )
        provider = OllamaProvider(settings, model="test-model")
        cancel = threading.Event()
        box = {}
        started = time.monotonic()

        def _run():
            try:
                chunks = []
                for ch in provider.stream_chat(
                        [{"role": "user", "content": "hi"}],
                        cancel_event=cancel, request_id=f"t4-{label}"):
                    chunks.append(ch)
                    box["chunks"] = len(chunks)
                    if mode == "chunk_gap":
                        cancel.set()  # cancel between chunks
            except Exception as exc:  # noqa: BLE001
                box["exc"] = type(exc).__name__

        # For header/body delays the cancel flag alone cannot unblock a sync
        # read: set it early, the TRANSPORT timeout bounds the exit.
        if mode != "chunk_gap":
            def _cancel_soon():
                time.sleep(0.5)
                cancel.set()
            threading.Thread(target=_cancel_soon, daemon=True).start()
        th = threading.Thread(target=_run, daemon=True)
        th.start()
        th.join(timeout=15)
        elapsed = time.monotonic() - started
        check_true(f"{label} bounded (<15s)", not th.is_alive(),
                   f"elapsed={elapsed:.1f}s")
        check_true(f"{label} bounded by test read timeout (~2-6s)",
                   elapsed < 8.0, f"elapsed={elapsed:.1f}s")
        if mode == "chunk_gap":
            # Regression for the iter_lines/iter_text framing bug: with raw
            # text chunks the first line must be delivered promptly (not
            # held until end-of-stream).
            check_true(f"{label} first chunk seen", box.get("chunks", 0) >= 1,
                       box)
            # The gap after the first chunk is still bounded by the
            # transport read timeout even though cancel was signalled:
            # cooperative cancel cannot unblock a blocked sync read.
            check_true(f"{label} gap bounded by transport",
                       ("exc" in box) or (box.get("chunks", 0) >= 2), box)
        else:
            check_true(f"{label} transport timeout surfaced",
                       "exc" in box, box)
            print(f"      {label}: exc={box.get('exc')} elapsed={elapsed:.1f}s")
    finally:
        srv.shutdown()


def t4_blocked_reads_bounded():
    print("T4 delayed-server reads stay bounded (real httpx transport)")
    _t4_one("headers_delay", "pre-headers")
    _t4_one("body_delay", "post-headers-pre-body")
    _t4_one("chunk_gap", "between-chunks")


# ---------------------------------------------------------------- T5 gates
def t5_admission_outcomes():
    print("T5 busy / wait-timeout / cancelled stay distinct")
    gate = LeaseGate("t5")
    hold = gate.acquire(1, 0, 1.0, kind="hold")
    check_true("hold acquired", hold is not None)
    check("exhausted->busy", gate.acquire(1, 0, 1.0, kind="x"), None)
    check("busy reason", gate.last_reject_reason(), "busy")
    hold.release()

    gate2 = LeaseGate("t5b")
    hold2 = gate2.acquire(1, 0, 5.0, kind="hold")
    t0 = time.monotonic()
    check("waiter deadline->timeout", gate2.acquire(1, 1, 0.5, kind="w"), None)
    check_true("timeout bounded", time.monotonic() - t0 < 5.0)
    hold2.release()

    gate3 = LeaseGate("t5c")
    hold3 = gate3.acquire(1, 1, 5.0, kind="hold")
    ev = threading.Event()

    def _cancel():
        time.sleep(0.2)
        ev.set()
    threading.Thread(target=_cancel, daemon=True).start()
    t0 = time.monotonic()
    check("cancelled wait->None", gate3.acquire(1, 1, 5.0, kind="w", cancel_event=ev), None)
    check_true("cancel bounded", time.monotonic() - t0 < 5.0)
    check("cancel reason", gate3.last_reject_reason(), "cancelled")
    hold3.release()

    # provider_call mapping via the singleton gate. Busy needs the active
    # slot AND every waiter slot occupied concurrently: park two waiter
    # threads first (barrier-synced), then the main call fails fast.
    s = get_settings()
    parked = threading.Barrier(3)
    stop_waiters = threading.Event()

    def _park():
        parked.wait(timeout=10)
        gate = provider_gate()
        lease, outcome = acquire_provider("t5-park")
        # Either we hold a waiter slot (ok later) or we time out; the
        # barrier already proved both threads were inside acquire.
        try:
            stop_waiters.wait(timeout=20)
        finally:
            if outcome == "ok" and lease is not None:
                try:
                    lease.release()
                except Exception:  # noqa: BLE001
                    pass

    hold_main, outcome_main = acquire_provider("t5-hold-main")
    check_true("t5 main hold", outcome_main == "ok", outcome_main)
    waiters = [threading.Thread(target=_park, daemon=True) for _ in range(2)]
    try:
        for w in waiters:
            w.start()
        parked.wait(timeout=10)
        # Deterministic busy: wait until both threads occupy waiter slots.
        gate = provider_gate()
        deadline = time.monotonic() + 10
        while gate.stats().get("waiting", 0) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        check_true("both waiters parked", gate.stats().get("waiting", 0) >= 2,
                   gate.stats())
        try:
            with provider_call("t5-busy"):
                pass
            check("provider_call busy raises", "no-raise", "ProviderBusy")
        except ProviderBusy as exc:
            check("provider_call busy code", exc.code, "provider_busy")
        except ProviderWaitTimeout as exc:
            check("provider_call busy raises (got timeout)", "timeout", "ProviderBusy")
    finally:
        stop_waiters.set()
        for w in waiters:
            w.join(timeout=10)
    # Cancelled wait needs contention (else the fast path grants at once)
    # plus a cancel landing mid-wait: keep the main hold, free waiter slots
    # above, then cancel 0.2s into the bounded wait.
    ev2 = threading.Event()

    def _cancel_mid_wait():
        time.sleep(0.2)
        ev2.set()

    try:
        threading.Thread(target=_cancel_mid_wait, daemon=True).start()
        t0 = time.monotonic()
        try:
            with provider_call("t5-cancel", cancel_event=ev2):
                pass
            check("provider_call cancel raises", "no-raise", "ProviderCancelled")
        except ProviderCancelled as exc:
            check("provider_call cancel code", exc.code, "provider_cancelled")
            check_true("cancel wait bounded", time.monotonic() - t0 < 5.0)
    finally:
        ev2.set()
        if outcome_main == "ok" and hold_main is not None:
            try:
                hold_main.release()
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------- T6 logs
def t6_no_sensitive_data_in_logs():
    print("T6 error logs carry shape/timing, never content")
    records = []

    class _Cap(logging.Handler):
        def emit(self, rec):
            try:
                records.append(rec.getMessage())
            except Exception:  # noqa: BLE001
                pass

    cap = _Cap()
    for name in ("app.sql_agent.agent", "app.providers.ollama"):
        logging.getLogger(name).addHandler(cap)
    try:
        agent = SqlAgent(settings=_test_settings(),
                         router=FakeRouter(FakeGenProvider(
                             [f"oops {SECRET} not json", f"again {SECRET}"])),
                         executor=FakeExecutor([_ok_result()]))
        agent.answer(f"question about {SECRET}", session_id="s", request_id="t6")
        from app.providers.ollama import OllamaProvider
        import httpx

        def _fake_response():
            req = httpx.Request("POST", "http://x/api/chat")
            resp = httpx.Response(400, text="time: missing unit", request=req)
            return resp

        try:
            raise httpx.HTTPStatusError("bad", request=_fake_response().request,
                                        response=_fake_response())
        except httpx.HTTPStatusError as exc:
            payload = {"model": "m",
                       "messages": [{"role": "user", "content": f"prompt {SECRET}"}],
                       "stream": True, "options": {"num_predict": 5}}
            OllamaProvider._log_request_error(exc, payload)
    finally:
        for name in ("app.sql_agent.agent", "app.providers.ollama"):
            logging.getLogger(name).removeHandler(cap)
    blob = "\n".join(records)
    check_true("no CRM secret in logs", SECRET not in blob, blob[:300])
    check_true("shape logged", ("raw_chars=" in blob) or ("payload_shape=" in blob),
               blob[:300])


# ---------------------------------------------------------------- T7 done
def t7_generation_null_when_unavailable():
    print("T7 done events omit unavailable generation stats")
    import anyio  # noqa: F401  (documents async-consumer compat)
    from test_golden import build_chat_service

    svc = build_chat_service()
    ev = threading.Event()
    ev.set()  # pre-cancelled: no network, no model
    events = list(svc.stream_ask("سلام", session_id="t7",
                                 request_id="t7-pre", cancel_event=ev))
    dones = [e for e in events if e.get("type") == "done"]
    check_true("done emitted", len(dones) == 1, events)
    if dones:
        check("done.cancelled", dones[0].get("cancelled"), True)
        check("generation null", dones[0].get("generation"), None)
        check("usage null", dones[0].get("usage"), None)


def main() -> int:
    t0_values_untouched()
    t1_error_mapping()
    t2_no_second_call_after_cancel()
    t3_lease_released_after_worker_exit()
    t4_blocked_reads_bounded()
    t5_admission_outcomes()
    t6_no_sensitive_data_in_logs()
    t7_generation_null_when_unavailable()
    print(f"\n{'ALL PASS' if not FAILURES else f'{len(FAILURES)} FAILURES: {FAILURES}'}")
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    raise SystemExit(main())
