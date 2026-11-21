"""Independent model registry.

Single source of truth for the full list of selectable models (Local + Cloud).
It deliberately has NO dependency on Chroma, RAG or the analytics stack, so
``GET /api/chat/models`` keeps working even when those services are broken.

  - Local models are registered in MODEL_CATALOG and checked against the
    models Ollama actually has installed (``/api/tags``). If Ollama is off or a
    model is missing, only that model is flagged ``available=False``.
  - Cloud models come from the static Model Catalog and only depend on the
    presence of the OpenAI-compatible API key/base. They share one base URL and
    one API key; they differ only by ``id`` (the model identifier sent to the
    API).

A failure in any one service marks the affected models unavailable but never
raises -- the registry always returns a complete, safe list.
The configured native Gemini entry is displayed disabled: registration does
not grant application-data egress or confirm successful inference.
"""

import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import get_settings
from app.providers.model_catalog import ModelCatalog
from app.providers.base import ModelServiceError

logger = logging.getLogger(__name__)

# Discovery timeout: long enough to be useful, short enough never to block the
# API meaningfully. A refused connection returns almost immediately anyway.
# Synchronous API handlers run this bounded probe in their worker thread.
OLLAMA_TAGS_TIMEOUT = 3.0
# Cache installed models so the model-list endpoint / chat do not hammer
# /api/tags. Discovery is only refreshed when the cache expires.
_INSTALLED_CACHE_TTL = 60.0
# Discovery progress guard so a slow /api/tags never stalls the UI selector.
_DISCOVERY_LOCK = threading.Lock()


@dataclass
class RegistryModel:
    id: str
    provider: str                 # "local" | "openai" | "gemini"
    display: str
    capabilities: list[str]
    available: bool
    tier: str = ""
    reason: str = ""
    # input/output price per 1M tokens (display + rough cost estimate).
    input_price: float = 0.0
    output_price: float = 0.0
    # Ollama-reported model metadata (only meaningful for local models).
    size: int | None = None       # bytes, from /api/tags
    modified_at: str = ""         # ISO timestamp, from /api/tags


class ModelRegistry:
    """Serves the discoverable model list without touching RAG/Chroma."""

    def __init__(self, settings=None) -> None:
        self._settings = settings or get_settings()

    # -- helpers -------------------------------------------------------------
    def installed_models(self, *, refresh=False) -> dict[str, dict]:
        """Installed model names from Ollama, with a short cache/ TTL."""
        key = self._settings.ollama_base_url.rstrip('/')
        with _DISCOVERY_LOCK:
            cached = _INSTALLED_CACHE.get(key)
        now = time.monotonic()
        ttl = 3.0 if cached is not None and cached[2] is not None else _INSTALLED_CACHE_TTL
        if not refresh and cached is not None and now - cached[0] < ttl:
            if cached[2] is not None:
                raise ModelServiceError(*cached[2])
            return dict(cached[1])
        try:
            url = f"{self._settings.ollama_base_url.rstrip('/')}/api/tags"
            with httpx.Client(timeout=OLLAMA_TAGS_TIMEOUT) as client:
                resp = client.get(url)
                resp.raise_for_status()
                data = resp.json()
            models: dict[str, dict] = {}
            for item in data.get("models", []):
                # Ollama versions expose either/both fields. Keep the exact
                # reported model name as the routing identifier; no guessed
                # aliases can accidentally mark a different tag available.
                for value in (item.get("name"), item.get("model")):
                    if isinstance(value, str) and value.strip():
                        models[value.strip().lower()] = item
            with _DISCOVERY_LOCK:
                _INSTALLED_CACHE[key] = (time.monotonic(), models, None)
            return dict(models)
        except Exception as exc:
            timed_out = isinstance(exc, httpx.TimeoutException)
            error = ('MODEL_DISCOVERY_TIMEOUT', 'مهلت دریافت فهرست مدل‌ها تمام شد.', 504) if timed_out else (
                'MODEL_SERVICE_UNAVAILABLE', 'دریافت فهرست مدل‌ها ممکن نیست؛ اتصال سرویس مدل را بررسی کنید.', 503)
            with _DISCOVERY_LOCK:
                _INSTALLED_CACHE[key] = (time.monotonic(), {}, error)
            logger.warning('Ollama discovery failed type=%s', type(exc).__name__)
            raise ModelServiceError(*error) from None

    def _ollama_installed(self):
        """Compatibility helper for availability display, never execution policy."""
        try:
            return self.installed_models()
        except ModelServiceError:
            return {}

    def model_capabilities(self,name):
        """Read installed model metadata only; never load/download a model."""
        try:
            with httpx.Client(timeout=OLLAMA_TAGS_TIMEOUT) as client:
                response=client.post(self._settings.ollama_base_url.rstrip('/')+'/api/show',json={'model':name})
                response.raise_for_status()
                caps=response.json().get('capabilities')
            return caps if isinstance(caps,list) and all(isinstance(c,str) for c in caps) else []
        except Exception:
            raise ModelServiceError('MODEL_METADATA_UNAVAILABLE','قابلیت تولید متن مدل محلی تأیید نشد.',503) from None

    def _cloud_status(self) -> tuple[bool, str]:
        if not getattr(self._settings, "openai_api_key", ""):
            return False, "کلید API ابری (OPENAI_API_KEY) تنظیم نشده است."
        if not getattr(self._settings, "openai_base_url", ""):
            return False, "پایگاه API ابری (OPENAI_BASE_URL) تنظیم نشده است."
        return True, ""

    def resolve(self, model_id: str) -> RegistryModel:
        spec = ModelCatalog.require(model_id)
        return self._build_model(spec)

    def _build_model(self, spec: Any) -> RegistryModel:
        size: int | None = None
        modified_at = ""
        if spec.provider == "local":
            item = self._ollama_installed().get(spec.id.strip().lower())
            available = item is not None
            reason = "" if available else "مدل روی Ollama نصب نیست یا Ollama خاموش است."
            if item:
                size = item.get("size")
                modified_at = item.get("modified_at") or ""
        elif spec.provider == "openai":
            available, reason = self._cloud_status()
        else:
            available, reason = False, f"ارائه‌دهنده نامشخص: {spec.provider}"
        return RegistryModel(
            id=str(item.get('name') or item.get('model') or spec.id) if spec.provider == 'local' and item else spec.id,
            provider=spec.provider,
            display=spec.display,
            capabilities=spec.capability(),
            available=available,
            tier=spec.tier,
            reason=reason,
            input_price=spec.input_price,
            output_price=spec.output_price,
            size=size,
            modified_at=modified_at,
        )

    def list(self) -> list[dict]:
        registry: list[RegistryModel] = []
        for spec in ModelCatalog.list_specs():
            registry.append(self._build_model(spec))
        # Native Gemini is distinct from the historical OpenAI-compatible
        # Gemini entries. Display configuration without granting app egress.
        configured = getattr(self._settings, 'gemini_model', '')
        if isinstance(configured, str):
            model = configured.removeprefix('models/')
            key = getattr(self._settings, 'gemini_api_key', '')
            if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', model) and not (key and key in model):
                registry.append(RegistryModel(
                    id=model, provider='gemini', display=f'{model} — Gemini مستقیم (آزمایشی)',
                    capabilities=['text'], available=False, tier='experimental',
                    reason='اتصال مستقیم Gemini برای چت برنامه و ارسال دادهٔ CRM فعال نشده است.',
                ))
        # Expose any installed Ollama models which are not yet in the static
        # catalog. They remain local/Ollama models and are selectable by their
        # exact API name, while catalog entries retain their richer capability
        # metadata.
        known = {model.id.lower() for model in registry}
        for name, item in self._ollama_installed().items():
            if name not in known:
                registry.append(RegistryModel(
                    id=str(item.get('name') or item.get('model') or name),
                    provider="local",
                    display=str(item.get('name') or item.get('model') or name),
                    capabilities=list(item.get("capabilities") or []),
                    available=True,
                    tier="local",
                    size=item.get("size"),
                    modified_at=item.get("modified_at") or "",
                ))
        return [_to_dict(m) for m in registry]

    def is_local_model_available(self, model_id: str) -> bool:
        spec = ModelCatalog.get(model_id)
        if not spec or spec.provider != "local":
            return True  # not a local model; availability handled by the provider
        return model_id.strip().lower() in self.installed_models()

    def is_installed(self, model_id: str) -> bool:
        """True when Ollama actually has this model installed (dynamic)."""
        return model_id.strip().lower() in self.installed_models()

    def resolve_provider(self, model_id: str) -> str | None:
        """Transport provider for a model id.

        Static catalog entries win; otherwise an id installed on Ollama
        resolves to ``local``. Returns ``None`` when the model is unknown, so
        callers can surface a clear ``provider/model not set`` error instead of
        rejecting a valid, dynamically-discovered local model.
        """
        spec = ModelCatalog.get(model_id)
        if spec is not None:
            return spec.provider
        if self.is_installed(model_id):
            return "local"
        return None


# module-level tiny cache
_INSTALLED_CACHE: dict[str, Any] = {}


def _to_dict(m: RegistryModel) -> dict:
    caps = m.capabilities
    return {
        "id": m.id,
        "provider": m.provider,
        "display": m.display,
        "tier": m.tier,
        "capabilities": caps,
        "reasoning": "reasoning" in caps,
        "vision": "vision" in caps,
        "dashboard": "dashboard" in caps,
        "available": m.available,
        "reason": m.reason,
        "input_price": m.input_price,
        "output_price": m.output_price,
        "size": m.size,
        "modified_at": m.modified_at,
    }
