"""Replay a previously validated direct record query with its original binds."""
from dataclasses import dataclass
import re

from sqlglot import Dialect, exp, parse_one
from sqlglot.tokens import TokenType

from app.core.text_normalization import normalize_text
from app.text2sql.entity_display import detail_fields
from app.text2sql.validation import InvalidQuery


LIST = re.compile(r"^(?:(\d+)\s*(?:تا\s*ش(?:و|ون)?|تا(?:\s+ازش)?)\s+)?"
                  r"(?:لیست\s*ش|فهرست\s*ش|نشونم بده|نشانم بده|نشون بده|نشان بده|نمایش بده)$")
FIRST_OWNER = re.compile(r"^(?:اولی\s*ش|اولین(?:\s+مورد)?)\s+مالک\s*ش\s+(?:کیه|کیست|چه کسی است)$")


def followup(question):
    text = normalize_text(question).strip(" ؟?!.،,")
    if FIRST_OWNER.fullmatch(text):
        return "owner", None
    match = LIST.fullmatch(text)
    if match:
        return "list", match[1]
    return None


@dataclass(frozen=True)
class PreviousResult:
    source: str
    query: object
    request: object = None
    identity: object = None
    first_owner: str | None = None


def _direct_select(sql, spec):
    tree = parse_one(sql, read="tsql")
    if not isinstance(tree, exp.Select) or any(tree.args.get(key) for key in
            ("with_", "joins", "group", "having", "distinct")):
        return None, None
    origin = tree.args.get("from_")
    table = origin.this if origin else None
    if (not isinstance(table, exp.Table) or (table.db.casefold(), table.name.casefold()) !=
            (spec["schema"].casefold(), spec["table"].casefold()) or len(list(tree.find_all(exp.Select))) != 1):
        return None, None
    return tree, table


def remember(source, spec, query, result, kind, *, request=None, identity=None):
    if kind not in ("list", "count") or not detail_fields(source, spec["columns"]):
        return None
    tree, _ = _direct_select(query.sql, spec)
    if tree is None:
        return None
    projections = [item.unalias() for item in tree.expressions]
    if kind == "count":
        if len(projections) != 1 or not isinstance(projections[0], exp.Count):
            return None
        counted = projections[0].this
        if not (isinstance(counted, exp.Star)
                or isinstance(counted, exp.Column) and counted.name.casefold() == spec["key"].casefold()):
            return None
    elif not all(isinstance(item, exp.Column) for item in projections):
        return None
    owner = None
    if source == "incident" and result.rows:
        index = next((i for i, col in enumerate(projections)
                      if isinstance(col, exp.Column) and col.name.casefold() == "owneridname"), None)
        if index is not None and index < len(result.rows[0]) and isinstance(result.rows[0][index], str):
            owner = result.rows[0][index]
    return PreviousResult(source, query, request, identity, owner)


def replay(previous, spec, limit):
    sql = previous.query.sql
    tokens = [t for t in Dialect.get_or_raise("tsql").tokenize(sql) if t.token_type == TokenType.PLACEHOLDER]
    if len(tokens) != len(previous.query.params):
        raise InvalidQuery("entity_filter")
    params = {f"turn_p{i}": value for i, value in enumerate(previous.query.params)}
    for key, token in reversed(list(zip(params, tokens))):
        sql = sql[:token.start] + f"@{key}" + sql[token.end + 1:]
    tree, table = _direct_select(sql, spec)
    if tree is None:
        raise InvalidQuery("entity_filter")
    tree.set("expressions", [exp.column(field, table=table.alias_or_name, quoted=True)
                             for field in detail_fields(previous.source, spec["columns"])])
    # An ORDER BY alias may no longer exist after changing the projection.
    order = tree.args.get("order")
    if order:
        projected = {field.casefold() for field in spec["columns"]}
        if any(col.name.casefold() not in projected for col in order.find_all(exp.Column)):
            raise InvalidQuery("entity_filter")
    tree.limit(limit, copy=False)
    return tree.sql(dialect="tsql"), params
