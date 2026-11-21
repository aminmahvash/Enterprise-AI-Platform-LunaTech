"""Pydantic schemas shared across API endpoints."""

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    default_provider: str
    sql: dict | None = None
    ollama: dict | None = None