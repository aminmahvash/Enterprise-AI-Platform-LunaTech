"""The SQL-free switch uses a separate server-gated endpoint."""
from __future__ import annotations

from uuid import UUID

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.core.auth import get_authorized_principal

ORIGIN = "http://127.0.0.1:18006"


class TurnInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    enabled: StrictBool
    question: str | None = Field(default=None, min_length=1, max_length=600)
    session_id: UUID | None = None
    choice: UUID | None = None

    @model_validator(mode="after")
    def validate_turn(self):
        if bool(self.question) == bool(self.choice) or self.choice and not self.session_id:
            raise ValueError("Supply a question or a choice with a session")
        if self.question and any(ord(char) < 32 and char not in "\t\n\r" for char in self.question):
            raise ValueError("Invalid question")
        return self


def install(app, settings, service):
    @app.post("/api/text2sql")
    def turn(body: TurnInput, request: Request, principal=Depends(get_authorized_principal)):
        if (request.client is None or request.client.host != "127.0.0.1"
                or request.headers.get("host") != "127.0.0.1:18006"
                or request.headers.get("origin") != ORIGIN
                or any(name in request.headers for name in ("forwarded", "x-forwarded-for", "x-forwarded-host"))):
            raise HTTPException(403, "درخواست باید از رابط محلی ۱۸۰۰۶ ارسال شود.")
        if not settings.text2sql_enabled or not body.enabled:
            raise HTTPException(404, "حالت SQL آزاد خاموش است.")
        return service.turn(principal, body.question, str(body.session_id) if body.session_id else None,
                            str(body.choice) if body.choice else None)
