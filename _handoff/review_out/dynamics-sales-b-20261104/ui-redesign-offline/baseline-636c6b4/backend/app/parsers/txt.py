"""Plain text file extraction."""

from pathlib import Path

from app.parsers.base import BaseParser, FileKind, ParsedFile


class TXTParser(BaseParser):
    def parse(self, file_path: str) -> ParsedFile:
        path = Path(file_path)
        content = path.read_text(encoding="utf-8", errors="replace").strip()
        return ParsedFile(kind=FileKind.TEXT, content=content)