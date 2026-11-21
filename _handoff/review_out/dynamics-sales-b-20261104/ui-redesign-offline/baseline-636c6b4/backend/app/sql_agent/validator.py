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
    7. Projection stars are rejected. The returned result is bounded with
       TOP <max_rows>; computational subqueries must not be silently cut.
    8. Maximum statement length is enforced before any parsing is attempted.
"""

from __future__ import annotations

import logging
import re

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import Scope, traverse_scope

from app.sql_agent import catalog as _catalog
from app.sql.safety import UnsafeSqlError, lexical_sql
from app.sql_agent.trace import SQL_VALIDATION_CODES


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
    "dateadd", "datediff", "datepart", "year", "month", "day", "row_number", "dense_rank",
    "case", "if", "current_timestamp", "timestrtotime", "time_str_to_time",
    "tsordstodate", "ts_or_ds_to_date", "extract", "date_add", "date_diff",
    # logical/boolean operators that sqlglot surfaces as Func nodes in some
    # parse shapes (AND under NOT EXISTS, etc.) -- they are operators, not calls.
    "and", "or", "not", "exists", "nullif", "coalesce", "isnull",
})


class SqlValidationError(ValueError):
    """Raised when a generated statement fails any safety/shape check."""

    def __init__(self, message, *, rule_code='SQL_VALIDATION_REJECTED'):
        super().__init__(message)
        self.rule_code = (rule_code if type(rule_code) is str and rule_code in SQL_VALIDATION_CODES
                          else 'SQL_VALIDATION_REJECTED')


def _select_root(tree: exp.Expression) -> exp.Select:
    """Return the outer SELECT of a (possibly CTE-wrapped) query tree."""
    if isinstance(tree, exp.Select):
        return tree
    if isinstance(tree, exp.With) and isinstance(tree.this, exp.Select):
        return tree.this
    raise SqlValidationError("پرس‌وجو باید یک دستور SELECT (یا WITH ... SELECT) باشد.")


def _has_bare_aggregate(select: exp.Select) -> bool:
    return not select.args.get("group") and any(
        node.find_ancestor(exp.Select) is select and not node.find_ancestor(exp.Window)
        for node in select.find_all(*_AGG_FUNCS)
    )


def _has_star(select: exp.Select) -> bool:
    return any(e.is_star for e in select.expressions)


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


def _validate_schema(tree: exp.Expression, snapshot: _catalog.ActiveSourcesSnapshot) -> None:
    """Resolve columns per SQL scope; prove mandatory catalog relationship edges."""
    scopes = traverse_scope(tree)
    if not scopes or any(not isinstance(s.expression, exp.Select) for s in scopes):
        raise SqlValidationError("ساختار scope پشتیبانی نمی‌شود.")
    physical_specs = {spec["physical_name"].lower(): spec for spec in snapshot.sources.values()}
    for table in tree.find_all(exp.Table):
        spec = physical_specs.get(table.name.lower())
        if table.catalog or (table.db and (spec is None or
                table.db.lower() != str(spec.get("schema") or "").lower())):
            raise SqlValidationError("پیشوند database یا schema تأییدنشده مجاز نیست.", rule_code='NAMESPACE_NOT_ALLOWED')
    physical = {s["physical_name"].lower(): key for key, s in snapshot.sources.items()}
    maps = {}
    visiting = set()

    def sources(scope):
        if scope in maps:
            return maps[scope]
        if scope in visiting:
            raise SqlValidationError("CTE بازگشتی مجاز نیست.")
        visiting.add(scope)
        result = {}
        for alias, (_, source) in scope.selected_sources.items():
            if isinstance(source, Scope):
                sources(source)
                names = source.outer_columns or [e.alias_or_name for e in source.expression.expressions]
                if len(names) != len(source.expression.expressions) or any(not n for n in names):
                    raise SqlValidationError("تعداد یا نام ستون‌های خروجی قابل بررسی نیست.")
                names = [n.lower() for n in names if n]
                if len(names) != len(set(names)):
                    raise SqlValidationError("نام خروجی مبهم است.")
                result[alias.lower()] = (None, frozenset(names))
            else:
                logical = physical.get(source.name.lower())
                if logical is None:
                    raise SqlValidationError("این داده در این نصب فعال نیست", rule_code='SOURCE_NOT_ALLOWED')
                schema = snapshot.sources[logical].get("schema")
                if schema:
                    # Canonicalize only parser-resolved physical sources; CTE
                    # names/aliases are never rewritten by string replacement.
                    source.set("db", exp.to_identifier(schema, quoted=True))
                result[alias.lower()] = (logical, frozenset(
                    c.lower() for c in snapshot.sources[logical]["columns"]))
        visiting.remove(scope)
        maps[scope] = result
        return result

    for scope in scopes:
        sources(scope)

    # Without approved edges, the pilot permits one source input, including
    # a linear CTE/derived projection, but no second read or predicate input.
    # Count repeated reads and derived/CTE references too: an IN over the same
    # CTE can infer an unapproved self-relationship without a second table name.
    source_reads = sum(logical is not None for entries in maps.values()
                       for logical, _ in entries.values())
    predicate_input = any(scope.is_subquery and maps[scope] for scope in scopes)
    if not snapshot.relationships and (source_reads > 1 or predicate_input):
        raise SqlValidationError("رابطه چندمنبعی برای این پایلوت تأیید نشده است.", rule_code='MULTI_SOURCE_NOT_APPROVED')

    def resolve(scope, col):
        current = scope
        while current:
            entries = maps[current]
            qualifier, name = (col.table or "").lower(), col.name.lower()
            if qualifier:
                if qualifier in entries:
                    logical, cols = entries[qualifier]
                    if name not in cols:
                        raise SqlValidationError("این داده در این نصب فعال نیست", rule_code='COLUMN_NOT_ALLOWED')
                    return current, qualifier, logical
            else:
                matches = [(a, l) for a, (l, cols) in entries.items() if name in cols]
                if len(matches) > 1:
                    raise SqlValidationError("ستون مبهم است.")
                if matches:
                    return current, matches[0][0], matches[0][1]
            # A missing unqualified local column may still exist in the real
            # source but be inactive. Never reinterpret it as a correlated
            # outer column; correlations must name their source explicitly.
            if not current.is_subquery or not qualifier:
                break
            current = current.parent
        raise SqlValidationError("ستون یا alias مجاز نیست.", rule_code='COLUMN_NOT_ALLOWED')

    def conjuncts(node):
        if isinstance(node, exp.Paren):
            return conjuncts(node.this)
        if isinstance(node, exp.And):
            return conjuncts(node.this) + conjuncts(node.expression)
        return [node] if node is not None else []

    def mandatory_exists_path(child, ancestor):
        # An inner predicate constrains its own inputs. It constrains an
        # outer row only through a positive, mandatory EXISTS at each level.
        # A scalar aggregate may emit a row even when its input is empty.
        while child is not ancestor:
            parent = child.parent
            exists = child.expression.parent
            if parent is None or not isinstance(exists, exp.Exists):
                return False
            if (child.expression.args.get("group") or child.expression.args.get("having")
                    or any(child.find_all(exp.AggFunc))):
                return False
            where = parent.expression.args.get("where")
            if not any(exists is fact for fact in conjuncts(where.this if where else None)):
                return False
            child = parent
        return True

    linked = set()
    for scope in scopes:
        select = scope.expression
        output_aliases = {e.alias.lower() for e in select.expressions if e.alias}
        # Scope.columns omits names matching output aliases even inside ORDER
        # expressions. Walk this scope's AST so only a bare ORDER BY alias is
        # exempted; child scopes resolve their own correlations below.
        for column in scope.find_all(exp.Column):
            if column.db or column.catalog:
                raise SqlValidationError("پیشوند ستون مجاز نیست.")
            ordered = column.parent
            if (not column.table and column.name.lower() in output_aliases and
                    isinstance(ordered, exp.Ordered) and ordered.this is column and
                    ordered.parent is select.args.get("order")):
                continue
            resolve(scope, column)
        where = select.args.get("where")
        facts = conjuncts(where.this if where else None)
        for join in select.args.get("joins") or []:
            if join.side or join.kind not in ("", "INNER") or join.args.get("on") is None:
                raise SqlValidationError("فقط INNER JOIN با ON قابل بررسی مجاز است.", rule_code='JOIN_FORM_UNSUPPORTED')
            facts += conjuncts(join.args["on"])

        def edge(eq):
            if not isinstance(eq, exp.EQ) or not isinstance(eq.this, exp.Column) or not isinstance(eq.expression, exp.Column):
                return None
            left, right = eq.this, eq.expression
            if not left.table or not right.table:
                return None
            lb, rb = resolve(scope, left), resolve(scope, right)
            for rel in snapshot.relationships:
                f, t = rel["from"], rel["to"]
                fc, tc = rel["from_column"].lower(), rel["to_column"].lower()
                if (lb[2], left.name.lower(), rb[2], right.name.lower()) == (f, fc, t, tc):
                    return rel, lb, rb
                if (rb[2], right.name.lower(), lb[2], left.name.lower()) == (f, fc, t, tc):
                    return rel, rb, lb
            return None

        def prove(match):
            rel, source, target = match
            poly = rel.get("polymorphic")
            if poly:
                values = []
                for fact in facts:
                    relevant = [c for c in fact.find_all(exp.Column)
                                if c.name.lower() == poly["from_type_column"].lower() and resolve(scope, c) == source]
                    if relevant and (not isinstance(fact, exp.EQ) or not
                            ((isinstance(fact.this, exp.Column) and isinstance(fact.expression, exp.Literal)) or
                             (isinstance(fact.expression, exp.Column) and isinstance(fact.this, exp.Literal)))):
                        raise SqlValidationError("قید نوع پیچیده قابل بررسی نیست.")
                    if not relevant:
                        continue
                    for col, literal in ((fact.this, fact.expression), (fact.expression, fact.this)):
                        if isinstance(col, exp.Column) and isinstance(literal, exp.Literal):
                            if col.name.lower() == poly["from_type_column"].lower() and resolve(scope, col) == source:
                                values.append(str(literal.this))
                if not values or any(v != str(poly["to_type_value"]) for v in values):
                    raise SqlValidationError("قید نوع چندریختی غایب یا متناقض است.")
            for binding in (source, target):
                if mandatory_exists_path(scope, binding[0]):
                    linked.add(binding)

        available = {select.args["from_"].this.alias_or_name.lower()} if select.args.get("from_") else set()
        for join in select.args.get("joins") or []:
            on = conjuncts(join.args["on"])
            matches = [edge(fact) for fact in on]
            matches = [m for m in matches if m is not None]
            joined_alias = join.this.alias_or_name.lower()
            if not matches or not any(
                m[1][0] is scope and m[2][0] is scope and
                ((m[1][1] == joined_alias and m[2][1] in available) or
                 (m[2][1] == joined_alias and m[1][1] in available)) for m in matches):
                raise SqlValidationError("JOIN با رابطه فعال کاتالوگ هم‌خوان نیست.")
            for match in matches:
                prove(match)
            available.add(joined_alias)
        # Optional or opaque correlations must not escape relationship proof
        # merely because AND-flattening did not expose a mandatory edge.
        for predicate in scope.find_all(exp.Predicate):
            bindings = {resolve(scope, col)[0] for col in predicate.find_all(exp.Column)
                        if col.find_ancestor(exp.Select) is select}
            if len(bindings) > 1 and (edge(predicate) is None or not any(
                    predicate is fact for fact in facts)):
                raise SqlValidationError("رابطه هم‌بسته الزام‌آور یا قابل بررسی نیست.")
        for fact in facts:
            match = edge(fact)
            if match and (match[1][0] is not scope or match[2][0] is not scope):
                prove(match)
    for scope, entries in maps.items():
        for alias, (logical, _) in entries.items():
            if logical and snapshot.sources[logical].get("parent_required") and (scope, alias, logical) not in linked:
                raise SqlValidationError("این منبع فقط با رابطه معتبر به والد مجاز است.")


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
            raise SqlValidationError(f"تابع خارج از whitelist است: {node.sql_name()}", rule_code='FUNCTION_NOT_ALLOWED')


def _validate_and_bound(
    sql: str,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_length: int = DEFAULT_MAX_LENGTH,
    snapshot: _catalog.ActiveSourcesSnapshot | None = None,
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
    if type(max_rows) is not int or max_rows <= 0 or type(max_length) is not int or max_length <= 0:
        raise SqlValidationError("حدود SQL باید عدد صحیح مثبت باشند.")

    if len(raw) > max_length:
        raise SqlValidationError(f"طول SQL بیش از حد مجاز است (حداکثر {max_length} کاراکتر).")

    try:
        lexical_sql(raw)
    except UnsafeSqlError:
        raise SqlValidationError("کامنت یا ساختار lexical نامعتبر است.", rule_code='LEXICAL_REJECTED') from None
    if ";" in raw:
        raise SqlValidationError("کاراکتر «;» در SQL مجاز نیست.", rule_code='STATEMENT_SEPARATOR')

    match = _BLACKLIST.search(raw)
    if match:
        raise SqlValidationError(f"SQL شامل عبارت ممنوع است: {match.group(0)!r}")

    try:
        statements = sqlglot.parse(raw, dialect="tsql")
    except Exception as exc:  # noqa: BLE001 - any parser failure is a rejection
        raise SqlValidationError(f"SQL قابل تفسیر (parse) نیست: {exc}", rule_code='SQL_PARSE_REJECTED') from exc

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SqlValidationError("فقط یک دستور SQL مجاز است.")

    tree = statements[0]
    # Query-valued IN and scalar subqueries do not have a relationship proof in
    # this bounded tool contract. Derived tables/CTEs and checked EXISTS remain supported.
    for subquery in tree.find_all(exp.Subquery):
        if not isinstance(subquery.parent,(exp.From,exp.Join,exp.Exists)):
            parent=subquery.parent;inner=subquery.this;outer=parent.find_ancestor(exp.Select)
            inside=(inner.args.get('from_').this if isinstance(inner,exp.Select) and inner.args.get('from_') else None)
            outside=(outer.args.get('from_').this if isinstance(outer,exp.Select) and outer.args.get('from_') else None)
            projected=inner.expressions[0] if isinstance(inner,exp.Select) and len(inner.expressions)==1 else None
            primary_keys={s.get('id_column','').lower() for s in (snapshot if snapshot is not None else _catalog.get_active_sources()).sources.values()
                          if isinstance(inside,exp.Table) and s['physical_name'].lower()==inside.name.lower()}
            identity_aggregate=(isinstance(parent,exp.In) and isinstance(parent.this,exp.Column)
                and isinstance(inside,exp.Table) and isinstance(outside,exp.Table) and inside.name.lower()==outside.name.lower()
                and not inner.args.get('joins') and isinstance(projected,(exp.Min,exp.Max)) and isinstance(projected.this,exp.Column)
                and parent.this.name.lower()==projected.this.name.lower() and parent.this.name.lower() in primary_keys)
            if identity_aggregate:continue
            raise SqlValidationError('این شکل زیرپرس‌وجو قرارداد رابطه قابل بررسی ندارد.',rule_code='JOIN_FORM_UNSUPPORTED')
    if not isinstance(tree, (exp.Select, exp.With)):
        raise SqlValidationError(
            f"دستور باید SELECT باشد؛ نوع دریافتی: {type(tree).__name__}"
        )

    select = _select_root(tree)
    if any(not isinstance(star.parent, exp.Count) for star in tree.find_all(exp.Star)):
        raise SqlValidationError("ستاره فقط در COUNT(*) مجاز است.", rule_code='PROJECTION_STAR')

    # Any DML/DDL expression nested anywhere (e.g. inside a subquery that
    # sqlglot still parsed as a Select wrapper) is rejected defensively.
    forbidden_nodes = (
        exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Alter,
        exp.Create, exp.Merge, exp.Command, exp.Into,
    )
    if any(select.find_all(*forbidden_nodes)):
        raise SqlValidationError("SQL شامل زیرعبارت غیرمجاز (DML/DDL) است.")

    try:
        _validate_schema(tree, snapshot if snapshot is not None else _catalog.get_active_sources())
    except (_catalog.CatalogConfigError, SqlValidationError):
        raise
    except Exception:
        raise SqlValidationError("ساختار scope قابل بررسی نیست.") from None
    _validate_function_names(tree)
    _validate_date_functions(tree)

    for scope in traverse_scope(tree):
        current = scope.expression
        if _has_star(current):
            raise SqlValidationError("SELECT * و alias.* مجاز نیست.", rule_code='PROJECTION_STAR')
        limit = current.args.get("limit")
        if limit is not None:
            value = limit.expression
            if not isinstance(value, exp.Literal) or value.is_string or not str(value.this).isdigit() or int(value.this) <= 0 or limit.args.get("limit_options"):
                raise SqlValidationError("TOP باید عدد صحیح مثبت و بدون PERCENT/TIES باشد.")
            if int(value.this) > max_rows:
                if current is not select:
                    raise SqlValidationError("TOP زیرپرس‌وجو از سقف مجاز بیشتر است.")
                _inject_top(current, max_rows)
        elif current is select and not _has_bare_aggregate(current):
            # A CTE feeding AVG/SUM/COUNT is computation, not a returned page.
            # Injecting TOP there silently changes the aggregate's meaning.
            _inject_top(current, max_rows)

    return tree.sql(dialect="tsql")


def validate_and_bound(
    sql: str,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_length: int = DEFAULT_MAX_LENGTH,
    *, snapshot: _catalog.ActiveSourcesSnapshot | None = None,
) -> str:
    """Validate SQL and log the pass/rejection outcome without user data.

    Full statements are never logged: generated SQL may embed customer names
    or dates as literals. Only shape metadata (length, statement kind) and
    the rule name are recorded.
    """
    logger.info("[SQL_AGENT_VALIDATOR] started sql_len=%d", len(sql or ""))
    try:
        bounded = _validate_and_bound(sql, max_rows=max_rows, max_length=max_length, snapshot=snapshot)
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
