"""Schemas for chat endpoints."""

from typing import Any

from pydantic import BaseModel, Field, model_validator


class TimeFilterSpec(BaseModel):
    preset: str | None = None
    start: str | None = None
    end: str | None = None
    field: str | None = None
    time_zone: str = "Asia/Tehran"


class ChatRequest(BaseModel):
    question: str
    fluent_result_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    cancel_fluent: bool = False
    fluent_status_only: bool = False
    candidate_id: str | None = Field(default=None, max_length=36)
    visible_result_id: str | None = Field(default=None,max_length=32,pattern=r'^[a-f0-9]{32}$')
    # file_id is retained for clients using the original single-file API.
    file_id: str | None = None
    file_ids: list[str] = Field(default_factory=list)
    all_files: bool = False
    max_tokens: int | None = None
    session_id: str | None = None
    stream: bool = False
    # auto uses DEFAULT_PROVIDER; local/cloud/openai/anthropic/gemini/custom select provider.
    provider_mode: str = "auto"
    # optional explicit model id (from the model catalog or connection settings).
    model: str | None = None
    # optional base64/jpeg image for vision-capable models.
    image_b64: str | None = None
    # Client-generated id used only to cancel a live local stream.
    request_id: str | None = None
    # Optional active connection profile id from Model Connection Settings
    connection_id: str | None = None
    # UI time-range filter applied to SQL retrieval. One of
    # 7d|30d|90d|365d|all. Textual and UI windows are intersected server-side.
    date_filter: str | None = None
    # Structured time filter object (Frozen Contract 1.1.0)
    time_filter: TimeFilterSpec | None = None
    # Client-side conversation history, OLDEST FIRST:
    #   [{"role": "user", "content": "آخرین تیکت چیه؟"},
    #  {"role": "assistant", "content": "آخرین تیکت CAS-03742-... است."}]
    # The frontend SHOULD send the last ~8 turns (user + assistant) on every
    # request so follow-up questions («توضیح بده»، «بیشتر») resolve to the
    # previous answer even after a backend restart or with a fresh session_id.
    # When omitted, the backend falls back to its in-memory session store.
    history: list[dict[str, str]] = Field(default_factory=list)

    @model_validator(mode="after")
    def normalize_file_selection(self):
        if self.file_id and self.file_id not in self.file_ids:
            self.file_ids.insert(0, self.file_id)
        self.file_ids = list(dict.fromkeys(file_id for file_id in self.file_ids if file_id))
        self.provider_mode = self.provider_mode.strip().lower()
        allowed_modes = {"auto", "local", "cloud", "gemini", "openai", "anthropic", "custom"}
        if self.provider_mode not in allowed_modes:
            raise ValueError(f"provider_mode باید یکی از {', '.join(sorted(allowed_modes))} باشد.")
        if self.date_filter is not None:
            self.date_filter = self.date_filter.strip().lower() or "all"
            if self.date_filter not in {"7d", "30d", "90d", "365d", "all"}:
                raise ValueError("date_filter باید یکی از 7d، 30d، 90d، 365d یا all باشد.")

        if self.time_filter is not None:
            if self.time_filter.preset:
                self.time_filter.preset = self.time_filter.preset.strip().lower()
                if self.time_filter.preset not in {"7d", "30d", "90d", "365d", "all"}:
                    raise ValueError("time_filter.preset باید یکی از 7d، 30d، 90d، 365d یا all باشد.")
                if self.date_filter and self.date_filter != "all" and self.time_filter.preset != "all" and self.date_filter != self.time_filter.preset:
                    raise ValueError("تعارض فیلتر زمانی: مقدار date_filter با time_filter.preset همخوانی ندارد.")
            if self.time_filter.start and self.time_filter.end:
                if str(self.time_filter.start) > str(self.time_filter.end):
                    raise ValueError("بازه زمانی نامعتبر: تاریخ شروع نمی‌تواند پس از تاریخ پایان باشد.")
            if self.time_filter.field:
                allowed_fields = {"created_on", "scheduled_end", "modified_on"}
                if self.time_filter.field.lower() not in allowed_fields:
                    raise ValueError(f"فیلد تاریخ نامعتبر: فیلد باید یکی از {', '.join(allowed_fields)} باشد.")
            if not self.date_filter and self.time_filter.preset:
                self.date_filter = self.time_filter.preset
        elif self.date_filter:
            self.time_filter = TimeFilterSpec(preset=self.date_filter)

        return self


class ChatResponse(BaseModel):
    answer: str
    kind: str
    sources: list[dict] = []
    table: dict[str, Any] | None = None
    meta: dict[str, Any] | None = None
    retrieved_count: int = 0
    scores: list[float] = []
    used_threshold: bool = False
    usage: dict[str, Any] | None = None
    provider: str = ""
    model: str = ""
    session_id: str = ""
    request_id: str = ""
    progress: str = ""
    elapsed_ms: int = 0
