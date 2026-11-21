"""Schemas for the generic SQL-table RAG endpoints."""

from typing import Any

from pydantic import BaseModel, Field


class IndexTableRequest(BaseModel):
    database: str | None = None
    table: str | None = None
    # Optional subset of columns whose values are embedded.
    columns: list[str] = Field(default_factory=list)
    # Optional column used as the stable record identifier (default: PK / sniffed).
    id_column: str | None = None
    # Optional raw SQL WHERE clause (read-only) to limit which rows are indexed.
    filter: str | None = None
    # Optional max rows to sample (TOP N); useful to test the pipeline on a
    # small subset before indexing the whole table.
    limit: int | None = None
    # force=True clears the table's existing vectors and re-indexes all rows.
    force: bool = True


class IndexTableResponse(BaseModel):
    status: str = "ok"
    database: str = ""
    table: str = ""
    records: int = 0
    documents: int = 0
    chunks: int = 0
    full: bool = True
    incremental: bool = False
    synced_at: str = ""
    message: str = ""


class RagQueryRequest(BaseModel):
    question: str
    database: str | None = None
    table: str | None = None
    top_k: int | None = None
    provider_mode: str = "auto"
    model: str | None = None
    # Exclusive bounds (YYYY-MM-DD) applied to the ``date`` metadata. Both are
    # optional; when set, retrieval is narrowed to this inclusive time window.
    start_date: str | None = None
    end_date: str | None = None


class RagQueryResponse(BaseModel):
    answer: str
    sources: list[dict] = Field(default_factory=list)
    retrieved_count: int = 0
    used_threshold: bool = False
    provider: str = ""
    model: str = ""


class RagStatusResponse(BaseModel):
    sql_server: dict[str, Any] = Field(default_factory=dict)
    vector_db: dict[str, Any] = Field(default_factory=dict)
    tables_indexed: dict[str, Any] = Field(default_factory=dict)
    embedding_provider: str = ""
    embedding: dict[str, Any] = Field(default_factory=dict)
    last_sync: str = ""
    vector_count: int = 0


class KBBuildRequest(BaseModel):
    force: bool = False
    database: str | None = None
    table: str | None = None
    columns: list[str] = Field(default_factory=list)
    id_column: str | None = None
    limit: int | None = None


class KBProgressResponse(BaseModel):
    status: str
    started_at: float | None = None
    finished_at: float | None = None
    elapsed_s: int = 0
    phase: str = ""
    phase_label: str = ""
    database: str = ""
    table: str = ""
    records_total: int = 0
    records_read: int = 0
    records_processed: int = 0
    chunks: int = 0
    embeddings: int = 0
    percent: int = 0
    message: str = ""
    error: Any = None
    full: bool = True
    incremental: bool = False
    # Before the first build/sync these are intentionally None ("sync not run").
    synced_at: str | None = None
    last_sync: str | None = None
