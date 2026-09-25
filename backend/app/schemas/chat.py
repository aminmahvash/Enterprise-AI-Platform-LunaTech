"""Schemas for chat endpoints."""

from typing import Any

from pydantic import BaseModel, Field, model_validator


class ChatRequest(BaseModel):
    question: str
    # file_id is retained for clients using the original single-file API.
    file_id: str | None = None
    file_ids: list[str] = Field(default_factory=list)
    all_files: bool = False
    max_tokens: int | None = None
    session_id: str | None = None
    stream: bool = False
    # auto uses DEFAULT_PROVIDER; local/cloud explicitly select the provider.
    provider_mode: str = "auto"
    # optional explicit model id (from the model catalog).
    model: str | None = None
    # optional base64/jpeg image for vision-capable models.
    image_b64: str | None = None
    # Client-generated id used only to cancel a live local stream.
    request_id: str | None = None
    # UI time-range filter applied to SQL retrieval. One of
    # 7d|30d|90d|365d|all. Textual and UI windows are intersected server-side.
    date_filter: str | None = None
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
        if self.provider_mode not in {"auto", "local", "cloud"}:
            raise ValueError("provider_mode باید یکی از auto، local یا cloud باشد.")
        if self.date_filter is not None:
            self.date_filter = self.date_filter.strip().lower() or "all"
            if self.date_filter not in {"7d", "30d", "90d", "365d", "all"}:
                raise ValueError("date_filter باید یکی از 7d، 30d، 90d، 365d یا all باشد.")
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
