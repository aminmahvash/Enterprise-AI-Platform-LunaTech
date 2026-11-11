"""Compile the understood scope and prove its binds before Reader dispatch."""
from dataclasses import dataclass

from sqlglot import Dialect, exp, parse_one
from sqlglot.tokens import TokenType

from app.core.text_normalization import normalize_text
from app.services.timefilter import _month_norm
from app.sql.safety import validate_select
from app.text2sql.engine import compile_engine, question_bounds
from app.text2sql.entity_display import _state_labels, detail_fields
from app.text2sql.entity_guard import _conjuncts
from app.text2sql.service import StopTurn
from app.text2sql.understanding import PILOT, grounded
from app.text2sql.validation import InvalidQuery, Query


@dataclass(frozen=True)
class Filter:
    column: str
    name: str
    op: str
    value: str | int
    label: str


OPS = {"=": exp.EQ, ">=": exp.GTE, "<": exp.LT}


def verified_filters(request, spec, question, identities):
    filters = []
    for identity in identities:
        if identity.role == "owner":
            filters.append(Filter("OwnerId", "owner_id", "=", identity.id, "کارشناس"))
        elif request.source == identity.source:
            filters.append(Filter(spec["key"], "subject_id", "=", identity.id, "مشتری"))
        elif identity.customer_type is not None:
            filters += [Filter("CustomerId", "subject_id", "=", identity.id, "مشتری"),
                        Filter("CustomerIdType", "subject_type", "=", identity.customer_type, "نوع مشتری")]
        else:
            raise StopTurn("reference_scope_unavailable")
    if request.state:
        options = spec.get("codes", {}).get("StateCode", {})
        if request.source == "incident":
            options = _state_labels(options)
        codes = {int(code) for code, label in options.items()
                 if normalize_text(label) == normalize_text(request.state)}
        if len(codes) != 1:
            raise StopTurn("reference_scope_unavailable")
        filters.append(Filter("StateCode", "state_id", "=", codes.pop(), request.state))
    if request.period:
        if not grounded(request.period, question):
            raise StopTurn("date_basis")
        field = "CreatedOn" if request.date_field == "created" else "ClosedOn"
        if spec["columns"].get(field, {}).get("timezone") != "UTC":
            raise StopTurn("closed_date_unavailable" if request.date_field == "closed" else "date_basis")
        period = _month_norm(request.period)
        bounds = question_bounds(period) or question_bounds("در " + period)
        if len(bounds) != 2:
            raise StopTurn("date_basis")
        filters += [Filter(field, "period_start", ">=", bounds[0], request.period),
                    Filter(field, "period_end", "<", bounds[1], request.period)]
    if not {item.column for item in filters} <= spec["columns"].keys():
        raise StopTurn("reference_scope_unavailable")
    if len({item.name for item in filters}) != len(filters):
        raise StopTurn("ambiguity")
    return tuple(filters)


def merge_filters(previous, additions):
    combined = {item.name: item for item in previous}
    for item in additions:
        if item.name in combined and combined[item.name].value != item.value:
            raise StopTurn("conflicting_followup")
        combined[item.name] = item
    return tuple(combined.values())


def marked_query(query):
    """Recover bind positions from an already compiled ODBC query."""
    tokens = [token for token in Dialect.get_or_raise("tsql").tokenize(query.sql)
              if token.token_type == TokenType.PLACEHOLDER and token.text == "?"]
    if len(tokens) != len(query.params):
        raise InvalidQuery("parameter")
    sql = query.sql
    params = {f"saved_{index}": value for index, value in enumerate(query.params)}
    for key, token in reversed(list(zip(params, tokens))):
        sql = sql[:token.start] + "@" + key + sql[token.end + 1:]
    return parse_one(sql, read="tsql"), params


def direct_anchor(tree, spec):
    origin = tree.args.get("from_") if isinstance(tree, exp.Select) else None
    table = origin.this if origin else None
    if (not isinstance(table, exp.Table)
            or (table.db.casefold(), table.name.casefold()) != (spec["schema"].casefold(), spec["table"].casefold())
            or tree.args.get("joins") or tree.args.get("with_") or len(list(tree.find_all(exp.Select))) != 1):
        raise InvalidQuery("entity_filter")
    return table


def prove_filters(query, spec, required):
    if not required:
        return
    tree, params = marked_query(query)
    table = direct_anchor(tree, spec)
    where = tree.args.get("where")
    confirmed = set()
    for predicate in _conjuncts(where.this if where else None):
        for item in required:
            if not isinstance(predicate, OPS[item.op]):
                continue
            column, bind = predicate.this, predicate.expression
            if item.op == "=" and isinstance(column, exp.Parameter):
                column, bind = bind, column
            if (not isinstance(column, exp.Column) or column.name.casefold() != item.column.casefold()
                    or column.table.casefold() not in ("", table.alias_or_name.casefold())
                    or not isinstance(bind, exp.Parameter)):
                continue
            actual = params.get(bind.name)
            if type(actual) is type(item.value) and actual == item.value:
                confirmed.add(item.name)
    if confirmed != {item.name for item in required}:
        raise InvalidQuery("entity_filter")


def filter_sql(filters, alias=None):
    return " AND ".join(f"{'[' + alias + '].' if alias else ''}[{item.column}] {item.op} @{item.name}"
                        for item in filters)


def display_fields(source, spec):
    fields = detail_fields(source, spec["columns"])
    if fields:
        return fields
    descriptive = ("Name", "FullName", "CompanyName", "StateCode", "StatusCode", "CreatedOn",
                   "OwnerIdName", "InvoiceNumber", "EstimatedValue")
    return tuple(field for field in descriptive if field in spec["columns"])


def sort_list(tree, table, spec, order):
    key = exp.column(spec["key"], table=table.alias_or_name, quoted=True)
    ordered = list(tree.args["order"].expressions) if tree.args.get("order") else []
    if not ordered and "CreatedOn" in spec["columns"]:
        created = exp.column("CreatedOn", table=table.alias_or_name, quoted=True)
        ordered.append(exp.Ordered(this=created, desc=order not in {"asc", "oldest"}))
    if not any(isinstance(item.this, exp.Column) and item.this.name.casefold() == spec["key"].casefold()
               for item in ordered):
        ordered.append(exp.Ordered(this=key, desc=order not in {"asc", "oldest"}))
    tree.set("order", exp.Order(expressions=ordered))


def pilot_sql(request, spec, filters, limit, identities):
    """Bind only complete historic pilot intent shapes; other shapes need SQL from the model."""
    entry = PILOT.get(request.intent)
    if entry is None or entry[:2] != (request.source, request.operation):
        return None
    kind = request.intent
    if request.order not in ("default", "newest") or request.date_field != "created":
        return None
    customer = kind in ("INCIDENT_CUSTOMER_COUNT_SQL", "INCIDENT_COMPANY_LIST_SQL", "INCIDENT_LATEST_ENTITY_SQL")
    dated = kind in ("INCIDENT_DATE_COUNT_SQL", "INCIDENT_DATE_LIST_SQL")
    state = next((item for item in filters if item.name == "state_id"), None)
    if customer != bool(identities) or (customer and (len(identities) != 1 or identities[0].role != "customer")):
        return None
    if dated != bool(request.period) or dated and _month_norm(request.period).strip() not in {
            "امروز", "دیروز", "این هفته", "این ماه", "در این هفته", "در این ماه"}:
        return None
    state_expected = {
        "INCIDENT_OPEN_COUNT_SQL": "باز", "INCIDENT_OPEN_LIST_SQL": "باز",
        "INCIDENT_ACTIVE_COUNT_SQL": "باز",
    }.get(kind)
    if state_expected and (state is None or normalize_text(state.label) not in {"باز", "فعال"}):
        return None
    if state and not (state_expected or customer or request.source in {"opportunity", "lead"}):
        return None
    if request.limit and request.operation != "list":
        return None
    where = filter_sql(filters)
    table = f"[{spec['schema']}].[{spec['table']}]"
    tail = " WHERE " + where if where else ""
    if kind == "INCIDENT_STATUS_SUMMARY_SQL":
        field = "StatusCode" if request.group == "status_reason" else "StateCode"
        if request.group not in ("state", "status_reason") or field not in spec["columns"]:
            return None
        return f"SELECT [{field}], COUNT_BIG(*) AS [TicketCount] FROM {table} GROUP BY [{field}]"
    if request.operation == "count":
        return f"SELECT COUNT_BIG(*) AS [TotalCount] FROM {table}{tail}"
    fields = display_fields(request.source, spec)
    if not fields:
        return None
    if kind in ("INCIDENT_LATEST_SQL", "INCIDENT_LATEST_ENTITY_SQL") and request.limit not in (None, 1):
        return None
    if kind in ("INCIDENT_LATEST_SQL", "INCIDENT_LATEST_ENTITY_SQL"):
        limit = 1
    columns = ", ".join(f"[{field}]" for field in fields)
    return f"SELECT TOP ({limit}) {columns} FROM {table}{tail}"


def _record_projections(tree):
    return not any(tree.args.get(key) for key in ("distinct", "group", "having")) and all(
        isinstance(item.unalias(), exp.Column) for item in tree.expressions)


def compile_scope(sql, values, installation, source, kind, filters, limit, order):
    """Validate the entire proposal before adding display fields or a stable order."""
    spec = installation.sources[source]
    query = compile_engine(sql, values, installation, (source,), None, "query")
    prove_filters(query, spec, filters)
    tree = parse_one(sql, read="tsql")
    if kind == "count":
        if (tree.args.get("group") or tree.args.get("having") or len(tree.expressions) != 1
                or not isinstance(tree.expressions[0].unalias(), exp.Count)):
            raise InvalidQuery("count_shape")
        counted = tree.expressions[0].unalias().this
        if not (isinstance(counted, exp.Star)
                or isinstance(counted, exp.Column) and counted.name.casefold() == spec["key"].casefold()):
            raise InvalidQuery("count_shape")
    elif kind == "list":
        if not _record_projections(tree):
            raise InvalidQuery("list_shape")
        table = direct_anchor(tree, spec)
        existing = {item.unalias().name.casefold() for item in tree.expressions}
        output = {item.alias_or_name.casefold() for item in tree.expressions}
        for field in display_fields(source, spec):
            if field.casefold() not in existing | output:
                tree.append("expressions", exp.column(field, table=table.alias_or_name, quoted=True))
        sort_list(tree, table, spec, order)
        # Respect the user's limit. A model's narrower, unrequested TOP cannot
        # silently shrink the page.
        tree.limit(limit, copy=False)
    elif kind == "aggregate":
        measures = [item.unalias() for item in tree.expressions if isinstance(item.unalias(), exp.AggFunc)]
        if not measures:
            raise InvalidQuery("aggregate_shape")
        if tree.args.get("group"):
            if order == "default" or not tree.args.get("order"):
                grouping = tree.args["group"].expressions
                tree.set("order", exp.Order(expressions=[exp.Ordered(this=measures[0].copy(), desc=order != "asc"),
                              *[exp.Ordered(this=item.copy()) for item in grouping]]))
            tree.limit(limit, copy=False)
    rewritten = tree.sql(dialect="tsql")
    if rewritten != sql:
        query = compile_engine(rewritten, values, installation, (source,), None, "query")
        prove_filters(query, spec, filters)
    return query


def replay_scope(previous, installation, source, kind, filters, additions, limit):
    spec = installation.sources[source]
    tree, params = marked_query(previous)
    table = direct_anchor(tree, spec)
    if tree.args.get("distinct") or tree.args.get("group") or tree.args.get("having"):
        raise InvalidQuery("previous_scope")
    if additions:
        predicate = filter_sql(additions, table.alias_or_name)
        tree.where(predicate, append=True, copy=False, dialect="tsql")
        params.update({item.name: item.value for item in additions})
    if kind == "count":
        tree.set("expressions", [exp.alias_(exp.Count(this=exp.Star(), big_int=True), "TotalCount")])
        tree.set("order", None)
        tree.set("limit", None)
    else:
        fields = display_fields(source, spec)
        if not fields:
            raise InvalidQuery("projection")
        tree.set("expressions", [exp.column(field, table=table.alias_or_name, quoted=True) for field in fields])
        tree.limit(limit, copy=False)
    return compile_scope(tree.sql(dialect="tsql"), params, installation, source, kind, filters, limit, "default")


def next_page(query, spec, offset, limit):
    """Paginate a validated, ordered single-table SELECT using server-only binds."""
    tree = parse_one(query.sql, read="tsql")
    direct_anchor(tree, spec)
    if not _record_projections(tree) or not tree.args.get("order") or not tree.args.get("limit"):
        raise InvalidQuery("previous_scope")
    tree.set("limit", None)
    sql = tree.sql(dialect="tsql") + " OFFSET ? ROWS FETCH NEXT ? ROWS ONLY"
    validate_select(sql)
    return Query(sql, (*query.params, offset, limit), (*query.names, "page_offset", "page_limit"))
