"""Factory to build concrete model/embedding providers from configuration.

The factory centralizes provider instantiation so the rest of the app
never depends on a specific provider class.
"""

import inspect
from functools import lru_cache

from app.core.config import Settings, get_settings
from app.providers.anthropic import AnthropicProvider
from app.providers.base import ModelProvider
from app.providers.gemini import GeminiProvider
from app.providers.ollama import OllamaProvider
from app.providers.openai import OpenAIProvider
from app.providers.sentence_transformer import SentenceTransformerEmbedding


def _accepts_model_arg(cls: type) -> bool:
    """Whether a provider class constructor takes a `model` keyword arg."""
    try:
        sig = inspect.signature(cls.__init__)
    except (TypeError, ValueError):
        return False
    return "model" in sig.parameters


_PROVIDERS: dict[str, type[ModelProvider]] = {
    "local": OllamaProvider,
    "openai": OpenAIProvider,
    "gemini": GeminiProvider,
    "anthropic": AnthropicProvider,
    "sentence_transformers" : SentenceTransformerEmbedding,

}


class ProviderFactory:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def create(self, provider_name: str | None = None, model: str | None = None) -> ModelProvider:
        from app.core.provider_policy import enforce_factory_provider_policy

        name = (provider_name or self._settings.default_provider).strip().lower()
        enforce_factory_provider_policy(name, self._settings)
        cls = _PROVIDERS.get(name)
        if cls is None:
            raise ValueError(f"Unknown AI provider: {name!r}. Available: {list(_PROVIDERS)}")
        if model is not None and _accepts_model_arg(cls):
            return cls(self._settings, model=model)
        return cls(self._settings)

    def supported_providers(self) -> list[str]:
        return list(_PROVIDERS)


@lru_cache
def get_provider_factory() -> ProviderFactory:
    return ProviderFactory()