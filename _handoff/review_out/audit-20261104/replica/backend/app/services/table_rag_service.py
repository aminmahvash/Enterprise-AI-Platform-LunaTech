"""Generic SQL Server table -> RAG pipeline.

This is the generic counterpart of the app's RAG work: given *any* table in
*any* visible database, it reads the schema + rows through the read-only
:class:`app.sql.client.SqlClient`, turns each row into a document, chunks and
embeds it with the app's shared embedding provider, and stores the vectors in a
single vector collection tagged with ``database``/``table`` metadata.

No code changes are needed to index a new table: pass a different
``database``/``table`` (and optionally ``columns``/``id_column``/``filter``) to
:meth:`index_table`. Retrieval can scope to a table/database using the same
metadata. There is deliberately **no** table-specific class in this module.

    SQL -> Data Access Layer -> Row -> Document -> Chunk -> Embedding
        -> Vector DB -> Retrieval (filter by table/database) -> LLM -> Answer
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.providers.embeddings import EmbeddingProvider, get_embedding_provider
from app.rag.chunker import Chunker
from app.rag.chroma_store import ChromaVectorStore
from app.rag.vectorstore import VectorStore
from app.services.gates import ProviderBusy, ProviderWaitTimeout, provider_call
from app.services.hybrid_router import HybridRouter, TaskCategory

logger = logging.getLogger(__name__)

_META_ALLOWED = (str, bool, int, float)
_TEXT_TYPES = {"varchar", "nvarchar", "char", "nchar", "text", "ntext"}
_METE_HINTS = ("status", "state", "title", "subject", "priority", "category", "type", "assignee", "responsible", "created", "updated", "date", "datecreated", "creation")

_EMBED_BATCH = 64


@dataclass
class IndexResult:
    database: str = ""
    table: str = ""
    records: int = 0
    documents: int = 0
    chunks: int = 0
    full: bool = True
    incremental: bool = False
    synced_at: str = ""
    message: str = ""


@dataclass
class QueryResult:
    answer: str = ""
    sources: list[dict] = field(default_factory=list)
    retrieved_count: int = 0
    used_threshold: bool = False
    provider: str = ""
    model: str = ""


@dataclass
class _Doc:
    record_id: str
    text: str
    metadata: dict


class TableRagService:
    """Generic SQL-table ingestion + RAG retrieval shared by all tables."""

    def __init__(self, settings: Settings | None = None, embedder: EmbeddingProvider | None = None, store: VectorStore | None = None) -> None:
        self._settings = settings or get_settings()
        self._embedder = embedder
        self._store = store
        self._router = HybridRouter(self._settings)
        self._sql_client = None

    # ------------------------------------------------------------- lazy depd'n
    @property
    def embedder(self) -> EmbeddingProvider:
        if self._embedder is None:
            self._embedder = get_embedding_provider()
        return self._embedder

    def _chunker(self) -> Chunker:
        return Chunker(
            chunk_size=self._settings.rag_sql_chunk_size,
            overlap=self._settings.rag_sql_chunk_overlap,
        )

    def _get_store(self) -> VectorStore:
        if self._store is None:
            self._store = ChromaVectorStore(
                persist_dir=self._settings.vector_store_path,
                collection_name=self._settings.chroma_sql_collection,
            )
        return self._store

    def _sql(self):
        if self._sql_client is None:
            from app.sql.client import SqlClient

            self._sql_client = SqlClient(self._settings)
        return self._sql_client

    # --------------------------------------------------------------- indexing
    def index_table(
        self,
        database: str | None = None,
        table: str | None = None,
        columns: list[str] | None = None,
        id_column: str | None = None,
        filter_sql: str | None = None,
        force: bool = True,
        limit: int | None = None,
        progress_cb=None,
    ) -> IndexResult:
        db = (database or self._settings.sql_default_database or self._settings.sql_database or "").strip()
        table = (table or self._settings.sql_default_table or "").strip()
        if not table:
            raise ValueError("وارد کردن نام جدول (table) الزامی است.")
        result = IndexResult(database=db, table=table)

        def _p(phase: str, **extra):
            if progress_cb is None:
                return
            try:
                progress_cb(phase=phase, database=db, table=table, **extra)
            except Exception:  # noqa: BLE001
                logger.debug("[RAG] progress_cb raised (ignored)")
        t_build = time.perf_counter()
        _p("connecting")
        logger.info("[RAG] Index request database=%s table=%s force=%s limit=%s", db or "(default)", table, force, limit)

        sql = self._sql()
        ping = sql.ping()
        if ping.get("status") != "ok":
            raise RuntimeError(f"SQL Server unreachable: {ping.get('status')} — {ping.get('detail')}")
        logger.info("[RAG] SQL connection OK (database=%s)", db or ping.get("database"))
        _p("reading_schema")

        # Resolve the real (case-correct) table name against INFORMATION_SCHEMA
        # and inspect its schema in the target database/schema.
        real_table = sql.resolve_table(table, database=db or None)
        info = sql.schema(real_table, database=db or None)
        if info is None or not info.columns:
            raise RuntimeError(f"Schema of '{table}' could not be inspected or it has no columns.")
        col_names = [c.get("name") for c in info.columns]

        pk = sql.primary_keys(real_table, database=db or None)
        resolved_id = id_column or self._settings.sql_id_column
        if not resolved_id:
            resolved_id = pk[0] if pk else _looks_like_id(col_names, table)
        if resolved_id and resolved_id not in col_names:
            logger.warning("[RAG] id column '%s' not in table columns; falling back.", resolved_id)
            resolved_id = pk[0] if pk else _looks_like_id(col_names, table)

        text_cols = self._resolve_text_columns(info, columns or self._settings.sql_text_column_list)
        meta_cols = self._resolve_meta_columns(info, resolved_id, self._settings.sql_meta_column_list)
        date_col = self._resolve_date_column(info, meta_cols)
        logger.info(
            "[RAG] columns -> id=%s text=%s meta=%s",
            resolved_id or "(auto-hash)", ",".join(text_cols), ",".join(meta_cols),
        )

        sel_cols = _unique_order([*text_cols, *meta_cols, resolved_id] if resolved_id else [*text_cols, *meta_cols])
        select = sql.qualified_table(real_table, database=db or None)
        col_list = ", ".join(_qi(c) for c in (sel_cols or [c["name"] for c in info.columns]))
        # A positive ``limit`` samples only the first N rows (useful for a
        # quick pipeline test before embedding the whole table).
        top_clause = f"TOP {int(limit)} " if (limit and int(limit) > 0) else ""
        query = f"SELECT {top_clause}{col_list} FROM {select}"
        if filter_sql and filter_sql.strip():
            query = f"{query} WHERE {filter_sql.strip()}"
        logger.info("[SQL] Connection: %s (db=%s) table=%s", ping.get("status") if ping.get("status") != "ok" else "OK", db or ping.get("database"), table)
        logger.info("[SQL] Reading table: %s", f"{db}.{real_table}" if db else real_table)
        _p("reading_rows", phase_label="در حال خواندن داده‌ها از SQL Server")
        t_sql = time.perf_counter()
        rows = sql.rows(query)
        sql_elapsed = time.perf_counter() - t_sql

        if not rows:
            logger.info("[SQL] No records returned for table '%s'.", f"{db}.{table}" if db else table)
            result.message = "No rows returned from the source table."
            result.synced_at = _now_iso()
            self._save_state(result, db, table, [])
            _p("done", records_total=0, records_processed=0, chunks=0, embeddings=0, percent=100, synced_at=result.synced_at)
            return result
        rows_total = len(rows)
        _p("reading_rows", phase_label="در حال خواندن داده‌ها از SQL Server", records_total=rows_total, records_read=rows_total, records_processed=0, percent=15)
        logger.info("[SQL] Records found: %d (%.2fs)", rows_total, sql_elapsed)

        logger.info("[CHUNK] Processing %d records...", len(rows))
        t_chunk = time.perf_counter()
        _p("processing", phase_label="در حال پردازش و پاک‌سازی رکوردها", records_total=rows_total, records_read=rows_total, records_processed=0, percent=25)
        docs = self._rows_to_documents(rows, resolved_id, text_cols, meta_cols, db, table, date_column=date_col)
        docs = [d for d in docs if d.text.strip()]
        chunk_elapsed = time.perf_counter() - t_chunk
        logger.info("[CHUNK] Records processed: %d | Chunks created: %d (%.2fs)", len(rows), len(docs), chunk_elapsed)
        _p("processing", phase_label="در حال پردازش و پاک‌سازی رکوردها", records_total=rows_total, records_read=rows_total, records_processed=len(rows), chunks=len(docs), percent=40)

        doc_ids = [d.record_id for d in docs]
        # Decide replacement scope for incremental sync.
        store = self._get_store()
        processed = self._load_table_state(db, table).get("processed_ids", [])
        target_doc_ids = set(doc_ids)
        if not force and processed:
            to_index = [d for d in docs if d.record_id in target_doc_ids and d.record_id not in set(process for process in processed)]
            changed = [d for d in docs if d.record_id in set(processed)]
            # Re-index only new/changed; delete their old vectors.
            logger.info("[RAG] Incremental: %d new, %d changed", len(to_index), len(changed))
            for d in [*to_index, *changed]:
                try:
                    store.delete_where({"table": table, "record_id": d.record_id})
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[RAG] delete_where failed on %s.%s: %s", table, d.record_id, exc)
            pending = [*to_index, *changed]
            result.incremental = True
            result.full = False
        else:
            # Full (re)index: clear this table's vectors, then re-add.
            logger.info("[RAG] Full (re)index: clearing table vectors for %s.%s", db or "(default)", table)
            try:
                store.delete_where({"table": table})
            except Exception as exc:  # noqa: BLE001
                logger.warning("[RAG] clear table vectors failed: %s", exc)
            pending = docs
            result.full = True

        # Embed + store.
        embed = self.embedder
        logger.info("[EMBEDDING] Provider: %s | Model: %s | Device: %s | Batch size: %s",
                    getattr(embed, "name", "?"), _provider_model(embed), _provider_field(embed, "device"),
                    self._settings.embedding_batch_size)
        # ---- dimension guard: never mix vectors from two embedding models ----
        provider_dim = _probe_dimension(embed)
        stored_dim = store.peek_dimension()
        if stored_dim and provider_dim and stored_dim != provider_dim:
            logger.warning(
                "[CHROMA] Dimension mismatch: stored=%s vs model=%s. Old collection was built by a different embedding model.",
                stored_dim, provider_dim,
            )
            if not force:
                raise RuntimeError(
                    f"Collection '{self._settings.chroma_sql_collection}' has dimension {stored_dim} "
                    f"but the active embedding model produces {provider_dim} (different model). "
                    "Run a FULL rebuild (force=true) to recreate the collection for the current model."
                )
            store.reset_collection()
            logger.info("[CHROMA] Collection recreated for dimension %s (was %s).", provider_dim, stored_dim)

        chroma_before = int(store.count())
        logger.info("[CHROMA] Collection: %s | Vectors before: %d", self._settings.chroma_sql_collection, chroma_before)
        added = 0
        total_pending = len(pending)
        _p("embedding", phase_label="در حال تولید Embedding", records_total=rows_total, records_processed=len(docs), chunks=total_pending, embeddings=0, percent=45)
        t_embed = time.perf_counter()
        for i in range(0, total_pending, _EMBED_BATCH):
            group = pending[i : i + _EMBED_BATCH]
            texts = [d.text for d in group]
            try:
                vecs = embed.embed_documents(texts)
            except Exception as exc:  # noqa: BLE001
                logger.error("[EMBEDDING] Batch embedding FAILED at %d/%d: %s", i, total_pending, exc)
                raise RuntimeError(f"Embedding failed at {i}/{total_pending}: {exc}") from exc
            ids = [f"{db}.{table}::{d.record_id}::c{idx}" for idx, d in enumerate(group)]
            metas = [d.metadata for d in group]
            store.add_documents(ids, texts, vecs, metas)
            added += len(group)
            done_ratio = (i + len(group)) / total_pending if total_pending else 1.0
            if added % 500 < _EMBED_BATCH:
                logger.info("[EMBEDDING] Progress: %d/%d", added, total_pending)
            _p(
                "embedding",
                phase_label="در حال تولید Embedding",
                records_total=rows_total,
                records_processed=len(docs),
                chunks=total_pending,
                embeddings=added,
                percent=min(98, int(45 + done_ratio * 50)),
            )
        embed_elapsed = time.perf_counter() - t_embed
        throughput = (added / embed_elapsed) if embed_elapsed > 0 else 0.0
        logger.info("[EMBEDDING] Completed | Vectors: %d | Embedding time: %.2fs | Throughput: %.1f chunks/sec",
                    added, embed_elapsed, throughput)
        logger.info("[CHROMA] Collection: %s | Vectors before: %d | inserted: %d | after: %d",
                    self._settings.chroma_sql_collection, chroma_before, added, int(store.count()))

        result.records = len(docs)
        result.documents = added
        result.chunks = added
        result.message = "Indexed successfully."
        result.synced_at = _now_iso()
        self._save_state(result, db, table, doc_ids)
        _p("done", phase_label="پایان", records_total=rows_total, records_processed=len(docs), chunks=added, embeddings=added, percent=100, synced_at=result.synced_at, full=result.full, incremental=result.incremental)
        total = time.perf_counter() - t_build
        logger.info(
            "[RAG] Knowledge Base build: SUCCESS | SQL extraction: %.2fs | Chunking: %.2fs | Embedding: %.2fs | Total: %.2fs",
            sql_elapsed, chunk_elapsed, embed_elapsed, total,
        )
        logger.info("[RAG] KB summary: table=%s records=%d chunks=%d vectors=%d", f"{db}.{table}" if db else table, result.records, result.chunks, added)
        return result

    # ------------------------------------------------------------- row->doc
    def _rows_to_documents(self, rows: list[dict], id_col: str | None, text_cols: list[str], meta_cols: list[str], db: str, table: str, date_column: str | None = None) -> list[_Doc]:
        docs: list[_Doc] = []
        for row in rows:
            record_id = _record_id(row, id_col)
            if not record_id:
                record_id = _fingerprint(row)
            text = _build_document_text(row, text_cols)
            if not text:
                continue
            meta = {"database": db, "table": table, "record_id": record_id, "source": "sql"}
            # A normalized, date-only ``YYYY-MM-DD`` marker (from the first
            # datetime column) so retrieval can be narrowed by time range.
            # ``date`` is the human-readable form; ``date_num`` (int YYYYMMDD)
            # is what Chroma's $gte/$lte can actually compare (Chroma only
            # supports numeric range operands).
            raw_date = row.get(date_column) if date_column else None
            if isinstance(raw_date, datetime):
                iso_date = raw_date.date().isoformat()
            elif isinstance(raw_date, str) and raw_date:
                iso_date = _coerce_date(raw_date)
            else:
                iso_date = None
            if iso_date:
                meta["date"] = iso_date
                try:
                    meta["date_num"] = int(iso_date.replace("-", ""))
                except ValueError:
                    meta["date_num"] = None
            for col in meta_cols:
                val = row.get(col)
                if val is None:
                    continue
                if isinstance(val, _META_ALLOWED):
                    meta[_clean_key(col)] = val
                elif isinstance(val, datetime):
                    meta[_clean_key(col)] = val.isoformat()
                else:
                    s = str(val)
                    if s and len(s) < 400:
                        meta[_clean_key(col)] = s
            docs.append(_Doc(record_id=record_id, text=text, metadata=meta))
        return docs

    def _resolve_text_columns(self, info, requested: list[str]) -> list[str]:
        names = {c.get("name") for c in info.columns}
        if requested:
            valid = [c for c in requested if c in names]
            if not valid:
                raise ValueError(f"Requested text columns not found in table {info.table}: {requested}")
            return valid
        out = []
        for col in info.columns:
            if not col.get("name"):
                continue
            dtype = (col.get("type") or "").lower()
            is_text = dtype in _TEXT_TYPES or dtype in ("varchar", "nvarchar", "char", "nchar")
            if is_text:
                out.append(col["name"])
        return out

    def _resolve_meta_columns(self, info, id_col: str | None, requested: list[str]) -> list[str]:
        names = {c.get("name") for c in info.columns}
        if requested:
            return [c for c in requested if c in names]
        out: list[str] = []
        if id_col and id_col in names:
            out.append(id_col)
        for col in info.columns:
            name = col.get("name")
            if not name or name == id_col:
                continue
            lowered = name.lower()
            dtype = (col.get("type") or "").lower()
            if dtype in ("datetime", "date", "datetime2", "smalldatetime"):
                out.append(name)
            elif any(h in lowered for h in _METE_HINTS):
                out.append(name)
        return list(dict.fromkeys(out))

    def _resolve_date_column(self, info, meta_cols: list[str] | None = None) -> str | None:
        """First datetime/date column, preferring one already in metadata."""
        names = {c.get("name") for c in info.columns}
        candidates = [c for c in (meta_cols or []) if c in names]
        candidates += [c.get("name") for c in info.columns if c.get("name") and c["name"] not in candidates]
        for name in candidates:
            if not name or name not in names:
                continue
            col = next((c for c in info.columns if c.get("name") == name), None)
            dtype = ((col or {}).get("type") or "").lower()
            if dtype in ("datetime", "date", "datetime2", "smalldatetime"):
                return name
        return None

    # --------------------------------------------------------------- retrieve
    def retrieve_records(
        self,
        question: str,
        database: str | None = None,
        table: str | None = None,
        top_k: int | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> tuple[str | None, list]:
        """Embed a question and return the closest matching SQL chunks.

        Unlike :meth:`query` this performs NO LLM call — it only returns the
        retrieved records so a caller (e.g. the chat service) can combine them
        with other context before handing everything to the model.

        Returns a tuple ``(embed_error_or_None, records)``.
        """
        if not question:
            return "سؤال نمی‌تواند خالی باشد.", []
        top_k = top_k or self._settings.rag_sql_top_k
        try:
            qvec = self.embedder.embed_query(question)
        except Exception as exc:  # noqa: BLE001
            logger.error("[RAG] Query embedding failed: %s", exc)
            return "پردازش سؤال با خطا مواجه شد: نتوانستم Embedding سؤال را تولید کنم. وضعیت Embedding را بررسی کنید.", []

        filter_meta = {}
        if table:
            filter_meta["table"] = table
        if database:
            filter_meta["database"] = database

        # Equality on table/database + optional date-range on the ``date``
        # metadata field. Post-filter by date as a safety net (in-memory store).
        range_where = _build_range_where("date", start_date, end_date)
        where = _merge_where(filter_meta, range_where)
        records = self._get_store().query(
            qvec,
            top_k=max(top_k * 3, top_k),
            filter_metadata=None,
            where=where,
        )
        if range_where:
            records = [
                r for r in records
                if _in_date_range(r.metadata.get("date"), start_date, end_date)
            ]
        records = records[:top_k]
        logger.info("[RAG] Retrieved chunks: %d", len(records))
        return None, records

    # ---------------------------------------------------------------- query
    def query(
        self,
        question: str,
        database: str | None = None,
        table: str | None = None,
        top_k: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> QueryResult:
        logger.info("[RAG] Query received (scope: db=%s table=%s)", database or "", table or "")
        top_k = top_k or self._settings.rag_sql_top_k
        threshold = self._settings.rag_sql_relevance_threshold

        embed_error, records = self.retrieve_records(question, database=database, table=table, top_k=top_k, start_date=start_date, end_date=end_date)
        if embed_error:
            return QueryResult(answer=embed_error)

        sources = [
            {
                "record_id": r.metadata.get("record_id"),
                "database": r.metadata.get("database"),
                "table": r.metadata.get("table"),
                "text": r.text,
                "score": r.distance,
                "distance": r.distance,
                "metadata": r.metadata,
                "type": "sql",
            }
            for r in records
        ]
        filtered = [s for s in sources if s.get("score") is None or s["score"] <= threshold]
        used_threshold = 0 < len(filtered) < len(sources)
        context_sources = filtered if filtered else sources[:1]

        if not context_sources:
            return QueryResult(
                answer="داده کافی در منابع ایندکس‌شده پیدا نشد. ابتدا جدول موردنظر را با POST /rag/index-table ایندکس کنید یا سؤال را دقیق‌تر بپرسید.",
                retrieved_count=0,
            )

        context = "\n\n---\n\n".join(f"[{s.get('table') or 'table'} {s.get('record_id')}]\n{s['text']}" for s in context_sources[:top_k])
        provider = self._router.get_selected_provider(provider_mode, TaskCategory.DEFAULT, model_override=model_override, question=question)
        system = (
            "تو یک دستیار فارسی هستی که بر اساس داده‌های بازیابی‌شده از پایگاه‌دادهٔ SQL پاسخ می‌دهی. "
            "Retrieved chunks شواهد جزئی هستند، نه کل دیتابیس و نه لزوماً جدیدترین رکوردها. "
            "فقط بر اساس متن‌های context پاسخ بده. اگر context حاوی دادهٔ کافی برای پاسخ نیست، صریحاً بگو "
            "در منابع ایندکس‌شده اطلاعات کافی پیدا نشد و از جعل کردن پاسخ بپرهیز. در صورت استفاده از یک رکورد، "
            "شناسه (record id) و جدول آن را هم ذکر کن."
        )
        messages = [{"role": "user", "content": f"context:\n{context}\n\nسؤال کاربر:\n{question}"}]
        try:
            with provider_call("table-rag-answer"):
                response = provider.chat(messages, system=system, max_tokens=self._settings.default_max_tokens)
        except (ProviderBusy, ProviderWaitTimeout):
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("[RAG] LLM answer generation failed: %s", exc)
            return QueryResult(
                answer="پاسخ تولید نشد: خطا در فراخوانی LLM. وضعیت provider را بررسی کنید.",
                sources=context_sources,
                retrieved_count=len(context_sources),
                provider=getattr(provider, "name", ""),
            )
        logger.info("[RAG] Answer generated")
        return QueryResult(
            answer=response.content,
            sources=context_sources,
            retrieved_count=len(context_sources),
            used_threshold=used_threshold,
            provider=response.provider or provider.name,
            model=response.model or getattr(provider, "model", ""),
        )

    # ---------------------------------------------------------------- status
    def status(self) -> dict:
        sql = self._sql()
        sql_status = sql.ping()
        store_status: dict[str, Any] = {}
        try:
            store = self._get_store()
            store_status["collection"] = self._settings.chroma_sql_collection
            store_status["chunks"] = int(store.count())
            store_status["status"] = "ok"
        except Exception as exc:  # noqa: BLE001
            store_status["status"] = "error"
            store_status["detail"] = str(exc)
        state = self._load_all_state()
        embedding_info = _safe_embedding_info(self._settings)
        return {
            "sql_server": sql_status,
            "vector_db": store_status,
            "tables_indexed": state.get("tables", {}),
            "embedding_provider": embedding_info.get("provider") or "unknown",
            "embedding": embedding_info,
            "last_sync": _latest_sync(state),
            "vector_count": int(store_status.get("chunks") or 0),
        }

    # --------------------------------------------------------------- state I/O
    def _state_path(self) -> Path:
        raw = self._settings.rag_sync_state_path or "./data/rag_sync_state.json"
        return Path(raw)

    def _state_key(self, db: str, table: str) -> str:
        return f"{db}.{table}" if db else table

    def _load_all_state(self) -> dict:
        try:
            p = self._state_path()
            if p.exists():
                with open(p, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    return data
        except Exception as exc:  # noqa: BLE001
            logger.warning("[RAG] Could not load sync state: %s", exc)
        return {}

    def _load_table_state(self, db: str, table: str) -> dict:
        return self._load_all_state().get("tables", {}).get(self._state_key(db, table), {})

    def _save_state(self, result: IndexResult, db: str, table: str, processed_ids: list[str]) -> None:
        try:
            all_state = self._load_all_state()
            tables = all_state.setdefault("tables", {})
            key = self._state_key(db, table)
            prev = tables.get(key, {})
            merged = prev.get("processed_ids", []) if prev else []
            merged = list(dict.fromkeys([str(x) for x in merged] + [str(x) for x in processed_ids]))
            tables[key] = {
                "synced_at": result.synced_at,
                "records": result.records,
                "chunks": result.chunks,
                "full": result.full,
                "processed_ids": merged[-50000:],
            }
            p = self._state_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(all_state, fh, ensure_ascii=False, indent=2)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[RAG] Could not save sync state: %s", exc)


# ---------------------------------------------------------------- helpers
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _latest_sync(state: dict) -> str:
    """Most recent ``synced_at`` across all indexed tables (or empty)."""
    best = ""
    for item in (state.get("tables") or {}).values():
        ts = (item or {}).get("synced_at") or ""
        if ts and (best == "" or ts > best):
            best = ts
    return best


def _provider_model(embed) -> str:
    try:
        return str(embed.info().get("model") or "")
    except Exception:  # noqa: BLE001
        return "?"


def _provider_field(embed, key: str) -> str:
    try:
        value = embed.info().get(key)
        return str(value) if value else "-"
    except Exception:  # noqa: BLE001
        return "-"


def _probe_dimension(embed) -> int | None:
    """Embed one probe text to learn the active model's vector dimension."""
    try:
        vec = embed.embed_texts(["متن"])
        if vec and isinstance(vec[0], (list, tuple)):
            return len(vec[0])
    except Exception as exc:  # noqa: BLE001
        logger.error("[EMBEDDING] probe dimension failed: %s", exc)
    return None


def _safe_embedding_info(settings) -> dict:
    """Embedding provider summary with a status flag; never raises."""
    from app.providers.embeddings import get_embedding_provider

    base = {
        "provider": settings.embedding_provider,
        "model": getattr(settings, "local_embedding_model", "") or "",
        "device": "",
        "dimension": None,
        "status": "unknown",
    }
    try:
        provider = get_embedding_provider()
        info = provider.info()
        base.update({k: v for k, v in info.items() if k in base or k in ("path", "gpu")})
        status = info.get("status")
        base["status"] = status if status in ("ok", "error") else ("ok" if info.get("provider") else "error")
        if base["status"] != "ok" and not base.get("detail"):
            base["detail"] = info.get("detail") or "embedding model failed to load"
        return base
    except Exception as exc:  # noqa: BLE001
        base["status"] = "error"
        base["detail"] = str(exc)
        model = base.get("model") or "BAAI/bge-m3"
        if settings.embedding_provider.strip().lower() == "local":
            logger.error("[EMBEDDING] Model %s was not found locally. Please copy/download the model on the Remote Server.\n%s", model, exc)
        return base


def _coerce_date(value: str) -> str | None:
    """Normalize a date/datetime string to a ``YYYY-MM-DD`` marker."""
    if not value:
        return None
    s = str(value).strip()
    if not s:
        return None
    for fmt in (
        "%Y/%m/%d", "%Y-%m-%d", "%Y%m%d", "%Y/%m/%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S.%f",
    ):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    # Last-chance: strip leading non-date characters (e.g. "-" for negatives).
    return s[:10]


def _build_range_where(field: str, start_date: str | None, end_date: str | None) -> list[dict]:
    """Build a list of Chroma range operator clauses for a date metadata field.

    Chroma's ``$gte``/``$lte`` only accept **numeric** operands, so we filter on
    the ``date_num`` metadata (integer YYYYMMDD) derived from the ``date`` field.
    Each operator must be its own operator expression; multiple ranges are
    combined with ``$and``. ``field`` is only used for the message/log clarity.
    """
    clauses: list[dict] = []
    if start_date:
        start_num = _to_yyyymmdd(start_date)
        if start_num is not None:
            clauses.append({"date_num": {"$gte": start_num}})
    if end_date:
        end_num = _to_yyyymmdd(end_date)
        if end_num is not None:
            clauses.append({"date_num": {"$lte": end_num}})
    return clauses


def _to_yyyymmdd(value: str | None) -> int | None:
    if not value:
        return None
    digits = str(value).replace("-", "").replace("/", "")[:8]
    if digits.isdigit() and len(digits) == 8:
        return int(digits)
    iso = _coerce_date(value)
    if iso:
        return int(iso.replace("-", ""))
    return None


def _merge_where(equality: dict, range_clauses: list[dict] | None) -> dict | None:
    """Combine equality filters and range clauses into a single Chroma where.

    Returns ``None`` when nothing to filter on (matches the store's convention).
    """
    parts: list[dict] = []
    for k, v in (equality or {}).items():
        if v is None:
            continue
        parts.append({k: {"$eq": v}})
    for clause in range_clauses or []:
        parts.append(clause)
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    return {"$and": parts}


def _in_date_range(value: Any, start_date: str | None, end_date: str | None) -> bool:
    """Post-filter a record's ``date`` metadata against the range (safety net)."""
    if not start_date and not end_date:
        return True
    if value is None:
        return False
    d = _coerce_date(str(value))
    if not d:
        return False
    if start_date and d < start_date:
        return False
    if end_date and d > end_date:
        return False
    return True


def _qi(value: str) -> str:
    return "[" + value.replace("]", "]]") + "]"


def _clean_key(col: str) -> str:
    return str(col).replace(" ", "_")


def _looks_like_id(names: list[str], table: str | None = None) -> str | None:
    lowered = {n.lower(): n for n in names}
    for cand in ("id", "incident_id", "row_id", "record_id", "code"):
        if cand in lowered:
            return lowered[cand]
    if table:
        base = table.lower().strip() + "id"  # e.g. incident -> incidentid
        if base in lowered:
            return lowered[base]
    # Fallback: first column whose name ends with 'id' (a likely identifier).
    for n in names:
        if n.lower().endswith("id"):
            return n
    return None


def _unique_order(iterable) -> list[str]:
    seen = set()
    out = []
    for item in iterable:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _record_id(row: dict, id_col: str | None) -> str | None:
    if not id_col:
        return None
    val = row.get(id_col)
    if val is None:
        return None
    return str(val) if not isinstance(val, _META_ALLOWED) else str(val)


def _build_document_text(row: dict, text_cols: list[str]) -> str:
    lines = []
    for col in text_cols:
        val = row.get(col)
        if val is None:
            continue
        lines.append(f"{col.replace('_', ' ')}: {val}")
    return "\n".join(lines).strip()


def _fingerprint(row: dict) -> str:
    payload = json.dumps(row, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.md5(payload.encode("utf-8")).hexdigest()  # noqa: S324 - only for stable id
