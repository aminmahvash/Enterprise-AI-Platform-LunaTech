"""Require an outer WHERE conjunct using the server-bound CRM identity."""
from sqlglot import Dialect, exp, parse_one
from sqlglot.tokens import TokenType

from app.text2sql.validation import InvalidQuery


def binding(identity):
    if identity.role == "owner":
        return {"OwnerId": ("OwnerId", identity.id)}
    return {"CompanyId": ("CustomerId", identity.id),
            "CustomerType": ("CustomerIdType", identity.customer_type)}


def _conjuncts(node):
    if isinstance(node, exp.Paren):
        yield from _conjuncts(node.this)
    elif isinstance(node, exp.And):
        yield from _conjuncts(node.this)
        yield from _conjuncts(node.expression)
    else:
        yield node


def _equalities(sql, source, parameter_type):
    tree = parse_one(sql, read="tsql")
    origin = tree.args.get("from_") if isinstance(tree, exp.Select) else None
    table = origin.this if origin else None
    if (not isinstance(table, exp.Table) or table.name.casefold() != source["table"].casefold()
            or table.db.casefold() != source["schema"].casefold()
            or tree.args.get("joins") or tree.args.get("with_")):
        raise InvalidQuery("entity_filter")
    where = tree.args.get("where")
    for clause in _conjuncts(where.this if where else None):
        if not isinstance(clause, exp.EQ):
            continue
        column, value = clause.this, clause.expression
        if isinstance(column, parameter_type):
            column, value = value, column
        if (isinstance(column, exp.Column) and column.table.casefold() in ("", table.alias_or_name.casefold())
                and isinstance(value, parameter_type)):
            yield column.name.casefold(), value.name


def prove_named_parameters(sql, source, required):
    actual = set(_equalities(sql, source, exp.Parameter))
    expected = {(field.casefold(), name) for name, (field, _) in required.items()}
    if not expected <= actual:
        raise InvalidQuery("entity_filter")


def prove_entity_filter(query, source, identity, *, extra=()):
    required = [*binding(identity).values(), *extra]
    tokens = [token for token in Dialect.get_or_raise("tsql").tokenize(query.sql)
              if token.token_type == TokenType.PLACEHOLDER and token.text == "?"]
    if len(tokens) != len(query.params):
        raise InvalidQuery("entity_filter")
    sql = query.sql
    for index, token in reversed(list(enumerate(tokens))):
        sql = sql[:token.start] + f":entity_bind_{index}" + sql[token.end + 1:]
    confirmed = set()
    for column, parameter in _equalities(sql, source, exp.Placeholder):
        if parameter.startswith("entity_bind_"):
            bound = query.params[int(parameter.rsplit("_", 1)[1])]
            for field, expected in required:
                if column == field.casefold() and type(bound) is type(expected) and bound == expected:
                    confirmed.add(field)
    if confirmed != {field for field, _ in required}:
        raise InvalidQuery("entity_filter")
