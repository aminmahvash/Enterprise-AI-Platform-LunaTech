"""File upload + processing service.

Upload is intentionally decoupled from indexing (RAG / Chroma / embeddings):

  1) Save bytes + metadata -> success (file is usable / visible).
  2) Indexing (extract -> chunk -> embed -> Chroma) is attempted but fully
     guarded. If it fails (Chroma broken, Ollama off, embedding model broken,
     OCR/dependency error) the file is still uploaded and visible with status
     ``indexing_failed`` instead of making the upload endpoint fail.

Statuses:
  uploaded       -- bytes saved, metadata saved, indexing not yet done
  processing     -- indexing in progress
  indexed        -- text embedded into the vector store (text files) or parsed
  indexing_failed-- indexing threw an error (error message stored on record)
"""

import logging
import uuid
from pathlib import Path
from typing import Callable

from app.core.config import Settings, get_settings
from app.parsers.factory import ParserFactory
from app.rag.pipeline import RAGPipeline
from app.services.file_repository import FileRecord, FileRepository

logger = logging.getLogger(__name__)

STATUS_UPLOADED = "uploaded"
STATUS_PROCESSING = "processing"
STATUS_INDEXED = "indexed"
STATUS_INDEXING_FAILED = "indexing_failed"
STATUS_FAILED = "failed"

# The "ready" state a file must reach before it can be used in chat/RAG.
# "indexed" is the canonical ready status; "ready" is kept for legacy
# persisted records from earlier versions.
READY_STATUSES = {STATUS_INDEXED, "ready"}


def is_ready(status: str) -> bool:
    """True when a file is usable in chat/RAG."""
    return status in READY_STATUSES


class UploadValidationError(Exception):
    pass


class FileService:
    def __init__(
        self,
        repository: FileRepository,
        parser_factory: ParserFactory,
        rag_pipeline_factory: Callable[[], RAGPipeline],
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository
        self._parsers = parser_factory
        # A callable that lazily builds a RAG pipeline. May raise if the RAG
        # stack is unavailable; it is only ever called inside a guarded block.
        self._rag_factory = rag_pipeline_factory
        self._settings = settings or get_settings()

    def upload(self, filename: str, content: bytes) -> FileRecord:
        """Validate + persist the upload, then best-effort index it.

        Returns the final record (with status indexed / indexing_failed).
        Never raises for indexing problems -- validation errors are the only
        way this can raise, and they map to 4xx in the API layer.
        """
        self._validate(filename, content)
        ext = Path(filename).suffix.lower()
        stored_name = f"{uuid.uuid4().hex}{ext}"
        upload_dir = Path(self._settings.upload_dir)
        upload_dir.mkdir(parents=True, exist_ok=True)
        stored_path = upload_dir / stored_name
        stored_path.write_bytes(content)

        kind = "tabular" if self._parsers.is_tabular(str(stored_path)) else "text"
        record = self._repo.create(filename, stored_name, ext, kind, len(content))  # status=uploaded
        try:
            self.index_file(record.id, stored_path)
        except Exception as exc:  # noqa: BLE001 - indexing must not break upload
            logger.exception("Indexing failed for file %s (%s)", record.id, filename)
            self._repo.update_status(record.id, STATUS_INDEXING_FAILED, str(exc))
        return self._repo.get(record.id)

    def index_file(self, file_id: str, stored_path: Path) -> None:
        """Parse + embed a stored file into the vector store."""
        record = self._repo.get(file_id)
        if not record:
            return
        # Tabular files don't need embedding; parsing validates them. Mark
        # them indexed so they are ready for on-demand analytics.
        if record.kind != "text":
            self._repo.update_status(file_id, STATUS_INDEXED)
            return

        self._repo.update_status(file_id, STATUS_PROCESSING, "")
        parser = self._parsers.get_parser(str(stored_path))
        parsed = parser.parse(str(stored_path))
        rag = self._rag_factory()  # lazy; may raise -> caught by caller
        rag.ingest_text(
            parsed.content,
            file_id,
            record.filename,
            "text",
            pages=parsed.pages or None,
        )
        self._repo.update_status(file_id, STATUS_INDEXED)

    def _validate(self, filename: str, content: bytes) -> None:
        if not filename:
            raise UploadValidationError("نام فایل نمی‌تواند خالی باشد.")
        ext = Path(filename).suffix.lower()
        if ext not in self._settings.allowed_extension_set:
            raise UploadValidationError(f"نوع فایل «{ext}» مجاز نیست. پسوندهای مجاز: {self._settings.allowed_extension_set}")
        if len(content) > self._settings.max_upload_bytes:
            raise UploadValidationError(
                f"حجم فایل از حداکثر مجاز ({self._settings.max_upload_size_mb}MB) بیشتر است."
            )

    def list_files(self) -> list[FileRecord]:
        return self._repo.list()

    def get_file(self, file_id: str) -> FileRecord | None:
        return self._repo.get(file_id)

    def delete_file(self, file_id: str) -> bool:
        record = self._repo.delete(file_id)
        if not record:
            return False
        # remove from vector store if text (best-effort, never fatal)
        if record.kind == "text":
            try:
                rag = self._rag_factory()
                rag.delete_file(file_id)
            except Exception:
                logger.warning("Vector deletion skipped for %s", file_id)
        # remove stored file
        try:
            (Path(self._settings.upload_dir) / record.stored_name).unlink(missing_ok=True)
        except Exception:
            pass
        return True

    def parse_for_analytics(self, file_id: str):
        """Parse a stored file into tabular data for the analytics engine."""
        record = self._repo.get(file_id)
        if not record or record.kind != "tabular":
            return None
        stored_path = Path(self._settings.upload_dir) / record.stored_name
        if not stored_path.exists():
            return None
        parser = self._parsers.get_parser(str(stored_path))
        return parser.parse(str(stored_path))
