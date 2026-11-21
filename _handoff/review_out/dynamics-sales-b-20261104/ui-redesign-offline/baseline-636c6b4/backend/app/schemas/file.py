"""Schemas for file endpoints."""

from pydantic import BaseModel


class FileOut(BaseModel):
    id: str
    filename: str
    extension: str
    kind: str
    size: int
    status: str
    error: str = ""
    created_at: str


class FileListResponse(BaseModel):
    files: list[FileOut]