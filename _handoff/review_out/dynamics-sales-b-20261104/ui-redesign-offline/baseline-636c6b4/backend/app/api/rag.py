"""Generic SQL-table RAG endpoints.

These route to the shared :class:`app.services.table_rag_service.TableRagService`
so any database/table can be indexed and queried without new code. The
``incident`` table is just the pre-configured validation target.

Endpoints:
    POST  /api/rag/index-table   index any table (generic)
    POST  /api/rag/sync          convenience alias -> index default table
    POST  /api/rag/query         ask a question over indexed data
    GET   /api/rag/status        SQL + vector DB + indexing state
"""

import logging
import traceback
import threading
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.auth import get_authorized_principal
from app.core.config import get_settings
from app.schemas.rag import (
    IndexTableRequest,
    IndexTableResponse,
    KBBuildRequest,
    KBProgressResponse,
    RagQueryRequest,
    RagQueryResponse,
    RagStatusResponse,
)
from app.services.table_rag_service import TableRagService
from app.services import kb_builder

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/rag", tags=["rag"], dependencies=[Depends(get_authorized_principal)])
_STATUS_CACHE: tuple[float, dict] | None = None
_STATUS_CACHE_LOCK = threading.Lock()
_STATUS_CACHE_TTL_SECONDS = 30.0


@router.get("/sql-test")
def sql_test():
    """Read-only SQL Server connection diagnostic.

    ONLY tests connectivity + SELECT 1 + database/table visibility. Never
    embeds, never indexes, never writes. Passwords are never returned.
    """
    from app.sql.client import SqlClient

    settings = get_settings()
    report = {
        "sql_host": settings.sql_host,
        "sql_port": settings.sql_port or 1433,
        "sql_database": settings.sql_database or "(not set)",
        "auth_mode": (settings.sql_auth_mode or "windows"),
        "username_set": bool(settings.sql_username),
        "password_set": bool(settings.sql_password),
        "stages": {},
    }

    # Stage 1: TCP reachability (independent of credentials).
    import socket

    host, port = settings.sql_host, int(settings.sql_port or 1433)
    tcp_ok = False
    try:
        with socket.create_connection((host, port), timeout=5):
            tcp_ok = True
    except Exception as exc:  # noqa: BLE001
        report["stages"]["tcp"] = {"status": "FAIL", "detail": f"{type(exc).__name__}: {exc}"}
    else:
        report["stages"]["tcp"] = {"status": "OK", "detail": f"{host}:{port} reachable"}

    # Stage 2: authentication + read-only queries.
    if tcp_ok:
        client = SqlClient(settings)
        ping = client.ping()
        report["stages"]["auth_select1"] = ping
        if ping.get("status") == "ok":
            dbs = client.list_databases()
            report["stages"]["databases"] = {"status": "OK", "count": len(dbs), "names": dbs[:50]}
            db_ok = bool(settings.sql_database) and settings.sql_database in dbs
            report["stages"]["database_accessible"] = {
                "status": "OK" if db_ok else "NO",
                "detail": f"'{settings.sql_database}' visible"
                if db_ok
                else f"'{settings.sql_database}' not listed (or list not permitted)",
            }
            tables = client.list_tables()
            want = (settings.sql_default_table or "").strip().lower()
            table_ok = any((t or "").lower() == want for t in tables) if want else False
            report["stages"]["incident_table"] = {
                "status": "OK" if table_ok else "NO",
                "detail": f"'{settings.sql_default_table}' found" if table_ok else f"'{settings.sql_default_table}' not in: {tables[:100]}",
            }
    return report


def _service() -> TableRagService:
    return TableRagService(get_settings())


@router.post("/index-table", response_model=IndexTableResponse)
def index_table(payload: IndexTableRequest):
    try:
        result = _service().index_table(
            database=payload.database,
            table=payload.table,
            columns=payload.columns or None,
            id_column=payload.id_column,
            filter_sql=payload.filter,
            force=payload.force,
            limit=payload.limit,
        )
    except ValueError as exc:
        logger.error("[RAG] index-table ValueError: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.error("[RAG] index-table failed: %s\n%s", exc, traceback.format_exc())
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return IndexTableResponse(
        status="ok",
        database=result.database,
        table=result.table,
        records=result.records,
        documents=result.documents,
        chunks=result.chunks,
        full=result.full,
        incremental=result.incremental,
        synced_at=result.synced_at,
        message=result.message,
    )


class _SyncRequest(BaseModel):
    # Kept minimal; explicit /index-table is the full-featured entrypoint.
    database: str | None = None
    table: str | None = None


@router.post("/sync", response_model=IndexTableResponse)
def sync(payload: _SyncRequest | None = None):
    """Convenience: index the default (or requested) table, full re-index."""
    request = payload or _SyncRequest()
    return index_table(
        IndexTableRequest(database=request.database, table=request.table, force=True)
    )


@router.post("/query", response_model=RagQueryResponse)
def query(payload: RagQueryRequest):
    question = (payload.question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="سؤال نمی‌تواند خالی باشد.")
    try:
        result = _service().query(
            question,
            database=payload.database,
            table=payload.table,
            top_k=payload.top_k,
            provider_mode=payload.provider_mode,
            model_override=payload.model,
            start_date=payload.start_date,
            end_date=payload.end_date,
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("[RAG] query failed: %s\n%s", exc, traceback.format_exc())
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return RagQueryResponse(
        answer=result.answer,
        sources=result.sources,
        retrieved_count=result.retrieved_count,
        used_threshold=result.used_threshold,
        provider=result.provider,
        model=result.model,
    )


@router.post("/build", response_model=KBProgressResponse)
def build(payload: KBBuildRequest | None = None):
    """Start building/updating the knowledge base in the background.

    The HTTP call returns immediately; live progress is read from
    ``GET /api/rag/progress``. ``force=true`` does a full rebuild; otherwise an
    incremental sync of new/changed records is attempted.
    """
    request = payload or KBBuildRequest()
    try:
        kb_builder.start_build(
            force=request.force,
            database=request.database,
            table=request.table,
            columns=request.columns or None,
            id_column=request.id_column,
            limit=request.limit,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.error("[RAG] build failed to start: %s\n%s", exc, traceback.format_exc())
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return KBProgressResponse(**kb_builder.get_progress())


@router.get("/progress", response_model=KBProgressResponse)
def progress():
    """Read the current knowledge-base build progress/timer."""
    return KBProgressResponse(**kb_builder.get_progress())


@router.get("/status", response_model=RagStatusResponse)
def status():
    global _STATUS_CACHE
    now = time.monotonic()
    with _STATUS_CACHE_LOCK:
        if _STATUS_CACHE and now - _STATUS_CACHE[0] < _STATUS_CACHE_TTL_SECONDS:
            return RagStatusResponse(**_STATUS_CACHE[1])
    try:
        data = _service().status()
    except Exception as exc:  # noqa: BLE001
        logger.error("[RAG] status failed: %s\n%s", exc, traceback.format_exc())
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    data["embedding"] = data.get("embedding") or {}
    with _STATUS_CACHE_LOCK:
        _STATUS_CACHE = (now, data)
    return RagStatusResponse(**data)


@router.get("/embedding-test")
def embedding_test():
    """Real embedding health check.

    Loads the active embedding model, embeds a short Persian text, verifies the
    output dimension and measures latency. On failure the full stack trace is
    logged and a clear error is returned (model may be missing locally).
    """
    import time
    from app.providers.embeddings import get_embedding_provider

    settings = get_settings()
    provider = get_embedding_provider()
    info = provider.info()
    text = "خرابی پرینتر در شعبه مرکزی تهران توسط مشتری گزارش شده است و نیاز به تعویض کارتریج دارد."
    try:
        t0 = time.perf_counter()
        vecs = provider.embed_texts([text])
        latency_ms = int((time.perf_counter() - t0) * 1000)
    except Exception as exc:  # noqa: BLE001
        logger.error("[EMBEDDING TEST] FAILED\n%s", traceback.format_exc())
        model = info.get("model") or getattr(settings, "local_embedding_model", "") or "BAAI/bge-m3"
        if settings.embedding_provider.strip().lower() == "local":
            logger.error("[EMBEDDING] Model %s was not found locally. Please copy/download the model on the Remote Server.", model)
        detail = str(exc)
        if "ModelNotFound" in detail or "LocalEntryNotFoundError" in detail or "offline" in detail.lower():
            detail = f"Model {model} was not found locally. Please copy/download the model on the Remote Server."
        return {"status": "error", "provider": info.get("provider"), "model": model, "detail": detail}

    dimension = len(vecs[0]) if vecs else 0
    logger.info(
        "[EMBEDDING TEST] Provider: %s | Model: %s | Device: %s | Input chars: %d | Dimension: %d | Latency: %dms | Status: OK",
        info.get("provider"), info.get("model") or "?", info.get("device") or "-", len(text), dimension, latency_ms,
    )
    if info.get("device") == "cuda":
        logger.info("[EMBEDDING TEST] GPU: %s", info.get("gpu"))
    result = dict(info)
    result.update({"status": "ok", "dimension": dimension, "latency_ms": latency_ms, "input_chars": len(text)})
    return result
