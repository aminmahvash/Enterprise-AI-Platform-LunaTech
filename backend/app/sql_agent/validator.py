"""Fail-closed SQL validation for the free-form Text-to-SQL agent.

This is the *only* safety gate between an LLM-generated statement and the
read-only CRM connection used by :mod:`app.sql_agent.executor`. It is
deliberately stricter than :mod:`app.sql.safety` (used by the existing
Global SQL Analytics feature): a bare semicolon is rejected outright (no
"tolerate one trailing semicolon" exception), and the statement is parsed
with :mod:`sqlglot` (``dialect="tsql"``) so a query that merely *contains* the
word ``SELECT`` somewhere but is not actually a single read-only SELECT can
never slip through.

Schema-driven guardrails (the allowlist and join graph come from
:mod:`app.sql_agent.catalog` -- never hard-coded here):

    1. Exactly one statement; it must be a ``SELECT`` (a leading ``WITH`` CTE
       is allowed as long as the query it wraps is a ``SELECT``).
    2. Only tables declared in ``schema_catalog.json`` may be referenced, and
       only their declared columns. Unknown tables/columns fail closed.
    3. A side-effect blacklist (INSERT/UPDATE/DELETE/DROP/ALTER/CREATE/EXEC/
       EXECUTE/TRUNCATE/GRANT/xp_/sp_) is rejected anywhere in the text.
    4. ``;``, line comments and block comments are forbidden outright.
    5. Every ``JOIN`` must follow an entry in the catalog ``relationships``
       list (matched by the ON columns, direction-independent); a join between
       unrelated tables is rejected.
    6. A table marked ``parent_required`` (e.g. ``annotation``,
       ``activitypointer``) may only be queried when joined to its parent --
       it can never appear standalone.
    7. If the statement is ``SELECT *`` or has neither ``TOP`` nor a bare
       aggregate function, ``TOP <max_rows>`` is injected automatically.
    8. Maximum statement length is enforced before any parsing is attempted.
"""

from __future__ import annotations

import logging
import re

import sqlglot
from sqlglot import exp

from app.sql_agent import catalog as _catalog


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
    # logical/boolean operators that sqlglot surfaces as Func nodes in some
    # parse shapes (AND under NOT EXISTS, etc.) -- they are operators, not calls.
    "and", "or", "not", "exists", "nullif", "coalesce", "isnull",
})


class SqlValidationError(ValueError):
    """Raised when a generated statement fails any safety/shape check."""


def _select_root(tree: exp.Expression) -> exp.Select:
    """Return the outer SELECT of a (possibly CTE-wrapped) query tree."""
    if isinstance(tree, exp.Select):
        return tree
    if isinstance(tree, exp.With) and isinstance(tree.this, exp.Select):
        return tree.this
    raise SqlValidationError("پرس‌وجو باید یک دستور SELECT (یا WITH ... SELECT) باشد.")


def _has_bare_aggregate(select: exp.Select) -> bool:
    return any(select.find_all(*_AGG_FUNCS))


def _has_star(select: exp.Select) -> bool:
    return any(isinstance(e, exp.Star) for e in select.expressions)


def _inject_top(select: exp.Select, max_rows: int) -> None:
    select.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))


# ---------------------------------------------------------------------------
# Catalog-derived allowlists (lower-cased). Never hard-coded table/column names.
# ---------------------------------------------------------------------------
def _logical_tables() -> dict[str, str]:
    """Map every accepted spelling (logical key + physical name) -> logical key."""
    mapping: dict[str, str] = {}
    for key, spec in _catalog.tables().items():
        mapping[key.lower()] = key
        phys = str(spec.get("physical_name") or "")
        if phys:
            mapping[phys.lower()] = key
    return mapping


def _resolve_table_identifier(name: str) -> str | None:
    if not name:
        return None
    return _logical_tables().get(name.lower())


def _columns_for(logical: str) -> frozenset[str]:
    return frozenset(c.lower() for c in _catalog.table_columns(logical))


def _matches_relationship(
    rels: list[dict],
    lt: str,
    lc: str,
    rt: str,
    rc: str,
) -> bool:
    for rel in rels:
        f = str(rel.get("from") or "").lower()
        t = str(rel.get("to") or "").lower()
        fc = str(rel.get("from_column") or "").lower()
        tc = str(rel.get("to_column") or "").lower()
        if f == lt and t == rt and fc == lc and tc == rc:
            return True
        if f == rt and t == lt and fc == rc and tc == lc:
            return True
    return False


def _col_parts(node: exp.Expression) -> tuple[str, str]:
    if not isinstance(node, exp.Column):
        return "", ""
    return (str(node.table or ""), str(node.name or ""))


def _resolve_join_edges(
    on: exp.Expression,
    alias_to_table: dict[str, str],
) -> list[tuple[str, str, str, str]]:
    """Flatten a JOIN ON into ``(left_table, left_col, right_table, right_col)``.

    Only ``col = col`` (optionally ANDed) is accepted; anything else is
    fail-closed. Every ON column must be explicitly qualified with its table
    alias so the relationship can be verified against the catalog.
    """
    edges: list[tuple[str, str, str, str]] = []

    def walk(node: exp.Expression) -> None:
        if isinstance(node, exp.And):
            walk(node.this)
            walk(node.expression)
            return
        if not isinstance(node, exp.EQ):
            raise SqlValidationError("شرط JOIN باید برابری ستون‌ها (col = col) باشد.")
        lq, lc = _col_parts(node.this)
        rq, rc = _col_parts(node.expression)
        if not lq or not rq:
            raise SqlValidationError("ستون‌های ON باید با alias جدول مشخص شوند تا رابطه قابل بررسی باشد.")
        lt = alias_to_table.get(lq.lower())
        rt = alias_to_table.get(rq.lower())
        if not lt or not rt:
            raise SqlValidationError("ستون ON به جدول ناشناخته اشاره می‌کند.")
        edges.append((lt, lc.lower(), rt, rc.lower()))

    walk(on)
    return edges


def _validate_schema(tree: exp.Expression) -> None:
    """Allow only catalog tables/columns; enforce the join + parent guardrails.

    SQL aliases (``cnt``, ``rn``), derived-table aliases (``t``) and CTE names
    (``x``) are produced by a valid SELECT and must be usable by the outer
    query. They are accepted only after collecting actual ``AS`` aliases from
    this very AST; arbitrary source columns remain fail-closed.
    """
    aliases = {a.alias.lower() for a in tree.find_all(exp.Alias) if a.alias}
    cte_aliases = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE) if c.alias_or_name}
    derived_aliases = {
        sub.alias_or_name.lower() for sub in tree.find_all(exp.Subquery)
        if sub.alias_or_name
    }
    valid_derived = aliases | cte_aliases | derived_aliases

    # Resolve every physical table reference and build the alias map.
    alias_to_table: dict[str, str] = {}
    scope_tables: list[str] = []
    for table in tree.find_all(exp.Table):
        name = table.name or ""
        logical = _resolve_table_identifier(name)
        if logical is None:
            # A reference to a CTE / derived alias is fine (it is produced by
            # a valid SELECT in this very query); anything else fails closed.
            if name.lower() in valid_derived:
                continue
            raise SqlValidationError(f"جدول خارج از شِمای مجاز است: {name}")
        if logical not in scope_tables:
            scope_tables.append(logical)
        alias = table.alias_or_name or ""
        if alias:
            alias_to_table[alias.lower()] = logical
        alias_to_table[name.lower()] = logical

    for column in tree.find_all(exp.Column):
        cname = (column.name or "").lower()
        qual = (column.table or "").lower()
        if qual:
            if qual in valid_derived:
                continue
            logical = alias_to_table.get(qual)
            if logical is None:
                raise SqlValidationError(f"کیفیت جدول ناشناخته برای ستون است: {column.name}")
            if cname not in _columns_for(logical):
                raise SqlValidationError(f"ستون خارج از شِمای مجاز است: {column.name}")
        else:
            if cname in valid_derived:
                continue
            if any(cname in _columns_for(t) for t in scope_tables):
                continue
            raise SqlValidationError(f"ستون خارج از شِمای مجاز است: {column.name}")

    # Join guardrail: every JOIN must follow a catalog relationship, and its
    # ON must reference the relationship's columns (direction-independent).
    joined_tables: set[str] = set()
    for join in tree.find_all(exp.Join):
        on = join.args.get("on")
        if on is None:
            raise SqlValidationError("JOIN باید شرط ON داشته باشد.")
        edges = _resolve_join_edges(on, alias_to_table)
        for lt, lc, rt, rc in edges:
            rels = _catalog.relationships_for(lt, rt)
            if not rels:
                raise SqlValidationError(f"JOIN غیرمجاز است: {lt} ↔ {rt} (رابطه در کاتالوگ نیست).")
            if not _matches_relationship(rels, lt, lc, rt, rc):
                raise SqlValidationError("شرط JOIN با ستون‌های رابطهٔ کاتالوگ هم‌خوان نیست.")
            joined_tables.add(lt)
            joined_tables.add(rt)

    # Parent guardrail: a table marked parent_required (only-child) may only
    # be queried joined to its parent -- never standalone. A correlated
    # subquery (NOT EXISTS ... WHERE child.ObjectId = parent.IncidentId) also
    # satisfies the parent link, so both explicit JOINs and correlated
    # predicates are accepted.
    correlated_tables: set[str] = set()
    for eq in tree.find_all(exp.EQ):
        lq, lc = _col_parts(eq.this)
        rq, rc = _col_parts(eq.expression)
        if not lq or not rq:
            continue
        lt = alias_to_table.get(lq.lower())
        rt = alias_to_table.get(rq.lower())
        if not lt or not rt:
            continue
        rels = _catalog.relationships_for(lt, rt)
        if rels and _matches_relationship(rels, lt, lc.lower(), rt, rc.lower()):
            correlated_tables.add(lt)
            correlated_tables.add(rt)

    for logical in scope_tables:
        if _catalog.requires_parent(logical) and logical not in joined_tables and logical not in correlated_tables:
            raise SqlValidationError(
                f"جدول «{logical}» فقط با join به جدول والد (incident) مجاز است."
            )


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
            to = node.args.get("to")
            if to is not None and to.this == exp.DataType.Type.DATE and _func_arity(node) != 2:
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
    """Validate SQL and log the pass/rejection outcome without user data.

    Full statements are never logged: generated SQL may embed customer names
    or dates as literals. Only shape metadata (length, statement kind) and
    the rule name are recorded.
    """
    logger.info("[SQL_AGENT_VALIDATOR] started sql_len=%d", len(sql or ""))
    try:
        bounded = _validate_and_bound(sql, max_rows=max_rows, max_length=max_length)
    except SqlValidationError as exc:
        # Stable class name only: messages embed table/column identifiers,
        # which must not reach ordinary logs (see function docstring).
        logger.warning(
            "[SQL_AGENT_VALIDATOR] rejected sql_len=%d rule=%s",
            len(sql or ""),
            type(exc).__name__,
        )
        raise
    head = (bounded or "").lstrip()[:4].upper()
    logger.info(
        "[SQL_AGENT_VALIDATOR] passed sql_len=%d bounded_len=%d head=%s",
        len(sql or ""), len(bounded or ""), head,
    )
    return bounded
