"""Word document (.docx) text extraction."""

from app.parsers.base import BaseParser, FileKind, ParsedFile


class DocxParser(BaseParser):
    def parse(self, file_path: str) -> ParsedFile:
        try:
            from docx import Document
        except ImportError:
            raise RuntimeError("python-docx is not installed. Install project dependencies first.")

        document = Document(file_path)
        parts: list[str] = []

        # Extract paragraphs.
        for paragraph in document.paragraphs:
            text = (paragraph.text or "").strip()
            if text:
                parts.append(text)

        # Extract table cell text so tabular content is not lost.
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))

        content = "\n".join(parts).strip()
        return ParsedFile(kind=FileKind.TEXT, content=content)
