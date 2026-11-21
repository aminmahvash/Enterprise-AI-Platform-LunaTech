"""Standalone unit tests for the SQL-Agent (no LLM, no SQL Server).

Covers:
  1) Correction-slot call ceilings with a scripted FakeProvider:
       a) first-time success                  -> exactly 1 LLM call
       b) bad JSON -> retry -> success        -> exactly 2 LLM calls
       c) exec error -> repair -> success     -> exactly 2 LLM calls, 2 exec rounds
       d) bad JSON -> retry ok -> exec error  -> NO third call (clean failure)
  2) Multi-intent routing of the new JSON contract:
       e) intent=CHAT / DOCS -> zero SQL executions, intent surfaced in meta
       f) clarify / R12 out-of-schema -> clarify surfaced, nothing executed
  3) Multi-query batch (R8): one generation, all queries executed, combined
     Persian answer built by the formatter (never an LLM).
  4) Validator: 6 allowed queries, 4 malicious rejections (incl. ";" and
     UPDATE and xp_cmdshell).
  5) Formatter: number / list / table / truncated + answer_type rendering
     (record lines, R9 difference).

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_sql_agent.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from app.providers.base import ModelResponse
from app.sql_agent.agent import SqlAgent, _gregorian_to_jalali
from app.sql_agent import prompts
from app.sql_agent.executor import ExecutionResult
from app.sql_agent.formatter import format_answer, format_results
from app.sql_agent.validator import SqlValidationError, validate_and_bound

_COUNT_OK = (
    '{"intent":"DATA","answer_type":"count","answer_fields":["cnt"],'
    '"sql":["SELECT COUNT(*) AS cnt FROM incident"],"clarify":null}'
)
_EXEC_ERROR_SQL = (
    '{"intent":"DATA","answer_type":"count","answer_fields":["cnt"],'
    '"sql":["SELECT COUNT(*) AS cnt FROM incident WHERE StateCode = 0"],"clarify":null}'
)
_REPAIR_OK = _COUNT_OK
_CHAT_OK = '{"intent":"CHAT","answer_type":"general","answer_fields":[],"sql":[],"clarify":null}'
_DOCS_OK = '{"intent":"DOCS","answer_type":"general","answer_fields":[],"sql":[],"clarify":null}'
_CLARIFY_OK = '{"intent":"DATA","answer_type":"general","answer_fields":[],"sql":[],"clarify":"کدام مشتری را منظور دارید؟"}'
_R12_OK = '{"intent":"DATA","answer_type":"general","answer_fields":[],"sql":[],"clarify":"این داده در CRM موجود نیست"}'
_MULTI_OK = (
    '{"intent":"DATA","answer_type":"list","answer_fields":["cnt","TicketNumber"],'
    '"sql":["SELECT COUNT(*) AS cnt FROM incident",'
    '"SELECT TOP 1 TicketNumber FROM incident ORDER BY CreatedOn DESC"],'
    '"clarify":null}'
)
_RECORD_OK = (
    '{"intent":"DATA","answer_type":"single_record","answer_fields":["TicketNumber","Title"],'
    '"sql":["SELECT TOP 1 TicketNumber, Title FROM incident ORDER BY CreatedOn DESC"],"clarify":null}'
)
_DIFF_OK = (
    '{"intent":"DATA","answer_type":"list","answer_fields":["maede","hossein"],'
    '"sql":["SELECT SUM(CASE WHEN OwnerIdName LIKE N\'%مائده%\' THEN 1 ELSE 0 END) AS maede, '
    "SUM(CASE WHEN OwnerIdName LIKE N'%حسین%' THEN 1 ELSE 0 END) AS hossein FROM incident\"],"
    '"clarify":null}'
)


class FakeProvider:
    """Returns scripted contents in order; counts generate() calls."""

    name = "fake"

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def generate(self, prompt: str, system: str | None = None, max_tokens: int | None = None, **kwargs) -> ModelResponse:
        self.calls += 1
        content = self._responses.pop(0) if self._responses else ""
        return ModelResponse(content=content, usage=None, provider=self.name, model="fake")


class FakeRouter:
    def __init__(self, provider: FakeProvider) -> None:
        self._provider = provider

    def get_selected_provider(self, *args, **kwargs) -> FakeProvider:
        return self._provider


class FakeExecutor:
    """Returns scripted ExecutionResults in order; counts execute() calls."""

    def __init__(self, results: list[ExecutionResult]) -> None:
        self._results = list(results)
        self.calls: list[str] = []

    def execute(self, sql: str) -> ExecutionResult:
        self.calls.append(sql)
        return self._results.pop(0) if self._results else ExecutionResult(
            ok=True, columns=[], rows=[], truncated=False, error="", elapsed_ms=0,
        )


def _settings() -> SimpleNamespace:
    tmp = Path(tempfile.mkdtemp(prefix="sql_agent_test_")) / "sql_agent.jsonl"
    return SimpleNamespace(
        sql_agent_enabled=True,
        sql_agent_provider_mode="auto",
        sql_agent_sql_max_tokens=400,
        sql_agent_repair_max_tokens=400,
        sql_agent_timeout=15,
        sql_agent_max_rows=200,
        sql_agent_max_sql_executions=2,
        sql_agent_max_queries=3,
        sql_agent_max_sql_length=4000,
        sql_agent_readonly_dsn="",
        sql_agent_log_path=str(tmp),
    )


def _ok_result(columns: list[str], rows: list[dict]) -> ExecutionResult:
    return ExecutionResult(ok=True, columns=columns, rows=rows, truncated=False, error="", elapsed_ms=1)


def _err_result(message: str) -> ExecutionResult:
    return ExecutionResult(ok=False, columns=[], rows=[], truncated=False, error=message, elapsed_ms=1)


def run_agent(provider: FakeProvider, executor: FakeExecutor, question: str = "سؤال آزمایشی") -> dict:
    agent = SqlAgent(settings=_settings(), router=FakeRouter(provider), executor=executor)
    from unittest.mock import patch
    # A synthetic executor grants no production CRM access. Authorization is
    # tested separately; this fixture exercises the real SQL/repair pipeline.
    with patch('app.sql_agent.catalog.require_pilot_data_access', return_value=None):
        return agent.answer(question, session_id="s1")


def test_correction_slot() -> int:
    failures = 0

    # a) first-time success -> exactly 1 LLM call, 1 SQL execution
    provider = FakeProvider([_COUNT_OK])
    executor = FakeExecutor([_ok_result(["cnt"], [{"cnt": 7}])])
    result = run_agent(provider, executor)
    assert provider.calls == 1, f"(a) expected 1 LLM call, got {provider.calls}"
    assert len(executor.calls) == 1, f"(a) expected 1 SQL run, got {len(executor.calls)}"
    assert result["answer"] == "تعداد تیکت: 7", result["answer"]
    assert result['meta']['entity'] == 'incident'
    assert result["meta"]["status"] == "done" and result["meta"]["intent"] == "DATA"
    print("PASS (a) first-time success: 1 LLM call, 1 SQL execution, code-built answer")

    # b) bad JSON -> one retry -> success -> exactly 2 LLM calls
    provider = FakeProvider(["this is not json", _COUNT_OK])
    executor = FakeExecutor([_ok_result(["cnt"], [{"cnt": 7}])])
    result = run_agent(provider, executor)
    assert provider.calls == 2, f"(b) expected 2 LLM calls, got {provider.calls}"
    assert len(executor.calls) == 1
    assert result["meta"]["status"] == "done"
    print("PASS (b) bad JSON -> retry -> success: exactly 2 LLM calls")

    # c) valid JSON, execution error -> repair -> success -> exactly 2 calls, 2 exec rounds
    provider = FakeProvider([_EXEC_ERROR_SQL, _REPAIR_OK])
    executor = FakeExecutor([_err_result("SQL Server timeout."), _ok_result(["cnt"], [{"cnt": 9}])])
    result = run_agent(provider, executor)
    assert provider.calls == 2, f"(c) expected 2 LLM calls, got {provider.calls}"
    assert len(executor.calls) == 2, f"(c) expected 2 SQL runs, got {len(executor.calls)}"
    assert result["meta"]["status"] == "done"
    print("PASS (c) exec error -> repair -> success: exactly 2 calls, 2 SQL runs")

    # d) bad JSON -> retry ok -> exec error -> NO third call, clean Persian failure
    provider = FakeProvider(["garbage", _EXEC_ERROR_SQL])
    executor = FakeExecutor([_err_result("SQL Server timeout.")])
    result = run_agent(provider, executor)
    assert provider.calls == 2, f"(d) expected exactly 2 LLM calls, got {provider.calls}"
    assert len(executor.calls) == 1, f"(d) expected exactly 1 SQL run (no repair), got {len(executor.calls)}"
    assert "متأسفانه" in result["answer"], result["answer"]
    assert result["meta"]["status"] == "execution_failed"
    print("PASS (d) slot spent on JSON retry: no third call, clean failure message")

    return failures


def test_intent_routing() -> int:
    failures = 0

    # e) CHAT -> zero SQL executions, intent surfaced for the chat layer
    provider = FakeProvider([_CHAT_OK])
    executor = FakeExecutor([])
    result = run_agent(provider, executor, "تو چه کارهایی می‌توانی انجام بدهی؟")
    assert provider.calls == 1 and len(executor.calls) == 0
    assert result["answer"] == "" and result["meta"]["intent"] == "CHAT"
    assert result["meta"]["status"] == "routed_chat"
    print("PASS (e) intent=CHAT: no SQL executed, intent in meta")

    # f) DOCS -> same routing behaviour
    provider = FakeProvider([_DOCS_OK])
    executor = FakeExecutor([])
    result = run_agent(provider, executor, "چطور لاگین IFD را انجام بدهم؟")
    assert provider.calls == 1 and len(executor.calls) == 0
    assert result["meta"]["intent"] == "DOCS" and result["meta"]["status"] == "routed_docs"
    print("PASS (f) intent=DOCS: no SQL executed, intent in meta")

    # g) clarify -> surfaced to the caller, nothing executed
    provider = FakeProvider([_CLARIFY_OK])
    executor = FakeExecutor([])
    result = run_agent(provider, executor)
    assert provider.calls == 1 and len(executor.calls) == 0
    assert result["clarify"] == "کدام مشتری را منظور دارید؟"
    print("PASS (g) clarify: surfaced, nothing executed")

    # h) R12 out-of-schema -> DATA + empty sql + clarify text
    provider = FakeProvider([_R12_OK])
    executor = FakeExecutor([])
    result = run_agent(provider, executor, "سود شرکت چقدر است؟")
    assert len(executor.calls) == 0
    assert result["clarify"] == "این داده در CRM موجود نیست"
    print("PASS (h) R12 out-of-schema: clean clarify, nothing executed")

    # i) multi-query batch (R8): 1 generation, all queries executed, combined answer
    provider = FakeProvider([_MULTI_OK])
    executor = FakeExecutor([
        _ok_result(["cnt"], [{"cnt": 12}]),
        _ok_result(["TicketNumber"], [{"TicketNumber": "CAS-00001-AAAAAA"}]),
    ])
    # Batch-shape regression, independent of disabled customer relations.
    # Authorized GUID-bound customer fixtures live in customer_count_contract.
    result = run_agent(provider, executor, "تعداد و آخرین تیکت را بگو")
    assert provider.calls == 1, f"(i) expected 1 LLM call, got {provider.calls}"
    assert len(executor.calls) == 2, f"(i) expected 2 SQL runs, got {len(executor.calls)}"
    assert "12" in result["answer"] and "CAS-00001-AAAAAA" in result["answer"], result["answer"]
    assert result["meta"]["row_count"] == 2
    print("PASS (i) multi-query batch: 1 call, 2 executions, combined answer")

    # j) empty result -> "یافت نشد." without any extra LLM call
    provider = FakeProvider([_COUNT_OK])
    executor = FakeExecutor([_ok_result(["cnt"], [])])
    result = run_agent(provider, executor)
    assert provider.calls == 1 and result["answer"] == "یافت نشد."
    print("PASS (j) empty result: no extra LLM call")

    return failures


def test_chat_service_wiring() -> int:
    """ChatService invokes SQL-Agent only for the router's final fallback."""
    from app.services.chat_service import ChatService
    from app.services.question_router import QuestionRoute, get_question_router

    assert hasattr(ChatService, "_maybe_answer_sql_agent")
    router = get_question_router()
    assert router.classify("وضعیت پروژه چیست؟").route is QuestionRoute.SQL_AGENT
    assert router.classify("تعداد تیکت‌های امروز چقدر است؟").route is not QuestionRoute.SQL_AGENT
    assert router.classify("سلام").route is not QuestionRoute.SQL_AGENT
    assert router.classify("چطور با IFD وارد سیستم شوم؟").route is not QuestionRoute.SQL_AGENT
    print("PASS ChatService wiring: only SQL_AGENT route invokes the model pipeline")
    return 0


def test_prompt_context() -> int:
    failures = 0

    # Jalali anchor from the approved spec: 2026-09-02 == 1405/06/11
    assert _gregorian_to_jalali(2026, 9, 2) == (1405, 6, 11), _gregorian_to_jalali(2026, 9, 2)
    assert _gregorian_to_jalali(2026, 8, 23) == (1405, 6, 1), _gregorian_to_jalali(2026, 8, 23)
    print("PASS prompt-context: Jalali conversion matches the spec anchors")

    from app.sql_agent import catalog
    system = prompts.build_system_prompt("2026-09-02", "1405/06/11", "نیت: DATA (count)", snapshot=catalog.get_active_sources())
    assert "__TODAY_GREGORIAN__" not in system and "__TODAY_JALALI__" not in system
    assert "__HISTORY__" not in system
    assert "TODAY_GREGORIAN=2026-09-02" in system and "TODAY_JALALI=1405/06/11" in system
    assert "نیت: DATA (count)" in system
    assert "حداکثر ۳ کوئری" in system  # contract line intact
    print("PASS prompt-context: runtime placeholders substituted, contract text intact")

    return failures


def test_validator() -> int:
    failures = 0

    allowed = [
        "SELECT COUNT(*) AS cnt FROM Incident",
        "SELECT TOP 10 CustomerIdName, COUNT(*) AS cnt FROM Incident GROUP BY CustomerIdName ORDER BY cnt DESC",
        "WITH x AS (SELECT CustomerIdName, COUNT(*) AS cnt FROM Incident GROUP BY CustomerIdName) SELECT AVG(cnt) FROM x",
        "SELECT IncidentId FROM Incident",  # explicit projection -> TOP injected
        "SELECT TicketNumber, Title FROM Incident WHERE StateCode = 0",
        "SELECT TOP 500 TicketNumber FROM Incident",  # -> clamped to TOP 200
    ]
    for sql in allowed:
        try:
            out = validate_and_bound(sql, max_rows=200)
        except SqlValidationError as exc:
            print(f"FAIL validator rejected allowed SQL: {sql}\n       reason: {exc}")
            failures += 1
            continue
        if sql == "SELECT IncidentId FROM Incident" and "TOP 200" not in out:
            print(f"FAIL validator did not force TOP 200 on explicit projection: {out}")
            failures += 1
    assert "TOP 200" in validate_and_bound("SELECT TOP 500 TicketNumber FROM Incident")
    print("PASS validator: 6 allowed queries accepted (+ TOP forcing/clamping)")

    malicious = [
        "SELECT 1; SELECT 2",
        "UPDATE dbo.Incident SET Title = N'x'",
        "EXEC xp_cmdshell 'dir'",
        "DELETE FROM dbo.Incident",
    ]
    for sql in malicious:
        try:
            validate_and_bound(sql, max_rows=200)
        except SqlValidationError:
            continue
        print(f"FAIL validator accepted malicious SQL: {sql}")
        failures += 1
    print("PASS validator: 4 malicious queries rejected (; / UPDATE / xp_cmdshell / DELETE)")

    # A2 schema enforcement: approved nested/aggregate syntax works, while
    # foreign tables, invented columns and comment vectors fail closed.
    approved_complex = [
        "SELECT AVG(CAST(cnt AS FLOAT)) AS avg_tickets FROM (SELECT COUNT(*) AS cnt FROM incident GROUP BY CustomerIdName) t",
        "SELECT TOP 1 TicketNumber, Title, CreatedOn FROM incident WHERE CustomerIdName = (SELECT TOP 1 CustomerIdName FROM incident GROUP BY CustomerIdName ORDER BY COUNT(*) DESC) ORDER BY CreatedOn DESC",
        "SELECT SUM(CASE WHEN OwnerIdName LIKE N'%حسین%' THEN 1 ELSE 0 END) AS hossein FROM incident",
    ]
    from app.sql_agent import catalog
    # General parser regressions use a synthetic approved graph; the live
    # pilot's single-input restriction is covered by separate negative tests.
    synthetic = catalog.ActiveSourcesSnapshot(catalog.get_active_sources().sources,
        tuple(dict(r, pilot_enabled=True) for r in catalog.relationships()))
    for sql in approved_complex:
        validate_and_bound(sql, snapshot=synthetic)
    rejected_schema = [
        "SELECT TOP 1 WrongColumn FROM incident",
        "SELECT TOP 1 TicketNumber FROM incident -- hidden comment",
        "SELECT TOP 1 TicketNumber FROM incident /* hidden comment */",
        "SELECT ABS(StateCode) FROM incident",
        "SELECT TOP 1 Name FROM SomeUnknownTable",
    ]
    for sql in rejected_schema:
        try:
            validate_and_bound(sql)
        except SqlValidationError:
            continue
        print(f"FAIL validator accepted schema/comment violation: {sql}")
        failures += 1
    print("PASS validator: A2 schema allowlist + comments enforced")

    allowed_dates = [
        "SELECT GETDATE() AS d FROM incident",
        "SELECT DATEADD(DAY, -7, GETDATE()) AS d FROM incident",
        "SELECT DATEDIFF(DAY, CreatedOn, GETDATE()) AS d FROM incident",
        "SELECT DATEPART(MONTH, CreatedOn) AS d FROM incident",
        "SELECT YEAR(CreatedOn), MONTH(CreatedOn), DAY(CreatedOn) FROM incident",
        "SELECT CAST(CreatedOn AS DATE), CONVERT(DATE, CreatedOn) FROM incident",
    ]
    for sql in allowed_dates:
        validate_and_bound(sql)
    print("PASS validator: approved T-SQL date functions/signatures accepted")

    date_injections = [
        "SELECT DATEADD(DAY, 1, GETDATE()); DROP TABLE incident",
        "SELECT DATEADD(DAY, 1, GETDATE()) FROM incident -- DELETE FROM incident",
        "SELECT DATEADD(DAY, (SELECT COUNT(*) FROM Account), GETDATE()) FROM incident",
        "SELECT GETDATE(1) FROM incident",
    ]
    for sql in date_injections:
        try:
            validate_and_bound(sql)
        except SqlValidationError:
            continue
        print(f"FAIL validator accepted date-function injection: {sql}")
        failures += 1
    print("PASS validator: date-function injection attempts rejected")

    return failures


def test_formatter() -> int:
    failures = 0

    single = format_answer(["cnt"], [{"cnt": 1234}])
    assert single == "نتیجه: 1,234", single
    print("PASS formatter: single number with thousands separator")

    listing = format_answer(["name"], [{"name": "الف"}, {"name": "ب"}, {"name": "پ"}])
    assert listing.splitlines()[0] == "1) الف" and listing.splitlines()[2] == "3) پ", listing
    print("PASS formatter: numbered Persian list for single column")

    table = format_answer(["customer", "cnt"], [{"customer": "الف", "cnt": 5}, {"customer": "ب", "cnt": 3}])
    assert table.startswith("| customer | cnt |") and "| --- | --- |" in table and "| الف | 5 |" in table, table
    print("PASS formatter: markdown table for multi-column rows")

    truncated = format_answer(["name"], [{"name": f"r{i}"} for i in range(200)], truncated=True, total_hint=350)
    assert "نمایش 200 مورد اول از 350" in truncated, truncated
    print("PASS formatter: truncation notice rendered")

    # single_record -> labeled Persian field lines
    record = format_results("single_record", [
        {"columns": ["TicketNumber", "Title", "CreatedOn", "OwnerIdName", "CustomerIdName"],
         "rows": [{"TicketNumber": "CAS-00001-AAAAAA", "Title": "تست", "CreatedOn": "2026-09-01T10:00:00",
                   "OwnerIdName": "حسین نظری", "CustomerIdName": "شرکت الف"}], "truncated": False},
    ])
    assert "شماره تیکت: CAS-00001-AAAAAA" in record and "عنوان: تست" in record and "مالک: حسین نظری" in record, record
    print("PASS formatter: single_record rendered with Persian field labels")

    # R9 difference: one row, two numeric columns -> difference computed in code
    diff = format_results("list", [
        {"columns": ["maede", "hossein"], "rows": [{"maede": 10, "hossein": 7}], "truncated": False},
    ])
    assert "maede: 10" in diff and "hossein: 7" in diff and "اختلاف: 3" in diff and "برتری با: maede" in diff, diff
    print("PASS formatter: R9 comparison with code-computed difference")

    return failures


def test_catalog_guardrails() -> int:
    """Fail-closed guardrails driven by schema_catalog.json.

    - allowlist now includes the extra catalog tables (account/contact/etc.);
    - a JOIN must follow a catalog relationship (matched on the ON columns);
    - a parent_required table (annotation/activitypointer) may only be
      queried JOINed to its parent, never standalone.
    """
    failures = 0
    from app.sql_agent import catalog

    # object_type_codes + incident_customer are read from the JSON, not code.
    assert catalog.object_type_code("account") == 1
    assert catalog.object_type_code("contact") == 2
    assert catalog.object_type_code("annotation") == 5
    assert catalog.object_type_code("activitypointer") == 4200
    assert catalog.object_type_code("incident") == 112
    assert catalog.incident_customer_targets() == {"1": "account", "2": "contact"}
    assert catalog.incident_customer_type_column() == "CustomerIdType"
    assert catalog.is_incident_customer_polymorphic() is True

    # Parser positives use synthetic approvals; installation edges stay closed.
    snapshot = catalog.ActiveSourcesSnapshot(catalog.get_active_sources().sources,
        tuple(dict(r, pilot_enabled=True) for r in catalog.relationships()))
    ok_joins = [
        "SELECT i.TicketNumber, a.Name FROM Incident AS i JOIN Account AS a ON i.CustomerId = a.AccountId WHERE i.CustomerIdType=1",
        "SELECT i.TicketNumber, c.FullName FROM Incident AS i JOIN Contact AS c ON i.CustomerId = c.ContactId WHERE i.CustomerIdType=2",
        "SELECT an.NoteText FROM AnnotationBase AS an JOIN Incident AS i ON an.ObjectId = i.IncidentId WHERE an.ObjectTypeCode=112",
        "SELECT ap.Description FROM ActivityPointerBase AS ap JOIN Incident AS i ON ap.RegardingObjectId = i.IncidentId WHERE ap.RegardingObjectTypeCode=112",
    ]
    for sql in ok_joins:
        try:
            validate_and_bound(sql, snapshot=snapshot)
        except SqlValidationError as exc:
            print(f"FAIL catalog-guardrail rejected a valid relationship join: {sql}\n       {exc}")
            failures += 1
            continue
    print("PASS catalog-guardrail: relationship joins accepted (incl. polymorphic parents)")

    # A join between unrelated tables is rejected (fail-closed).
    bad_joins = [
        "SELECT a.Name, c.FullName FROM Account AS a JOIN Contact AS c ON a.AccountId = c.ContactId",
        "SELECT i.TicketNumber, s.FullName FROM Incident AS i JOIN SystemUser AS s ON i.CustomerId = s.SystemUserId",
    ]
    for sql in bad_joins:
        try:
            validate_and_bound(sql, snapshot=snapshot)
        except SqlValidationError as exc:
            assert str(exc) == "JOIN با رابطه فعال کاتالوگ هم‌خوان نیست."
            continue
        print(f"FAIL catalog-guardrail accepted a join not in the catalog: {sql}")
        failures += 1
    print("PASS catalog-guardrail: non-catalog joins rejected")

    # A parent_required table queried standalone (no join to incident) is rejected.
    for sql in [
        "SELECT NoteText FROM AnnotationBase",
        "SELECT Description FROM ActivityPointerBase",
    ]:
        try:
            validate_and_bound(sql)
        except SqlValidationError as exc:
            assert str(exc) == "این منبع فقط با رابطه معتبر به والد مجاز است."
            continue
        print(f"FAIL catalog-guardrail accepted a standalone only-child table: {sql}")
        failures += 1
    print("PASS catalog-guardrail: standalone only-child tables rejected")

    return failures


def main() -> int:
    failures = 0
    failures += test_correction_slot()
    failures += test_intent_routing()
    failures += test_chat_service_wiring()
    failures += test_prompt_context()
    failures += test_validator()
    failures += test_formatter()
    failures += test_catalog_guardrails()
    if failures:
        print(f"RESULT: {failures} failure(s)")
        return 1
    print("RESULT: ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
