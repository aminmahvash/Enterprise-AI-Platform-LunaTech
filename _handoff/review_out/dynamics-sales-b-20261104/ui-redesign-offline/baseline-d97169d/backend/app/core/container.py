"""Dependency container.

Wires all services together and exposes small factory callables used to
build RAG pipelines / analytics engines on demand (so provider selection
via the hybrid router happens per request).

Design rule: constructing the container must NOT touch Chroma, RAG or the
embedding stack. Those are built lazily only when a request actually needs
them (file indexing / RAG chat). This keeps ``GET /api/chat/models``,
``GET /api/files`` and ``POST /api/files/upload`` working even when Chroma,
Ollama or the embedding model is broken.
"""

import logging
from functools import lru_cache

from app.core.config import get_settings
from app.parsers.factory import ParserFactory
from app.rag.pipeline import RAGPipeline
from app.rag.vectorstore_factory import get_vector_store
from app.services.chat_service import ChatService
from app.services.file_repository import FileRepository
from app.services.file_service import FileService
from app.services.hybrid_router import HybridRouter, TaskCategory
from app.services.model_registry import ModelRegistry
from app.analytics.pandas_engine import PandasAnalyticsEngine
from app.providers.embeddings import get_embedding_provider

logger = logging.getLogger(__name__)


def build_rag_pipeline(
    router: HybridRouter,
    provider_mode: str = "auto",
    model_override: str | None = None,
    question: str | None = None,
    file_count: int = 0,
):
    vector_store = get_vector_store()  # lazy & guarded; never raises
    embedding_provider = get_embedding_provider()
    model_provider = router.get_selected_provider(
        provider_mode,
        TaskCategory.DEFAULT,
        model_override=model_override,
        question=question,
        file_count=file_count,
    )
    return RAGPipeline(vector_store, embedding_provider, model_provider)


def build_ingest_pipeline():
    """RAG pipeline used ONLY for indexing (no chat model required).

    Ingestion needs a vector store + embeddings; it never calls the LLM. By
    building a provider object here (instead of routing through the chat model
    selector) indexing no longer depends on whether a chat model is installed
    or on Ollama being reachable -- it only depends on the embedding/vector
    backend, which is guarded lazily.
    """
    from app.providers.factory import ProviderFactory

    vector_store = get_vector_store()  # lazy & guarded; never raises
    embedding_provider = get_embedding_provider()
    model_provider = ProviderFactory().create("local")  # unused during ingest
    return RAGPipeline(vector_store, embedding_provider, model_provider)


def build_analytics_engine(
    router: HybridRouter,
    provider_mode: str = "auto",
    model_override: str | None = None,
    question: str | None = None,
    file_count: int = 0,
):
    model_provider = router.get_selected_provider(
        provider_mode,
        TaskCategory.DEFAULT,
        model_override=model_override,
        question=question,
        file_count=file_count,
    )
    return PandasAnalyticsEngine(model_provider)


class Container:
    def __init__(self) -> None:
        settings = get_settings()
        self.settings = settings
        self.router = HybridRouter()
        self.parser_factory = ParserFactory()
        self.file_repository = FileRepository(f"{settings.data_dir}/files.json")
        # FileService receives a *factory* (not a RAG pipeline instance) so the
        # Chroma / embedding stack is only initialized when a file is indexed.
        self.file_service = FileService(
            self.file_repository,
            self.parser_factory,
            build_ingest_pipeline,
            settings,
        )
        self.chat_service = ChatService(
            self.file_service,
            self.file_repository,
            self.router,
            build_rag_pipeline,
            build_analytics_engine,
        )
        self.model_registry = ModelRegistry(settings)


@lru_cache
def get_container() -> Container:
    return Container()
