"""Chat API endpoint."""

import json
import logging
import threading
import time
import traceback
import uuid
from queue import Empty, Full, Queue
from threading import Event, Lock
from threading import Thread

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from app.core.container import Container, get_container
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.session_ids import (
    REQUEST_INVALID_CODE,
    REQUEST_INVALID_MESSAGE,
    SESSION_INVALID_CODE,
    SESSION_INVALID_MESSAGE,
    classify_request_id,
    classify_session_id,
    new_request_id,
    new_session_id,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])
# Active streams keyed by request id. Values are per-run dicts holding the
# run's own cancel event plus an owner token, so cleanup can only remove
# the entry that belongs to the same run (never a reused id's entry).
_ACTIVE_STREAMS: dict[str, dict] = {}
_STREAM_LOCK = Lock()
_STREAM_HEARTBEAT_SECONDS = 15.0
_STREAM_SLOTS: threading.BoundedSemaphore | None = None
_STREAM_SLOTS_SIZE = 0
_STREAM_SLOTS_GUARD = Lock()


def _rid(payload: ChatRequest) -> str:
    return (getattr(payload, "request_id", None) or "").strip() or uuid.uuid4().hex[:12]


def _resolve_ids(payload: ChatRequest, *, pre_sse: bool) -> tuple[str, str]:
    """Validate or mint session/request ids with stable behaviour.

    Missing (absent/``None``) ids are minted server-side exactly once here;
    the service layer then reuses them verbatim. Empty, whitespace-only or
    malformed ids are rejected with 422 without reflecting the input.
    """
    session_status, session_value = classify_session_id(payload.session_id)
    if session_status == "invalid":
        raise HTTPException(
            status_code=422,
            detail=f"[422] {SESSION_INVALID_MESSAGE} (code={SESSION_INVALID_CODE})",
        )
    request_status, request_value = classify_request_id(payload.request_id)
    if request_status == "invalid":
        raise HTTPException(
            status_code=422,
            detail=f"[422] {REQUEST_INVALID_MESSAGE} (code={REQUEST_INVALID_CODE})",
        )
    _ = pre_sse
    return (
        session_value if session_value is not None else new_session_id(),
        request_value if request_value is not None else new_request_id(),
    )


def _acquire_stream_slot(timeout_seconds: float) -> bool:
    """Take one concurrent-stream slot, fail-closed on exhaustion.

    The semaphore is process-local: it bounds a single worker only and is
    not a multi-worker solution (see topology limits in the report).
    """
    global _STREAM_SLOTS, _STREAM_SLOTS_SIZE
    from app.core.config import get_settings

    want = max(1, int(getattr(get_settings(), "stream_max_concurrent", 32) or 32))
    with _STREAM_SLOTS_GUARD:
        if _STREAM_SLOTS is None or _STREAM_SLOTS_SIZE != want:
            _STREAM_SLOTS = threading.BoundedSemaphore(want)
            _STREAM_SLOTS_SIZE = want
    return _STREAM_SLOTS.acquire(timeout=max(0.0, float(timeout_seconds)))


def _release_stream_slot() -> None:
    try:
        if _STREAM_SLOTS is not None:
            _STREAM_SLOTS.release()
    except Exception:  # noqa: BLE001 - release is best-effort
        pass


def _stream_settings() -> tuple[int, float]:
    """Bounded-handoff settings (queue slots, one put/get slice)."""
    from app.core.config import get_settings

    settings = get_settings()
    return (
        max(1, int(getattr(settings, "stream_queue_maxsize", 100) or 100)),
        max(0.5, float(getattr(settings, "stream_queue_timeout_seconds", 5.0) or 5.0)),
    )


def _detail(status: int, detail: str, request_id: str) -> str:
    """Readable error string carrying the request id (no secrets)."""
    return f"[{status}] request_id={request_id} {detail}"


def _sse(event: dict) -> str:
    """Encode one normalized SSE event without buffering a response body."""
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _stream_error_component(exc: Exception) -> str:
    """Classify a stream error without ever masking the original exception.

    Importing ``httpx`` inside this small mapper protects the SSE error path if
    an incomplete deployment has a dependency/import problem.  The fallback
    component still lets the caller send an SSE error instead of raising a
    secondary ``NameError`` while handling the original failure.
    """
    try:
        import httpx

        if isinstance(exc, httpx.ConnectError):
            return "HTTP_CLIENT"
        if isinstance(exc, (httpx.ReadTimeout, httpx.RemoteProtocolError, httpx.HTTPStatusError)):
            return "OLLAMA_OR_CLOUD"
    except Exception:  # noqa: BLE001 - error classification must never fail
        return "FASTAPI"
    return "FASTAPI"


@router.post("", response_model=ChatResponse)
def chat(payload: ChatRequest, container: Container = Depends(get_container)):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="سؤال نمی‌تواند خالی باشد.")
    session_id, request_id = _resolve_ids(payload, pre_sse=False)
    started = time.perf_counter()
    logger.info("[CHAT] request received request_id=%s streaming=False", request_id)
    try:
        result = container.chat_service.ask(
            question,
            file_ids=payload.file_ids,
            all_files=payload.all_files,
            max_tokens=payload.max_tokens,
            session_id=session_id,
            provider_mode=payload.provider_mode,
            model_override=payload.model,
            image_b64=payload.image_b64,
            request_id=request_id,
            date_filter=payload.date_filter,
            history=payload.history,
        )
        logger.info(
            "[CHAT] completed request_id=%s provider=%s model=%s duration=%.3fs",
            request_id, result.provider, result.model, time.perf_counter() - started,
        )
    except ValueError as exc:
        # Validation-shaped failures carry a fixed message; raw args (which
        # may echo paths or identifiers) stay out of ordinary logs.
        logger.error("[CHAT] ValueError request_id=%s type=%s", request_id, type(exc).__name__)
        logger.debug("[CHAT] ValueError request_id=%s args=%s", request_id, exc.args)
        raise HTTPException(status_code=400, detail=_detail(400, str(exc), request_id), headers={"X-Request-ID": request_id})
    except Exception as exc:  # noqa: BLE001
        # Client and ordinary logs carry no raw internals (SQL text and
        # parameters must never leak through error paths); the traceback
        # stays available at debug level for operators.
        logger.error("[CHAT] exception request_id=%s type=%s", request_id, type(exc).__name__)
        logger.debug("[CHAT] traceback request_id=%s\n%s", request_id, traceback.format_exc())
        raise HTTPException(status_code=502, detail=_detail(502, "خطای داخلی سرور.", request_id), headers={"X-Request-ID": request_id})
    return ChatResponse(
        answer=result.answer,
        kind=result.kind,
        sources=result.sources,
        table=result.table,
        meta=result.meta,
        retrieved_count=result.retrieved_count,
        scores=result.scores or [],
        used_threshold=result.used_threshold,
        usage=result.usage,
        provider=result.provider,
        model=result.model,
        session_id=result.session_id,
        request_id=request_id,
        progress=result.progress,
        elapsed_ms=result.elapsed_ms,
    )


@router.post("/stream")
def chat_stream(payload: ChatRequest, container: Container = Depends(get_container)):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="سؤال نمی‌تواند خالی باشد.")

    session_id, request_id = _resolve_ids(payload, pre_sse=True)
    from app.core.config import get_settings as _get_settings

    _slot_timeout = float(getattr(_get_settings(), "stream_slot_timeout_seconds", 5.0) or 5.0)
    if not _acquire_stream_slot(_slot_timeout):
        logger.error("[STREAM] slot_exhausted request_id=%s", request_id)
        raise HTTPException(
            status_code=503,
            detail="[503] ظرفیت streaming تکمیل است. لطفاً دوباره تلاش کنید.",
            headers={"X-Request-ID": request_id},
        )
    cancel_event = Event()
    _run_token = object()
    with _STREAM_LOCK:
        if request_id in _ACTIVE_STREAMS:
            # Duplicate active request id: atomic reject before SSE starts.
            # The running entry is never overwritten.
            _release_stream_slot()
            _slot_held = False
            logger.error("[STREAM] duplicate_request_id request_id=%s", request_id)
            raise HTTPException(
                status_code=409,
                detail="[409] درخواستی با این شناسه در حال اجراست.",
                headers={"X-Request-ID": request_id},
            )
        _ACTIVE_STREAMS[request_id] = {"event": cancel_event, "owner": _run_token}

    started = time.perf_counter()

    def event_stream():
        # NOTE: intentionally a sync generator (served via Starlette's
        # threadpool): an async variant deadlocked the in-process ASGI test
        # client, which must stay usable for regression tests. Client abort
        # propagates here as GeneratorExit at the suspended yield, which
        # sets the run's cancel event below.
        queue_maxsize, queue_slice = _stream_settings()
        events: Queue[dict | Exception | None] = Queue(maxsize=queue_maxsize)

        def produce():
            try:
                for event in container.chat_service.stream_ask(
                    question,
                    file_ids=payload.file_ids,
                    all_files=payload.all_files,
                    max_tokens=payload.max_tokens,
                    session_id=session_id,
                    provider_mode=payload.provider_mode,
                    model_override=payload.model,
                    cancel_event=cancel_event,
                    request_id=request_id,
                    date_filter=payload.date_filter,
                    history=payload.history,
                ):
                    # No early break on cancel: stream_ask itself emits the
                    # authoritative terminal done(cancelled) event, which the
                    # consumer must still receive.
                    try:
                        events.put(event, timeout=queue_slice)
                    except Full:
                        # Consumer gone: abandon instead of deadlocking the
                        # producer or cleanup (daemon thread, documented).
                        logger.error("[STREAM] queue_full_abandoned request_id=%s", request_id)
                        return
            except Exception as exc:  # noqa: BLE001
                try:
                    events.put(exc, timeout=queue_slice)
                except Full:
                    pass
            finally:
                try:
                    events.put(None, timeout=queue_slice)
                except Full:
                    pass

        logger.info("[STREAM] request_started request_id=%s", request_id)
        yield _sse({"type": "stream_started", "request_id": request_id,
                    "session_id": session_id})
        logger.info(
            "[STREAM] first_event_sent request_id=%s latency=%.3fs",
            request_id, time.perf_counter() - started,
        )
        Thread(target=produce, name=f"chat-stream-{request_id}", daemon=True).start()
        try:
            while True:
                try:
                    event = events.get(timeout=_STREAM_HEARTBEAT_SECONDS)
                except Empty:
                    if cancel_event.is_set():
                        break
                    logger.info("[STREAM] heartbeat_sent request_id=%s", request_id)
                    yield ": keepalive\n\n"
                    continue
                if event is None:
                    break
                if isinstance(event, Exception):
                    raise event
                if event.get("type") == "chunk":
                    event["type"] = "token"
                    event["request_id"] = request_id
                if event.get("type") == "done":
                    logger.info(
                        "[STREAM] stream_completed request_id=%s duration=%.3fs",
                        request_id, time.perf_counter() - started,
                    )
                    event["request_id"] = request_id
                elif event.get("type") == "error":
                    event["request_id"] = request_id
                yield _sse(event)
        except GeneratorExit:
            # Client abort (browser Stop / closed connection): propagate to
            # the producer as cancellation. This is the disconnect signal
            # for the sync-generator topology; it fires when Starlette
            # closes the response iterator.
            logger.info("[STREAM] client_aborted request_id=%s", request_id)
            cancel_event.set()
            raise
        except ValueError as exc:
            logger.error("[STREAM] stream_error request_id=%s component=FASTAPI type=%s",
                         request_id, type(exc).__name__)
            yield _sse({"type": "error", "message": _detail(400, str(exc), request_id),
                        "code": "stream_failed", "request_id": request_id})
        except Exception as exc:  # noqa: BLE001
            # Never emit raw internals to the stream or ordinary logs; the
            # root cause stays available at debug level for operators.
            logger.error("[STREAM] stream_error_original request_id=%s type=%s",
                         request_id, type(exc).__name__)
            logger.debug("[STREAM] stream_traceback request_id=%s\n%s",
                         request_id, traceback.format_exc())
            component = _stream_error_component(exc)
            logger.error("[STREAM] stream_error_mapped request_id=%s component=%s",
                         request_id, component)
            yield _sse({"type": "error", "message": _detail(502, "خطای داخلی سرور.", request_id),
                        "code": "stream_failed", "request_id": request_id, "component": component})
        finally:
            # Cleanup removes only this run's own entry (owner-token check),
            # and the concurrency slot is always released here.
            with _STREAM_LOCK:
                current = _ACTIVE_STREAMS.get(request_id)
                if isinstance(current, dict) and current.get("owner") is _run_token:
                    _ACTIVE_STREAMS.pop(request_id, None)
            _release_stream_slot()

    # SSE needs explicit headers so reverse proxies (IIS/ARR, Nginx, Varnish)
    # do not buffer the whole response before forward it to the browser.
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream; charset=utf-8",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Nginx; ignored elsewhere
        },
    )


@router.post("/stream/{request_id}/cancel")
def cancel_chat_stream(request_id: str):
    """Abort a live Ollama stream and release its request state.

    Cancelling only signals the run's own cancel event; it is not proof
    that generation already stopped (see the stream contract).
    """
    with _STREAM_LOCK:
        entry = _ACTIVE_STREAMS.get(request_id)
    event = entry.get("event") if isinstance(entry, dict) else None
    if event is None:
        return {"cancelled": False, "request_id": request_id}
    event.set()
    return {"cancelled": True, "request_id": request_id}


@router.get("/models")
def list_models(container: Container = Depends(get_container)):
    # Uses the model registry which has NO dependency on Chroma/RAG, so model
    # listing keeps working even when those services are broken.
    return {"models": container.model_registry.list()}
