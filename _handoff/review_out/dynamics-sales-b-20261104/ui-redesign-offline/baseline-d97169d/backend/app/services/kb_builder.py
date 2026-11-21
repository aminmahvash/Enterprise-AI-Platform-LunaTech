"""Knowledge-base builder: runs a SQL->RAG index in a background thread and
publishes live progress so the Chat page can show a timer, records/chunks
counts, percentage and final result without blocking the HTTP request.

The backend is pinned to a single worker (see ``run_production.py``), so a
process-wide singleton registry is safe here — mirroring the stream-cancel
registry used by the chat API.
"""

from __future__ import annotations

import logging
import time
import threading
from typing import Any, Callable

from app.services.table_rag_service import TableRagService

logger = logging.getLogger(__name__)

_LOCK = threading.RLock()

# status: idle | running | success | error
_PROGRESS: dict[str, Any] = {
    "status": "idle",
    "started_at": None,
    "finished_at": None,
    "elapsed_s": 0,
    "phase": "",
    "phase_label": "",
    "database": "",
    "table": "",
    "records_total": 0,
    "records_read": 0,
    "records_processed": 0,
    "chunks": 0,
    "embeddings": 0,
    "percent": 0,
    "message": "",
    "error": None,
    "full": True,
    "incremental": False,
    "synced_at": None,
    "last_sync": None,
}


def _reset() -> None:
    global _PROGRESS
    with _LOCK:
        _PROGRESS = {
            "status": "running",
            "started_at": time.time(),
            "finished_at": None,
            "elapsed_s": 0,
            "phase": "",
            "phase_label": "",
            "database": "",
            "table": "",
            "records_total": 0,
            "records_read": 0,
            "records_processed": 0,
            "chunks": 0,
            "embeddings": 0,
            "percent": 0,
            "message": "",
            "error": None,
            "full": True,
            "incremental": False,
            "synced_at": None,
            "last_sync": None,
        }


def _update(**kwargs) -> None:
    with _LOCK:
        started = _PROGRESS.get("started_at") or time.time()
        _PROGRESS.update(kwargs)
        _PROGRESS["elapsed_s"] = int(time.time() - started)


def get_progress() -> dict:
    with _LOCK:
        started = _PROGRESS.get("started_at")
        if started and _PROGRESS.get("status") == "running":
            _PROGRESS["elapsed_s"] = int(time.time() - started)
        return dict(_PROGRESS)


def is_running() -> bool:
    with _LOCK:
        return _PROGRESS.get("status") == "running"


def start_build(
    force: bool = False,
    database: str | None = None,
    table: str | None = None,
    columns: list[str] | None = None,
    id_column: str | None = None,
    limit: int | None = None,
) -> None:
    """Launch a background index. Raises if a build is already running."""
    if is_running():
        raise RuntimeError("یک عملیات ساخت/به‌روزرسانی پایگاه دانش در حال اجراست. لطفاً منتظر بمانید.")
    _reset()
    _update(database=database or "", table=table or "", full=bool(force))

    def _progress_cb(**extra) -> None:
        _update(phase=extra.get("phase", ""), phase_label=extra.get("phase_label", ""),
                database=extra.get("database", ""), table=extra.get("table", ""),
                records_total=extra.get("records_total", 0),
                records_read=extra.get("records_read", 0),
                records_processed=extra.get("records_processed", 0),
                chunks=extra.get("chunks", 0), embeddings=extra.get("embeddings", 0),
                percent=extra.get("percent", 0), synced_at=extra.get("synced_at"))

    def _runner() -> None:
        service = TableRagService()
        try:
            result = service.index_table(
                database=database, table=table, columns=columns,
                id_column=id_column, force=force, limit=limit,
                progress_cb=_progress_cb,
            )
            with _LOCK:
                _PROGRESS["status"] = "success"
                _PROGRESS["finished_at"] = time.time()
                _PROGRESS["percent"] = 100
                _PROGRESS["chunks"] = result.chunks
                _PROGRESS["records_processed"] = result.records
                _PROGRESS["records_total"] = result.records
                _PROGRESS["full"] = result.full
                _PROGRESS["incremental"] = result.incremental
                _PROGRESS["synced_at"] = result.synced_at
                _PROGRESS["last_sync"] = result.synced_at
                _PROGRESS["phase"] = "done"
                _PROGRESS["phase_label"] = "پایان"
                _PROGRESS["elapsed_s"] = int(time.time() - _PROGRESS.get("started_at", time.time()))
        except Exception as exc:  # noqa: BLE001
            logger.exception("[KB-BUILD] background index failed")
            with _LOCK:
                _PROGRESS["status"] = "error"
                _PROGRESS["error"] = str(exc)
                _PROGRESS["finished_at"] = time.time()
                _PROGRESS["elapsed_s"] = int(time.time() - _PROGRESS.get("started_at", time.time()))

    thread = threading.Thread(target=_runner, name="kb-build", daemon=True)
    thread.start()


def run_sync(
    force: bool = False,
    database: str | None = None,
    table: str | None = None,
    columns: list[str] | None = None,
    id_column: str | None = None,
    limit: int | None = None,
) -> dict:
    """Run an index synchronously in the calling (request) thread."""
    service = TableRagService()
    result = service.index_table(
        database=database, table=table, columns=columns,
        id_column=id_column, force=force, limit=limit,
    )
    return {
        "status": "ok",
        "database": result.database,
        "table": result.table,
        "records": result.records,
        "documents": result.documents,
        "chunks": result.chunks,
        "full": result.full,
        "incremental": result.incremental,
        "synced_at": result.synced_at,
        "message": result.message,
    }
