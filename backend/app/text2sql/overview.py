"""Single-source overview metrics derived from a guarded count's predicates."""
from sqlglot import exp

from app.text2sql.active_answers import active_titles
from app.text2sql.understood_sql import Filter, capture_scope, compile_scope, direct_anchor, marked_query, verified_filters
from app.text2sql.understanding import DataRequest
from app.text2sql.service import StopTurn
from app.text2sql.validation import InvalidQuery


OVERVIEW_SCHEMA = {
    "type": "object",
    "properties": {"action": {"type": "string"}, "source": {"type": "string"}},
    "required": ["action", "source"],
}
INSTRUCTION = (
    "Decide whether the original message asks for a broad activity or business overview. Return "
    "{action: overview, source: exact catalog key if explicitly mentioned, otherwise empty string}. "
    "Explicit requests for a list, which specific records were registered, detailed rows, a ranking, a record, a particular measure, or a "
    "conversation follow-up are not overviews. Never reinterpret an unsupported business metric. "
    "For those and for non-reports return {action: normal, source: empty string}. "
    "Keep time and filter words in the original request. Never choose a default source for an unscoped overview."
)


def report_sources(installation, requested):
    titles = active_titles(installation)
    if requested:
        return (requested,) if requested in titles else ()
    # SchemaManager.state orders its physical source names this way as well.
    return tuple(sorted((key for key in titles if installation.sources[key].get("overview_include") is True),
                        key=lambda key: (installation.sources[key]["schema"], installation.sources[key]["table"])))


def count_shape(query, spec, source):
    tree, params = marked_query(query)
    direct_anchor(tree, spec)
    scope = capture_scope(query, spec, source, "count")
    if scope is None or any(tree.args.get(key) for key in ("distinct", "limit", "order", "having")):
        raise InvalidQuery("overview_scope")
    measure = tree.expressions[0].unalias()
    if not isinstance(measure, exp.Count) or not isinstance(measure.this, exp.Column):
        raise InvalidQuery("overview_count")
    return tree, params, scope


def group_query(query, installation, source, field, required):
    spec = installation.sources[source]
    tree, params, _ = count_shape(query, spec, source)
    if field not in spec["columns"]:
        raise InvalidQuery("overview_dimension")
    column = exp.column(field, table=direct_anchor(tree, spec).alias_or_name, quoted=True)
    measure = tree.expressions[0].unalias().copy()
    tree.set("expressions", [column.copy(), exp.alias_(measure, "TotalCount")])
    tree.group_by(column.copy(), copy=False)
    return compile_scope(tree.sql(dialect="tsql"), params, installation, source, "aggregate", required, 5, "default")


def count_variant(query, installation, source, required, *, include_people=None, count_option_exclusions=False):
    from app.text2sql.entity_guard import _conjuncts
    from app.text2sql.engine import BIND

    spec = installation.sources[source]
    tree, params, _ = count_shape(query, spec, source)
    where = tree.args.get("where")
    terms = list(_conjuncts(where.this)) if where else []
    if count_option_exclusions:
        exclusions = [term for term in terms if approved_exclusion(term, params, spec)]
        if not exclusions:
            raise InvalidQuery("overview_exclusions")
        terms = [term for term in terms if term not in exclusions]
        terms.append(exp.or_(*(term.this.copy() for term in exclusions)))
    if include_people:
        field, names = include_people
        if field not in spec.get("person_columns", ()):
            raise InvalidQuery("overview_dimension")
        markers = []
        for index, name in enumerate(names):
            bind = f"overview_person_{index}"
            params[bind] = name
            markers.append(exp.Parameter(this=exp.Var(this=bind)))
        terms.append(exp.In(this=exp.column(field, quoted=True), expressions=markers))
    tree.set("where", exp.Where(this=exp.and_(*terms)) if terms else None)
    sql = tree.sql(dialect="tsql")
    names = set(BIND.findall(sql))
    return compile_scope(sql, {name: value for name, value in params.items() if name in names},
                         installation, source, "count", required, 1, "default")


def approved_exclusion(term, params, spec):
    if not isinstance(term, exp.Not) or not isinstance(term.this, exp.In):
        return ()
    membership = term.this
    if not isinstance(membership.this, exp.Column):
        return ()
    codes = spec.get("codes", {}).get(membership.this.name, {})
    values = [params.get(value.name) for value in membership.expressions if isinstance(value, exp.Parameter)]
    if values and len(values) == len(membership.expressions) and all(str(value) in codes for value in values):
        return tuple(codes[str(value)] for value in values)
    return ()


def summarize(engine, model, principal, source, title, question, bounds, prior, trace, is_current):
    from app.text2sql.entity_guard import _conjuncts
    from app.text2sql.fluent_display import numeric_guard, table_evidence

    installation = engine.installation
    spec = installation.sources[source]
    if bounds and spec["columns"].get("CreatedOn", {}).get("timezone") != "UTC":
        raise StopTurn("date_basis")
    state = prior.state if prior and prior.source == source else ""
    request = DataRequest(question=question[:600], source=source, operation="count", intent="free_sql",
                          names=[], state=state, period="", date_field="created", limit=None,
                          order="default", metric="count", group="none")
    required = verified_filters(request, spec, question, ())
    if bounds:
        required += (Filter("CreatedOn", "period_start", ">=", bounds[0], "بازهٔ سؤال"),
                     Filter("CreatedOn", "period_end", "<", bounds[1], "بازهٔ سؤال"))
    query, _ = engine._generate(model, principal, request, question, required, 1, trace, is_current,
                                prepare_only=True)
    tree, params, _ = count_shape(query, spec, source)
    run = lambda statement, limit: engine._read(statement, principal, (source,), trace, is_current,
                                                  stage="overview_metric", limit=limit)
    total = engine._scalar(run(query, 1))
    rows = [["تعداد کل", title, total]]
    notices = []
    if total == 0:
        notices.append("موردی ثبت نشده")

    where = tree.args.get("where")
    excluded_labels = [label for term in (_conjuncts(where.this) if where else ())
                       for label in approved_exclusion(term, params, spec)]
    if excluded_labels:
        removed = engine._scalar(run(count_variant(query, installation, source, required,
                                                    count_option_exclusions=True), 1))
        if removed > 0:
            label = "، ".join(dict.fromkeys(excluded_labels))
            rows.append(["موارد حذف‌شده", label, removed])
            notices.append(f"{removed} مورد از «{label}» حذف شد")
    for field in (next((name for name, codes in spec.get("codes", {}).items()
                        if name in spec["columns"] and codes), None),
                  next((name for name in spec.get("person_columns", ()) if name in spec["columns"]), None)):
        if not field or not total:
            continue
        grouped = group_query(query, installation, source, field, required)
        codes = spec.get("codes", {}).get(field)
        for value, number in run(grouped, 5).rows:
            label = codes.get(str(value), "نامشخص") if codes else (value or "نامشخص")
            if not codes and value in spec.get("system_users", ()):
                label += " (کاربر سیستمی)"
            rows.append([spec.get("panel_labels", {}).get(field) or spec["columns"][field]["meaning"], label, number])
    persons = [field for field in spec.get("person_columns", ()) if field in spec["columns"]]
    system_users = tuple(spec.get("system_users", ()))
    if total and persons and system_users:
        system = engine._scalar(run(count_variant(query, installation, source, required,
                                                  include_people=(persons[0], system_users)), 1))
        if system > total / 2:
            notices.append("بیشتر رکوردها به کاربران سیستمی مربوط‌اند.")
    table = {"title": title, "columns": ["شاخص", "عنوان", "تعداد"], "rows": rows}
    answer = " · ".join((f"تعداد کل {total}", *notices))
    evidence = {**table, "rows": [dict(zip(table["columns"], row)) for row in rows]}
    _, allowed = table_evidence(evidence, question)
    if not numeric_guard(answer, allowed):
        raise InvalidQuery("overview_numeric_guard")
    return engine._reply(trace, "done", trace["session_id"], answer=answer, table=table,
                         sql=query.sql, execution_path="overview")
