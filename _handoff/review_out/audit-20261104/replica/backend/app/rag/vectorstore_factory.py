"""Vector store factory to swap the vector database implementation.

Making this lazy + guarded is what lets the rest of the backend keep working
when Chroma is broken. On Chroma failure:

  1. the persisted data dir is backed up (renamed, never deleted);
  2. an empty fresh Chroma store is created so indexing can work later;
  3. if that also fails, an in-memory fallback keeps RAG functional for the
     current process.

None of this touches the model registry, file listing or file upload.
"""

import logging
import time
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings
from app.rag.chroma_store import ChromaVectorStore
from app.rag.vectorstore import InMemoryVectorStore, VectorStore

logger = logging.getLogger(__name__)


class VectorStoreFactory:
    def create(self, backend: str = "chroma") -> VectorStore:
        backend = backend.lower()
        if backend == "chroma":
            return ChromaVectorStore()
        raise ValueError(f"Unknown vector store backend: {backend}")


def _backup_corrupt_chroma(settings) -> None:
    """Rename a corrupt/incompatible Chroma dir to a timestamped backup.

    Backs up instead of deleting so no user data is lost.
    """
    target = Path(settings.vector_store_path)
    if not target.exists():
        return
    backup = target.parent / f"{target.name}_backup_{int(time.time())}"
    try:
        target.rename(backup)
        logger.warning("Chroma data dir renamed to backup: %s", backup)
    except Exception as exc:  # noqa: BLE001 - keep going even if rename fails
        logger.warning("Could not back up Chroma data dir %s: %s", target, exc)


_SQLITE_MAGIC = b"SQLite format 3\x00"


def _chroma_data_corrupt(settings) -> bool:
    """Best-effort check that the persisted sqlite is actually a SQLite DB.

    Detecting this before handing the path to chromadb avoids triggering a
    chromadb failed-open state (which often breaks a same-process retry) and
    lets us back up + recreate cleanly.
    """
    sqlite = Path(settings.vector_store_path) / "chroma.sqlite3"
    try:
        with open(sqlite, "rb") as fh:
            header = fh.read(16)
        return len(header) < 16 or not header.startswith(_SQLITE_MAGIC)
    except FileNotFoundError:
        return False
    except Exception:  # noqa: BLE001 - unreadable file => treat as corrupt
        return True


@lru_cache
def get_vector_store() -> VectorStore:
    """Return a usable vector store, never raising."""
    settings = get_settings()
    if _chroma_data_corrupt(settings):
        logger.warning("Chroma data file is not a valid SQLite DB; backing up and recreating.")
        _backup_corrupt_chroma(settings)
    try:
        return VectorStoreFactory().create("chroma")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Chroma init failed (%s). Backing up data and retrying.", exc)
        _backup_corrupt_chroma(settings)
    try:
        return VectorStoreFactory().create("chroma")
    except Exception as exc2:  # noqa: BLE001
        logger.exception("Chroma still unavailable (%s). Using in-memory fallback.", exc2)
        return InMemoryVectorStore()
