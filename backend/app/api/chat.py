"""Chat API endpoint."""

import json
import logging
import time
import traceback
import uuid
from threading import Event, Lock
from queue import Empty, Queue
from threading import Thread

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from app.core.container import Container, get_container
from app.schemas.chat import ChatRequest, ChatResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])
_ACTIVE_STREAMS: dict[str, Event] = {}
_STREAM_LOCK = Lock()
_STREAM_HEARTBEAT_SECONDS = 15.0


def _rid(payload: ChatRequest) -> str:
    return (getattr(payload, "request_id", None) or "").strip() or uuid.uuid4().hex[:12]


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
    request_id = _rid(payload)
    started = time.perf_counter()
    logger.info("[CHAT] request received request_id=%s streaming=False", request_id)
    try:
        result = container.chat_service.ask(
            question,
            file_ids=payload.file_ids,
            all_files=payload.all_files,
            max_tokens=payload.max_tokens,
            session_id=getattr(payload, "session_id", None),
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
        logger.error("[CHAT] ValueError request_id=%s args=%s", request_id, exc.args)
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
        progress=result.progress,
        elapsed_ms=result.elapsed_ms,
    )


@router.post("/stream")
def chat_stream(payload: ChatRequest, container: Container = Depends(get_container)):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="سؤال نمی‌تواند خالی باشد.")

    if not payload.request_id:
        raise HTTPException(status_code=400, detail="request_id برای streaming محلی الزامی است.")
    cancel_event = Event()
    with _STREAM_LOCK:
        _ACTIVE_STREAMS[payload.request_id] = cancel_event

    request_id = payload.request_id
    started = time.perf_counter()

    def event_stream():
        events: Queue[dict | Exception | None] = Queue()

        def produce():
            try:
                for event in container.chat_service.stream_ask(
                    question,
                    file_ids=payload.file_ids,
                    all_files=payload.all_files,
                    max_tokens=payload.max_tokens,
                    session_id=payload.session_id,
                    provider_mode=payload.provider_mode,
                    model_override=payload.model,
                    cancel_event=cancel_event,
                    request_id=request_id,
                    date_filter=payload.date_filter,
                    history=payload.history,
                ):
                    events.put(event)
            except Exception as exc:  # noqa: BLE001
                events.put(exc)
            finally:
                events.put(None)

        logger.info("[STREAM] request_started request_id=%s", request_id)
        yield _sse({"type": "stream_started", "request_id": request_id})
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
        except ValueError as exc:
            logger.error("[STREAM] stream_error request_id=%s component=FASTAPI type=%s msg=%s",
                         request_id, type(exc).__name__, exc)
            yield _sse({"type": "error", "message": _detail(400, str(exc), request_id), "request_id": request_id})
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
            yield _sse({"type": "error", "message": _detail(502, "خطای داخلی سرور.", request_id), "request_id": request_id, "component": component})
        finally:
            with _STREAM_LOCK:
                _ACTIVE_STREAMS.pop(request_id, None)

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
    """Abort a live Ollama stream and release its request state."""
    with _STREAM_LOCK:
        event = _ACTIVE_STREAMS.get(request_id)
    if event is None:
        return {"cancelled": False, "request_id": request_id}
    event.set()
    return {"cancelled": True, "request_id": request_id}


@router.get("/models")
def list_models(container: Container = Depends(get_container)):
    # Uses the model registry which has NO dependency on Chroma/RAG, so model
    # listing keeps working even when those services are broken.
    return {"models": container.model_registry.list()}
