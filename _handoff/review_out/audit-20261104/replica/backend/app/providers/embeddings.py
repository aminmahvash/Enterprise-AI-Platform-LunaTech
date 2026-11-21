"""Embedding provider interface and factory.

Embeddings are decoupled from the chat model provider so RAG can run against a
local or API-based embedding model independently.

Selectable providers:
    local                -> BGE-M3 via sentence-transformers (default, no API)
    openai               -> OpenAI-compatible /embeddings endpoint (fallback)
    sentence_transformers-> legacy local sentence-transformers (paraphrase model)
"""

from abc import ABC, abstractmethod
from functools import lru_cache

from app.core.config import Settings, get_settings
from app.providers.openai import OpenAIProvider


class EmbeddingProvider(ABC):
    name: str

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.embed_texts(texts)

    def embed_query(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]

    def info(self) -> dict:
        """Health/diagnostic summary (provider + resolved model where known)."""
        return {"provider": self.name}


class LocalEmbeddingProvider(EmbeddingProvider):
    """BGE-M3 local embedding (sentence-transformers), fully on-premise."""

    name = "local"

    def __init__(self, settings: Settings | None = None) -> None:
        from app.providers.sentence_transformer import LocalEmbeddingProvider as _Impl

        self._impl = _Impl(settings)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return self._impl.embed_texts(texts)

    def info(self) -> dict:
        return self._impl.info()


class OpenAIEmbeddingProvider(EmbeddingProvider):
    name = "openai"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._impl = OpenAIProvider(settings)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        # Log a clear warning whenever an external embedding API is used.
        import logging

        logging.getLogger(__name__).warning(
            "[EMBEDDING] Provider: openai | Model: %s | WARNING: external embedding API is being used.",
            self._settings.openai_embedding_model,
        )
        return self._impl.embed(texts)

    def info(self) -> dict:
        return {
            "provider": self.name,
            "model": self._settings.openai_embedding_model or "",
            "path": "",
            "device": "cloud",
            "dimension": None,
            "status": "ok",
        }


class SentenceTransformerEmbedding(EmbeddingProvider):
    """Legacy local sentence-transformers (paraphrase) embeddings."""

    name = "sentence_transformers"

    def __init__(self, settings: Settings | None = None) -> None:
        from app.providers.sentence_transformer import SentenceTransformerEmbedding as _Impl

        self._impl = _Impl(settings)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return self._impl.embed_texts(texts)

    def info(self) -> dict:
        return self._impl.info()


_EMBEDDING_PROVIDERS = {
    "local": LocalEmbeddingProvider,
    "openai": OpenAIEmbeddingProvider,
    "sentence_transformers": SentenceTransformerEmbedding,
}


class EmbeddingProviderFactory:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def create(self, name: str | None = None) -> EmbeddingProvider:
        provider_name = (name or self._settings.embedding_provider).strip().lower()
        cls = _EMBEDDING_PROVIDERS.get(provider_name)
        if cls is None:
            raise ValueError(f"Unknown embedding provider: {provider_name!r}")
        return cls(self._settings)


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    """One process-wide embedding provider/model instance.

    BGE-M3 itself remains unchanged; this only prevents request/status paths
    from repeatedly wrapping and reinitializing the same cached model.
    """
    return EmbeddingProviderFactory(get_settings()).create()
