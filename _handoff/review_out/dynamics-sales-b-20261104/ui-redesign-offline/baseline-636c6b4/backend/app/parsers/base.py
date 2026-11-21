"""Base classes for file parsers.

Parsing is kept fully independent from AI and analytics. Each parser turns
a raw file path into a `ParsedFile` that downstream modules (RAG for text,
analytics for tabular) can consume.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum


class FileKind(str, Enum):
    TEXT = "text"
    TABULAR = "tabular"


@dataclass
class ParsedFile:
    kind: FileKind
    content: str = ""
    columns: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    row_count: int = 0
    # page -> text, used for PDF to carry page numbers through RAG chunks
    pages: list[str] = field(default_factory=list)


class BaseParser(ABC):
    """Interface every file parser must implement."""

    @abstractmethod
    def parse(self, file_path: str) -> ParsedFile:
        ...