"""Vector store interface.

RAG depends only on this interface so the underlying vector database
(ChromaDB now, others later) can be swapped without touching the pipeline.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class VectorRecord:
    id: str
    text: str
    embedding: list[float]
    metadata: dict
    distance: float | None = None


class VectorStore(ABC):
    @abstractmethod
    def add_documents(
        self,
        ids: list[str],
        texts: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict],
    ) -> None:
        ...

    @abstractmethod
    def query(
        self,
        embedding: list[float],
        top_k: int = 5,
        filter_metadata: dict | None = None,
    ) -> list[VectorRecord]:
        ...

    @abstractmethod
    def delete_by_file(self, file_id: str) -> None:
        ...

    @abstractmethod
    def delete_where(self, filter_metadata: dict) -> None:
        """Delete all vectors matching a metadata filter (e.g. an incident id)."""

    @abstractmethod
    def count(self) -> int:
        ...


class InMemoryVectorStore(VectorStore):
    """Fallback vector store to keep RAG from crashing when Chroma is broken.

    Keeps vectors in-process only (lost on restart). It exists so that a
    Chroma failure degrades RAG gracefully instead of taking down the whole
    backend: indexing still records the file and chat still works for the
    current process.
    """

    def __init__(self) -> None:
        self._docs: dict[str, tuple[str, list[float], dict]] = {}

    def add_documents(self, ids, texts, embeddings, metadatas) -> None:
        for i, doc_id in enumerate(ids):
            self._docs[doc_id] = (texts[i] if i < len(texts) else "", embeddings[i] if i < len(embeddings) else [], (metadatas[i] if i < len(metadatas) else {}) or {})

    def query(self, embedding, top_k=5, filter_metadata=None) -> list[VectorRecord]:
        import math
        fmeta = filter_metadata or {}
        scored = []
        for doc_id, (text, emb, meta) in self._docs.items():
            if fmeta and any(meta.get(k) != v for k, v in fmeta.items()):
                continue
            if not emb:
                continue
            dist = _cosine(embedding, emb)
            scored.append((dist, doc_id, text, meta))
        scored.sort(key=lambda x: x[0])
        return [
            VectorRecord(id=d, text=t, embedding=[], distance=dist, metadata={**m, "distance": dist})
            for dist, d, t, m in scored[:top_k]
        ]

    def delete_by_file(self, file_id: str) -> None:
        for doc_id in [k for k, v in self._docs.items() if v[2].get("file_id") == file_id]:
            self._docs.pop(doc_id, None)

    def delete_where(self, filter_metadata: dict) -> None:
        for doc_id in [k for k, v in self._docs.items() if all(v[2].get(fk) == fv for fk, fv in (filter_metadata or {}).items())]:
            self._docs.pop(doc_id, None)

    def count(self) -> int:
        return len(self._docs)


def _cosine(a: list[float], b: list[float]) -> float:
    import math
    if len(a) != len(b) or not a:
        return float("inf")
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return float("inf")
    # 1 - cosine similarity, in the same "0 = identical" convention as Chroma.
    return 1.0 - dot / (na * nb)