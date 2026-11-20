"""Application configuration loaded from environment variables.

No secrets or hard-coded provider values live in the source code.
All settings are read from environment / .env files.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

import math


BASE_DIR = Path(__file__).resolve().parent.parent.parent  # backend/
PROJECT_ROOT = BASE_DIR.parent
OWNER_SQL_MAX_ROWS = 50


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # -- App ---
    app_name: str = "Enterprise AI Platform"
    app_version: str = "0.1.0"
    debug: bool = False
    cors_origins: str = "*"

    # -- Server --
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000

    # -- Storage / Data paths (relative to project root) --
    upload_dir: str = str(PROJECT_ROOT / "storage" / "uploads")
    data_dir: str = str(PROJECT_ROOT / "data")
    vector_store_path: str = str(PROJECT_ROOT / "data" / "vectorstore")

    # -- Upload constraints --
    max_upload_size_mb: int = 20
    allowed_extensions: str = ".pdf,.txt,.docx,.csv,.xlsx,.xls"

    # -- Token / generation defaults --
    # Cloud simple-question budget. Short/direct answers for free-form asks.
    # Exposed as (none) / default; users can still override per request.
    default_max_tokens: int = 300
    # Separate bounded budget for an explanatory public answer; SQL unchanged.
    general_chat_max_tokens: int = Field(default=2048, ge=128, le=4096)
    general_chat_detail_max_tokens: int = Field(default=4096, ge=2048, le=4096)
    # Budget for "complete/detailed" and heavy-analysis cloud answers. Raised
    # high enough that a genuinely comprehensive answer can actually be
    # produced instead of being cut off. Exposed as COMPLEX_TASK_MAX_TOKENS.
    complex_task_max_tokens: int = 4096
    # Reasoning models spend this shared completion budget on hidden reasoning
    # and visible text. Keep it configurable for the deployed model/provider.
    reasoning_min_completion_tokens: int = 2048
    # Used only when a reasoning model ends with finish_reason=length and no
    # visible text was returned.
    reasoning_retry_completion_tokens: int = 4096

    # -- Default AI provider / hybrid routing --
    # Possible values: local, openai, gemini, anthropic
    default_provider: str = "local"
    # Providers used for specific task categories. Leave empty to fall back to default.
    sensitive_data_provider: str = ""          # e.g. "local"
    complex_task_provider: str = ""            # e.g. "openai"
    embedding_provider: str = "local"          # local | openai

    # -- Local model (Ollama) --
    ollama_base_url: str = "http://localhost:11434"
    # Default (text) local model for ordinary questions / RAG.
    ollama_model: str = "qwen2.5:14b"
    # Local vision model for image chat.
    ollama_vision_model: str = "qwen2.5vl:7b"
    # Local dashboard / HTML generation model.
    ollama_dashboard_model: str = "MHKetbi/UIGEN-T1-Qwen-14:latest"
    ollama_embedding_model: str = "nomic-embed-text"
    # Number of CPU threads for Ollama. "0" => let Ollama use the machine's
    # full CPU; a positive value pins it. Exposed as OLLAMA_NUM_THREADS.
    ollama_num_threads: int = 0
    # Output ceiling (num_predict / max_tokens) for local models. We never
    # truncate below this so long answers are not cut off. When the model and
    # CPU allow, raise it (e.g. 8192) for "complete/detailed" answers.
    ollama_max_tokens: int = 8192
    # Timeout (seconds) for Ollama HTTP calls. CPU inference of models like
    # Qwen2.5:14b is much slower than cloud APIs, so a generous value avoids
    # httpx.ReadTimeout. Exposed as OLLAMA_TIMEOUT.
    ollama_timeout: int = 0  # 0 => no timeout (wait indefinitely)
    # Separate, configurable connect/read timeouts for the streaming path.
    # ``ollama_read_timeout`` covers the gap between streamed chunks; for a
    # long on-prem generation it must be large (0 => never cut). Exposed as
    # OLLAMA_CONNECT_TIMEOUT / OLLAMA_READ_TIMEOUT.
    ollama_connect_timeout: int = 15
    # Interim default 90s (finite): 0/None/negative mean "never cut", which
    # leaves abandoned pumps unbounded. 90 is a test assumption (prefill up
    # to ~60s), not a measurement. Exposed as OLLAMA_READ_TIMEOUT.
    ollama_read_timeout: int = 90
    # Explicit DEVELOPMENT-ONLY unlimited wait for local Ollama on CPU.
    # Default OFF. When True AND the selected provider is local Ollama:
    #   - the provider-buffer collection deadline is disabled (None), and
    #   - the HTTP read timeout on the normal + streaming paths is disabled
    #     (read=None) while the connect timeout is preserved.
    # It never affects cloud providers or the default behaviour.
    # Exposed as OLLAMA_DEV_UNLIMITED_WAIT. WARNING: dev only, never enable
    # in production: a hung model then holds its slot indefinitely.
    ollama_dev_unlimited_wait: bool = False
    # Optional value forwarded to Ollama's ``keep_alive`` request field.
    # Must be a duration with a UNIT (e.g. "15m", "1h", "24h") or "0".
    # NOTE: this Ollama build REJECTS the unitless "-1" (→ HTTP 400
    # "time: missing unit in duration -1"), so we use a long bounded value:
    # "24h" keeps the model resident ~all day, avoiding the multi-minute cold
    # reload of qwen2.5:14b after idle. Empty defers to the Ollama server
    # default (5m), which unloads the model and caused the observed lag.
    ollama_keep_alive: str = "24h"
    # Optional lightweight startup warm-up. It preloads the default model in a
    # background thread; disabled by default to avoid consuming CPU/RAM
    # unexpectedly at startup.
    ollama_warmup_enabled: bool = False
    # Ceiling (seconds) for the background warm-up HTTP call. A cold 14B model
    # load on CPU can take minutes, far beyond a short default timeout.
    ollama_warmup_timeout: int = 600
    # Cache TTL (seconds) for Ollama model discovery.
    ollama_discovery_ttl: int = 60

    # -- Local embeddings (BGE-M3 via sentence-transformers) --
    # Default local embedding model. BGE-M3 produces 1024-dim dense vectors and
    # runs fully on-premise (no embedding API). It is EXPECTED to be downloaded
    # once on the deploying (Remote) server and reused from the HF cache.
    local_embedding_model: str = "BAAI/bge-m3"
    # Optional explicit path to the local model. When set it is loaded directly
    # from that path; when empty the Hugging Face cache is used. Set HF_HUB_OFFLINE=1
    # / TRANSFORMERS_OFFLINE=1 to forbid any network call during load.
    local_model_path: str = ""
    # Model input batch size used while embedding KB documents.
    embedding_batch_size: int = 16
    # Optional forced device ("cuda"/"cpu"). Empty => auto (cuda > mps > cpu).
    embedding_device: str = ""
    # Legacy local embedding model name (used only by EMBEDDING_PROVIDER=sentence_transformers).
    sentence_transformer_model: str = "paraphrase-multilingual-MiniLM-L12-v2"

    # -- OpenAI --
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    # Read timeout (seconds) for Cloud streaming. 0 => never cut an extended
    # generation. Exposed as OPENAI_STREAM_READ_TIMEOUT.
    openai_stream_read_timeout: int = 0

    # -- Gemini --
    gemini_api_key: str = ""
    gemini_experimental_enabled: bool = False
    gemini_synthetic_fixture: bool = False
    gemini_base_url: str = "https://generativelanguage.googleapis.com"
    gemini_model: str = ""  # Must be explicitly configured; never choose a cloud model.

    # -- Anthropic --
    anthropic_api_key: str = ""
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_model: str = "claude-3-5-haiku-latest"

    # -- ChromaDB --
    chroma_collection: str = "enterprise_ai_docs"

    # -- SQL Server (incident RAG data source, read-only) --
    sql_host: str = ""
    sql_port: int = 1433
    sql_database: str = ""
    sql_username: str = ""
    sql_password: str = ""
    # windows | sql. Default windows (Windows Authentication / Trusted_Connection).
    sql_auth_mode: str = "windows"
    sql_driver: str = ""  # empty => auto-detect among installed ODBC drivers
    sql_encrypt: str = "no"
    sql_trust_server_certificate: str = "yes"
    sql_connect_timeout: int = 10

    # -- SQL Server (generic, read-only) --
    # Default database/table used when a request does not specify one. The
    # pipeline is fully generic: any database/table name can be passed at call
    # time via the API, these are only conveniences with "incident" as the
    # pre-configured validation target.
    sql_default_database: str = ""
    sql_default_table: str = "incident"
    # ``table`` whose primary-key column is consumed as the record identifier.
    # Left empty for auto-detection from INFORMATION_SCHEMA.
    sql_id_column: str = ""
    # ``table`` last-changed column used for incremental sync; empty => full/upsert
    # by diffing the previously indexed record ids.
    sql_updated_column: str = ""
    # Optional comma-separated column overrides applied when a request does not
    # specify columns explicitly. Empty => auto-detected text columns.
    sql_text_columns: str = ""
    sql_meta_columns: str = ""
    sql_sync_batch: int = 500

    # -- Global SQL Analytics (database-wide questions) --
    # Statement timeout (seconds) applied to every LLM-generated analytics
    # query, and the maximum number of rows returned to the LLM (result safety).
    sql_query_timeout: int = 30
    sql_max_rows: int = 200
    # TTL (seconds) for the cached schema metadata (tables/columns/primary keys)
    # used by the analytics pipeline. Keeps repeated questions from re-reading
    # INFORMATION_SCHEMA on every turn.
    sql_schema_cache_ttl: int = 120
    # Comma-separated candidate table names considered for database-wide
    # questions. Only tables that actually exist in INFORMATION_SCHEMA are used;
    # nothing is invented. Discovery is case-insensitive.
    sql_global_tables: str = "incident,account,contact,subject,contract"
    # Token budget for the SQL-generation and answer-generation LLM calls.
    sql_analytics_max_tokens: int = 1200

    # -- Generic SQL -> RAG (embedding / retrieval / answer) --
    # Single vector collection tagged by ``database`` and ``table`` metadata, so
    # retrieval can filter per table/database without per-table classes.
    chroma_sql_collection: str = "sql_rag"
    rag_sql_top_k: int = 5
    rag_sql_relevance_threshold: float = 1.4
    rag_sql_chunk_size: int = 1500
    rag_sql_chunk_overlap: int = 200
    rag_sync_state_path: str = str(PROJECT_ROOT / "data" / "rag_sync_state.json")

    # -- Text-to-SQL agent (multi-intent SQL-Agent with bounded repair loop) --
    # Enable/disable the whole module without touching the router logic.
    sql_agent_enabled: bool = True
    # Separate opt-in for the isolated 18006 prototype.
    text2sql_enabled: bool = False
    unified_chat_enabled: bool = False
    offline_rules_enabled: bool = False
    schema_builder_enabled: bool = False
    general_answer_active_only: bool = True
    clarify_buttons: bool = False
    dashboard_tab: bool = False
    dashboard_detail: bool = False
    source_chips: bool = False
    result_chart: bool = False
    schema_ai_fill: bool = False
    post_activate_check: bool = False
    default_time_createdon: bool = False
    fluent_answer_enabled: bool = False
    # Provider/model selection is delegated to HybridRouter (provider_mode is
    # forwarded from the caller); these settings only bound token/attempt
    # budgets so CPU inference stays predictable.
    sql_agent_provider_mode: str = "auto"
    # Separate from free-chat consent. Only a server-side approval can allow
    # the selected cloud profile to receive the approved catalog + question.
    # SQL rows, prior history and raw DB errors are never included.
    sql_agent_cloud_schema_approved: bool = False
    sql_agent_sql_max_tokens: int = 400
    sql_agent_repair_max_tokens: int = 400
    # Statement timeout (seconds) for every SQL Server execution.
    sql_agent_timeout: int = 15
    # Row cap enforced both by the executor and the validator (forces a
    # TOP N when the generated SQL has neither TOP nor a bare aggregate).
    sql_agent_max_rows: int = 200
    # Hard ceiling on LLM calls: generation + at most ONE corrective call
    # (JSON retry OR repair -- the shared per-request correction slot).
    sql_agent_max_sql_executions: int = 2
    # Maximum queries per LLM generation (prompt contract: "حداکثر ۳ کوئری").
    sql_agent_max_queries: int = 3
    # Maximum characters accepted for a single generated SQL statement.
    sql_agent_max_sql_length: int = 4000
    # Required independent, permission-verified connection for SQL_AGENT.
    # Never falls back to SQL_USERNAME/SQL_PASSWORD or logs this secret.
    sql_agent_readonly_dsn: str = ""
    # JSON Lines structured log for every question handled by the agent.
    sql_agent_log_path: str = str(PROJECT_ROOT / "data" / "logs" / "sql_agent.jsonl")

    # -- Streaming sanitized delivery (interim conservative defaults) --
    # The provider stream path buffers raw model text and delivers only the
    # whole-buffer-masked answer (see ChatService provider section). These
    # caps are a documented interim decision: no magic numbers live in the
    # service/router; tune them with deployment evidence.
    # Max raw provider characters retained per stream (chars).
    stream_buffer_max_chars: int = 20000
    # Wall-clock budget (seconds) for collecting one provider stream.
    stream_buffer_timeout_seconds: float = 60.0
    # Handoff queue between the SSE producer thread and the response
    # generator (events, not chars).
    stream_queue_maxsize: int = 100
    # Timeout (seconds) for one handoff put/get slice.
    stream_queue_timeout_seconds: float = 5.0
    # Concurrent live streams per process; exhaustion fails closed (503).
    stream_max_concurrent: int = 32
    # Timeout (seconds) to acquire a stream slot.
    stream_slot_timeout_seconds: float = 5.0
    # -- Provider admission (interim conservative dev/test values) --
    # Shared by /ask and stream: at most one active model generation per
    # process with two bounded waiters; further callers fail fast. These
    # numbers are NOT a capacity benchmark and NOT final production
    # approval (see the phase report). Units noted per field.
    # Max simultaneous model generations in this process (count).
    provider_max_inflight: int = 1
    # Max callers waiting for a provider slot, shared across transports.
    provider_max_waiters: int = 2
    # Max seconds a waiter waits for a provider slot (seconds).
    provider_acquire_timeout_seconds: float = 10.0
    # Slow-consumer policy: sustained full-queue stall (seconds) before a
    # controlled consumer_stalled failure; stalled transport send (seconds).
    consumer_queue_stall_timeout_seconds: float = 5.0
    transport_send_timeout_seconds: float = 10.0
    # Byte caps (bytes; UTF-8 length for text, never RSS).
    # Max raw bytes of one provider chunk.
    read_chunk_max_bytes: int = 16384
    # Max bytes of one provider frame/line.
    provider_frame_or_line_max_bytes: int = 262144
    # Max queued payload bytes per payload queue.
    queued_payload_max_bytes: int = 262144
    # Max accumulated collected output bytes.
    collected_output_max_bytes: int = 2097152

    # -- Pilot Security Boundaries (Package 1) --
    pilot_mode: bool = True
    pilot_dynamic_local_models: bool = False
    pilot_incident_status_templates: bool = False
    pilot_allow_files: bool = False
    pilot_allowed_providers: str = "local"
    pilot_allowed_models: str = "qwen2.5:14b,qwen2.5vl:7b,MHKetbi/UIGEN-T1-Qwen-14:latest,nomic-embed-text,BAAI/bge-m3"
    pilot_allowed_ollama_urls: str = "http://localhost:11434,http://127.0.0.1:11434"
    pilot_allowlist_json: str = ""
    pilot_dev_stub_auth: bool = False
    environment: str = "production"

    @property
    def sql_server_address(self) -> str:
        """host[,port] fragment used by the ODBC server attribute."""
        port = self.sql_port or 1433
        if port != 1433:
            return f"{self.sql_host},{port}"
        return self.sql_host

    @property
    def sql_text_column_list(self) -> list[str]:
        return [c.strip() for c in self.sql_text_columns.split(",") if c.strip()]

    @property
    def sql_meta_column_list(self) -> list[str]:
        return [c.strip() for c in self.sql_meta_columns.split(",") if c.strip()]

    @property
    def sql_global_table_list(self) -> list[str]:
        return [c.strip() for c in self.sql_global_tables.split(",") if c.strip()]

    @model_validator(mode="after")
    def _resolve_paths(self):
        """Resolve relative storage paths against PROJECT_ROOT.

        An .env may set paths like ./data (relative to the working directory).
        To be independent of where uvicorn is launched (IIS / NSSM / service),
        relative paths are rebased onto the project root; absolute paths are
        kept unchanged.
        """
        for attr in ("upload_dir", "data_dir", "vector_store_path", "rag_sync_state_path", "sql_agent_log_path"):
            raw = getattr(self, attr)
            if raw and not Path(raw).is_absolute():
                setattr(self, attr, str((PROJECT_ROOT / raw).resolve()))
        return self

    @model_validator(mode="after")
    def _validate_streaming_caps(self):
        """Fail fast on invalid streaming/provider capacity values.

        Zero, negative, None or non-finite numbers are rejected instead of
        being silently replaced by defaults: an unlimited read timeout or a
        zero-capacity gate must be an explicit, reviewed decision, never an
        accident of configuration. This includes an explicit ``0`` for
        ``ollama_read_timeout`` (the former "never cut" spelling).
        """
        positive_ints = (
            "stream_buffer_max_chars", "stream_queue_maxsize",
            "stream_max_concurrent", "provider_max_inflight",
            "provider_max_waiters", "read_chunk_max_bytes",
            "provider_frame_or_line_max_bytes", "queued_payload_max_bytes",
            "collected_output_max_bytes",
        )
        positive_floats = (
            "stream_buffer_timeout_seconds", "stream_queue_timeout_seconds",
            "stream_slot_timeout_seconds", "provider_acquire_timeout_seconds",
            "consumer_queue_stall_timeout_seconds", "transport_send_timeout_seconds",
            "ollama_read_timeout",
        )
        for attr in positive_ints:
            value = getattr(self, attr)
            if value is None or not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{attr} must be a positive integer.")
        for attr in positive_floats:
            value = getattr(self, attr)
            if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{attr} must be a positive number.")
            if not math.isfinite(float(value)) or float(value) <= 0:
                raise ValueError(f"{attr} must be a positive finite number.")
        return self

    @model_validator(mode="after")
    def _validate_pilot_security(self):
        env_clean = (getattr(self, "environment", "") or "production").strip().lower()
        if self.pilot_dev_stub_auth and env_clean != "development":
            raise ValueError(
                "FATAL: pilot_dev_stub_auth is strictly forbidden in production. "
                "It requires an explicit environment='development' and intentional activation."
            )
        return self

    @property
    def pilot_allowed_provider_set(self) -> set[str]:
        return {p.strip().lower() for p in self.pilot_allowed_providers.split(",") if p.strip()}

    @property
    def pilot_allowed_model_set(self) -> set[str]:
        return {m.strip() for m in self.pilot_allowed_models.split(",") if m.strip()}

    @property
    def pilot_allowed_ollama_url_set(self) -> set[str]:
        return {u.strip().rstrip("/") for u in self.pilot_allowed_ollama_urls.split(",") if u.strip()}

    @property
    def max_upload_bytes(self) -> str:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def allowed_extension_set(self) -> set[str]:
        return {ext.strip().lower() for ext in self.allowed_extensions.split(",") if ext.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
