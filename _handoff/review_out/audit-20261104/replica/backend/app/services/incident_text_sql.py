"""Safe Text-to-SQL fallback for analytical Incident questions.

Purpose
-------
The deterministic tools in :mod:`app.services.incident_sql` cover exact/count/
latest/owner/customer questions. This module is the *fallback* for analytical
Incident questions that no deterministic tool matches (top customers, distinct
customer counts, averages, per-year counts, ...). It uses an LLM to generate a
read-only ``SELECT`` against the configured ``dbo.<SQL_DEFAULT_TABLE>`` view,
then passes it through a deliberately paranoid, fail-closed validator before
anything is sent to SQL Server.

Safety model
------------
There is **no** database-level read-only protection on the production CRM
connection. The validator here is the ONLY guard between a generated query and
real data loss. It therefore rejects anything that is not a single, read-only,
bounded ``SELECT`` (or ``WITH ... SELECT``) against exactly one allow-listed
view, using only allow-listed columns, with no comments, no multi-statements and
no side-effect keyword ANYWHERE in the raw text.

The reader is reminded that the existing generic ``app.sql.safety.validate_select``
strips comments/string literals before scanning, which could let a hidden comment
slip past it. This validator does the opposite: it scans the raw text and rejects
comments and dangerous keywords before any stripping. This module never depends on
``validate_select`` for its own safety guarantees.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

from app.core.config import Settings, get_settings
from app.services import incident_sql as _incident
from app.services.hybrid_router import HybridRouter, TaskCategory

logger = logging.getLogger(__name__)

# Hard bound on how many result rows the fallback will ever accept / emit.
MAX_ROWS = 100

# ---------------------------------------------------------------------------
# Fail-closed validator
# ---------------------------------------------------------------------------
# Side-effecting / statement-invoking / bypass keywords. These are checked
# against the RAW text (including inside comments and string literals). If any
# appears at all, the query is rejected -- we never try to reason about a
# "safe" context.
_FORBIDDEN_KEYWORDS = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|merge|into|"
    r"exec|execute|sp_|sp_executesql|grant|deny|revoke|declare|"
    r"set|cursor|backup|restore|reconfigure|rename|bulk|shutdown|kill|"
    r"bulkinsert|readtext|writetext|openrowset|opendatasource)\b",
    re.IGNORECASE,
)

_LEAD_KEYWORD = {"SELECT", "WITH"}

# A non-whitespace, non-semicolon continuation after a ";" means a second
# statement was injected.
_MULTI_STATEMENT = re.compile(r";\s*\S")

_TOP_WITH_BOUND = re.compile(r"\bTOP\s*\(?\s*(\d+)\s*\)?", re.IGNORECASE)
_GROUP_BY = re.compile(r"\bGROUP\s+BY\b", re.IGNORECASE)
_SCALAR_AGGREGATE = re.compile(r"\b(count|sum|avg|min|max)\b", re.IGNORECASE)

# Object references scanned after FROM / JOIN to confirm only the allow-listed
# view is touched.
_TABLE_REF = re.compile(
    r"\b(?:from|join)[\s,]+(?:\[[^\]]+\]|\w+)"
    r"(\.(?:\[[^\]]+\]|\w+))*",
    re.IGNORECASE,
)

# T-SQL tokens that are plain keywords / functions / operators (not user data).
# Anything else that survives identifier extraction must be an allow-listed
# incident column, else the query is rejected. Kept intentionally generous to
# avoid false-rejecting valid aggregates while still catching invented columns.
_KEYWORDS_AND_FUNCS = frozenset({
    "select", "with", "from", "where", "group", "by", "having", "order", "top",
    "as", "asc", "desc", "distinct", "or", "and", "not", "all", "any",
    "between", "in", "is", "null", "like", "count", "sum", "avg", "min", "max",
    "year", "month", "day", "cast", "convert", "isnull", "coalesce", "nullif",
    "replace", "lower", "upper", "ltrim", "rtrim", "len", "substring",
    "charindex", "left", "right", "case", "when", "then", "else", "end", "over",
    "partition", "rows", "range", "between", "and", "preceding", "following",
    "unbounded", "row_number", "rank", "dense_rank", "ntile", "first_value",
    "last_value", "lag", "lead", "iif", "isdate", "isnumeric", "abs", "floor",
    "ceiling", "round", "newid", "getdate", "getutcdate", "percent", "no",
    "join", "inner", "left", "outer", "right", "full", "cross", "on",
    # common single-character aliases
    "c", "n", "p", "x", "y", "z", "d", "m", "cnt", "o", "t", "i", "a", "b", "s",
})


class UnsafeIncidentSqlError(ValueError):
    """Raised when a generated query fails the fail-closed incident checks."""


def _strip_string_literals(sql: str) -> str:
    """Replace T-SQL string literals with spaces (scan helper only)."""
    return re.sub(r"'(?:[^']|'')*'", " ", sql or "")


def allowed_columns_lower() -> frozenset[str]:
    """Lower-cased set of every real incident column from the project mapping.

    Derived purely from :data:`app.services.incident_sql._COLUMN_CANDIDATES`
    (the actual project mapping). No live database query is performed.
    """
    out: set[str] = set()
    for candidates in _incident._COLUMN_CANDIDATES.values():
        for candidate in candidates:
            out.add(candidate.lower())
    return frozenset(out)


def _extract_column_violations(sql: str, table: str, database: str | None) -> list[str]:
    """Return non-allow-listed bare identifiers, or ``[]`` if all are allowed.

    ``AS``-introduced aliases and the view/schema/database names are excluded;
    every other bare identifier must be an allow-listed incident column.
    """
    allowed = set(allowed_columns_lower())
    for name in (table, "dbo", "incident", database):
        if name:
            allowed.add(name.lower())

    clean = _strip_string_literals(sql)
    # Identifiers introduced by AS are aliases / result names, not data columns.
    aliases = {m.group(1).lower() for m in re.finditer(r"\bAS\s+([a-zA-Z_][a-zA-Z0-9_]*)", clean, re.I)}
    allowed |= aliases

    bad: list[str] = []
    for token in re.findall(r"[\[\]]?([a-zA-Z_][a-zA-Z0-9_]*)[\[\]]?", clean):
        low = token.lower()
        if low in _KEYWORDS_AND_FUNCS or low in allowed or low in aliases or len(token) <= 1:
            continue
        bad.append(token)
    return bad


def validate_incident_sql(
    sql: str,
    table: str,
    database: str | None = None,
) -> str:
    """Validate a generated Incident SQL statement (fail-closed).

    Returns the trimmed original statement on success; raises
    :class:`UnsafeIncidentSqlError` on ANY violation. This is the sole safety
    gate for the Text-to-SQL fallback.
    """
    if not sql or not sql.strip():
        raise UnsafeIncidentSqlError("SQL خالی است.")

    raw = sql
    low = raw.lower()

    # 1) Comment / injection vectors: reject block AND line comments entirely.
    if "/*" in low or "*/" in low:
        raise UnsafeIncidentSqlError("SQL شامل کامنت بلوکی (/* */) است.")
    if "--" in low:
        raise UnsafeIncidentSqlError("SQL شامل کامنت خطی (--) است.")

    # 2) Forbidden keywords ANYWHERE in the raw text (never stripped).
    if _FORBIDDEN_KEYWORDS.search(raw):
        raise UnsafeIncidentSqlError("SQL شامل کلمهٔ ممنوع (نوشت/پاک‌کردن/exec/...) است.")

    # 3) Exactly one statement (a single trailing ";" is tolerated).
    if _MULTI_STATEMENT.search(raw):
        raise UnsafeIncidentSqlError("SQL شامل چند statement است.")

    # 4) Must lead with SELECT or WITH (single leading keyword).
    tokens = raw.strip().split()
    assert tokens, "SQL has no tokens"
    first = tokens[0].upper()
    if first not in _LEAD_KEYWORD:
        raise UnsafeIncidentSqlError("SQL باید با SELECT (یا WITH ... SELECT) شروع شود.")
    if "select" not in low:
        raise UnsafeIncidentSqlError("SQL باید شامل یک SELECT باشد.")

    # 5) Only the configured view may be referenced (no sys.*,
    #    INFORMATION_SCHEMA.*, no other tables, no subqueries onto them).
    refs = _TABLE_REF.findall(raw)
    joined = " ".join("".join(ref) for ref in refs)
    if not refs:
        raise UnsafeIncidentSqlError("SQL هیچ FROM/JOIN معتبری ندارد.")
    if "sys." in joined.lower() or "information_schema" in joined.lower():
        raise UnsafeIncidentSqlError("SQL به جدول‌های سیستمی اشاره می‌کند.")

    allowed_parts = {t for t in (table, database, "dbo") if t}
    allowed_parts.add("incident")
    seen_tables = 0
    for ref in refs:
        ref = "".join(ref)
        parts = [p.strip("[]").strip() for p in ref.split(".") if p.strip("[]").strip()]
        if not parts:
            continue
        for part in parts:
            # 'sys' / 'information_schema' are explicit rejects everywhere.
            if part.lower() in ("sys", "information_schema"):
                raise UnsafeIncidentSqlError("SQL به جدول سیستمی اشاره می‌کند.")
            if part.lower() not in allowed_parts:
                raise UnsafeIncidentSqlError(
                    f"SQL به شیء خارج از محدودهٔ مجاز اشاره می‌کند: {part}")
        seen_tables += 1
    if seen_tables == 0:
        raise UnsafeIncidentSqlError("SQL هیچ جدول/نمای معتبری را پرس‌وجو نمی‌کند.")

    # 6) Allow-listed columns only (best-effort but fail-closed on unknowns).
    violations = _extract_column_violations(raw, table, database)
    if violations:
        raise UnsafeIncidentSqlError(
            "SQL از ستون‌های خارج از allowlist استفاده می‌کند: " + ", ".join(sorted(set(violations))))

    # 7) Row bound: TOP N (<= MAX_ROWS) OR a scalar aggregate with no GROUP BY.
    top = _TOP_WITH_BOUND.search(raw)
    if top:
        bound = int(top.group(1))
        if not (1 <= bound <= MAX_ROWS):
            raise UnsafeIncidentSqlError(
                f"محدودیت TOP باید بین 1 تا {MAX_ROWS} باشد (دریافت {bound}).")
    elif _GROUP_BY.search(raw):
        raise UnsafeIncidentSqlError(
            "پرس‌وجوی گروه‌بندی بدون TOP مجاز نیست (خطر بازگشت حجم زیاد ردیف).")
    elif not _SCALAR_AGGREGATE.search(raw):
        raise UnsafeIncidentSqlError(
            "SQL هیچ محدودیت تعداد ردیف (TOP/aggregate) ندارد.")

    return raw


# ---------------------------------------------------------------------------
# Schema card (built from the project mapping ONLY -- no live DB query)
# ---------------------------------------------------------------------------
def build_schema_card(settings: Settings | None = None) -> str:
    """Compact read-only schema card for the LLM, from the project mapping.

    The view name comes from ``SQL_DEFAULT_TABLE``; the columns come from
    :data:`app.services.incident_sql._COLUMN_CANDIDATES`. Nothing is fetched
    from the live database.
    """
    settings = settings or get_settings()
    table = (settings.sql_default_table or "incident").strip() or "incident"
    lines = [
        f"TABLE [dbo].[{table}]  (view, READ-ONLY) -- incident records",
        "Allowed columns and their roles:",
    ]
    for role, candidates in _incident._COLUMN_CANDIDATES.items():
        line = f"  - {candidates[0]}   (role: {role})"
        if len(candidates) > 1:
            line += f"   / aliases: {', '.join(candidates[1:])}"
        lines.append(line)
    lines += [
        "",
        "Rules:",
        f"  - Write ONE read-only SELECT against [dbo].[{table}] only.",
        "  - Use ONLY the columns listed above. Never invent a column.",
        f"  - Prefer TOP N (1..{MAX_ROWS}) for any limit.",
        "  - For Persian partial names use LIKE with N handled as a literal.",
        "  - For a year filter use a half-open range, e.g. CreatedOn >= 'YYYY-01-01'",
        "    AND CreatedOn < 'YYYY+1-01-01'. (Prefer the created/date column.)",
        "  - Return only the SQL. No markdown fences, no extra text.",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# LLM prompt
# ---------------------------------------------------------------------------
_SQL_GEN_SYSTEM = (
    "You are a T-SQL expert for a read-only CRM Incident view. Your only job "
    "is to turn a user question into ONE safe, read-only SELECT statement.\n"
    "{schema_card}\n"
    "Output ONLY the raw SQL statement. Do NOT wrap it in markdown, do not add "
    "semicolons, comments or explanations."
)


# ---------------------------------------------------------------------------
# Execution + Persian answer formatting
# ---------------------------------------------------------------------------
def _format_persian_answer(columns: list[str], rows: list[dict]) -> str:
    if not rows:
        return "نتیجه‌ای یافت نشد.\nمنبع: SQL Server / incident"

    numeric_columns = [c for c in columns if c and c.lower() not in (
        "customer", "owner", "ticket", "title", "created", "customeridname",
        "owneridname", "ticketnumber", "createdon", "name", "accountname",
    )]

    # Scalar result: a single row with a single (mostly numeric) column.
    if len(rows) == 1 and len(columns) == 1 and rows[0].get(columns[0]) is not None:
        value = rows[0][columns[0]]
        return f"نتیجه: {value}\nمنبع: SQL Server / incident"

    # Ranked / grouped list: "name -> count".
    if {c.lower() for c in columns} >= {"ticket_count"} or len(columns) >= 2:
        label_col = columns[0]
        count_col = next((c for c in columns if c.lower() == "ticket_count"), columns[-1])
        if any(r.get(count_col) is not None for r in rows):
            lines = [f"{i}) {r.get(label_col) or 'نامشخص'} – {r.get(count_col) or 0}" for i, r in enumerate(rows[:MAX_ROWS], start=1)]
            return "\n".join(lines) + "\nمنبع: SQL Server / incident"

    # Generic compact table fallback.
    head = ", ".join(str(c) for c in columns)
    lines = [f"ستون‌ها: {head}", f"{len(rows)} سطر بازگشت داده شد:"]
    for r in rows[:MAX_ROWS]:
        lines.append("  " + "; ".join(f"{c}={r.get(c)}" for c in columns))
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


class IncidentTextSqlService:
    """Full pipeline: route -> schema card -> LLM -> validator -> execute -> answer."""

    def __init__(
        self,
        settings: Settings | None = None,
        router: HybridRouter | None = None,
        client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._router = router or HybridRouter(self._settings)
        self._client = client

    def _sql_client(self):
        from app.sql.client import SqlClient
        if self._client is None:
            self._client = SqlClient(self._settings)
        return self._client

    def _table(self) -> str:
        return (self._settings.sql_default_table or "incident").strip() or "incident"

    def _database(self) -> str | None:
        return (self._settings.sql_default_database or self._settings.sql_database or "").strip() or None

    def generate_sql(self, question: str, provider, request_id: str = "", start_date: str | None = None, end_date: str | None = None) -> str:
        """Ask the LLM for a single read-only SELECT and return the raw SQL."""
        schema_card = build_schema_card(self._settings)
        prompt = (
            f"{_SQL_GEN_SYSTEM.format(schema_card=schema_card, max_rows=MAX_ROWS)}\n\n"
            f"\nUser question (in Persian): {question}\n\nSQL:"
        )
        if start_date and end_date:
            prompt += (
                "\nMANDATORY: every incident query/subquery must include the exact predicate "
                f"CreatedOn >= '{start_date}' AND CreatedOn < '{end_date}'."
            )
        try:
            resp = provider.generate(
                prompt,
                system="Return only raw T-SQL SELECT. No markdown, no comments.",
                max_tokens=self._settings.sql_analytics_max_tokens,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("[TEXT_SQL] LLM generation failed request_id=%s %s", request_id or "-", exc)
            raise
        raw = (resp.content or "").strip()
        # Strip a single markdown fence if the model wrapped it anyway.
        raw = re.sub(r"^```(?:sql)?\s*", "", raw, flags=re.I)
        raw = re.sub(r"\s*```$", "", raw)
        return raw.strip()

    def validate(self, sql: str) -> str:
        return validate_incident_sql(sql, self._table(), self._database())

    @staticmethod
    def _bind_effective_range(sql: str, start_date: str | None, end_date: str | None) -> tuple[str, list[str]]:
        if not start_date or not end_date:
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
            raise UnsafeIncidentSqlError("فیلتر بازه مؤثر در SQL تولیدشده وجود ندارد.")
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
    ) -> dict | None:
        """Run the full fallback pipeline.

        Returns a result dict, or ``None`` when it cannot be answered safely
        (caller shows the "could not be generated safely" Persian message).
        """
        rid = request_id or ""
        started = time.perf_counter()
        try:
            sql = self._sql_client()
            ping = sql.ping_cached()
            if ping.get("status") != "ok":
                logger.info("[TEXT_SQL] sql_unavailable request_id=%s", rid or "-")
                return None
        except Exception as exc:  # noqa: BLE001
            logger.warning("[TEXT_SQL] connectivity probe failed request_id=%s %s", rid or "-", exc)
            return None

        provider = self._router.get_selected_provider(
            provider_mode, TaskCategory.DEFAULT,
            model_override=model_override, question=question, file_count=0,
        )

        generated_sql = ""
        reason = ""
        for attempt in (1, 2):
            try:
                generated_sql = self.generate_sql(question, provider, rid, start_date, end_date)
                self.validate(generated_sql)
                logger.info("[TEXT_SQL] generated_validated request_id=%s attempt=%d", rid or "-", attempt)
                break
            except Exception as exc:  # noqa: BLE001
                reason = str(exc)
                logger.warning(
                    "[TEXT_SQL] generation/validation rejected request_id=%s attempt=%d reason=%s",
                    rid or "-", attempt, reason,
                )
                generated_sql = ""
                if attempt == 2:
                    logger.warning("[TEXT_SQL] rejected_sql request_id=%s sql=%r reason=%s", rid or "-", generated_sql, reason)
                    return None

        t_exec = time.perf_counter()
        try:
            generated_sql, sql_params = self._bind_effective_range(generated_sql, start_date, end_date)
            result = self._sql_client().exec_readonly(
                generated_sql,
                params=sql_params,
                max_rows=MAX_ROWS,
                timeout=self._settings.sql_query_timeout,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[TEXT_SQL] execution error request_id=%s %s", rid or "-", str(exc)[:400])
            return None
        exec_ms = int((time.perf_counter() - t_exec) * 1000)

        rows = result.get("rows", [])
        columns = result.get("columns", [])
        answer = _format_persian_answer(columns, rows)
        meta = {
            "source_type": "incident_text_sql",
            # ``_qi`` is a method on IncidentSqlService, not a module function;
            # calling it as ``_incident._qi`` raised AttributeError and turned
            # every successful Text-to-SQL run into "unavailable".
            "table": self._table(),
            "request_id": rid,
            "intent": "incident_analytical_fallback",
            "query_executed": True,
            "generated_sql": generated_sql,
            "sql_execution_time_ms": exec_ms,
            "row_count": len(rows),
        }
        logger.info(
            "[TEXT_SQL] completed request_id=%s rows=%d duration_ms=%d",
            rid or "-", len(rows), exec_ms,
        )
        return {
            "answer": answer,
            "kind": "incident_text_sql",
            "sources": [],
            "meta": meta,
            "table": {"columns": columns, "rows": rows[:MAX_ROWS]},
            "retrieved_count": len(rows),
            "usage": None,
            "provider": getattr(provider, "name", ""),
            "model": getattr(provider, "model", "") or getattr(provider, "_model", ""),
            "session_id": session_id,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }
