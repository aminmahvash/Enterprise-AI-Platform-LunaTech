"""Strict shape checks plus the existing catalog validator and T-SQL renderer."""
from __future__ import annotations

import re
from dataclasses import dataclass
from math import isfinite

import sqlglot
from sqlglot import exp

from app.sql.safety import UnsafeSqlError, lexical_sql
from app.sql_agent.validator import SqlValidationError, validate_and_bound
from app.text2sql.catalog import IDENTIFIER

MAX_ROWS = 200
MAX_LENGTH = 4000
PARAM = re.compile(r"p[1-9][0-9]?\Z")
MARKER = re.compile(r":(p[1-9][0-9]?|company_id)\b")
BANNED = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|MERGE|CREATE|DROP|ALTER|TRUNCATE|EXEC(?:UTE)?|INTO|"
    r"OPENROWSET|OPENQUERY|OPENDATASOURCE|WAITFOR|DECLARE|GRANT|REVOKE|DENY|"
    r"DBCC|RECONFIGURE|USE|OPTION|NEXT\s+VALUE\s+FOR)\b|\b(?:xp_|sp_)\w*",
    re.I,
)
SHAPE = {
    exp.Select: {"expressions", "from_", "joins", "where", "group", "having", "order", "limit",
                 "with_", "distinct"},
    exp.Table: {"this", "db", "alias"},
    exp.Column: {"this", "table"},
    exp.Join: {"this", "on", "kind", "side"},
    exp.With: {"expressions"},
    exp.CTE: {"this", "alias"},
    exp.TableAlias: {"this"},
    exp.Group: {"expressions"},
    exp.Order: {"expressions"},
    exp.Limit: {"expression"},
    exp.Distinct: {"expressions"},
}
# Positive expression vocabulary. Future parser shapes fail closed.
EXPRESSION_TYPES = {
    exp.Identifier, exp.From, exp.Where, exp.Having, exp.Ordered, exp.Alias,
    exp.And, exp.Or, exp.Not, exp.Paren, exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE,
    exp.In, exp.Is, exp.Null, exp.Between, exp.Like, exp.Add, exp.Sub, exp.Mul, exp.Div,
    exp.Mod, exp.Neg, exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Star,
    exp.Case, exp.If, exp.Coalesce, exp.Nullif, exp.Literal, exp.Placeholder,
}


class InvalidQuery(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Query:
    sql: str
    params: tuple
    names: tuple
    masked_positions: tuple = ()


def _present(value):
    return value is not None and value is not False and value != []


def _validate_nodes(tree, edges):
    discriminator = {(edge["polymorphic"]["from_type_column"].lower(),
                      str(edge["polymorphic"]["to_type_value"]))
                     for edge in edges if edge.get("polymorphic")}
    if len(list(tree.walk())) > 320 or len(list(tree.find_all(exp.Select))) > 4:
        raise InvalidQuery("complexity")
    for node in tree.walk():
        kind = type(node)
        if kind in SHAPE:
            if any(_present(v) for k, v in node.args.items() if k not in SHAPE[kind]):
                raise InvalidQuery("shape")
        elif kind not in EXPRESSION_TYPES:
            raise InvalidQuery("expression")
        if isinstance(node, exp.Identifier) and not IDENTIFIER.fullmatch(node.name):
            raise InvalidQuery("identifier")
        if isinstance(node, exp.Literal):
            parent = node.parent
            if isinstance(parent, exp.Limit) and not node.is_string and node.this.isascii() and node.this.isdigit():
                if parent.parent is not tree:
                    raise InvalidQuery("inner_limit")
                continue
            other = (parent.expression if parent.this is node else parent.this) if isinstance(parent, exp.EQ) else None
            if (not node.is_string and isinstance(other, exp.Column)
                    and (other.name.lower(), node.this) in discriminator):
                continue
            raise InvalidQuery("literal")
        if isinstance(node, exp.Placeholder) and not PARAM.fullmatch(node.name):
            raise InvalidQuery("parameter")
        if isinstance(node, exp.In) and node.args.get("query"):
            raise InvalidQuery("shape")
    if not tree.args.get("from_"):
        raise InvalidQuery("source")
    for select in tree.find_all(exp.Select):
        if any(item.unalias().is_star for item in select.expressions):
            raise InvalidQuery("PROJECTION_STAR")
        labels = [item.alias_or_name.lower() for item in select.expressions]
        if not all(labels) or len(labels) > 20 or len(set(labels)) != len(labels):
            raise InvalidQuery("projection")
        if any(not isinstance(item, (exp.Column, exp.Alias)) for item in select.expressions):
            raise InvalidQuery("projection")


def _bind_company(tree, installation, sources, company_id):
    if tree.args.get("with_"):
        raise InvalidQuery("company_scope")
    table = tree.args["from_"].this
    if not isinstance(table, exp.Table):
        raise InvalidQuery("company_scope")
    anchor = next((installation.sources[key] for key in sources
                   if installation.sources[key]["table"].lower() == table.name.lower()), {})
    company = anchor.get("company")
    if not company:
        raise InvalidQuery("company_scope")
    alias = table.alias_or_name
    condition = exp.column(company["id"], table=alias).eq(exp.Placeholder(this="company_id"))
    extra = {"company_id": company_id}
    if "type" in company:
        # An approved discriminator literal is needed for the legacy JOIN proof.
        value = company["value"]
        condition = exp.and_(condition, exp.column(company["type"], table=alias).eq(exp.Literal.number(value)))
    tree.where(condition, append=True, copy=False)
    return extra


def _check_phones(tree, installation):
    joins = tree.args.get("joins") or []
    anchor = tree.args["from_"].this
    if (len(joins) != 1 or joins[0].side != "LEFT" or tree.args.get("where")
            or any(tree.args.get(clause) for clause in ("group", "having", "distinct", "limit"))
            or anchor.name.lower() != installation.sources["account"]["table"].lower()
            or joins[0].this.name.lower() != installation.sources["contact"]["table"].lower()):
        raise InvalidQuery("phone_contract")
    projected = set()
    for item in tree.expressions:
        col = item.this if isinstance(item, exp.Alias) else item
        if isinstance(col, exp.Column):
            projected.add((col.table.lower(), col.name.lower()))
    contact = joins[0].this.alias_or_name.lower()
    account = anchor.alias_or_name.lower()
    predicate = joins[0].args["on"]
    if not isinstance(predicate, exp.And) or not all(
            isinstance(fact, exp.EQ) for fact in (predicate.this, predicate.expression)):
        raise InvalidQuery("phone_contract")
    relationship = next((edge for edge in installation.edges(("account", "contact"))
                         if edge["from"] == "contact" and edge["to"] == "account"
                         and edge.get("polymorphic")), None)
    if relationship is None:
        raise InvalidQuery("phone_contract")
    poly = relationship["polymorphic"]

    def parts(item):
        if isinstance(item, exp.Column):
            return item.table.lower(), item.name.lower()
        if isinstance(item, exp.Literal) and not item.is_string:
            return "", item.this
        raise InvalidQuery("phone_contract")

    facts = {frozenset((parts(fact.this), parts(fact.expression)))
             for fact in (predicate.this, predicate.expression)}
    expected = {
        frozenset(((account, relationship["to_column"].lower()), (contact, relationship["from_column"].lower()))),
        frozenset(((contact, poly["from_type_column"].lower()), ("", str(poly["to_type_value"])))),
    }
    if facts != expected:
        raise InvalidQuery("phone_contract")
    required = {(account, field) for field in ("telephone1", "telephone2", "telephone3", "fax")}
    required |= {(contact, field) for field in ("fullname", "telephone1", "telephone2", "telephone3", "mobilephone")}
    if not required <= projected:
        raise InvalidQuery("phone_contract")


def _masked_positions(tree, installation, sources):
    protected = [col for col in tree.find_all(exp.Column) if col.name.lower() == "description"]
    if not protected:
        return ()
    account = installation.sources.get("account", {})
    description = account.get("columns", {}).get("Description", {})
    origin = tree.args.get("from_")
    table = origin.this if origin else None
    incident = (installation.environment == "live" and set(sources) == {"incident"}
                and "Description" in installation.sources.get("incident", {}).get("columns", {})
                and isinstance(table, exp.Table) and table.db.casefold() == "dbo"
                and table.name.casefold() == "incident")
    masked = ("account" in sources and description.get("display_only") == "mask_secrets"
              and isinstance(table, exp.Table) and table.name.casefold() == "account")
    if (not (incident or masked)
            or any(tree.args.get(k) for k in ("with_", "joins", "distinct", "group", "having"))):
        raise InvalidQuery("masked_projection")
    positions = []
    for column in protected:
        expression = column.parent if isinstance(column.parent, exp.Alias) else column
        position = next((i for i, item in enumerate(tree.expressions) if item is expression), None)
        if position is None or column.table and column.table.lower() != table.alias_or_name.lower():
            raise InvalidQuery("masked_projection")
        order = tree.args.get("order")
        if order and any(c.name.lower() == expression.alias_or_name.lower() for c in order.find_all(exp.Column)):
            raise InvalidQuery("masked_projection")
        positions.append(position)
    return tuple(positions) if masked else ()


def compile_query(sql, values, installation, sources, *, company_id=None, purpose="query"):
    if (not isinstance(sql, str) or not sql.strip() or len(sql) > MAX_LENGTH
            or ";" in sql or BANNED.search(sql)):
        raise InvalidQuery("statement")
    try:
        lexical_sql(sql)
        parsed = sqlglot.parse(sql, read="tsql")
    except (UnsafeSqlError, sqlglot.errors.SqlglotError, RecursionError):
        raise InvalidQuery("parse") from None
    if len(parsed) != 1 or not isinstance(parsed[0], exp.Select):
        raise InvalidQuery("statement")
    tree = parsed[0]
    edges = installation.edges(sources)
    _validate_nodes(tree, edges)
    masked_positions = _masked_positions(tree, installation, sources)
    markers = {node.name for node in tree.find_all(exp.Placeholder)}
    if not isinstance(values, dict) or markers != values.keys():
        raise InvalidQuery("parameter")
    for value in values.values():
        if (type(value) not in (str, int, float, bool)
                or type(value) is str and (len(value) > 200 or "\0" in value)
                or type(value) is int and not -(2**63) <= value < 2**63
                or type(value) is float and not isfinite(value)):
            raise InvalidQuery("parameter")
    values = dict(values)
    if purpose == "company_phones":
        _check_phones(tree, installation)
    if purpose == "primary_phone":
        origin = tree.args.get("from_")
        source = origin.this if origin else None
        projections = tree.expressions
        field = projections[0].unalias() if len(projections) == 1 else None
        account = installation.sources.get("account", {})
        if (company_id is None or not isinstance(source, exp.Table)
                or source.name.lower() != account.get("table", "").lower()
                or not isinstance(field, exp.Column) or field.name.lower() != "telephone1"
                or any(tree.args.get(clause) for clause in
                       ("where", "joins", "with_", "group", "having", "distinct", "limit"))):
            raise InvalidQuery("primary_phone_scope")
    if company_id is not None:
        values.update(_bind_company(tree, installation, sources, company_id))
    try:
        bounded = validate_and_bound(tree.sql(dialect="tsql"), max_rows=MAX_ROWS, max_length=MAX_LENGTH,
                                     snapshot=installation.snapshot(sources), allow_left=True)
    except SqlValidationError as exc:
        raise InvalidQuery(exc.rule_code) from None
    names = tuple(MARKER.findall(bounded))
    if set(names) != values.keys():
        raise InvalidQuery("parameter")
    return Query(MARKER.sub("?", bounded), tuple(values[name] for name in names), names, masked_positions)
