"""In-memory + JSON persisted repository for uploaded file metadata.

Kept simple for phase 1; can be swapped for a real database (SQLite/Postgres)
without changing callers.
"""

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path


class FileRecord:
    def __init__(self, record: dict) -> None:
        self.id: str = record["id"]
        self.filename: str = record["filename"]
        self.stored_name: str = record["stored_name"]
        self.extension: str = record["extension"]
        self.kind: str = record["kind"]            # text | tabular
        self.size: int = record["size"]
        self.status: str = record["status"]        # uploaded|processing|indexed|indexing_failed
        self.error: str = record.get("error", "")
        self.created_at: str = record.get("created_at", "")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "filename": self.filename,
            "stored_name": self.stored_name,
            "extension": self.extension,
            "kind": self.kind,
            "size": self.size,
            "status": self.status,
            "error": self.error,
            "created_at": self.created_at,
        }


class FileRepository:
    def __init__(self, db_path: str) -> None:
        self._path = Path(db_path)
        self._lock = threading.Lock()
        self._records: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if self._path.exists():
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
                self._records = {r["id"]: r for r in data}
            except Exception:
                self._records = {}

    def _persist(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(list(self._records.values()), ensure_ascii=False, indent=2), encoding="utf-8")

    def create(self, filename: str, stored_name: str, extension: str, kind: str, size: int) -> FileRecord:
        with self._lock:
            record = {
                "id": uuid.uuid4().hex,
                "filename": filename,
                "stored_name": stored_name,
                "extension": extension,
                "kind": kind,
                "size": size,
                "status": "uploaded",
                "error": "",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._records[record["id"]] = record
            self._persist()
            return FileRecord(record)

    def update_status(self, file_id: str, status: str, error: str = "") -> None:
        with self._lock:
            if file_id in self._records:
                self._records[file_id]["status"] = status
                self._records[file_id]["error"] = error
                self._persist()

    def get(self, file_id: str) -> FileRecord | None:
        rec = self._records.get(file_id)
        return FileRecord(rec) if rec else None

    def list(self) -> list[FileRecord]:
        return [FileRecord(r) for r in sorted(self._records.values(), key=lambda x: x.get("created_at", ""), reverse=True)]

    def delete(self, file_id: str) -> FileRecord | None:
        with self._lock:
            rec = self._records.pop(file_id, None)
            if rec:
                self._persist()
                return FileRecord(rec)
        return None