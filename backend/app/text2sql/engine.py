from __future__ import annotations

import json
import re

from sqlglot import exp, parse_one

from app.core.text_normalization import normalize_text
from app.text2sql.reader import ReadError, normalize_company
from app.text2sql.service import (GLOBAL, PHONE, PRIMARY_PHONE, REFERENCE, RELATIVE, Service,
                                  StopTurn, _record_sql)
from app.text2sql.validation import InvalidQuery, compile_query

FIELDS = {"tables", "sql", "params", "answer_kind"}
KINDS = {"count", "list", "aggregate", "value"}
BIND = re.compile(r"(?<![@\w])@([A-Za-z][A-Za-z0-9_]*)\b")
OPEN_TICKET = re.compile(r"\bتیکت(?:\s*ها(?:ی)?)?\s+باز\b")
NAMED_REQUEST = re.compile(r"تیکت.*زده|فاکتور\s*های\s+(?!را\b|رو\b|باز\b|کل\b|چند\b|ریالی\b)\S")
SYSTEM_TASK = (
    "Return exactly one JSON object with keys tables, sql, params, answer_kind. "
    "tables contains only logical keys listed under columns. sql is one fresh T-SQL SELECT, "
    "or null if the requested meaning is unsupported. params is a JSON object. "
    "Use @name in SQL for each value, with key name (without @) in params. "
    "For named-company questions put the verbatim company name in params.company, "
    "and never reference @company or filter by the company name in SQL. The server resolves "
    "it uniquely and adds the account predicate. Otherwise omit params.company. "
    "Use TOP for lists, COUNT_BIG for counts, and GROUP BY for grouped statistics. "
    "Use only listed physical columns and join keys. Do not change status meaning. "
    "Do not compare different currencies as one amount. answer_kind is count, list, aggregate or value."
)


def first_object(content):
    if not isinstance(content, str) or len(content) > 12000:
        raise ValueError("model_json")
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", content):
        try:
            value, _ = decoder.raw_decode(content, match.start())
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("model_json")


def compile_engine(sql, params, installation, names, company, purpose):
    if not isinstance(sql, str) or not isinstance(params, dict):
        raise InvalidQuery("model_json")
    markers = {}

    def marker(match):
        name = match.group(1)
        if name not in params or name == "company" or len(markers) >= 99:
            raise InvalidQuery("parameter")
        return ":" + markers.setdefault(name, f"p{len(markers) + 1}")

    canonical = BIND.sub(marker, sql)
    if markers.keys() != params.keys():
        raise InvalidQuery("parameter")
    return compile_query(canonical, {dest: params[src] for src, dest in markers.items()},
                         installation, names, company_id=company, purpose=purpose)


class Engine(Service):
    """One model proposal per request, with the existing Reader and admission."""

    def _proposal(self, model, question, context, current, trace, *, repair=None):
        payload = {"task": SYSTEM_TASK, **context, "question": question,
                   "has_current_company": bool(current),
                   "format": {"tables": [], "sql": None, "params": {}, "answer_kind": "list"}}
        if repair is not None:
            payload["repair"] = repair
            payload["task"] += " Repair only these same tables and use no params.company; the identity is already bound."
        value = self._model(model, payload, "engine", trace)
        if not isinstance(value, dict) or set(value) != FIELDS:
            raise StopTurn("validation")
        return value

    def _plan(self, model, question, current, trace):
        text = normalize_text(question)
        if RELATIVE.search(question):
            raise StopTurn("date_basis")
        if re.search(r"\bمالک(?:\s*ها(?:ی)?)?\b", text) and not any(
                "OwnerId" in spec["columns"] for spec in self.installation.sources.values()):
            raise StopTurn("reference_scope_unavailable")
        context = self.installation.engine_context(question)
        proposal = self._proposal(model, question, context, current, trace)
        names, sql, params, kind = (proposal[k] for k in ("tables", "sql", "params", "answer_kind"))
        if (not isinstance(names, list) or not all(isinstance(key, str) for key in names)
                or len(set(names)) != len(names) or not set(names) <= context["columns"].keys()
                or not isinstance(kind, str) or kind not in KINDS or not isinstance(params, dict)):
            raise StopTurn("validation")
        if not names or sql is None:
            raise StopTurn("reference_scope_unavailable")
        name = params.get("company")
        if "company" in params and (not isinstance(name, str) or not 2 <= len(name) <= 100
                                   or normalize_company(name) not in normalize_company(question)):
            raise StopTurn("company_name")
        scope = "named" if name else "current" if REFERENCE.search(question) else "global"
        if scope == "global" and (current and not GLOBAL.search(question) or NAMED_REQUEST.search(text)):
            raise StopTurn("company_context")
        purpose = "query"
        if PRIMARY_PHONE.search(text):
            if scope == "global":
                raise StopTurn("company_context")
            purpose = "primary_phone"
        elif PHONE.search(question):
            if not self.installation.company_phones_enabled:
                raise StopTurn("phone_contract")
            purpose = "company_phones"
        return dict(sources=names, scope=scope, company_name=name, purpose=purpose,
                    sql=sql, params={key: val for key, val in params.items() if key != "company"}, kind=kind)

    def _generate_and_read(self, model, principal, question, plan, company, trace):
        names = plan["sources"]
        self._permit(principal, names)
        sql, params = plan["sql"], plan["params"]
        for attempt in range(2):
            try:
                query = compile_engine(sql, params, self.installation, names, company, plan["purpose"])
                self._verify_intent(question, query, plan)
                _record_sql(trace, "query" if not attempt else "repair_query", query)
                result = self.reader.execute(query, trace["request_id"])
            except (InvalidQuery, ReadError) as exc:
                if isinstance(exc, ReadError) and exc.code != "execution":
                    raise
                trace.setdefault("query_rejections", []).append(exc.code)
                if attempt:
                    raise StopTurn("validation") from None
                from app.sql_agent.record_analysis import clean_text

                repair = {"error": str(exc), "sql": clean_text(sql[:4000]) if isinstance(sql, str) else ""}
                updated = self._proposal(model, question, self.installation.engine_context(question, names),
                                         company, trace, repair=repair)
                if (not isinstance(updated["tables"], list) or updated["tables"] != names
                        or updated["answer_kind"] != plan["kind"] or updated["sql"] is None):
                    raise StopTurn("validation")
                sql, params = updated["sql"], updated["params"]
                continue
            break
        self._permit(principal, names)
        if query.masked_positions:
            from app.services.incident_sql import mask_secrets
            from app.sql_agent.record_analysis import clean_text

            for row in result.rows:
                for position in query.masked_positions:
                    if row[position] is not None:
                        row[position] = clean_text(mask_secrets(row[position]))
        return query, result

    def _verify_intent(self, question, query, plan):
        from app.sql_agent.semantic_request import Predicate, SemanticRequest, validate_semantics
        from app.sql_agent.validator import SqlValidationError

        tree = parse_one(query.sql, read="tsql")
        if plan["kind"] == "count":
            measures = [part.unalias() for part in tree.expressions]
            if len(measures) != 1 or not isinstance(measures[0], exp.Count) or tree.args.get("group"):
                raise InvalidQuery("count_shape")
        text = normalize_text(question)
        if not OPEN_TICKET.search(text):
            return
        names = plan["sources"]
        catalog = self.installation.sources.get("incident", {})
        codes = catalog.get("codes", {}).get("StateCode", {})
        open_codes = tuple(int(code) for code, label in codes.items() if label == "باز")
        if "incident" not in names or len(open_codes) != 1 or tree.args.get("joins") or tree.args.get("with_"):
            raise InvalidQuery("open_state")
        count = bool(re.search(r"\b(?:چند|تعداد)\b", text))
        if count and plan["kind"] != "count":
            raise InvalidQuery("count_shape")
        values = iter(query.params)
        def bound(node):
            if isinstance(node, exp.Placeholder):
                value = next(values)
                return exp.Literal.number(value) if type(value) is int else exp.Literal.string(str(value))
            return node
        request = SemanticRequest("incident", "count" if count else "list",
                                  (Predicate("StateCode", "in", open_codes),))
        try:
            validate_semantics(tree.transform(bound).sql(dialect="tsql"), request, self.installation.snapshot(names))
        except SqlValidationError:
            raise InvalidQuery("open_state") from None
