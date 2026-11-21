"""ChromaDB-backed vector store implementation."""

import logging
from pathlib import Path

from app.core.config import get_settings
from app.rag.vectorstore import VectorRecord, VectorStore


class ChromaVectorStore(VectorStore):
    def __init__(self, persist_dir: str | None = None, collection_name: str | None = None) -> None:
        settings = get_settings()
        self._persist_dir = persist_dir or settings.vector_store_path
        self._collection_name = collection_name or settings.chroma_collection
        Path(self._persist_dir).mkdir(parents=True, exist_ok=True)
        self._connect()

    def _connect(self):
        # ChromaDB 0.5.x telemetry can be incompatible with newer PostHog
        # releases on Windows. It is not needed for this on-premise product.
        # Set this before importing Chroma so CollectionAdd/Query events are
        # never sent and cannot pollute the server log.
        import chromadb
        from chromadb.config import Settings
        logger = logging.getLogger(__name__)

        class _NoopTelemetry:
            """Disable optional Chroma telemetry in local deployments."""

            def capture(self, *args, **kwargs) -> None:
                return None

        # Chroma 0.5's telemetry implementation may call an incompatible
        # PostHog capture signature. Replacing it with a no-op avoids the
        # noisy error without affecting collection add/query behavior.
        try:
            import chromadb.telemetry.product.posthog as chroma_posthog

            chroma_posthog.Posthog.capture = _NoopTelemetry.capture
        except (ImportError, AttributeError):
            pass

        try:
            self._client = chromadb.PersistentClient(
                path=self._persist_dir,
                settings=Settings(anonymized_telemetry=False),
            )
            self._build_collection()
        except KeyError as exc:
            # Persisted data written by a different chromadb version can expose
            # a "_type" metadata field this version doesn't understand. Surface
            # it clearly so the factory can back the data up and recreate.
            logger.error(
                "Chroma metadata incompatibility (KeyError: %s). Persisted data at %s "
                "may be from a different chromadb version.",
                exc, self._persist_dir,
            )
            raise
        except Exception:
            logger.error("Chroma connect failed for persist dir=%s", self._persist_dir)
            raise

    def _build_collection(self):
        """(Re)create the collection handle (used on connect and on reset)."""
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def add_documents(
        self,
        ids: list[str],
        texts: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict],
    ) -> None:
        if not ids:
            return
        self._collection.add(
            ids=ids,
            documents=texts,
            embeddings=embeddings,
            metadatas=metadatas,
        )

    def query(
        self,
        embedding: list[float],
        top_k: int = 5,
        filter_metadata: dict | None = None,
        where: dict | None = None,
    ) -> list[VectorRecord]:
        # ``where`` takes precedence: callers that need range operators
        # (e.g. time filtering on a ``date`` metadata field) build a full Chroma
        # where expression themselves. Otherwise treat ``filter_metadata`` as an
        # equality map and normalize it into a where expression.
        if where is None:
            where = _build_where(filter_metadata or None)
        matching = self._collection.get(where=where, include=[])
        available = len(matching.get("ids", []))
        if available == 0:
            return []
        result = self._collection.query(
            query_embeddings=[embedding],
            n_results=min(top_k, available),
            where=where,
            include=["documents", "metadatas", "distances"]
        )

        records: list[VectorRecord] = []

        ids = result.get("ids", [[]])[0]
        docs = result.get("documents", [[]])[0]
        metas = result.get("metadatas", [[]])[0]
        distances = result.get("distances", [[]])[0]

        for i in range(len(ids)):
            distance = distances[i] if i < len(distances) else None
            records.append(
                VectorRecord(
                    id=ids[i],
                    text=docs[i] if i < len(docs) else "",
                    embedding=[],
                    distance=distance,
                    metadata={
                        **(metas[i] or {}),
                        "distance": distance,
                    },
                )
            )

        return records

    def delete_by_file(self, file_id: str) -> None:
        self._collection.delete(where={"file_id": file_id})

    def delete_where(self, filter_metadata: dict) -> None:
        where = filter_metadata or None
        if not where:
            return
        self._collection.delete(where=_build_where(where))

    def count(self) -> int:
        return self._collection.count()

    def peek_dimension(self) -> int | None:
        """Dimension of the first stored vector, or ``None`` if empty.

        Used to detect a collection built by a *different* embedding model so
        we never mix vectors of different dimensions in one collection.
        """
        try:
            got = self._collection.get(limit=1, include=["embeddings"])
            embs = got.get("embeddings") or []
            if embs:
                vec = embs[0]
                if isinstance(vec, list) and vec:
                    return len(vec)
        except Exception as exc:  # noqa: BLE001 - collection may be unreadable/corrupt
            import logging

            logging.getLogger(__name__).error("[CHROMA] peek_dimension failed: %s", exc)
        return None

    def reset_collection(self) -> None:
        """Drop and recreate this collection (all vectors lost).

        Used only when the persisted collection has a different embedding
        dimension than the active model and a full rebuild is requested.
        """
        import logging

        logger = logging.getLogger(__name__)
        try:
            if getattr(self, "_client", None) is not None:
                self._client.delete_collection(self._collection_name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[CHROMA] Could not delete old collection (%s); will recreate.", exc)
        self._build_collection()


def _build_where(filter_metadata: dict | None) -> dict | None:
    """Convert a plain metadata dict into a Chroma ``where`` expression.

    Chroma supports an equality shorthand ({'field': value}) for a single field
    but requires ``$and`` for multiple fields. Normalize so callers can pass a
    simple ``{'database': ..., 'table': ...}`` dict and it just works.
    """
    if not filter_metadata:
        return None
    items = {k: v for k, v in filter_metadata.items() if v is not None}
    if not items:
        return None
    if len(items) == 1:
        k, v = next(iter(items.items()))
        return {k: {"$eq": v}}
    return {"$and": [{k: {"$eq": v}} for k, v in items.items()]}
