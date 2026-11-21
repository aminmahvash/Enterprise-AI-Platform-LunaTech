"""End-to-end service-path test for deterministic relative date counts.

No live SQL/LLM is contacted. It runs QuestionRouter -> ChatService handler ->
IncidentSqlService parameterized date-range method using the real service code
and a fake read-only DB client.
"""

from __future__ import annotations

import sys
from datetime import date
from types import SimpleNamespace

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import app.services.question_router as question_router_module
from app.services.chat_service import ChatService
from app.services.incident_sql import IncidentSqlService
from app.services.question_router import QuestionRoute, QuestionRouter
from app.services.timefilter import resolve_effective_range


class FakeClient:
    def __init__(self) -> None:
        self.calls = []

    def resolve_table(self, table, database=None):
        return "Incident"

    def schema(self, table, database=None):
        return SimpleNamespace(columns=[
            {"name": "TicketNumber"}, {"name": "CreatedOn"},
            {"name": "Title"}, {"name": "OwnerIdName"}, {"name": "CustomerIdName"},
        ])

    def qualified_table(self, table, database=None):
        return "[LunaGroup_MSCRM].[dbo].[Incident]"

    def exec_readonly(self, sql, params=None, max_rows=None, timeout=None):
        self.calls.append((sql, list(params or []), max_rows, timeout))
        return {"columns": ["total_count"], "rows": [{"total_count": 42}], "truncated": False}


def main() -> int:
    fixed_router = QuestionRouter()
    original_get_router = question_router_module.get_question_router
    question_router_module.get_question_router = lambda: _FixedTodayRouter(fixed_router)
    try:
        settings = SimpleNamespace(
            sql_default_database="LunaGroup_MSCRM",
            sql_database="",
            sql_default_table="incident",
            sql_query_timeout=30,
        )
        fake_client = FakeClient()
        incident_service = IncidentSqlService(settings=settings, client=fake_client)

        chat = object.__new__(ChatService)
        chat._settings = settings
        chat._incident_sql_service = incident_service
        chat._sessions = SimpleNamespace(append=lambda *args: None)
        chat._router = None

        result = chat._maybe_answer_incident_sql(
            "این هفته چند تیکت ثبت شده است؟",
            history=[],
            session_id="e2e",
            request_id="relative-date-test",
            effective_range=resolve_effective_range("این هفته چند تیکت ثبت شده است؟", "all", date(2026, 9, 2)),
        )
        assert result is not None
        assert result.kind == "incident_sql"
        assert result.table["rows"][0]["total_count"] == 42
        assert "42" in result.answer
        sql, params, max_rows, timeout = fake_client.calls[-1]
        assert "[CreatedOn] >= ? AND [CreatedOn] < ?" in sql
        assert params == ["2026-08-29", "2026-09-03"]
        assert max_rows == 1 and timeout == 30
        assert "2026-08-29" not in sql and "2026-09-03" not in sql
        print("PASS E2E relative date: route -> parameterized SQL -> integer answer=42")
        return 0
    finally:
        question_router_module.get_question_router = original_get_router


class _FixedTodayRouter:
    def __init__(self, router: QuestionRouter) -> None:
        self._router = router

    def classify(self, question: str, **kwargs):
        decision = self._router.classify(question, today=date(2026, 9, 2), **kwargs)
        assert decision.route is QuestionRoute.INCIDENT_DATE_COUNT_SQL
        return decision


if __name__ == "__main__":
    raise SystemExit(main())
