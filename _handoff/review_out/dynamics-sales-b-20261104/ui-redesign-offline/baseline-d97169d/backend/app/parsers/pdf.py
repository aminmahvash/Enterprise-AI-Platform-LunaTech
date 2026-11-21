"""PDF text extraction."""

from pathlib import Path

from app.parsers.base import BaseParser, FileKind, ParsedFile


class PDFParser(BaseParser):
    def parse(self, file_path: str) -> ParsedFile:
        try:
            from pypdf import PdfReader
        except ImportError:
            raise RuntimeError("pypdf is not installed. Install project dependencies first.")

        reader = PdfReader(file_path)
        pages: list[str] = []
        texts: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            texts.append(text)
            # Preserve the physical page index even when extraction returns
            # no text for a page; RAG skips empty pages but citations retain
            # their original page number.
            pages.append(text)
        content = "\n\n".join(texts).strip()
        return ParsedFile(
            kind=FileKind.TEXT,
            content=content,
            pages=pages,
            row_count=len(reader.pages),
        )
