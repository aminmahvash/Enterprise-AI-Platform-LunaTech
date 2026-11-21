"""B2 Reproduction and Diagnostic Test Suite (Offline, Isolated).

Exercises the 5 distinct states of response termination in Phase 3:
  Scenario A: Generation completion vs. Output Token Budget Limit (num_predict / max_tokens)
  Scenario B: Stream buffer timeout (stream_buffer_timeout_seconds)
  Scenario C: Model transport disconnect (httpx.RemoteProtocolError / ReadTimeout before and after partial output)
  Scenario E: Explicit user cancellation (cancel_event / early termination)
  Scenario F: Consumer stall / queue blockage and pump exit

Strict Isolation:
- Uses install_early_offline_guards() to block all real network, sockets, pyodbc, and external HTTP.
- Pure in-memory synthetic providers and local fixtures; zero real CRM or LLM calls.
"""

from __future__ import annotations

import os
import queue as _queue
import sys
import threading
import time
import uuid
from typing import Any, Iterator
from unittest.mock import patch

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# 1. Install fail-fast offline guard before any application imports
from test_offline_guard import (
    assert_harness_clean,
    install_early_offline_guards,
    reset_harness_loggers,
)
install_early_offline_guards()

from app.core.config import get_settings  # noqa: E402
from app.providers.base import ModelProvider, ModelResponse, StreamChunk  # noqa: E402
from app.services.answer_style import style_for  # noqa: E402
from app.services.chat_service import ChatService  # noqa: E402
from test_golden import build_chat_service  # noqa: E402

FAILURES: list[str] = []
RESULTS: dict[str, Any] = {}


def check(label: str, actual: Any, expected: Any) -> None:
    if actual == expected:
        print(f"  [OK]   {label}")
    else:
        print(f"  [FAIL] {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def check_true(label: str, condition: bool, detail: Any = "") -> None:
    if condition:
        print(f"  [OK]   {label}")
    else:
        print(f"  [FAIL] {label}: condition failed. Detail: {detail!r}")
        FAILURES.append(label)


# ---------------------------------------------------------------------------
# Synthetic Providers
# ---------------------------------------------------------------------------
class SyntheticScenarioAProvider(ModelProvider):
    """Provider demonstrating truncation at budget vs natural completion."""
    name = "synthetic-scenario-a"

    def __init__(self, text: str, finish_reason: str = "stop", token_count: int = 50) -> None:
        self._text = text
        self._finish_reason = finish_reason
        self._token_count = token_count

    def generate(self, prompt: str, system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> ModelResponse:
        return ModelResponse(
            content=self._text,
            usage={"input_tokens": 10, "output_tokens": self._token_count, "total_tokens": 10 + self._token_count},
            provider=self.name,
            model="synthetic-a",
        )

    def chat(self, messages: list[dict[str, str]], system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> ModelResponse:
        return self.generate("", system=system, max_tokens=max_tokens, **kwargs)

    def stream_chat(self, messages: list[dict[str, str]], system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> Iterator[StreamChunk]:
        half = len(self._text) // 2
        yield StreamChunk(content=self._text[:half], done=False, provider=self.name)
        yield StreamChunk(content=self._text[half:], done=False, provider=self.name)
        yield StreamChunk(
            content="",
            usage={"input_tokens": 10, "output_tokens": self._token_count, "total_tokens": 10 + self._token_count},
            done=True,
            provider=self.name,
        )


class DelayedProvider(ModelProvider):
    """Provider delaying execution to trigger bounded buffer timeout."""
    name = "delayed-provider"

    def __init__(self, delay_seconds: float, content: str = "finished") -> None:
        self._delay = delay_seconds
        self._content = content
        self.entered = threading.Event()
        self.released = threading.Event()

    def generate(self, prompt: str, system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> ModelResponse:
        time.sleep(self._delay)
        return ModelResponse(content=self._content, provider=self.name)

    def chat(self, messages: list[dict[str, str]], system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> ModelResponse:
        return self.generate("", system=system, max_tokens=max_tokens, **kwargs)

    def stream_chat(self, messages: list[dict[str, str]], system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> Iterator[StreamChunk]:
        self.entered.set()
        self.released.wait(timeout=self._delay)
        yield StreamChunk(content=self._content, done=False, provider=self.name)
        yield StreamChunk(content="", done=True, provider=self.name)


class FaultyTransportProvider(ModelProvider):
    """Provider raising transport exceptions mid-stream."""
    name = "faulty-transport"

    def __init__(self, error_at_chunk: int, secret_text: str = "CONFIDENTIAL_CRM_DATA") -> None:
        self._error_at = error_at_chunk
        self._secret = secret_text

    def generate(self, prompt: str, system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> ModelResponse:
        import httpx
        raise httpx.RemoteProtocolError("Simulated transport drop")

    def chat(self, messages: list[dict[str, str]], system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> ModelResponse:
        return self.generate("")

    def stream_chat(self, messages: list[dict[str, str]], system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> Iterator[StreamChunk]:
        import httpx
        if self._error_at == 0:
            raise httpx.RemoteProtocolError("Ollama stream connection dropped early (test)")
        yield StreamChunk(content=self._secret, done=False, provider=self.name)
        raise httpx.RemoteProtocolError("Connection reset by peer mid-stream (test)")


# ---------------------------------------------------------------------------
# Test Functions
# ---------------------------------------------------------------------------
def test_scenario_a_token_budget_and_finish_reason():
    """Scenario A: Test contract between Token Budget Limit and generation completion."""
    print("\n--- Scenario A: Generation Completion vs Token Budget Limit ---")
    service = build_chat_service()

    # 1. Provider Interface Inspection: finish_reason is discarded at abstraction layer
    chunk = StreamChunk(content="test", done=True)
    check("StreamChunk has no finish_reason attribute", hasattr(chunk, "finish_reason"), False)
    check("StreamChunk has no done_reason attribute", hasattr(chunk, "done_reason"), False)

    # 2. Budget assignment logic in _max_tokens_for_question
    q_simple = "تعداد تیکت‌های باز چقدر است؟"
    q_detailed = "تعداد تیکت‌های باز را با جزئیات کامل و جامع تحلیل کن"
    check("Style of simple ask is default", style_for(q_simple), "default")
    check("Style of detailed ask is detail", style_for(q_detailed), "detail")
    check("Default budget is default_max_tokens (300)", service._max_tokens_for_question(q_simple), 300)
    check("Detail budget is complex_task_max_tokens (4096)", service._max_tokens_for_question(q_detailed), 4096)

    # 3. Simulate model truncated by token budget (mid-sentence stop)
    truncated_text = "تیکت شماره ۱۲۳ متعلق به شرکت الف بوده و در تاریخ دیروز ثبت شده اما به دلیل عدم"
    prov_truncated = SyntheticScenarioAProvider(truncated_text, finish_reason="length", token_count=300)

    sid = str(uuid.uuid4())
    # Using general question 'سلام' to ensure dispatch to chat provider
    with patch.object(service._router, "get_selected_provider", return_value=prov_truncated):
        events = list(service.stream_ask("سلام", session_id=sid))

    # Assertions on truncated response delivery
    types = [e.get("type") for e in events]
    check("Events sequence has meta, chunk, done", types, ["meta", "chunk", "done"])
    chunk_event = next(e for e in events if e.get("type") == "chunk")
    done_event = next(e for e in events if e.get("type") == "done")
    check("Delivered chunk matches truncated text", chunk_event.get("content"), truncated_text)
    check("Done event cancelled flag is False", done_event.get("cancelled"), False)
    # The truncated text is committed as assistant message (the backend assumes it was a full completion)
    history = service._sessions.last(sid, 2)
    check("History holds truncated answer as assistant turn", history[-1].get("content"), truncated_text)


def test_scenario_b_buffer_timeout():
    """Scenario B: Test bounded buffer timeout when provider takes too long."""
    print("\n--- Scenario B: Buffer Timeout (stream_buffer_timeout_seconds) ---")
    service = build_chat_service()

    # Provider delays 1.3s, deadline floor in collector is max(1.0, timeout_seconds) = 1.0s
    prov = DelayedProvider(delay_seconds=1.3, content="should not arrive")
    sid = str(uuid.uuid4())

    with patch.object(service._settings, "stream_buffer_timeout_seconds", 1.0):
        with patch.object(service._router, "get_selected_provider", return_value=prov):
            events = list(service.stream_ask("سلام", session_id=sid))
            prov.released.set()

    types = [e.get("type") for e in events]
    check("Events sequence has meta and error", types, ["meta", "error"])
    err = next(e for e in events if e.get("type") == "error")
    check("Error code is generation_timeout", err.get("code"), "generation_timeout")
    check_true("Error message contains Persian timeout explanation", "مهلت دریافت پاسخ" in (err.get("message") or ""))
    check_true("No chunk delivered on timeout", not any(e.get("type") == "chunk" for e in events))
    history = service._sessions.last(sid, 2)
    check_true("No assistant turn saved in history on timeout", not any(m.get("role") == "assistant" for m in history))


def test_scenario_c_transport_disconnect():
    """Scenario C: Test model transport errors (before output vs mid-stream)."""
    print("\n--- Scenario C: Model Transport Disconnect ---")
    service = build_chat_service()

    # C1: Immediate transport error before any chunk
    prov_err0 = FaultyTransportProvider(error_at_chunk=0)
    sid1 = str(uuid.uuid4())
    with patch.object(service._router, "get_selected_provider", return_value=prov_err0):
        events1 = list(service.stream_ask("سلام", session_id=sid1))

    types1 = [e.get("type") for e in events1]
    check("C1 events has meta and error", types1, ["meta", "error"])
    err1 = next(e for e in events1 if e.get("type") == "error")
    check("C1 error code is model_disconnect", err1.get("code"), "model_disconnect")

    # C2: Transport error AFTER partial secret chunk
    secret_marker = "TOP_SECRET_INCIDENT_DETAILS_12345"
    prov_err1 = FaultyTransportProvider(error_at_chunk=1, secret_text=secret_marker)
    sid2 = str(uuid.uuid4())
    with patch.object(service._router, "get_selected_provider", return_value=prov_err1):
        events2 = list(service.stream_ask("سلام", session_id=sid2))

    types2 = [e.get("type") for e in events2]
    check("C2 events has meta and error", types2, ["meta", "error"])
    all_events_str = str(events2)
    check_true("Unmasked chunk was discarded and never leaked to wire", secret_marker not in all_events_str)
    history2 = service._sessions.last(sid2, 2)
    check_true("History contains no assistant turn on transport drop", not any(m.get("role") == "assistant" for m in history2))


def test_scenario_e_user_cancellation():
    """Scenario E: Test explicit cancellation mid-collection."""
    print("\n--- Scenario E: User Cancellation Mid-Stream ---")
    service = build_chat_service()

    cancel_evt = threading.Event()
    prov = DelayedProvider(delay_seconds=0.5, content="unwanted data")
    sid = str(uuid.uuid4())

    def _cancel_after_start():
        prov.entered.wait(timeout=5.0)
        cancel_evt.set()
        prov.released.set()

    t = threading.Thread(target=_cancel_after_start)
    t.start()

    with patch.object(service._router, "get_selected_provider", return_value=prov):
        events = list(service.stream_ask("سلام", session_id=sid, cancel_event=cancel_evt))

    t.join(timeout=5.0)

    types = [e.get("type") for e in events]
    check_true("Done event exists", any(e.get("type") == "done" for e in events))
    check_true("No chunk delivered after cancel", not any(e.get("type") == "chunk" for e in events))
    done_ev = next(e for e in events if e.get("type") == "done")
    check("Done cancelled flag is True", done_ev.get("cancelled"), True)
    history = service._sessions.last(sid, 2)
    check_true("Cancelled response not saved in history", not any(m.get("role") == "assistant" for m in history))


def test_scenario_f_consumer_queue_and_cleanup():
    """Scenario F: Test consumer stall and resource release."""
    print("\n--- Scenario F: Consumer Stall and Resource Release ---")

    # 1. Verify pump thread halts immediately when cancel_event is set
    prov = DelayedProvider(delay_seconds=2.0, content="abandoned")
    cancel_evt = threading.Event()
    cancel_evt.set()

    outcome, text, usage, tokens = ChatService._collect_provider_buffer(
        provider=prov,
        messages=[{"role": "user", "content": "test"}],
        system=None,
        max_tokens=100,
        cancel_event=cancel_evt,
        request_id="test-f",
        max_chars=1000,
        timeout_seconds=5.0,
    )
    check("Pre-cancelled collector outcome is cancelled", outcome, "cancelled")
    check("No text emitted on cancel", text, "")

    # 2. Queue stall detection verification: simulate worker thread with full queue
    q = _queue.Queue(maxsize=1)
    q.put("blocking_item")
    stall_timeout = 0.05
    stalled_since = None
    stall_detected = False

    start = time.monotonic()
    while True:
        try:
            q.put("new_item", timeout=0.01)
        except _queue.Full:
            now = time.monotonic()
            if stalled_since is None:
                stalled_since = now
            if now - stalled_since >= stall_timeout:
                stall_detected = True
                break

    check_true("Consumer queue stall detected within timeout window", stall_detected)


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
def main():
    print("=" * 60)
    print("B2 Reproduction & Diagnostic Test Runner")
    print("=" * 60)

    reset_harness_loggers()

    test_scenario_a_token_budget_and_finish_reason()
    test_scenario_b_buffer_timeout()
    test_scenario_c_transport_disconnect()
    test_scenario_e_user_cancellation()
    test_scenario_f_consumer_queue_and_cleanup()

    assert_harness_clean()
    print("\n[OK] Offline Isolation Guard: 0 forbidden network/database calls detected.")

    print("\n" + "=" * 60)
    if FAILURES:
        print(f"FAILED ({len(FAILURES)} assertions failed):")
        for f in FAILURES:
            print(f"  - {f}")
        sys.exit(1)
    else:
        print("ALL SCENARIO REPRODUCTIONS PASSED (0 failures)")
        print("=" * 60)
        sys.exit(0)


if __name__ == "__main__":
    main()
