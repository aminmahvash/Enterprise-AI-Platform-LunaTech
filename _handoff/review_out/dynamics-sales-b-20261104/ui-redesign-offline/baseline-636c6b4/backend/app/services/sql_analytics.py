"""Global SQL Analytics for database-wide questions.

Pipeline (read-only, RAG-independent):

    question -> schema discovery -> relevant tables/columns -> LLM SQL
    generation -> SQL validation/safety -> SQL Server (bounded) -> result
    -> LLM natural-language answer

This path is used *only* for questions that aggregate / count / rank / trend
across the whole database. RAG top-K is never the source of these numbers; the
SQL Server performs the real aggregation. Schema metadata is read through the
existing :class:`app.sql.client.SqlClient` (which now TTL-caches it), and every
generated statement is validated by :mod:`app.sql.safety` and executed with a
timeout + row cap.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from app.core.config import Settings, get_settings
from app.sql.client import SqlClient
from app.sql.safety import validate_select, UnsafeSqlError
from app.services.hybrid_router import HybridRouter, TaskCategory
from app.services.gates import ProviderBusy, ProviderWaitTimeout, provider_call
from app.services.incident_sql import mask_rows

logger = logging.getLogger(__name__)

_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)

_SQL_GEN_SYSTEM = (
    "You are a SQL Server (T-SQL) expert. Given the real schema below, write "
    "ONE read-only SELECT query that answers the user's question exactly.\n"
    "Rules:\n"
    "- Only SELECT. WITH/CTE, JOIN, GROUP BY, ORDER BY, TOP, OFFSET and "
    "aggregate functions are allowed.\n"
    "- Never use INSERT/UPDATE/DELETE/DROP/ALTER/TRUNCATE/CREATE/EXEC/MERGE or "
    "any stored procedure.\n"
    "- Use ONLY the tables and columns listed in the schema. Never invent names.\n"
    "- For year filters prefer a range, e.g. CreatedOn >= 'YYYY-01-01' AND "
    "CreatedOn < 'YYYY+1-01-01'.\n"
    "- Return only the columns needed to answer.\n"
    "- For ranking, add ORDER BY ... DESC and TOP N where the question names N.\n"
    "Output ONLY a single JSON object and nothing else:\n"
    '{"sql": "<the query>", "tables": ["<table used>"]}'
)

_ANSWER_SYSTEM = (
    "You answer database-analysis questions in Persian. Use ONLY the numbers in "
    "the query result; never change, guess or invent them. If the result is "
    "empty or truncated, say so plainly. Keep the answer natural and concise."
)


class SqlAnalyticsService:
    def __init__(self, settings: Settings | None = None, router: HybridRouter | None = None) -> None:
        self._settings = settings or get_settings()
        self._router = router or HybridRouter(self._settings)
        self._sql_client: SqlClient | None = None

    def _sql(self) -> SqlClient:
        if self._sql_client is None:
            self._sql_client = SqlClient(self._settings)
        return self._sql_client

    # ---------------------------------------------------------------- routing
    def is_available(self) -> bool:
        try:
            ping = self._sql().ping_cached()
            return ping.get("status") == "ok"
        except Exception:  # noqa: BLE001
            return False

    # ---------------------------------------------------------- schema build
    def _database_name(self) -> str:
        return (self._settings.sql_default_database or self._settings.sql_database or "").strip()

    def _discover_schema(self, request_id: str) -> tuple[list[dict], str]:
        """Return (selected table schemas, rendered schema text)."""
        sql = self._sql()
        db = self._database_name()
        available = {t.lower(): t for t in sql.list_tables(database=db or None)}

        selected: list[dict] = []
        seen: set[str] = set()
        for candidate in self._settings.sql_global_table_list:
            real = available.get(candidate.lower())
            if not real or real.lower() in seen:
                continue
            try:
                info = sql.schema(real, database=db or None)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[SQL_ANALYTICS] schema fetch failed for %s: %s", real, exc)
                continue
            if not info or not info.columns:
                continue
            pk = sql.primary_keys(real, database=db or None)
            selected.append({
                "table": real,
                "schema": info.schema or "dbo",
                "pk": pk or [],
                "columns": [{"name": c.get("name"), "type": c.get("type")} for c in info.columns],
            })
            seen.add(real.lower())

        names = [s["table"] for s in selected]
        logger.info("[SQL_ANALYTICS] schema_selected request_id=%s tables=%s", request_id or "-", ",".join(names) if names else "(none)")
        return selected, _render_schema(selected, db)

    # ------------------------------------------------------------ SQL gen
    def _generate_sql(
        self,
        question: str,
        schema_text: str,
        provider,
        request_id: str,
        feedback: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict:
        prompt = (
            f"Database schema:\n{schema_text}\n\n"
            f"User question: {question}\n"
        )
        if start_date and end_date:
            prompt += (
                "\nMANDATORY_EFFECTIVE_RANGE: every query/subquery reading incident must include "
                f"CreatedOn >= '{start_date}' AND CreatedOn < '{end_date}'.\n"
            )
        if feedback:
            prompt += f"\nPrevious attempt was rejected. Reason: {feedback}\nFix the SQL and try again."

        try:
            with provider_call("sql-analytics-generate"):
                resp = provider.generate(
                    prompt,
                    system=_SQL_GEN_SYSTEM,
                    max_tokens=self._settings.sql_analytics_max_tokens,
                )
        except (ProviderBusy, ProviderWaitTimeout):
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("[SQL_ANALYTICS] SQL generation LLM call failed: %s", exc)
            raise

        raw = (resp.content or "").strip()
        match = _JSON_RE.search(raw)
        if not match:
            logger.warning("[SQL_ANALYTICS] SQL generation output had no JSON. raw=%r", raw[:400])
            raise UnsafeSqlError("No JSON SQL object produced.")
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise UnsafeSqlError(f"Invalid JSON from SQL generator: {exc}") from exc
        if not isinstance(parsed, dict) or not parsed.get("sql"):
            raise UnsafeSqlError("SQL generator returned no 'sql' field.")
        return parsed

    # ------------------------------------------------------------- handling
    @staticmethod
    def _bind_effective_range(sql: str, start_date: str | None, end_date: str | None) -> tuple[str, list[str]]:
        if not start_date or not end_date or not re.search(r"(?i)\bincident\b", sql):
            return sql, []
        created = r"(?:(?:\[[^\]]+\]|[A-Za-z_]\w*)\.)?\[?CreatedOn\]?"
        pattern = re.compile(
            rf"(?i)({created}\s*(?:>=|<)\s*)N?'\s*({re.escape(start_date)}|{re.escape(end_date)})\s*'"
        )
        params: list[str] = []
        seen: set[str] = set()

        def replace(match):
            value = match.group(2)
            seen.add(value)
            params.append(value)
            return match.group(1) + "?"

        bound = pattern.sub(replace, sql)
        if seen != {start_date, end_date}:
            raise UnsafeSqlError("Generated incident SQL omitted the mandatory effective date range.")
        return bound, params

    def handle(
        self,
        question: str,
        provider_mode: str = "auto",
        model_override: str | None = None,
        max_tokens: int | None = None,
        request_id: str = "",
        session_id: str = "",
        start_date: str | None = None,
        end_date: str | None = None,
        *,
        deterministic_answer: bool = False,
    ) -> dict | None:
        """Run the full global-SQL analytics pipeline.

        Returns a result dict ready for :class:`ChatResult`, or ``None`` when
        the question cannot be handled safely (caller falls back to the
        existing SQL/RAG hybrid). Never raises to the caller.
        """
        rid = request_id or ""
        started = time.perf_counter()

        if not self.is_available():
            logger.info("[SQL_ANALYTICS] skipped request_id=%s reason=sql_unavailable", rid or "-")
            return None

        provider = self._router.get_selected_provider(
            provider_mode, TaskCategory.DEFAULT,
            model_override=model_override, question=question, file_count=0,
        )

        try:
            selected, schema_text = self._discover_schema(rid)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[SQL_ANALYTICS] schema discovery failed request_id=%s %s", rid or "-", exc)
            return None

        if not selected:
            logger.info("[SQL_ANALYTICS] no tables resolved request_id=%s", rid or "-")
            return None

        # Generate + validate (with one corrective retry each for validation
        # and execution errors).
        sql = ""
        tables_used: list[str] = []
        query_error = ""
        for attempt in (1, 2):
            try:
                parsed = self._generate_sql(question, schema_text, provider, rid, feedback=query_error or None, start_date=start_date, end_date=end_date)
                sql = (parsed.get("sql") or "").strip()
                tables_used = [t for t in (parsed.get("tables") or []) if t]
                logger.info("[SQL_ANALYTICS] query_generated request_id=%s attempt=%d", rid or "-", attempt)
                # Validate (rejects forbidden keywords / multi-statement / non-SELECT).
                validate_select(sql)
                logger.info("[SQL_ANALYTICS] query_validated request_id=%s", rid or "-")
                break
            except (UnsafeSqlError, ValueError) as exc:
                logger.warning("[SQL_ANALYTICS] query rejected request_id=%s attempt=%d reason=%s", rid or "-", attempt, exc)
                query_error = str(exc)
                sql = ""
                tables_used = []
            except Exception as exc:  # noqa: BLE001 - LLM call itself failed
                logger.warning("[SQL_ANALYTICS] query generation error request_id=%s attempt=%d %s", rid or "-", attempt, exc)
                if attempt == 2:
                    return None

        if not sql:
            return None

        logger.info("[SQL] generated_sql request_id=%s sql=%s", rid or "-", sql)
        logger.info("[SQL] query_started request_id=%s", rid or "-")
        t_exec = time.perf_counter()
        result: dict[str, Any] | None = None
        try:
            sql, sql_params = self._bind_effective_range(sql, start_date, end_date)
            result = self._sql().exec_readonly(
                sql,
                params=sql_params,
                max_rows=self._settings.sql_max_rows,
                timeout=self._settings.sql_query_timeout,
            )
        except Exception as exc:  # noqa: BLE001 - controlled SQL error
            query_error = str(exc)
            logger.warning("[SQL_ANALYTICS] query execution error request_id=%s %s", rid or "-", _redact(query_error))
            # One corrective retry driven by the real SQL error.
            try:
                parsed = self._generate_sql(question, schema_text, provider, rid, feedback=f"SQL Server error (fix it): {query_error}", start_date=start_date, end_date=end_date)
                sql = (parsed.get("sql") or "").strip()
                tables_used = [t for t in (parsed.get("tables") or []) if t]
                validate_select(sql)
            except Exception as exc2:  # noqa: BLE001
                logger.warning("[SQL_ANALYTICS] corrective regeneration failed request_id=%s %s", rid or "-", exc2)
                return None
            try:
                sql, sql_params = self._bind_effective_range(sql, start_date, end_date)
                result = self._sql().exec_readonly(
                    sql,
                    params=sql_params,
                    max_rows=self._settings.sql_max_rows,
                    timeout=self._settings.sql_query_timeout,
                )
            except Exception as exc2:  # noqa: BLE001
                logger.error("[SQL_ANALYTICS] query still failing request_id=%s %s", rid or "-", _redact(str(exc2)))
                return None

        exec_ms = int((time.perf_counter() - t_exec) * 1000)
        rows = result.get("rows", []) if result else []
        columns = result.get("columns", []) if result else []
        # Mask any credential in text cells before they reach the answer LLM
        # (layer 1) and before the raw rows are returned to the frontend
        # (layer 2). Numbers/dates pass through untouched.
        rows = mask_rows(rows)
        truncated = bool(result and result.get("truncated"))
        logger.info("[SQL] query_completed request_id=%s rows=%d duration_ms=%d truncated=%s", rid or "-", len(rows), exec_ms, truncated)

        # Both answer paths consume masked rows; the opt-in path makes no answer-model call.
        if deterministic_answer:
            answer = _deterministic_answer(columns, rows, truncated)
        else:
            answer = self._generate_answer(question, columns, rows, truncated, provider, max_tokens, rid)
        logger.info("[SQL_ANALYTICS] answer_generated request_id=%s", rid or "-")

        meta = {
            "source_type": "sql_global",
            "database": self._database_name(),
            "tables": tables_used or [s["table"] for s in selected],
            "request_id": rid,
            "query_executed": True,
            "generated_sql": sql,
            "sql_execution_time_ms": exec_ms,
            "row_count": len(rows),
        }
        logger.debug("[SQL_ANALYTICS] full_sql request_id=%s sql=%s", rid or "-", sql)

        return {
            "answer": answer,
            "kind": "sql_global",
            "sources": [],
            "meta": meta,
            "table": {"columns": columns, "rows": rows[:50]},
            "retrieved_count": len(rows),
            "usage": None,
            "provider": getattr(provider, "name", ""),
            "model": getattr(provider, "model", "") or getattr(provider, "_model", ""),
            "session_id": session_id,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }

    def _generate_answer(self, question: str, columns: list[str], rows: list[dict], truncated: bool, provider, max_tokens, request_id: str) -> str:
        result_text = _format_result(columns, rows, truncated)
        prompt = (
            f"Database query result:\n{result_text}\n\n"
            f"User question: {question}\n\n"
            "Answer in Persian using the exact numbers above."
        )
        try:
            with provider_call("sql-analytics-answer"):
                response = provider.chat(
                    [{"role": "user", "content": prompt}],
                    system=_ANSWER_SYSTEM,
                    max_tokens=max_tokens or self._settings.sql_analytics_max_tokens,
                )
        except (ProviderBusy, ProviderWaitTimeout):
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("[SQL_ANALYTICS] answer LLM call failed request_id=%s %s", request_id or "-", exc)
            return _plain_fallback(columns, rows, truncated)
        answer = (response.content or "").strip()
        return answer or _plain_fallback(columns, rows, truncated)


# ---------------------------------------------------------------- formatting
def _render_schema(selected: list[dict], db: str) -> str:
    lines: list[str] = []
    lines.append(f"Database: {db or '(default)'}")
    for t in selected:
        qual = f"{t['schema']}.{t['table']}"
        pk = ",".join(t["pk"]) if t.get("pk") else "(none)"
        lines.append(f"\nTABLE {qual}  PRIMARY KEY: {pk}")
        for col in t["columns"]:
            lines.append(f"  {col['name']} : {col['type'] or 'unknown'}")
    return "\n".join(lines)


def _format_result(columns: list[str], rows: list[dict], truncated: bool) -> str:
    if not rows:
        return "columns: " + (", ".join(columns) if columns else "(none)") + "\nrows: (empty)"
    lines = [f"columns: {', '.join(columns)}", f"rows ({len(rows)}):"]
    for row in rows:
        parts = []
        for c in columns:
            parts.append(f"{c}={row.get(c)}")
        lines.append("  " + ", ".join(parts))
    if truncated:
        lines.append("(result was truncated to the row limit)")
    return "\n".join(lines)


def _deterministic_answer(columns: list[str], rows: list[dict], truncated: bool) -> str:
    """Display only the masked payload, with the same 50-row projection as table."""
    def cell(value: Any) -> str:
        if value is None:
            return "NULL"
        # Strings are JSON-quoted; numeric values keep their existing representation.
        text = json.dumps(value, ensure_ascii=False) if isinstance(value, str) else str(value)
        if not isinstance(value, str):
            text = text.replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "\\r").replace("\n", "\\n")
        # No cell may close the code fence or introduce a physical line separator.
        return text.replace("`", "\\u0060").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")

    if not rows:
        lines = ["پرس‌وجو با موفقیت اجرا شد؛ هیچ ردیفی در نتیجه نیست."]
    else:
        lines = ["نتیجهٔ پرس‌وجو:", "```text", "\t".join(cell(str(c)) for c in columns)]
        for row in rows[:50]:
            lines.append("\t".join(cell(row[c]) for c in columns))
        lines.append("```")
        if len(rows) > 50:
            lines.append(f"برش نمایشی: 50 ردیف از {len(rows)} ردیف دریافت‌شده نمایش داده شد.")
    if truncated:
        lines.append("پرچم محدودشدن دریافت نتیجه فعال است؛ تعداد کل پایگاه داده از این نتیجه مشخص نیست.")
    return "\n".join(lines)


def _plain_fallback(columns: list[str], rows: list[dict], truncated: bool) -> str:
    if not rows:
        return "پرس‌وجو اجرا شد اما نتیج‌ه‌ای برگردانده نشد."
    head = ", ".join(str(columns).split(",")[:5]) if columns else ""
    suffix = " (نتایج به حداکثر ردیف محدود شد)." if truncated else "."
    vals = "; ".join(", ".join(f"{c}={row.get(c)}" for c in columns) for row in rows[:10])
    return f"نتیجه پرس‌وجو{suffix}\n{vals}"


def _redact(msg: str) -> str:
    return (msg or "")[:400]
