"""Hybrid AI routing.

Decides which provider handles a given request based on configuration
(and, in the future, smart routing rules). This is the extension point
where intelligent routing between local and cloud models will be added
without touching callers.

Task categories:
  - "sensitive":  data that must not leave the network -> local provider
  - "complex":    tasks that benefit from a stronger cloud model
  - "default":    the configured default provider
"""

from enum import Enum
from functools import lru_cache

from app.core.config import Settings, get_settings
from app.providers.base import ModelProvider
from app.providers.factory import ProviderFactory
from app.providers.model_catalog import ModelCatalog
from app.services.model_registry import ModelRegistry
from app.services.model_router import ModelRouter


class TaskCategory(str, Enum):
    SENSITIVE = "sensitive"
    COMPLEX = "complex"
    DEFAULT = "default"


class HybridRouter:
    def __init__(self, settings: Settings | None = None, factory: ProviderFactory | None = None) -> None:
        self._settings = settings or get_settings()
        self._factory = factory or ProviderFactory(self._settings)
        self._router = ModelRouter(self._factory)
        self._registry = ModelRegistry(self._settings)

    def get_provider(self, category: TaskCategory = TaskCategory.DEFAULT) -> ModelProvider:
        mapped_name = {
            TaskCategory.SENSITIVE: self._settings.sensitive_data_provider,
            TaskCategory.COMPLEX: self._settings.complex_task_provider,
            TaskCategory.DEFAULT: self._settings.default_provider,
        }.get(category, "")

        if mapped_name and mapped_name.strip():
            return self._factory.create(mapped_name)
        return self._factory.create(self._settings.default_provider)

    def get_selected_provider(
        self,
        mode: str = "auto",
        category: TaskCategory = TaskCategory.DEFAULT,
        model_override: str | None = None,
        question: str | None = None,
        file_count: int = 0,
        has_image: bool = False,
    ) -> ModelProvider:
        """Resolve an explicit UI choice without exposing credentials to UI.

        No per-request Ollama discovery happens here (that would block the
        start of generation). A selected catalog model such as qwen2.5:14b is
        passed straight to its provider; if Ollama does not have it, Ollama
        returns a per-model error at generation time that is surfaced cleanly.
        """
        mode = (mode or "auto").strip().lower()
        if mode == 'gemini':
            raise ValueError('Gemini فقط در مسیر صریح چت آزاد مجاز است؛ retrieval/SQL فعال نیست.')
        from app.core.provider_policy import validate_provider_request
        validate_provider_request(mode, model_override, self._settings)
        if model_override:
            expected_provider = ('local' if mode == 'local' and getattr(self._settings, 'pilot_dynamic_local_models', False)
                                 and self._registry.is_installed(model_override)
                                 else self._registry.resolve_provider(model_override))
            if expected_provider is None:
                raise ValueError(f"provider/model تنظیم نشده است: {model_override}")
            if mode == "cloud" and expected_provider != "openai":
                raise ValueError(f"مدل «{model_override}» ابری نیست.")
            if mode == "local" and expected_provider != "local":
                raise ValueError(f"مدل «{model_override}» محلی Ollama نیست.")
        if mode == "cloud" and not self._settings.openai_api_key:
            raise ValueError("Provider ابری تنظیم نشده است. OPENAI_API_KEY را در .env ریشه پروژه قرار دهید.")
        # No fallback: the selected provider/model is authoritative.
        return self._router.resolve(
            question or "",
            provider_mode=mode,
            model_override=model_override,
            file_count=file_count,
            has_image=has_image,
        )

    def list_supported_providers(self) -> list[str]:
        return self._factory.supported_providers()

    def list_models(self) -> list[dict]:
        return ModelCatalog.list()


@lru_cache
def get_hybrid_router() -> HybridRouter:
    return HybridRouter()
