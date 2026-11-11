"""Factory to build concrete model/embedding providers from configuration.

The factory centralizes provider instantiation so the rest of the app
never depends on a specific provider class.
"""

from __future__ import annotations

import inspect
from functools import lru_cache
from typing import Any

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
    "custom": OpenAIProvider,
    "sentence_transformers": SentenceTransformerEmbedding,
}


class ProviderFactory:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def create(
        self,
        provider_name: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        **kwargs: Any,
    ) -> ModelProvider:
        from app.core.provider_policy import enforce_factory_provider_policy

        name = (provider_name or self._settings.default_provider).strip().lower()
        has_override = bool(api_key or base_url or kwargs.get("is_connection"))
        enforce_factory_provider_policy(name, self._settings, allow_connection=has_override)

        cls = _PROVIDERS.get(name)
        if cls is None:
            raise ValueError(f"Unknown AI provider: {name!r}. Available: {list(_PROVIDERS)}")
        if name == "custom" and kwargs.get("env_extra"):
            from app.providers.extra_openai import ExtraOpenAIProvider, extra_profiles
            if not any((item["model"], item["base_url"], item["api_key"]) == (model, base_url, api_key)
                       for item in extra_profiles()):
                raise ValueError("Environment provider profile changed")
            cls = ExtraOpenAIProvider

        init_kwargs: dict[str, Any] = {}
        if model is not None and _accepts_model_arg(cls):
            init_kwargs["model"] = model
        if api_key is not None:
            init_kwargs["api_key"] = api_key
        if base_url is not None:
            init_kwargs["base_url"] = base_url
        if name == "custom":
            init_kwargs["provider_name"] = "custom"

        return cls(self._settings, **init_kwargs)

    def create_from_profile(self, profile: dict[str, Any]) -> ModelProvider:
        """Instantiate a provider from a decrypted connection profile snapshot."""
        prov = (profile.get("provider") or "local").strip().lower()
        model = profile.get("model")
        api_key = profile.get("api_key")
        base_url = profile.get("base_url")
        return self.create(
            prov,
            model=model,
            api_key=api_key,
            base_url=base_url,
            is_connection=True,
            env_extra=profile.get("env_extra") is True,
        )

    def supported_providers(self) -> list[str]:
        return list(_PROVIDERS)


@lru_cache
def get_provider_factory() -> ProviderFactory:
    return ProviderFactory()
