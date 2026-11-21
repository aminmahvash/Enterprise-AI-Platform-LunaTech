"""Analytics engine interface.

Tabular analytics is kept separate from both RAG and model providers so it
can grow (filtering, aggregation, sorting, grouping, statistics, charts)
without affecting the rest of the system.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class AnalyticsResult:
    answer: str
    table: dict | None = None          # rendered table (columns/rows) for the UI
    operation: str = ""


class AnalyticsEngine(ABC):
    @abstractmethod
    def analyze(
        self,
        question: str,
        columns: list[str],
        rows: list[dict],
        filename: str,
    ) -> AnalyticsResult:
        ...