"""The SQL-free switch uses a separate server-gated endpoint."""
from __future__ import annotations

from uuid import UUID

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.core.auth import get_authorized_principal

ORIGIN = "http://127.0.0.1:18006"
PATH = "/api/text2sql"


class TurnInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    enabled: StrictBool
    question: str | None = Field(default=None, min_length=1, max_length=600)
    session_id: UUID | None = None
    choice: UUID | None = None
    provider_mode: str | None = Field(default=None, max_length=30)
    model: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_turn(self):
        if bool(self.question) == bool(self.choice) or self.choice and not self.session_id:
            raise ValueError("Supply a question or a choice with a session")
        if self.question and any(ord(char) < 32 and char not in "\t\n\r" for char in self.question):
            raise ValueError("Invalid question")
        return self


def install(app, settings, service, *, owner_session=False):
    @app.get(PATH + "/status")
    def status(request: Request, principal=Depends(get_authorized_principal)):
        if (getattr(request.state, "authenticated_principal", None) != principal
                or principal.auth_source != "local_owner_session"):
            raise HTTPException(403, "نشست مالک لازم است.")
        from app.text2sql.runtime_flags import effective_flags
        manager = getattr(service, "schema_manager", None)
        return {"flags": effective_flags(settings), "active_schema": manager.version() if manager else None}

    @app.post(PATH)
    def turn(body: TurnInput, request: Request, principal=Depends(get_authorized_principal)):
        if owner_session and (getattr(request.state, "authenticated_principal", None) != principal
                              or principal.auth_source != "local_owner_session"):
            raise HTTPException(403, "نشست مالک برای این درخواست تأیید نشده است.")
        if not owner_session and (request.client is None or request.client.host != "127.0.0.1"
                or request.headers.get("host") != "127.0.0.1:18006"
                or request.headers.get("origin") != ORIGIN
                or any(name in request.headers for name in ("forwarded", "x-forwarded-for", "x-forwarded-host"))):
            raise HTTPException(403, "درخواست باید از رابط محلی ۱۸۰۰۶ ارسال شود.")
        if not settings.text2sql_enabled or not body.enabled:
            raise HTTPException(404, "حالت SQL آزاد خاموش است.")
        return service.turn(principal, body.question, str(body.session_id) if body.session_id else None,
                            str(body.choice) if body.choice else None,
                            selection=(body.provider_mode, body.model) if owner_session else None)
