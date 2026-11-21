"""Excel (.xlsx / .xls) parsing into rows/columns for analytics."""

import pandas as pd

from app.parsers.base import BaseParser, FileKind, ParsedFile
from app.parsers.csv import _df_to_parsed


class ExcelParser(BaseParser):
    def parse(self, file_path: str) -> ParsedFile:
        df = pd.read_excel(file_path)
        return _df_to_parsed(df)