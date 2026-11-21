"""FastAPI application entrypoint.

Wire up routes and middleware. Keeping route mounting here makes it easy to
add future module routes (crm, accounting, contract) as they become ready.
"""

import logging
import time
import traceback
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api import chat, dashboard, files, health, llm, rag
from app.core.config import get_settings
from app.core.logging_setup import setup_logging
from app.services import status as service_status

logger = logging.getLogger(__name__)
setup_logging()


class RootResponse(BaseModel):
    app: str
    version: str
    message: str
    docs: str
    health: str
    api: str


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        debug=settings.debug,
        lifespan=lifespan,
    )

    @app.get("/", response_model=RootResponse)
    def root():
        return RootResponse(
            app=settings.app_name,
            version=settings.app_version,
            message="این سرویس یک API است؛ لطفاً از رابط کاربری وب یا مسیرهای /api استفاده کنید.",
            docs="/docs",
            health="/api/health",
            api="/api",
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_split_origins(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router, prefix="/api")
    app.include_router(llm.router, prefix="/api")
    app.include_router(files.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")
    app.include_router(dashboard.router, prefix="/api")
    app.include_router(rag.router, prefix="/api")

    from app.core.local_test import install_local_test
    install_local_test(app, settings)

    # Per-request access log: method, path, status, duration. Catches requests
    # that fail before reaching a handler (e.g. IIS/ARR disconnects).
    @app.middleware("http")
    async def _access_log(request: Request, call_next):
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "REQUEST FAILED method=%s path=%s duration=%.3fs exc=%s: %s",
                request.method, request.url.path, time.perf_counter() - started,
                type(exc).__name__, exc,
            )
            raise exc
        logger.info(
            "REQUEST method=%s path=%s status=%s duration=%.3fs",
            request.method, request.url.path, response.status_code,
            time.perf_counter() - started,
        )
        return response

    # Global handler: never turn a real exception into a bare "Internal Server
    # Error". Log the full traceback and reflect the real message to the API
    # so the UI can show the cause + request_id.
    @app.exception_handler(Exception)
    async def _unhandled_exception(request: Request, exc: Exception):
        request_id = getattr(request.state, "request_id", "")
        logger.exception("UNHANDLED %s at %s (request_id=%s)", type(exc).__name__, request.url.path, request_id or "-")
        # The wire response is always generic: raw messages, SQL, paths or
        # file content must never reach the client. Full traceback stays in
        # server logs for operators.
        return JSONResponse(
            status_code=500,
            content={"detail": "[500] خطای داخلی سرور.", "request_id": request_id or ""},
        )

    return app


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    # Audit service health at startup in a way that can never crash the app.
    # The audit produces log lines only; failures are isolated per service.
    # SQL pilot startup must not load/embed documents or run unrelated probes.
    if not settings.pilot_mode:
        try:
            service_status.audit_services()
        except Exception:  # noqa: BLE001 - startup must never crash on a probe
            pass
    if settings.ollama_warmup_enabled and not settings.pilot_mode:
        import httpx
        from threading import Thread

        def _warm_ollama() -> None:
            try:
                payload = {
                    "model": settings.ollama_model,
                    "prompt": "",
                    "stream": False,
                    "keep_alive": settings.ollama_keep_alive or None,
                }
                logger.info("[OLLAMA] startup warm-up started model=%s", settings.ollama_model)
                # A cold 14B model load on CPU can take minutes, so the warm-up
                # gets its own generous ceiling instead of a short HTTP timeout.
                with httpx.Client(timeout=float(settings.ollama_warmup_timeout or 600)) as client:
                    response = client.post(f"{settings.ollama_base_url.rstrip('/')}/api/generate", json=payload)
                    response.raise_for_status()
                logger.info("[OLLAMA] startup warm-up completed model=%s", settings.ollama_model)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[OLLAMA] startup warm-up skipped: %s", exc)

        # Background preload: startup is never blocked, and the model finishes
        # loading (or fails softly) independent of request traffic.
        Thread(target=_warm_ollama, name="ollama-warmup", daemon=True).start()
    yield


def _split_origins(value: str) -> list[str]:
    if value.strip() == "*":
        return ["*"]
    return [o.strip() for o in value.split(",") if o.strip()]


app = create_app()
