"""Startup service audit.

Logs the reachability/health of each external or heavy service (Ollama,
Chroma, cloud API config) WITHOUT letting any single failure crash startup.
Each probe swallows its own errors.
"""

import logging
import time

import httpx

from app.core.config import get_settings
from app.rag.chroma_store import ChromaVectorStore

logger = logging.getLogger(__name__)


def _ollama_status(settings) -> dict:
    url = f"{settings.ollama_base_url.rstrip('/')}/api/tags"
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(url)
            names = set()
            if resp.status_code == 200:
                for m in resp.json().get("models", []):
                    n = m.get("name") or ""
                    if n:
                        names.add(n)
                return {"status": "ok", "models": len(names)}
            return {"status": "error", "detail": f"HTTP {resp.status_code}"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "detail": str(exc)}


def _chroma_status(settings) -> dict:
    try:
        store = ChromaVectorStore()
        count = store.count()
        return {"status": "ok", "count": count}
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "detail": str(exc)}


def _cloud_status(settings) -> dict:
    if not settings.openai_api_key:
        return {"status": "unconfigured", "detail": "OPENAI_API_KEY missing"}
    if not settings.openai_base_url:
        return {"status": "unconfigured", "detail": "OPENAI_BASE_URL missing"}
    return {"status": "ok", "base_url": settings.openai_base_url}


_EMBEDDING_ERROR_KEYS = ("keras", "tensorflow", "transformers", "is not yet supported")


def _embedding_status(settings) -> dict:
    try:
        from app.providers.embeddings import get_embedding_provider

        provider = get_embedding_provider()
        info = provider.info()  # loads model for local providers
        start = time.perf_counter()
        provider.embed_texts(["متن تست"])
        ms = int((time.perf_counter() - start) * 1000)
        dim = info.get("dimension")
        model = info.get("model") or ""
        logger.info(
            "[EMBEDDING] Provider: %s | Model: %s | Device: %s | Dimension: %s | Embedding time: %sms | Status: OK",
            info.get("provider"), model or "(?)", info.get("device") or "-", dim or "-", ms,
        )
        result = dict(info)
        result.update({"status": "ok", "latency_ms": ms})
        if info.get("device") == "cuda":
            logger.info("[EMBEDDING] GPU: %s", info.get("gpu"))
        return result
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        hint = ""
        low = msg.lower()
        if any(k in low for k in _EMBEDDING_ERROR_KEYS):
            hint = " (امکان ناسازگاری نسخه: pip install tf-keras)"
        model = getattr(settings, "local_embedding_model", "") or "BAAI/bge-m3"
        logger.error(
            "[EMBEDDING] ERROR | Provider: %s | Model: %s | Detail: %s",
            settings.embedding_provider, model, msg,
        )
        if settings.embedding_provider.strip().lower() == "local":
            logger.error(
                "[EMBEDDING] Model %s was not found locally. Please copy/download the model on the Remote Server.",
                model,
            )
        return {"status": "error", "detail": msg, "hint": hint, "model": model}


def _sql_status(settings) -> dict:
    """Read-only SQL connectivity probe. No secrets, never raises."""
    if not settings.sql_host:
        return {"status": "unconfigured", "detail": "SQL_HOST missing"}
    try:
        from app.sql.client import SqlClient

        return SqlClient(settings).ping()
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "detail": str(exc)}


def audit_services() -> dict:
    """Return + log the status of each service. Never raises."""
    settings = get_settings()
    audit = {
        "ollama": _ollama_status(settings),
        "chroma": _chroma_status(settings),
        "cloud_api": _cloud_status(settings),
        "embedding": _embedding_status(settings),
        "sql_server": _sql_status(settings),
    }
    for name, info in audit.items():
        st = info.get("status")
        if st == "ok":
            logger.info("Service %s: OK (%s)", name, _summary(info))
        elif st == "unconfigured":
            logger.warning("Service %s: %s", name, info.get("detail"))
        else:
            logger.error("Service %s: %s %s", name, info.get("detail"), info.get("hint", ""))
    return audit


def _summary(info: dict) -> str:
    items = [f"{k}={v}" for k, v in info.items() if k != "status"]
    return ", ".join(items)
