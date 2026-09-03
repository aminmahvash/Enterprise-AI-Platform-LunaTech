"""Fail-closed SQL validation for the free-form Text-to-SQL agent.

This is the *only* safety gate between an LLM-generated statement and the
read-only CRM connection used by :mod:`app.sql_agent.executor`. It is
deliberately stricter than :mod:`app.sql.safety` (used by the existing
Global SQL Analytics feature): a bare semicolon is rejected outright (no
"tolerate one trailing semicolon" exception), and the statement is parsed
with :mod:`sqlglot` (``dialect="tsql"``) so a query that merely *contains* the
word ``SELECT`` somewhere but is not actually a single read-only SELECT can
never slip through.

Rules (see project spec):
    1. Exactly one statement; it must be a ``SELECT`` (a leading ``WITH`` CTE
       is allowed as long as the query it wraps is a ``SELECT``).
    2. Only the approved ``incident`` schema is available. Every physical
       table and source column is checked from sqlglot's parsed AST.
    3. Only A2's side-effect blacklist is rejected: INSERT/UPDATE/DELETE/DROP/
       ALTER/CREATE/EXEC/EXECUTE/TRUNCATE/GRANT/xp_/sp_.
    4. ``;``, line comments and block comments are forbidden outright.
    5. If the statement is ``SELECT *`` or has neither ``TOP`` nor a bare
       aggregate function, ``TOP <max_rows>`` is injected automatically.
    5. Maximum statement length is enforced before any parsing is attempted.
"""

from __future__ import annotations

import logging
import re

import sqlglot
from sqlglot import exp


logger = logging.getLogger(__name__)

DEFAULT_MAX_ROWS = 200
DEFAULT_MAX_LENGTH = 4000

# Anywhere in the raw text (case-insensitive). Word-boundary so "sp_" also
# catches "sp_executesql" etc.  ``xp_``/``sp_`` are intentionally matched as
# prefixes without a trailing word boundary requirement.
_BLACKLIST = re.compile(
    r"\b(insert|update|delete|drop|alter|create|exec|execute|truncate|grant)\b|\b(?:xp_|sp_)\w*",
    re.IGNORECASE,
)

_ALLOWED_TABLES = frozenset({"incident"})
_ALLOWED_COLUMNS = frozenset({
    "incidentid", "ticketnumber", "title", "description", "createdon",
    "modifiedon", "owneridname", "customeridname", "subjectidname", "statecode",
})

_AGG_FUNCS = (exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max)
_DATEPARTS = frozenset({
    "year", "quarter", "month", "dayofyear", "day", "week", "weekday",
    "hour", "minute", "second", "millisecond", "microsecond", "nanosecond",
})
_ALLOWED_FUNCTION_NAMES = frozenset({
    "count", "sum", "avg", "min", "max", "cast", "convert", "getdate",
    "dateadd", "datediff", "datepart", "year", "month", "day", "row_number",
    "case", "if", "current_timestamp", "timestrtotime", "time_str_to_time",
    "tsordstodate", "ts_or_ds_to_date", "extract", "date_add", "date_diff",
})


class SqlValidationError(ValueError):
    """Raised when a generated statement fails any safety/shape check."""


def _select_root(tree: exp.Expression) -> exp.Select:
    """Return the outer SELECT of a (possibly CTE-wrapped) query tree."""
    if isinstance(tree, exp.Select):
        return tree
    # sqlglot attaches WITH as an arg on the Select node itself for T-SQL, so
    # a top-level With wrapper is rare, but handle it defensively.
    if isinstance(tree, exp.With) and isinstance(tree.this, exp.Select):
        return tree.this
    raise SqlValidationError("پرس‌وجو باید یک دستور SELECT (یا WITH ... SELECT) باشد.")


def _has_bare_aggregate(select: exp.Select) -> bool:
    return any(select.find_all(*_AGG_FUNCS))


def _has_star(select: exp.Select) -> bool:
    return any(isinstance(e, exp.Star) for e in select.expressions)


def _inject_top(select: exp.Select, max_rows: int) -> None:
    select.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))


def _validate_schema(tree: exp.Expression) -> None:
    """Allow exactly the incident table and its published column surface.

    SQL aliases (``cnt``, ``rn``, derived-table alias ``t``) are produced by a
    valid SELECT and must be usable by the outer query/order clause. They are
    therefore accepted only after collecting actual ``AS`` aliases from this
    very AST; arbitrary source columns remain fail-closed.
    """
    aliases = {a.alias.lower() for a in tree.find_all(exp.Alias) if a.alias}
    cte_aliases = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE) if c.alias_or_name}
    derived_aliases = {
        sub.alias_or_name.lower() for sub in tree.find_all(exp.Subquery)
        if sub.alias_or_name
    }
    valid_derived = aliases | cte_aliases | derived_aliases

    for table in tree.find_all(exp.Table):
        name = (table.name or "").lower()
        if name not in _ALLOWED_TABLES and name not in cte_aliases:
            raise SqlValidationError(f"جدول خارج از شِمای مجاز است: {table.name}")

    for column in tree.find_all(exp.Column):
        name = (column.name or "").lower()
        qualifier = (column.table or "").lower()
        if name in _ALLOWED_COLUMNS or name in aliases:
            continue
        # A derived/CTE alias may expose an alias created by its inner SELECT.
        if qualifier in valid_derived and name in aliases:
            continue
        raise SqlValidationError(f"ستون خارج از شِمای مجاز است: {column.name}")


def _func_arity(node: exp.Expression) -> int:
    """Count semantic function args while ignoring parser metadata flags."""
    keys = {
        "this", "expression", "expressions", "unit", "to", "format", "style",
    }
    count = 0
    for key, value in node.args.items():
        if key not in keys or value is None:
            continue
        count += len(value) if isinstance(value, list) else 1
    return count


def _datepart(node: exp.Expression) -> str:
    unit = node.args.get("unit") or node.args.get("this")
    return str(getattr(unit, "name", "") or getattr(unit, "this", "") or "").lower()


def _validate_date_functions(tree: exp.Expression) -> None:
    """Validate the exact A2 date-function signatures parsed by sqlglot."""
    for node in tree.walk():
        if isinstance(node, exp.DateAdd):
            if _func_arity(node) != 3 or _datepart(node) not in _DATEPARTS:
                raise SqlValidationError("DATEADD فقط با DATEADD(datepart, number, date) مجاز است.")
            if not isinstance(node.args.get("expression"), (exp.Literal, exp.Neg, exp.Column, exp.Add, exp.Sub, exp.Mod)):
                raise SqlValidationError("آرگومان number در DATEADD مجاز نیست.")
        elif isinstance(node, exp.DateDiff):
            if _func_arity(node) != 3 or _datepart(node) not in _DATEPARTS:
                raise SqlValidationError("DATEDIFF فقط با DATEDIFF(datepart, start, end) مجاز است.")
        elif isinstance(node, exp.Extract):
            part = str(getattr(node.args.get("this"), "this", "") or "").lower()
            if _func_arity(node) != 2 or part not in _DATEPARTS:
                raise SqlValidationError("DATEPART فقط با datepart مجاز و یک مقدار تاریخ مجاز است.")
        elif isinstance(node, (exp.Year, exp.Month, exp.Day)):
            if _func_arity(node) != 1:
                raise SqlValidationError(f"{node.key.upper()} فقط یک آرگومان می‌پذیرد.")
        elif isinstance(node, exp.Cast):
            target = node.args.get("to")
            if target is not None and target.this == exp.DataType.Type.DATE and _func_arity(node) != 2:
                raise SqlValidationError("CAST(... AS DATE) نامعتبر است.")
        elif isinstance(node, exp.Convert):
            # T-SQL CONVERT(type, expression [, style]); sqlglot emits 2/3.
            if _func_arity(node) not in {2, 3}:
                raise SqlValidationError("CONVERT فقط با ۲ یا ۳ آرگومان مجاز است.")

    # GETDATE() is parsed as CurrentTimestamp. Reject any textual attempt to
    # pass arguments, even if a future parser version accepts/coerces it.
    for match in re.finditer(r"\bGETDATE\s*\((.*?)\)", tree.sql(dialect="tsql"), re.IGNORECASE | re.DOTALL):
        if match.group(1).strip():
            raise SqlValidationError("GETDATE هیچ آرگومانی نمی‌پذیرد.")


def _validate_function_names(tree: exp.Expression) -> None:
    """Reject every SQL function not explicitly present in A2's whitelist."""
    for node in tree.find_all(exp.Func):
        name = node.sql_name().lower()
        if name not in _ALLOWED_FUNCTION_NAMES:
            raise SqlValidationError(f"تابع خارج از whitelist است: {node.sql_name()}")


def _validate_and_bound(
    sql: str,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_length: int = DEFAULT_MAX_LENGTH,
) -> str:
    """Validate a generated SQL statement and return the (possibly amended) SQL.

    Raises :class:`SqlValidationError` on ANY violation. On success the
    returned string is guaranteed to be a single read-only ``SELECT``
    (optionally ``WITH ... SELECT``) with either an explicit ``TOP N``
    (``N <= max_rows``) or a bare aggregate with no unbounded row return.
    """
    if not sql or not sql.strip():
        raise SqlValidationError("SQL خالی است.")

    raw = sql.strip()

    if len(raw) > max_length:
        raise SqlValidationError(f"طول SQL بیش از حد مجاز است (حداکثر {max_length} کاراکتر).")

    if ";" in raw:
        raise SqlValidationError("کاراکتر «;» در SQL مجاز نیست.")

    if "--" in raw or "/*" in raw or "*/" in raw:
        raise SqlValidationError("کامنت در SQL مجاز نیست.")

    match = _BLACKLIST.search(raw)
    if match:
        raise SqlValidationError(f"SQL شامل عبارت ممنوع است: {match.group(0)!r}")

    try:
        statements = sqlglot.parse(raw, dialect="tsql")
    except Exception as exc:  # noqa: BLE001 - any parser failure is a rejection
        raise SqlValidationError(f"SQL قابل تفسیر (parse) نیست: {exc}") from exc

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SqlValidationError("فقط یک دستور SQL مجاز است.")

    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.With)):
        raise SqlValidationError(
            f"دستور باید SELECT باشد؛ نوع دریافتی: {type(tree).__name__}"
        )

    select = _select_root(tree)

    # Any DML/DDL expression nested anywhere (e.g. inside a subquery that
    # sqlglot still parsed as a Select wrapper) is rejected defensively.
    forbidden_nodes = (
        exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Alter,
        exp.Create, exp.Merge, exp.Command,
    )
    if any(select.find_all(*forbidden_nodes)):
        raise SqlValidationError("SQL شامل زیرعبارت غیرمجاز (DML/DDL) است.")

    _validate_schema(tree)
    _validate_function_names(tree)
    _validate_date_functions(tree)

    limit = select.args.get("limit")
    has_star = _has_star(select)
    has_agg = _has_bare_aggregate(select)

    if has_star or (limit is None and not has_agg):
        _inject_top(select, max_rows)
    elif limit is not None:
        try:
            bound = int(limit.expression.this)
        except (AttributeError, TypeError, ValueError):
            bound = None
        if bound is not None and bound > max_rows:
            _inject_top(select, max_rows)

    return tree.sql(dialect="tsql")


def validate_and_bound(
    sql: str,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_length: int = DEFAULT_MAX_LENGTH,
) -> str:
    """Validate SQL and log the exact pass/rejection reason at the entry gate."""
    logger.info("[SQL_AGENT_VALIDATOR] started sql=%r", sql)
    try:
        bounded = _validate_and_bound(sql, max_rows=max_rows, max_length=max_length)
    except SqlValidationError as exc:
        logger.warning(
            "[SQL_AGENT_VALIDATOR] rejected sql=%r rule=%s",
            sql,
            exc,
        )
        raise
    logger.info("[SQL_AGENT_VALIDATOR] passed sql=%r bounded_sql=%r", sql, bounded)
    return bounded
