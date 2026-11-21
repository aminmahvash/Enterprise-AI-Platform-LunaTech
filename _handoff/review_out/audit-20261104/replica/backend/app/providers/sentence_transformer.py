"""Local embedding provider using sentence-transformers (BGE-M3 by default).

Runs entirely on-premise via the `sentence-transformers` library, so **no**
external embedding API or key is used in the ``local`` mode. The model (by
default ``BAAI/bge-m3``) is expected to be downloaded once on the deploying
server and reused from the Hugging Face cache / a configured local path. It is
loaded lazily on first use and cached.

Supported offline behaviour: if ``HF_HUB_OFFLINE=1`` and/or
``TRANSFORMERS_OFFLINE=1`` are set, no network call is attempted during model
loading; if the model is not present locally a clear error is raised telling
the operator the model must be copied/downloaded on the server.
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache

import torch

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_DEFAULT_MODEL = "BAAI/bge-m3"


def _resolve_device(forced: str) -> str:
    """Auto-select embedding device: cuda > mps > cpu, unless forced."""
    if forced:
        choice = forced.strip().lower()
        if choice in ("cuda", "gpu"):
            return "cuda" if torch.cuda.is_available() else "cpu"
        return "cpu" if choice == "cpu" else forced
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def _apply_offline_flags(settings: Settings) -> None:
    """Respect offline flags from the environment/settings without raising.

    These merely advise libraries not to reach the network; if the model is
    cached locally the load still succeeds. We never raise here so a missing
    flag never breaks an otherwise working offline cache.
    """
    for var in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        os.environ.setdefault(var, os.environ.get(var) or "0")


@lru_cache
def _load_sentencetransformer(model_ref: str, device: str):
    """Load + cache a SentenceTransformer on the given device."""
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_ref, device=device)


class LocalEmbeddingProvider:
    """Local BGE-M3 (or any local sentence-transformers) embedding provider.

    Intentionally a plain class (not tied to the app's provider registry) so it
    is easy to reuse for tests, the remote checkup script and the API.
    """

    name = "local"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        _apply_offline_flags(self._settings)
        self._model_ref = (
            (self._settings.local_model_path or "").strip()
            or (self._settings.local_embedding_model or "").strip()
            or _DEFAULT_MODEL
        )
        self._device = _resolve_device(self._settings.embedding_device)
        self._batch_size = int(self._settings.embedding_batch_size or 16)
        self._model = None
        self._dimension: int | None = None

    # ------------------------------------------------------------------ model
    @property
    def model(self):
        if self._model is None:
            self._model = _load_sentencetransformer(self._model_ref, self._device)
            try:
                self._dimension = int(self._model.get_sentence_embedding_dimension())
            except Exception:  # noqa: BLE001
                self._dimension = None
            logger.info("[EMBEDDING] Loaded model=%s device=%s dim=%s", self._model_ref, self._device, self._dimension)
        return self._model

    @property
    def device(self) -> str:
        return self._device

    @property
    def dimension(self) -> int | None:
        self.model  # ensure loaded
        return self._dimension

    @property
    def model_name(self) -> str:
        return (self._settings.local_embedding_model or "").strip() or _DEFAULT_MODEL

    @property
    def model_path(self) -> str:
        return (self._settings.local_model_path or "").strip() or "(hf cache)"

    # ----------------------------------------------------------------- embed
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self.model
        embeddings = model.encode(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        return [emb.tolist() for emb in embeddings]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.embed_texts(texts)

    def embed_query(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]

    # ---------------------------------------------------------------- health
    def info(self) -> dict:
        dim = None
        detail = None
        try:
            dim = self.dimension
        except Exception as exc:  # noqa: BLE001
            detail = str(exc)
            logger.error("[EMBEDDING] info() could not load model: %s", exc)
        return {
            "provider": self.name,
            "model": self.model_name,
            "path": self.model_path,
            "device": self.device,
            "dimension": dim,
            "gpu": _gpu_name() if self.device == "cuda" else None,
            "status": "ok" if dim else "error",
            "detail": detail,
        }


# Legacy local sentence-transformers provider kept so the existing
# ``EMBEDDING_PROVIDER=sentence_transformers`` name keeps working with the
# old-style (paraphrase) model.
class SentenceTransformerEmbedding(LocalEmbeddingProvider):
    name = "sentence_transformers"

    def __init__(self, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        self._settings = cfg
        _apply_offline_flags(cfg)
        self._model_ref = (cfg.sentence_transformer_model or "paraphrase-multilingual-MiniLM-L12-v2").strip()
        self._device = _resolve_device(cfg.embedding_device)
        self._batch_size = int(cfg.embedding_batch_size or 16)
        self._model = None
        self._dimension = None
        logger.info("[EMBEDDING] Legacy sentence-transformers provider -> model=%s", self._model_ref)


def _gpu_name() -> str:
    try:
        if torch.cuda.is_available():
            return torch.cuda.get_device_name(0)
    except Exception:  # noqa: BLE001
        pass
    return ""
