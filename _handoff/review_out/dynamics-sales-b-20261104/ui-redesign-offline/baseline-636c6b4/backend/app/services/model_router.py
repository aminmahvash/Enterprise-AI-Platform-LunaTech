"""Model router.

Chooses a provider + model for a request, or resolves an explicit user
override. This is a plain, framework-free decision layer entirely compatible
with the existing HybridRouter and ProviderFactory. A heavier orchestration
layer (e.g. LangGraph) can be introduced later for complex workflows without
rewriting the decisions defined here.

Routing rules (default 'auto'):
  - ordinary question / RAG      -> qwen2.5:14b (local)
  - image present                -> qwen2.5vl:7b (local vision)
  - dashboard / HTML request     -> MHKetbi/UIGEN-T1-Qwen-14 (local)
  - heavy analysis / many files  -> powerful cloud model
  - explicit 'local'             -> local (vision/dashboard-aware)
  - explicit 'cloud'             -> cloud (powerful for heavy, else fast)
  - explicit model id            -> always that model (user override wins)
"""

import re

from app.core.config import get_settings
from app.providers.base import ModelProvider
from app.providers.factory import ProviderFactory
from app.providers.model_catalog import ModelCatalog, TIER_POWERFUL
from app.services.model_registry import ModelRegistry

_HEAVY_PATTERN = re.compile(
    r"(مقایسه|تحلیل|خلاصه.*فایل|بررسی|دسته‌بند|گروه‌بند|پیش‌بینی|visual|dashboard|چند فایل|چندین|کامل)"
)

_DASHBOARD_PATTERN = re.compile(
    r"(داشبورد|dashboard|نمودار|chart|چارت|visual|تجسم|گراف|html|uigen|صفحه وب)",
    re.IGNORECASE,
)


class ModelRouter:
    def __init__(self, factory: ProviderFactory | None = None) -> None:
        self._factory = factory or ProviderFactory()
        self._defaults = get_settings()
        self._registry = ModelRegistry(self._defaults)

    def _fast_model(self, defaults: str) -> str:
        return self._defaults.openai_model or defaults

    def _powerful_cloud(self) -> str:
        """A powerful, non-local cloud model for heavy/analytics requests."""
        for m in ModelCatalog.list():
            if m["tier"] == TIER_POWERFUL and m["provider"] != "local":
                return m["id"]
        return self._fast_model("gpt-4o")

    def _local_spec(self, question: str, has_image: bool) -> str:
        """Local provider model, aware of vision and dashboard requests."""
        if has_image:
            return ModelCatalog.require("qwen2.5vl:7b").id
        if _DASHBOARD_PATTERN.search(question or ""):
            return ModelCatalog.require("MHKetbi/UIGEN-T1-Qwen-14:latest").id
        return ModelCatalog.require("qwen2.5:14b").id

    def auto_model(
        self,
        question: str,
        file_count: int = 0,
        has_image: bool = False,
    ) -> str:
        """Pick a model id for the 'auto' mode."""
        q = question or ""
        if has_image:
            return self._local_spec(q, True)
        if _DASHBOARD_PATTERN.search(q):
            return self._local_spec(q, False)
        if file_count >= 3 or _HEAVY_PATTERN.search(q):
            if getattr(self._defaults, "pilot_mode", False):
                return self._local_spec(q, False)
            return self._powerful_cloud()
        return "qwen2.5:14b"

    def resolve(
        self,
        question: str,
        provider_mode: str = "auto",
        model_override: str | None = None,
        file_count: int = 0,
        has_image: bool = False,
    ) -> ModelProvider:
        """Build the concrete provider for the request.

        Explicit model id wins. Otherwise resolve by provider_mode then auto.
        """
        if provider_mode == 'gemini':
            raise ValueError('Gemini فقط در مسیر صریح چت آزاد مجاز است.')
        if model_override:
            if provider_mode == 'local' and getattr(self._defaults, 'pilot_dynamic_local_models', False):
                if not self._registry.is_installed(model_override):
                    raise ValueError('مدل انتخاب‌شده در سرویس متصل موجود نیست.')
                return self._factory.create('local', model=model_override)
            spec = ModelCatalog.get(model_override)
            if spec is None:
                # Not in the static catalog. Accept it if Ollama actually has it
                # installed; otherwise it is a genuine configuration error. The
                # installed-model cache is short-TTL, so this only probes Ollama
                # once per cache window for an explicit, non-catalog override.
                if self._registry.is_installed(model_override):
                    return self._factory.create("local", model=model_override)
                raise ValueError(f"provider/model تنظیم نشده است: {model_override}")
        else:
            mode = (provider_mode or "auto").strip().lower()
            q = question or ""
            if mode == "local":
                spec = ModelCatalog.require(self._local_spec(q, has_image))
            elif mode == "cloud":
                if has_image or _DASHBOARD_PATTERN.search(q) or file_count >= 3 or _HEAVY_PATTERN.search(q):
                    spec = ModelCatalog.require(self._powerful_cloud())
                else:
                    spec = ModelCatalog.require(self._fast_model("gpt-5-nano"))
            else:
                auto_id = self.auto_model(q, file_count=file_count, has_image=has_image)
                spec = ModelCatalog.require(auto_id)

        if spec.provider == "local":
            provider = self._factory.create("local", model=spec.id)
            # Ensure the resolved local model (vision / dashboard / text) is the
            # one actually used, not just the .env default.
            if hasattr(provider, "_with_model") and getattr(provider, "model", None) != spec.id:
                return provider._with_model(spec.id)
            return provider

        if getattr(self._defaults, "pilot_mode", False) and spec.provider != "local":
            raise ValueError(f"Provider '{spec.provider}' is forbidden in pilot mode.")

        provider = self._factory.create(spec.provider)
        if hasattr(provider, "_with_model"):
            return provider._with_model(spec.id)
        return provider
