"""Read-only SQL execution for the Text-to-SQL agent.

Delegates to the project's existing, shared :class:`app.sql.client.SqlClient`
(``ApplicationIntent=ReadOnly`` + the ``validate_select`` guard baked into
every ``exec_readonly`` call -- see :mod:`app.sql.client`). This module adds
nothing beyond bounding rows/timeout and shaping the result/error for the
agent's repair loop; it never opens its own connection and never bypasses the
shared client's read-only guard.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings, get_settings
from app.sql.client import SqlClient

# Kept short and free of connection details (host/user/password never appear
# here) so it is always safe to feed straight into the repair-loop prompt.
_MAX_ERROR_CHARS = 500


@dataclass
class ExecutionResult:
    ok: bool
    columns: list[str]
    rows: list[dict[str, Any]]
    truncated: bool
    error: str
    elapsed_ms: int


class SqlExecutor:
    """Thin, bounded wrapper around :class:`SqlClient` for the agent."""

    def __init__(self, settings: Settings | None = None, client: SqlClient | None = None) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def _sql(self) -> SqlClient:
        if self._client is None:
            self._client = SqlClient(self._settings)
        return self._client

    def execute(self, sql: str, params: list[Any] | None = None) -> ExecutionResult:
        """Run one validated, read-only SELECT with the agent's bounds.

        Never raises: any driver/server error is captured and returned as a
        short, secret-free string in :attr:`ExecutionResult.error` so the
        caller can feed it straight into the one-shot repair prompt.
        """
        started = time.perf_counter()
        try:
            result = self._sql().exec_readonly(
                sql,
                params=params,
                max_rows=self._settings.sql_agent_max_rows,
                timeout=self._settings.sql_agent_timeout,
            )
        except Exception as exc:  # noqa: BLE001 - controlled SQL error, fed to repair prompt
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            return ExecutionResult(
                ok=False,
                columns=[],
                rows=[],
                truncated=False,
                error=_redact(str(exc)),
                elapsed_ms=elapsed_ms,
            )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return ExecutionResult(
            ok=True,
            columns=result.get("columns", []),
            rows=result.get("rows", []),
            truncated=bool(result.get("truncated")),
            error="",
            elapsed_ms=elapsed_ms,
        )


def _redact(message: str) -> str:
    return (message or "").strip()[:_MAX_ERROR_CHARS]
