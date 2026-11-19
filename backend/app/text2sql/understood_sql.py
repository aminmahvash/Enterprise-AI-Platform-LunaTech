"""Compile the understood scope and prove its binds before Reader dispatch."""
from dataclasses import dataclass

from sqlglot import Dialect, exp, parse_one
from sqlglot.tokens import TokenType

from app.core.text_normalization import normalize_text
from app.services.timefilter import _JALALI_MONTH_INDEX, _gregorian_to_jalali, _month_norm, tehran_today
from app.sql.safety import UnsafeSqlError, validate_select
from app.text2sql.engine import BIND, compile_engine, question_bounds
from app.text2sql.entity_display import _state_labels, detail_fields
from app.text2sql.entity_guard import _conjuncts
from app.text2sql.service import StopTurn
from app.text2sql.understanding import PILOT, grounded
from app.text2sql.validation import BANNED, MAX_LENGTH, MAX_ROWS, InvalidQuery, Query


@dataclass(frozen=True)
class Filter:
    column: str
    name: str
    op: str
    value: str | int | tuple[int, ...]
    label: str

    def values(self):
        return self.value if self.op in {"IN", "NOT IN"} else (self.value,)

    def parameters(self):
        if self.op in {"IN", "NOT IN"}:
            return {f"{self.name}_{index}": value for index, value in enumerate(self.values())}
        return {self.name: self.value}


CREATED_FIELD = "CreatedOn"


OPS = {"=": exp.EQ, ">=": exp.GTE, "<": exp.LT}
RECORD_OPS = {**OPS, ">": exp.GT, "<=": exp.LTE, "<>": exp.NEQ, "LIKE": exp.Like}


@dataclass(frozen=True)
class RecordPredicate:
    column: str
    operator: str
    values: tuple


@dataclass(frozen=True)
class SortColumn:
    column: str
    descending: bool


@dataclass(frozen=True)
class RecordScope:
    source: str
    predicates: tuple[RecordPredicate, ...]
    order: tuple[SortColumn, ...]

    def with_filters(self, filters):
        additions = (RecordPredicate(item.column, item.op, item.values()) for item in filters)
        return RecordScope(self.source, tuple(dict.fromkeys((*self.predicates, *additions))), self.order)


def current_jalali_year():
    today = tehran_today()
    return _gregorian_to_jalali(today.year, today.month, today.day)[0]


def verified_filters(request, spec, question, identities, *, open_status_codes=()):
    filters = []
    for identity in identities:
        if identity.role == "owner":
            filters.append(Filter("OwnerId", "owner_id", "=", identity.id, "کارشناس"))
        elif request.source == identity.source:
            filters.append(Filter(spec["key"], "subject_id", "=", identity.id, "مشتری"))
        elif spec.get("panel_columns") and request.source == "contact" and identity.source == "account" and "ParentCustomerId" in spec["columns"]:
            filters.append(Filter("ParentCustomerId", "subject_id", "=", identity.id, "مشتری"))
        elif identity.customer_type is not None:
            filters += [Filter("CustomerId", "subject_id", "=", identity.id, "مشتری"),
                        Filter("CustomerIdType", "subject_type", "=", identity.customer_type, "نوع مشتری")]
        else:
            raise StopTurn("reference_scope_unavailable")
    if open_status_codes:
        filters.append(Filter("StatusCode", "open_status", "IN", tuple(open_status_codes), request.state))
    elif request.state:
        state_field = "IsDisabled" if request.source == "systemuser" and spec.get("panel_columns") else "StateCode"
        options = spec.get("codes", {}).get(state_field, {})
        if request.source == "incident":
            options = _state_labels(options)
        codes = {int(code) for code, label in options.items()
                 if normalize_text(label) == normalize_text(request.state)}
        if len(codes) != 1:
            raise StopTurn("reference_scope_unavailable")
        filters.append(Filter(state_field, "state_id", "=", codes.pop(), request.state))
    if request.period:
        if not grounded(request.period, question):
            raise StopTurn("date_basis")
        field = CREATED_FIELD if request.date_field == "created" else "ClosedOn"
        if spec["columns"].get(field, {}).get("timezone") != "UTC":
            raise StopTurn("closed_date_unavailable" if request.date_field == "closed" else "date_basis")
        period = _month_norm(request.period)
        if days := getattr(request, "jalali_days", None):
            year = days.year or current_jalali_year()
            tokens = "".join(char if char.isalnum() else " " for char in period).split()
            numbers = [int(word) for word in tokens if word.isdecimal()]
            expected = [days.first, days.last] + ([days.year] if days.year is not None else [])
            if numbers != expected or {_JALALI_MONTH_INDEX[word] for word in tokens
                                       if word in _JALALI_MONTH_INDEX} != {days.month}:
                raise StopTurn("date_basis")
            bounds = question_bounds(f"از {year}/{days.month}/{days.first} تا {year}/{days.month}/{days.last}")
        else:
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


def direct_anchor(tree, spec, *, allow_joins=False):
    origin = tree.args.get("from_") if isinstance(tree, exp.Select) else None
    table = origin.this if origin else None
    if (not isinstance(table, exp.Table)
            or (table.db.casefold(), table.name.casefold()) != (spec["schema"].casefold(), spec["table"].casefold())
            or (tree.args.get("joins") and not allow_joins) or tree.args.get("with_") or len(list(tree.find_all(exp.Select))) != 1):
        raise InvalidQuery("entity_filter")
    return table


def prove_filters(query, spec, required, *, allow_joins=False):
    if not required:
        return
    tree, params = marked_query(query)
    table = direct_anchor(tree, spec, allow_joins=allow_joins)
    where = tree.args.get("where")
    confirmed = set()
    for predicate in _conjuncts(where.this if where else None):
        for item in required:
            aliases = (table.alias_or_name.casefold(),) if allow_joins else ("", table.alias_or_name.casefold())
            if item.op == "IN":
                if (isinstance(predicate, exp.In) and isinstance(predicate.this, exp.Column)
                        and predicate.this.name.casefold() == item.column.casefold()
                        and predicate.this.table.casefold() in aliases):
                    values = [params.get(node.name) for node in predicate.expressions if isinstance(node, exp.Parameter)]
                    if (len(values) == len(predicate.expressions) == len(item.values())
                            and all(type(value) is int for value in values)
                            and set(values) == set(item.values())):
                        confirmed.add(item.name)
                continue
            if not isinstance(predicate, OPS[item.op]):
                continue
            column, bind = predicate.this, predicate.expression
            if item.op == "=" and isinstance(column, exp.Parameter):
                column, bind = bind, column
            if (not isinstance(column, exp.Column) or column.name.casefold() != item.column.casefold()
                    or column.table.casefold() not in aliases
                    or not isinstance(bind, exp.Parameter)):
                continue
            actual = params.get(bind.name)
            if type(actual) is type(item.value) and actual == item.value:
                confirmed.add(item.name)
    if confirmed != {item.name for item in required}:
        raise InvalidQuery("entity_filter")


def filter_sql(filters, alias=None):
    conditions = []
    for item in filters:
        field = f"[{alias}].[{item.column}]" if alias else f"[{item.column}]"
        if item.op in {"IN", "NOT IN"}:
            marks = ", ".join("@" + name for name in item.parameters())
            conditions.append(f"{field} {item.op} ({marks})")
        else:
            conditions.append(f"{field} {item.op} @{item.name}")
    return " AND ".join(conditions)


def display_fields(source, spec):
    fields = detail_fields(source, spec["columns"])
    if fields:
        return fields
    if spec.get("panel_columns"):
        return tuple(name for name in spec["panel_columns"] if spec["columns"][name]["type"] != "uniqueidentifier")[:12]
    descriptive = ("Name", "FullName", "CompanyName", "StateCode", "StatusCode", "CreatedOn",
                   "OwnerIdName", "InvoiceNumber", "EstimatedValue")
    return tuple(field for field in descriptive if field in spec["columns"])


def sort_list(tree, table, spec, order):
    key = exp.column(spec["key"], table=table.alias_or_name, quoted=True)
    ordered = list(tree.args["order"].expressions) if tree.args.get("order") else []
    descending = order not in {"asc", "oldest"}
    if not ordered and "CreatedOn" in spec["columns"]:
        created = exp.column("CreatedOn", table=table.alias_or_name, quoted=True)
        ordered.append(exp.Ordered(this=created, desc=descending, nulls_first=not descending))
    if not any(isinstance(item.this, exp.Column) and item.this.name.casefold() == spec["key"].casefold()
               for item in ordered):
        ordered.append(exp.Ordered(this=key, desc=descending, nulls_first=not descending))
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


def compile_scope(sql, values, installation, source, kind, filters, limit, order, *, related=()):
    """Validate the entire proposal before adding display fields or a stable order."""
    spec = installation.sources[source]
    if kind == "count" and isinstance(sql, str) and len(sql) <= MAX_LENGTH and ";" not in sql and not BANNED.search(sql):
        try:
            tree = parse_one(validate_select(sql), read="tsql")
        except UnsafeSqlError:
            raise InvalidQuery("statement") from None
        if isinstance(tree, exp.Select) and len(tree.expressions) == 1 and isinstance(tree.expressions[0], exp.Count):
            tree.set("expressions", [exp.alias_(tree.expressions[0], "TotalCount")])
            sql = tree.sql(dialect="tsql")
    allowed = (source, *related)
    query = compile_engine(sql, values, installation, allowed, None, "query")
    prove_filters(query, spec, filters, allow_joins=bool(related))
    tree, values = marked_query(query)
    if related:
        direct_anchor(tree, spec, allow_joins=True)
        used_joins = {(join.this.db.casefold(), join.this.name.casefold()) for join in tree.args.get("joins", ())
                      if isinstance(join.this, exp.Table)}
        if used_joins != {(installation.sources[key]["schema"].casefold(), installation.sources[key]["table"].casefold())
                          for key in related}:
            raise InvalidQuery("join_scope")
    if kind == "count":
        if (tree.args.get("group") or tree.args.get("having") or len(tree.expressions) != 1
                or not isinstance(tree.expressions[0].unalias(), exp.Count)):
            raise InvalidQuery("count_shape")
        counted = tree.expressions[0].unalias().this
        if not (isinstance(counted, exp.Star)
                or isinstance(counted, exp.Column) and counted.name.casefold() == spec["key"].casefold()):
            raise InvalidQuery("count_shape")
        if isinstance(counted, exp.Star):
            table = direct_anchor(tree, spec, allow_joins=bool(related))
            tree.expressions[0].unalias().set("this", exp.column(spec["key"], table=table.alias_or_name, quoted=True))
    elif kind == "list":
        if not _record_projections(tree):
            raise InvalidQuery("list_shape")
        table = direct_anchor(tree, spec, allow_joins=bool(related))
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
                descending = order != "asc"
                tree.set("order", exp.Order(expressions=[
                    exp.Ordered(this=measures[0].copy(), desc=descending, nulls_first=not descending),
                    *[exp.Ordered(this=item.copy(), desc=False, nulls_first=True) for item in grouping],
                ]))
            tree.limit(limit, copy=False)
    rewritten = tree.sql(dialect="tsql")
    used = set(BIND.findall(rewritten))
    query = compile_engine(rewritten, {key: value for key, value in values.items() if key in used},
                           installation, allowed, None, "query")
    prove_filters(query, spec, filters, allow_joins=bool(related))
    return query


def capture_scope(query, spec, source, kind):
    """Keep only structured values from a validated query, with no stored SQL."""
    if kind not in ("count", "list"):
        return None
    try:
        tree, params = marked_query(query)
        table = direct_anchor(tree, spec)
    except InvalidQuery:
        return None
    if tree.args.get("distinct") or tree.args.get("group") or tree.args.get("having"):
        return None
    columns = {column.casefold(): column for column in spec["columns"]}

    def name(column):
        if isinstance(column, exp.Column) and column.table.casefold() in ("", table.alias_or_name.casefold()):
            return columns.get(column.name.casefold())
        return None

    predicates = []
    where = tree.args.get("where")
    for clause in _conjuncts(where.this) if where else ():
        operator = next((op for op, cls in RECORD_OPS.items() if isinstance(clause, cls)), None)
        if operator:
            column, param = clause.this, clause.expression
            if operator == "=" and isinstance(column, exp.Parameter):
                column, param = param, column
            if not name(column) or not isinstance(param, exp.Parameter) or param.name not in params:
                return None
            predicates.append(RecordPredicate(name(column), operator, (params[param.name],)))
        elif (isinstance(clause, exp.In) and name(clause.this) and clause.expressions
              and all(isinstance(item, exp.Parameter) and item.name in params for item in clause.expressions)):
            predicates.append(RecordPredicate(name(clause.this), "IN",
                                              tuple(params[item.name] for item in clause.expressions)))
        elif (isinstance(clause, exp.Not) and isinstance(clause.this, exp.In)
              and name(clause.this.this) and clause.this.expressions
              and all(isinstance(item, exp.Parameter) and item.name in params for item in clause.this.expressions)):
            predicates.append(RecordPredicate(name(clause.this.this), "NOT IN",
                                              tuple(params[item.name] for item in clause.this.expressions)))
        else:
            target = clause.this if isinstance(clause, exp.Not) else clause
            if not isinstance(target, exp.Is) or not isinstance(target.expression, exp.Null) or not name(target.this):
                return None
            predicates.append(RecordPredicate(name(target.this),
                                              "IS NOT NULL" if isinstance(clause, exp.Not) else "IS NULL", ()))
    ordering = []
    order = tree.args.get("order")
    projection_aliases = {item.alias_or_name.casefold(): item.unalias() for item in tree.expressions}
    for item in order.expressions if order else ():
        field = item.this
        if isinstance(field, exp.Column) and not field.table:
            field = projection_aliases.get(field.name.casefold(), field)
        physical = name(field)
        if not physical:
            return None
        ordering.append(SortColumn(physical, bool(item.args.get("desc"))))
    return RecordScope(source, tuple(predicates), tuple(ordering))


def record_query(scope, installation, kind, required, limit, *, offset=0):
    """Build a new guarded SELECT from the session's table, predicates and order."""
    if not scope or kind not in ("count", "list") or type(limit) is not int or not 1 <= limit <= MAX_ROWS:
        raise InvalidQuery("previous_scope")
    if type(offset) is not int or not 0 <= offset < 2**31 or offset and kind != "list":
        raise InvalidQuery("previous_scope")
    spec = installation.sources[scope.source]
    table = f"[{spec['schema']}].[{spec['table']}]"
    parameters = {}
    predicates = []
    for index, item in enumerate(scope.predicates):
        if item.column not in spec["columns"]:
            raise InvalidQuery("previous_scope")
        column = f"[{item.column}]"
        marks = []
        for value_index, value in enumerate(item.values):
            key = f"scope_{index}_{value_index}"
            parameters[key] = value
            marks.append("@" + key)
        if item.operator in {"IN", "NOT IN"} and marks:
            predicates.append(f"{column} {item.operator} ({', '.join(marks)})")
        elif item.operator in RECORD_OPS and len(marks) == 1:
            predicates.append(f"{column} {item.operator} {marks[0]}")
        elif item.operator in ("IS NULL", "IS NOT NULL") and not marks:
            predicates.append(f"{column} {item.operator}")
        else:
            raise InvalidQuery("previous_scope")
    tail = f"FROM {table}"
    if predicates:
        tail += " WHERE " + " AND ".join(predicates)
    if kind == "count":
        sql = f"SELECT COUNT_BIG([{spec['key']}]) AS [TotalCount] {tail}"
        return compile_scope(sql, parameters, installation, scope.source, kind, required, limit, "default")
    fields = display_fields(scope.source, spec)
    order = list(scope.order)
    if not order and "CreatedOn" in spec["columns"]:
        order.append(SortColumn("CreatedOn", True))
    if not any(item.column == spec["key"] for item in order):
        order.append(SortColumn(spec["key"], True))
    if not fields or not {item.column for item in order} <= spec["columns"].keys():
        raise InvalidQuery("previous_scope")
    columns = ", ".join(f"[{field}]" for field in fields)
    order_sql = ", ".join(f"[{item.column}] {'DESC' if item.descending else 'ASC'}" for item in order)
    tail += f" ORDER BY {order_sql}"
    bounded = compile_scope(f"SELECT TOP ({limit}) {columns} {tail}", parameters,
                            installation, scope.source, kind, required, limit, "default")
    if not offset:
        return bounded
    # OFFSET is only generated here, from the same validated structure.
    sql = f"SELECT {columns} {tail} OFFSET ? ROWS FETCH NEXT ? ROWS ONLY"
    names = tuple(BIND.findall(sql))
    sql = validate_select(BIND.sub("?", sql))
    params = tuple(parameters[name] for name in names)
    if params != bounded.params:
        raise InvalidQuery("previous_scope")
    page = Query(sql, (*params, offset, limit), (*names, "page_offset", "page_limit"))
    prove_filters(page, spec, required)
    return page
