"""Local LLM (Ollama) status endpoints.

Provides a dynamic, non-hard-coded view of the models Ollama actually has
installed, plus a dedicated health probe. Kept independent of RAG/Chroma so
these endpoints keep working even when the vector store or embedding stack is
broken.
"""

import time

import httpx
from fastapi import APIRouter, Depends

from app.core.auth import Principal, get_authorized_principal
from app.core.config import get_settings
from app.services.model_registry import ModelRegistry

router = APIRouter(prefix="/llm", tags=["llm"])


@router.get("/models")
def list_llm_models(principal: Principal = Depends(get_authorized_principal)):
    """All selectable models with real Ollama availability + metadata.

    Reuses the model registry (which probes ``GET /api/tags``), so the list is
    always derived from the live server and never hard-coded. Returns
    ``name``, ``size``, ``modified_at``, ``available`` and ``provider`` per
    model.
    """
    registry = ModelRegistry(get_settings())
    models = registry.list()
    out = []
    for m in models:
        out.append({
            "name": m.get("id"),
            "provider": m.get("provider"),
            "available": m.get("available"),
            "size": m.get("size"),
            "modified_at": m.get("modified_at"),
            "display": m.get("display"),
            "reason": m.get("reason"),
        })
    return {"models": out, "count": len(out)}


@router.get("/health")
def llm_health(principal: Principal = Depends(get_authorized_principal)):
    """Live Ollama health: connectivity, model inventory and response time.

    If Ollama is unreachable, this returns ``ollama=unavailable`` plus a clear
    ``error`` string instead of raising, so the UI can distinguish a gateway
    problem from a model/config problem.
    """
    settings = get_settings()
    ollama_url = settings.ollama_base_url
    started = time.perf_counter()
    connected = False
    error = None
    installed: dict[str, dict] = {}
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(f"{ollama_url.rstrip('/')}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            for item in data.get("models", []):
                name = item.get("name") or item.get("model")
                if name:
                    installed[name.strip()] = item
            connected = True
    except Exception as exc:  # noqa: BLE001
        error = str(exc)

    latency_ms = int((time.perf_counter() - started) * 1000)
    default_model = settings.ollama_model
    installed_lower = {k.lower() for k in installed}
    return {
        "ollama": "connected" if connected else "unavailable",
        "ollama_url": ollama_url,
        "models_count": len(installed),
        "models": sorted(installed.keys()),
        "default_model": default_model,
        "default_model_available": default_model.strip().lower() in installed_lower,
        "response_time_ms": latency_ms,
        "error": error,
    }
