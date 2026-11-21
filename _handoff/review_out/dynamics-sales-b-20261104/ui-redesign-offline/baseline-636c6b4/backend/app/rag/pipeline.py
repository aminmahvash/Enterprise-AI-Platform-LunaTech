"""RAG pipeline.

Runs the full document pipeline and handles retrieval + answer generation.
Deliberately decoupled from both the model provider and the vector store:
it receives the concrete implementations as collaborators.

Upload -> Extract -> Clean -> Chunk -> Embedding -> VectorStore
Retrieval -> LLM -> Answer
"""

from dataclasses import dataclass, field

from app.providers.base import ModelProvider
from app.providers.embeddings import EmbeddingProvider
from app.rag.clean import clean_text
from app.services.answer_style import system_prompt
from app.rag.chunker import Chunker
from app.rag.vectorstore import VectorStore

# Cosine distance in Chroma: 0 = identical, 2 = maximally dissimilar.
# Chunks scoring above this are treated as not relevant to the query.
# Kept lenient to avoid false "no relevant section" responses.
RELEVANCE_DISTANCE_THRESHOLD = 1.4


@dataclass
class RagContext:
    """Carries a RAG answer plus the retrieved sources."""

    answer: str
    sources: list[dict] = field(default_factory=list)
    retrieved_count: int = 0
    scores: list[float] = field(default_factory=list)
    used_threshold: bool = False
    answer_usage: dict | None = None
    provider: str = ""


class RAGPipeline:
    def __init__(
        self,
        vector_store: VectorStore,
        embedding_provider: EmbeddingProvider,
        model_provider: ModelProvider,
        chunker: Chunker | None = None,
    ) -> None:
        self._store = vector_store
        self._embeddings = embedding_provider
        self._model = model_provider
        self._chunker = chunker or Chunker()

    def ingest_text(
        self,
        text: str,
        file_id: str,
        filename: str,
        file_kind: str,
        pages: list[str] | None = None,
    ) -> int:
        if pages:
            n = 0
            for idx, page_text in enumerate(pages, start=1):
                n += self._ingest_segment(page_text, file_id, filename, file_kind, page=idx)
            return n
        return self._ingest_segment(text, file_id, filename, file_kind, page=None)

    def _ingest_segment(
        self,
        text: str,
        file_id: str,
        filename: str,
        file_kind: str,
        page: int | None,
    ) -> int:
        cleaned = clean_text(text)
        chunk_meta = {"file_id": file_id, "filename": filename, "kind": file_kind}
        if page is not None:
            chunk_meta["page"] = page
        chunks = self._chunker.chunk(cleaned, metadata=chunk_meta)
        if not chunks:
            return 0
        texts = [c.text for c in chunks]
        embeddings = self._embeddings.embed_documents(texts)
        ids = [f"{file_id}::p{page}::{c.index}" for c in chunks] if page else [f"{file_id}::{c.index}" for c in chunks]
        metadatas = [{**c.metadata, "chunk_index": c.index} for c in chunks]
        self._store.add_documents(ids, texts, embeddings, metadatas)
        return len(chunks)

    def delete_file(self, file_id: str) -> None:
        self._store.delete_by_file(file_id)

    def retrieve(self, query: str, file_ids: list[str], top_k: int = 5) -> list[dict]:
        query_embedding = self._embeddings.embed_query(query)
        sources: list[dict] = []
        # Chroma's simple metadata filter does not provide a portable IN
        # contract across versions. Query each selected file, then merge and
        # sort globally so every file contributes retrieval candidates.
        per_file_top_k = max(1, top_k)
        for file_id in file_ids:
            records = self._store.query(
                query_embedding,
                top_k=per_file_top_k,
                filter_metadata={"file_id": file_id},
            )
            sources.extend(
                {
                    "text": r.text,
                    "metadata": r.metadata,
                    "score": r.distance,
                    "distance": r.distance,
                }
                for r in records
            )
        return sorted(
            sources,
            key=lambda source: source["distance"] if source["distance"] is not None else float("inf"),
        )[:top_k]

    def answer(self, query: str, file_ids: list[str], filenames: list[str], max_tokens: int | None = None, history: list[dict[str, str]] | None = None) -> RagContext:
        sources = self.retrieve(query, file_ids)
        retrieved_count = len(sources)

        if retrieved_count == 0:
            return RagContext(
                answer="برای فایل‌های انتخاب‌شده هیچ محتوای ایندکس‌شده‌ای پیدا نشد. لطفاً وضعیت ایندکس فایل را بررسی یا فایل را دوباره آپلود کنید.",
                sources=[],
                retrieved_count=0,
                scores=[],
            )

        scores = [s.get("score") for s in sources if s.get("score") is not None]
        filtered = [
            s for s in sources
            if s.get("score") is None or s["score"] <= RELEVANCE_DISTANCE_THRESHOLD
        ]

        # If the closest chunk is far beyond the threshold, be honest but still
        # attempt an answer with the best available context instead of a blanket
        # "no relevant section" whenever any context exists.
        used_threshold = len(filtered) < len(sources) and len(filtered) > 0
        context_sources = filtered if len(filtered) > 0 else sources[:1]

        # Keep prompt compact to reduce prompt tokens. ``context_sources`` has
        # already been filtered by the caller's selected ``file_ids``, so this
        # content can only come from the explicitly selected file(s).
        context = "\n\n---\n\n".join(s["text"] for s in context_sources[:3])
        # Length-aware: "خلاصه" -> short, "کامل/جامع/با جزئیات" -> full.
        system = "مستند به فایل پاسخ بده. " + system_prompt(query, is_local=(self._model.name == "local"))
        prompt = (
            f"اسناد انتخاب‌شده: {', '.join(filenames)}\n\n"
            f"متن‌های بازیابی‌شده:\n{context}\n\n"
            f"سؤال کاربر:\n{query}"
        )
        messages = []
        if history:
            messages.extend(history[-6:])
        messages.append({"role": "user", "content": prompt})
        answer = self._model.chat(messages, system=system, max_tokens=max_tokens)
        return RagContext(
            answer=answer.content,
            answer_usage=answer.usage,
            sources=[
                {
                    "text": s["text"],
                    "preview": s["text"][:500],
                    "metadata": s["metadata"],
                    "filename": s["metadata"].get("filename", ""),
                    "file_id": s["metadata"].get("file_id", ""),
                    "page": s["metadata"].get("page"),
                    "score": s.get("score"),
                    "distance": s.get("distance"),
                }
                for s in context_sources
            ],
            retrieved_count=retrieved_count,
            scores=scores,
            used_threshold=used_threshold,
            provider=self._model.name,
        )
