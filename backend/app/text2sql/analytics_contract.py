"""Check the meaning of supported model-written grouped statistics."""
import re

from sqlglot import Dialect, exp, parse_one
from sqlglot.tokens import TokenType

from app.core.text_normalization import normalize_text
from app.services.timefilter import _month_norm
from app.sql_agent.temporal_contract import question_date_bounds
from app.text2sql.entity_guard import _conjuncts
from app.text2sql.validation import InvalidQuery


OWNER_GROUP = re.compile(r"\bهر\s+(?:مالک|کارشناس|مسئول)\b")
OWNER_RECORD_COUNT = re.compile(
    r"هر\s+(?:مالک|کارشناس|مسئول)\s+چند\s+تیکت\s+(?:ثبت\s+کرده|زده)(?:\s+است)?")
INVOICE_AVERAGE = re.compile(r"\bمیانگین\s+(?:مبلغ\s+)?فاکتور(?:\s*ها(?:ی)?)?\s+هر\s+مشتری\b")


def owner_state_breakdown(question):
    text = normalize_text(question)
    return bool(OWNER_GROUP.search(text) and re.search(r"\bتیکت\b", text)
                and {"باز", "بسته"} <= set(re.findall(r"\w+", text)))


def owner_record_count(question):
    remainder, _ = question_date_bounds(_month_norm(normalize_text(question)))
    return OWNER_RECORD_COUNT.fullmatch(normalize_text(remainder).strip(" ؟?!.،,")) is not None


def scoped_states(spec):
    from app.text2sql.entity_display import _state_labels

    labels = _state_labels(spec.get("codes", {}).get("StateCode"))
    grouped = {label: [int(code) for code, value in labels.items() if value == label]
               for label in ("باز", "بسته")}
    if not all(len(codes) == 1 for codes in grouped.values()):
        return None
    return {label: codes[0] for label, codes in grouped.items()}


def _field_names(expressions):
    return {node.name.casefold() for node in expressions if isinstance(node, exp.Column)}


def _unrestricted_or_not_null(where, field):
    if where is None:
        return True
    predicate = where.this
    if not isinstance(predicate, exp.Not) or not isinstance(predicate.this, exp.Is):
        return False
    comparison = predicate.this
    return (_field_names((comparison.this,)) == {field}
            and isinstance(comparison.expression, exp.Null))


def _bound_tree(query):
    tokens = [t for t in Dialect.get_or_raise("tsql").tokenize(query.sql) if t.token_type == TokenType.PLACEHOLDER]
    if len(tokens) != len(query.params):
        raise InvalidQuery("parameter")
    sql = query.sql
    for index, token in reversed(list(enumerate(tokens))):
        sql = sql[:token.start] + f":metric_{index}" + sql[token.end + 1:]
    return parse_one(sql, read="tsql"), {f"metric_{i}": value for i, value in enumerate(query.params)}


def verify_owner_state_breakdown(query, spec):
    tree, values = _bound_tree(query)
    group = tree.args.get("group")
    where = tree.args.get("where")
    states = scoped_states(spec)
    if (not states or not group or len(group.expressions) != 1 or _field_names(group.expressions) != {"ownerid"}
            or tree.args.get("having") or tree.args.get("joins") or tree.args.get("with_")
            or not _unrestricted_or_not_null(where, "ownerid")):
        raise InvalidQuery("owner_state_breakdown")
    outputs = [item.unalias() for item in tree.expressions]
    if len(outputs) != 3 or _field_names(outputs) != {"ownerid"}:
        raise InvalidQuery("owner_state_breakdown")
    found = set()
    for output, item in zip(tree.expressions, outputs):
        if isinstance(item, exp.Column):
            continue
        if not isinstance(item, exp.Count) or not isinstance(item.this, exp.Case):
            raise InvalidQuery("owner_state_breakdown")
        case = item.this
        branches = case.args.get("ifs", ())
        if case.this or len(branches) != 1 or case.args.get("default") is not None and not isinstance(case.args["default"], exp.Null):
            raise InvalidQuery("owner_state_breakdown")
        condition, included = branches[0].this, branches[0].args["true"]
        if (not isinstance(condition, exp.EQ) or not isinstance(condition.this, exp.Column)
                or condition.this.name.casefold() != "statecode" or not isinstance(condition.expression, exp.Placeholder)
                or not isinstance(included, exp.Placeholder) or values.get(included.name) is None):
            raise InvalidQuery("owner_state_breakdown")
        value = values.get(condition.expression.name)
        expected = {"opencount": states["باز"], "closedcount": states["بسته"]}.get(output.alias_or_name.casefold())
        if type(value) is not int or value != expected:
            raise InvalidQuery("owner_state_breakdown")
        found.add(value)
    if found != set(states.values()):
        raise InvalidQuery("owner_state_breakdown")


def verify_invoice_average(query, spec, measure=exp.Avg):
    tree, params = _bound_tree(query)
    fields = {"customerid", "customeridtype", "transactioncurrencyid"}
    group = tree.args.get("group")
    outputs = [item.unalias() for item in tree.expressions]
    measures = [item for item in outputs if isinstance(item, measure)]
    if (not group or _field_names(group.expressions) != fields or len(group.expressions) != len(fields)
            or _field_names(outputs) != fields or len(outputs) != len(fields) + 1
            or len(measures) != 1 or not isinstance(measures[0].this, exp.Column)
            or measures[0].this.name.casefold() != "totalamount" or tree.args.get("joins")
            or tree.args.get("with_") or tree.args.get("having")):
        raise InvalidQuery("invoice_average_scope")
    where = tree.args.get("where")
    clauses = list(_conjuncts(where.this if where else None))
    type_codes = {int(code) for code in spec.get("codes", {}).get("CustomerIdType", {})}
    types = next((item for item in clauses if isinstance(item, exp.In)
                  and _field_names((item.this,)) == {"customeridtype"}), None)
    bindings = [params.get(item.name) for item in types.expressions if isinstance(item, exp.Placeholder)] if types else []
    null_checks = [clause for clause in clauses if clause is not types]
    if measure is exp.Sum:
        null_checks = [clause for clause in null_checks
                       if not _unrestricted_or_not_null(exp.Where(this=clause), "totalamount")]
    if (len(type_codes) != 2 or len(bindings) != 2 or len(types.expressions) != 2
            or any(type(value) is not int for value in bindings) or set(bindings) != type_codes
            or len(null_checks) != 1
            or not _unrestricted_or_not_null(exp.Where(this=null_checks[0]), "customerid")):
        raise InvalidQuery("invoice_average_scope")
