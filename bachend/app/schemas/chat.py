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
    # today|7d|30d|60d|all (or empty = all). An explicit time window named in
    # the question itself always overrides this value.
    date_filter: str | None = None

    @model_validator(mode="after")
    def normalize_file_selection(self):
        if self.file_id and self.file_id not in self.file_ids:
            self.file_ids.insert(0, self.file_id)
        self.file_ids = list(dict.fromkeys(file_id for file_id in self.file_ids if file_id))
        self.provider_mode = self.provider_mode.strip().lower()
        if self.provider_mode not in {"auto", "local", "cloud"}:
            raise ValueError("provider_mode باید یکی از auto، local یا cloud باشد.")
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
    progress: str = ""
    elapsed_ms: int = 0
