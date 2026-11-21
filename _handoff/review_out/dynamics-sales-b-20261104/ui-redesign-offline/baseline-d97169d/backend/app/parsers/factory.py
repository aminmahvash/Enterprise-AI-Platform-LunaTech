"""Parser factory mapping file extensions to concrete parsers."""

from pathlib import Path

from app.parsers.base import BaseParser, FileKind
from app.parsers.csv import CSVParser
from app.parsers.docx import DocxParser
from app.parsers.excel import ExcelParser
from app.parsers.pdf import PDFParser
from app.parsers.txt import TXTParser

_PARSERS = {
    ".pdf": PDFParser,
    ".txt": TXTParser,
    ".docx": DocxParser,
    ".csv": CSVParser,
    ".xlsx": ExcelParser,
    ".xls": ExcelParser,
}


class ParserFactory:
    def get_parser(self, file_path: str) -> BaseParser:
        ext = Path(file_path).suffix.lower()
        cls = _PARSERS.get(ext)
        if cls is None:
            raise ValueError(f"Unsupported file type: {ext}")
        return cls()

    def is_tabular(self, file_path: str) -> bool:
        ext = Path(file_path).suffix.lower()
        return _PARSERS.get(ext) in (CSVParser, ExcelParser)

    def supported_extensions(self) -> list[str]:
        return list(_PARSERS)