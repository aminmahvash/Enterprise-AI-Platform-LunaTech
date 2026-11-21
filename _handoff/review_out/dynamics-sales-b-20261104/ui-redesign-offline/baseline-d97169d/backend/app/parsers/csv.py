"""Structured CSV parsing into rows/columns for analytics."""

from pathlib import Path

import pandas as pd

from app.parsers.base import BaseParser, FileKind, ParsedFile


class CSVParser(BaseParser):
    def parse(self, file_path: str) -> ParsedFile:
        df = pd.read_csv(file_path)
        return _df_to_parsed(df)


def _df_to_parsed(df: pd.DataFrame) -> ParsedFile:
    df = df.fillna("")
    columns = [str(c) for c in df.columns]
    rows = [dict(zip(columns, r)) for r in df.itertuples(index=False, name=None)]
    return ParsedFile(
        kind=FileKind.TABULAR,
        columns=columns,
        rows=rows,
        row_count=len(df),
    )