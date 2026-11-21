"""Structured JSON Lines logging for the Text-to-SQL agent.

Every handled question appends exactly one JSON object to
``logs/sql_agent.jsonl`` (path configurable via ``SQL_AGENT_LOG_PATH``). This
is intentionally independent from the project's line-based
``app.core.logging_setup`` handler: the acceptance criteria for this module
need a machine-readable per-question record (question, attempts, timings,
LLM call count), which a free-text log line cannot represent cleanly.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_WRITE_LOCK = threading.Lock()


@dataclass
class AttemptLog:
    sql: str
    ok: bool
    error: str = ""
    rows: int = 0
    latency_ms: int = 0


@dataclass
class SqlAgentRunLog:
    """Accumulates one question's trace, then writes a single JSONL record."""

    question: str
    session_id: str
    request_id: str = ""
    started: float = field(default_factory=time.perf_counter)
    attempts: list[AttemptLog] = field(default_factory=list)
    llm_calls: int = 0
    tokens: dict[str, int] = field(default_factory=dict)
    final_answer: str = ""
    clarify: str = ""
    status: str = "unknown"

    def add_attempt(self, sql: str, ok: bool, error: str, rows: int, latency_ms: int) -> None:
        self.attempts.append(AttemptLog(sql=sql, ok=ok, error=error, rows=rows, latency_ms=latency_ms))

    def add_llm_call(self, usage: dict[str, Any] | None = None) -> None:
        self.llm_calls += 1
        if usage:
            for key in ("input_tokens", "output_tokens", "total_tokens"):
                if key in usage:
                    self.tokens[key] = self.tokens.get(key, 0) + int(usage.get(key) or 0)

    def finish(self, answer: str = "", clarify: str = "", status: str = "done") -> dict[str, Any]:
        self.final_answer = answer
        self.clarify = clarify
        self.status = status
        return self.to_dict()

    def to_dict(self) -> dict[str, Any]:
        total_ms = int((time.perf_counter() - self.started) * 1000)
        return {
            "question": self.question,
            "session_id": self.session_id,
            "request_id": self.request_id,
            "status": self.status,
            "attempts": [
                {
                    "sql": a.sql,
                    "ok": a.ok,
                    "error": a.error,
                    "rows": a.rows,
                    "latency_ms": a.latency_ms,
                }
                for a in self.attempts
            ],
            "final_answer": self.final_answer,
            "clarify": self.clarify,
            "total_latency_ms": total_ms,
            "llm_calls": self.llm_calls,
            "tokens": self.tokens or None,
        }


def write_run_log(record: dict[str, Any], settings: Settings | None = None) -> None:
    """Append one JSON record to the configured JSONL log file.

    Never raises: a logging failure must not break the agent's answer path.
    """
    settings = settings or get_settings()
    path = Path(settings.sql_agent_log_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Company data, user text, SQL literals and driver diagnostics must not
        # be persisted merely because the owner is testing the panel.
        safe = {key: record.get(key) for key in (
            "session_id", "request_id", "status", "total_latency_ms", "llm_calls", "tokens")}
        safe["attempts"] = [{key: attempt.get(key) for key in ("ok", "rows", "latency_ms")}
                            for attempt in record.get("attempts", [])]
        # Diagnostic tags only, never question/option/row/driver contents.
        import re
        for key in ('event','stage','code','reason','route','provider_status'):
            value=record.get(key)
            if isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}',value):safe[key]=value
        from app.sql_agent.trace import safe_provider_diagnostic
        provider_diagnostic = safe_provider_diagnostic(record.get('provider_diagnostic'))
        if provider_diagnostic is not None:
            safe['provider_diagnostic'] = provider_diagnostic
        line = json.dumps(safe, ensure_ascii=False, default=str)
        with _WRITE_LOCK:
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except Exception as exc:  # noqa: BLE001
        logger.warning("[SQL_AGENT] failed to write structured log: %s", exc)
