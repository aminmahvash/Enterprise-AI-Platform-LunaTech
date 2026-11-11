from __future__ import annotations

import re

from sqlglot import exp, parse_one

from app.core.text_normalization import normalize_text
from app.sql_agent.requested_limit import requested_limit
from app.providers.json_output import first_object
from app.text2sql.ledger import BudgetError
from app.text2sql.reader import ReadError, normalize_company
from app.text2sql.service import (GLOBAL, PHONE, PRIMARY_PHONE, REFERENCE, RELATIVE, Service,
                                  StopTurn, _record_sql)
from app.text2sql.validation import MAX_ROWS, InvalidQuery, compile_query
from app.text2sql.analytics_contract import (INVOICE_AVERAGE, OWNER_GROUP, owner_record_count, owner_state_breakdown, scoped_states,
                                             verify_invoice_average, verify_owner_state_breakdown)

FIELDS = {"tables", "sql", "params", "answer_kind"}
KINDS = {"count", "list", "aggregate", "value"}
BIND = re.compile(r"(?<![@\w])@([A-Za-z][A-Za-z0-9_]*)\b")
CUSTOMER_RANK = re.compile(r"\bمشتری(?:\s*ها(?:یی?)?)?\b.*\bبیشترین\b.*\bتیکت\b")
INVOICE_MAX = re.compile(r"\bبیشترین\s+(?:مبلغ\s+)?فاکتور\b")
INVOICE_SUM = re.compile(r"\bجمع\s+مبلغ\s+فاکتور")
CUSTOMER_GROUP = re.compile(r"\bهر\s+مشتری\b")
COMPANY_TOTAL = re.compile(r"\bچند\s+تیکت\s+(?:ثبت\s+کرده|زده)\b")
OPEN_NAMED = re.compile(r"\bتیکت(?:\s*ها(?:ی)?)?\s+باز\s+\S.+?\s+(?:چند|چندتاست)\b")
OPEN_TICKET = re.compile(r"\bتیکت(?:\s*ها(?:ی)?)?\s+باز\b")
NAMED_REQUEST = re.compile(r"تیکت.*زده|فاکتور\s*های\s+(?!را\b|رو\b|باز\b|کل\b|چند\b|ریالی\b)\S")
SYSTEM_TASK = (
    "Return exactly one JSON object with keys tables, sql, params, answer_kind. "
    "tables contains only logical keys listed under columns. sql is one fresh T-SQL SELECT, "
    "or null if the requested meaning is unsupported. params is a JSON object. "
    "Use @name in SQL for each value, with key name (without @) in params. "
    "A predicate must look like WHERE [ApprovedColumn] = @state, with the reviewed code in params.state. "
    "Never put a status number or string directly in SQL, even when it is known. Only TOP and approved "
    "JOIN discriminators may use literal numbers. Give every computed column an ASCII alias. "
    "For named-company questions put the verbatim company name in params.company, "
    "and never reference @company or filter by the company name in SQL. The server resolves "
    "it uniquely and adds the account predicate. Prefer omitting company binds in SQL; if an ID predicate "
    "is necessary use only @account_id and omit its value from params. Never use a company name predicate. "
    "For a named-company ticket or invoice, select from the record table directly; do not join the account "
    "table merely to find its name or ID. Otherwise omit params.company. "
    "Use TOP with a numeric literal for lists, COUNT_BIG for counts, and GROUP BY for grouped statistics. "
    "For a primary phone use only the approved main phone column without TOP, JOIN or WHERE; "
    "the server adds the unique company ID. For an open ticket list include the ticket number. "
    "When ranking customers, group by the approved customer identifier and customer type, and output both "
    "with the count. For a ranking of all customers use an IN predicate with a named bind "
    "for each of the two approved customer types shown in metadata. Exclude null customer IDs. "
    "For tickets grouped per owner, use aggregate and group by the approved owner identifier only. "
    "Return that identifier with COUNT_BIG; the server resolves the display name. "
    "For tickets per customer, output CustomerId, CustomerIdType and COUNT_BIG, GROUP BY those two ID fields. "
    "Apply open-state filtering only to a part that explicitly asks for open tickets. "
    "An all-time company ticket count with no status specified must not use any status filter. "
    "For the customer of a highest invoice return its customer identifier, customer type, amount and currency. "
    "Use only listed physical columns and join keys. Do not change status meaning. "
    "Do not compare different currencies as one amount. "
    "If multiple requested facts are attributes of the same selected record, return one query "
    "projecting those attributes together. Split only independent requests with separate result sets. "
    "answer_kind is count, list, aggregate or value."
)


TOP_BIND = re.compile(r"^\s*SELECT\s+(?:DISTINCT\s+)?TOP\s*(?:\(\s*@([A-Za-z][A-Za-z0-9_]*)\s*\)|\s+@([A-Za-z][A-Za-z0-9_]*))(?=\s)", re.I)


def _stable_group_order(tree):
    group = tree.args.get("group")
    if not group or not group.expressions:
        return False
    counts = [(part, part.unalias()) for part in tree.expressions if isinstance(part.unalias(), exp.Count)]
    if not counts:
        return False
    projected, measure = counts[0]
    order = tree.args.get("order")
    ordered = order.expressions if order else ()
    if ordered:
        first = ordered[0]
        leaders = {measure.sql(normalize=True)}
        if projected.alias:
            leaders.add(exp.column(projected.alias).sql(normalize=True))
        trailing = {part.this.sql(normalize=True) for part in ordered[1:] if not part.args.get("desc")}
        keys = {part.sql(normalize=True) for part in group.expressions}
        if first.args.get("desc") and first.this.sql(normalize=True) in leaders and keys <= trailing:
            return False
    expressions = [exp.Ordered(this=measure.copy(), desc=True, nulls_first=False)]
    expressions.extend(exp.Ordered(this=key.copy(), desc=False, nulls_first=True) for key in group.expressions)
    tree.set("order", exp.Order(expressions=expressions))
    return True


def compile_engine(sql, params, installation, names, company, purpose, *, ordered_list=False, row_limit=None):
    if not isinstance(sql, str) or not isinstance(params, dict):
        raise InvalidQuery("model_json")
    params = dict(params)
    top = TOP_BIND.match(sql)
    if top:
        name = top.group(1) or top.group(2)
        count = params.get(name)
        if type(count) is not int or not 1 <= count <= MAX_ROWS:
            raise InvalidQuery("row_limit")
        prefix = sql[:top.end()].split("@", 1)[0].rstrip(" (")
        sql = f"{prefix} ({count})" + sql[top.end():]
        if name not in BIND.findall(sql):
            del params[name]
    reserved = set(BIND.findall(sql)) & {"account_id", "company_id"}
    if reserved:
        if company is None or reserved & params.keys():
            raise InvalidQuery("company_scope")
        params.update(dict.fromkeys(reserved, company))
    markers = {}

    def marker(match):
        name = match.group(1)
        if name not in params or name == "company" or len(markers) >= 99:
            raise InvalidQuery("parameter")
        return ":" + markers.setdefault(name, f"p{len(markers) + 1}")

    canonical = BIND.sub(marker, sql)
    if markers.keys() != params.keys():
        raise InvalidQuery("parameter")
    if reserved:
        from sqlglot.errors import ParseError
        try:
            tree = parse_one(canonical, read="tsql")
        except ParseError:
            raise InvalidQuery("parse") from None
        origin = tree.args.get("from_") if isinstance(tree, exp.Select) else None
        source = origin.this if origin else None
        anchor = next((installation.sources[name] for name in names
                       if isinstance(source, exp.Table)
                       and installation.sources[name]["table"].casefold() == source.name.casefold()), {})
        binding = anchor.get("company", {})
        targets = {markers[name] for name in reserved}
        for node in tree.find_all(exp.Placeholder):
            if node.name not in targets:
                continue
            parent = node.parent
            other = parent.expression if isinstance(parent, exp.EQ) and parent.this is node else (
                parent.this if isinstance(parent, exp.EQ) else None)
            clause = node.find_ancestor(exp.Where)
            if (not isinstance(other, exp.Column) or other.name.casefold() != binding.get("id", "").casefold()
                    or other.table.casefold() not in ("", source.alias_or_name.casefold())
                    or clause is None or clause.parent is not tree):
                raise InvalidQuery("company_scope")
    values = {dest: params[src] for src, dest in markers.items()}
    query = compile_query(canonical, values, installation, names, company_id=company, purpose=purpose)
    grouped = parse_one(canonical, read="tsql")
    if row_limit is not None and purpose == "query":
        if not isinstance(grouped, exp.Select) or not ordered_list and not grouped.args.get("group"):
            raise InvalidQuery("row_limit")
        grouped.limit(row_limit, copy=False)
        canonical = grouped.sql(dialect="tsql")
        query = compile_query(canonical, values, installation, names, company_id=company, purpose=purpose)
    if purpose == "query" and _stable_group_order(grouped):
        return compile_query(grouped.sql(dialect="tsql"), values, installation, names,
                             company_id=company, purpose=purpose)
    if ordered_list and purpose == "query":
        tree = parse_one(query.sql, read="tsql")
        origin = tree.args.get("from_")
        source = origin.this if origin else None
        if (isinstance(source, exp.Table) and not any(tree.args.get(key) for key in
                ("order", "distinct", "group", "having", "with_"))
                and not any(part.find(exp.AggFunc) for part in tree.expressions)):
            spec = next((installation.sources[name] for name in names
                         if installation.sources[name]["table"].casefold() == source.name.casefold()), None)
            if spec and "CreatedOn" in spec["columns"]:
                alias = exp.to_identifier(source.alias_or_name, quoted=True).sql(dialect="tsql")
                key = exp.to_identifier(spec["key"], quoted=True).sql(dialect="tsql")
                order = f" ORDER BY {alias}.[CreatedOn] DESC, {alias}.{key} DESC"
                query = compile_query(canonical + order, values, installation, names,
                                      company_id=company, purpose=purpose)
    return query


def ranking_limit(question):
    text = normalize_text(question)
    if not CUSTOMER_RANK.search(text):
        return None
    requested = re.search(r"\b(\d+)\s+مشتری\b", text)
    return min(int(requested.group(1)), MAX_ROWS) if requested else MAX_ROWS


def question_bounds(question):
    from app.services.timefilter import _JALALI_MONTH_RE, _month_norm, jalali_month_range
    from app.sql_agent.temporal_contract import question_date_bounds, utc_bounds

    text = normalize_text(question)
    try:
        _, explicit_bounds = question_date_bounds(question)
    except ValueError:
        raise StopTurn("date_basis") from None
    if explicit_bounds:
        return tuple(bound.isoformat(timespec="seconds") for bound in explicit_bounds)
    month = _JALALI_MONTH_RE.search(_month_norm(text))
    if not month:
        return ()
    period = jalali_month_range(text)
    if period is None:
        explicit = re.search(r"\b1[34]\d{2}\b", text)
        if explicit:
            period = jalali_month_range(f"در {month.group(0)} {explicit.group(0)}")
    if not period or not period.start or not period.end or period.start >= period.end:
        return ()
    return tuple(bound.isoformat(timespec="seconds") for bound in utc_bounds(period))


class Engine(Service):
    """One model proposal per request, with the existing Reader and admission."""

    def __init__(self, *args, labels=None, entity_codes=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.labels = labels
        self.entity_codes = {str(value): key for key, value in (entity_codes or {}).items()
                             if key in ("account", "contact")}

    def _check_question(self, question):
        from app.sql_agent.readonly_policy import policy_reason

        if policy_reason(question):
            raise StopTurn("policy")
        if len(self._question_parts(question)) == 1:
            super()._check_question(question)
            self._check_owner(question)
            self._date_fields(question)

    def _check_owner(self, question):
        text = normalize_text(question)
        if OWNER_GROUP.search(text) and "OwnerId" not in self.installation.sources.get("incident", {}).get("columns", {}):
            raise StopTurn("reference_scope_unavailable")

    def _date_fields(self, question):
        from app.services.timefilter import _JALALI_MONTH_RE, _month_norm

        bounds = question_bounds(question)
        if not bounds:
            if RELATIVE.search(question) or _JALALI_MONTH_RE.search(_month_norm(question)):
                raise StopTurn("date_basis")
            return (), ()
        sources = tuple(key for key, spec in self.installation.sources.items()
                        if spec["columns"].get("CreatedOn", {}).get("timezone") == "UTC")
        if not sources:
            raise StopTurn("date_basis")
        return bounds, sources

    @staticmethod
    def _question_parts(question):
        if owner_state_breakdown(question):
            return (question,)
        separators = list(re.finditer(r"[؟?؛;]\s*|\s+و\s+", question))
        cues = re.compile(r"\b(?:چند|چندتاست|تعداد|جمع|فهرست|بیشترین|کمترین|نشان|نمایش|بده|کیست|کدام)\b")
        for mark in separators:
            parts = (question[:mark.start()].strip(), question[mark.end():].strip())
            second = normalize_text(parts[1])
            if re.match(r"^برای\s+کدام\s+", second):
                continue
            if all(cues.search(normalize_text(part)) for part in parts):
                return parts
        return (question,)

    def _complete_turn(self, model, principal, question, plan, session, chosen, trace):
        if "parts" in plan:
            replies = []
            original = session.current_id
            for label, part, item in plan["parts"]:
                session.current_id = original
                try:
                    if isinstance(item, StopTurn):
                        raise item
                    reply = self._complete_turn(model, principal, part, item, session, None, trace)
                except (StopTurn, ReadError, BudgetError) as exc:
                    code = str(exc) if isinstance(exc, BudgetError) else exc.code
                    reply = self._reply(trace, code, trace["session_id"])
                replies.append({"label": label, **reply})
            return self._reply(trace, "done", trace["session_id"], queries=replies,
                               answer="نتیجهٔ هر بخش جداگانه آمده است.")
        reply = super()._complete_turn(model, principal, question, plan, session, chosen, trace)
        limit = requested_limit(question, MAX_ROWS)
        if limit and limit[1] and reply["code"] == "done":
            reply["answer"] += f"\nحداکثر {limit[0]} مورد نمایش داده شد."
        if self.labels is not None and reply.get("table"):
            from app.text2sql.display_labels import display_table
            from app.text2sql.reader import Result
            from app.text2sql.validation import Query

            table = reply["table"]
            reply["display_table"] = display_table(Query(reply["sql"], (), ()),
                Result(table["columns"], table["rows"], False), self.labels, principal,
                self.reader, trace, self.entity_codes)
        return reply

    def _proposal(self, model, question, context, current, trace, *, repair=None):
        from app.text2sql.entity_display import detail_fields

        payload = {"task": SYSTEM_TASK, **context, "question": question,
                   "has_current_company": bool(current),
                   "format": {"tables": [], "sql": None, "params": {}, "answer_kind": "list"}}
        payload["list_fields"] = {source: detail_fields(source, self.installation.sources[source]["columns"])
                                  for source in context["columns"] if source in ("incident", "invoice")}
        payload["task"] += (" For a list of individual records include the descriptive columns in list_fields "
                            "for its source. Do not add these columns to aggregates.")
        if owner_state_breakdown(question):
            states = scoped_states(self.installation.sources.get("incident", {}))
            if not states:
                raise StopTurn("reference_scope_unavailable")
            payload["owner_states"] = states
            payload["task"] += (" Return one aggregate grouped by OwnerId, with columns OwnerId and two conditional "
                                "counts aliased OpenCount and ClosedCount. Each is COUNT_BIG(CASE WHEN "
                                "StateCode = @its_status THEN @counted END) with a non-null bound counted value. "
                                "Use owner_states. WHERE may only exclude NULL OwnerId.")
        if INVOICE_AVERAGE.search(normalize_text(question)):
            codes = self.installation.sources.get("invoice", {}).get("codes", {}).get("CustomerIdType", {})
            if len(codes) != 2:
                raise StopTurn("reference_scope_unavailable")
            payload["approved_invoice_customer_types"] = [int(code) for code in codes]
            payload["task"] += (" Return AVG(TotalAmount) AS AverageAmount for each CustomerId, CustomerIdType "
                                "and TransactionCurrencyId together; group by all three so currencies never mix. "
                                "WHERE must exclude NULL CustomerId and use CustomerIdType IN with the two "
                                "approved_invoice_customer_types as separate binds. No other filters.")
        parts = self._question_parts(question)
        if repair is None and len(parts) == 2:
            payload["parts"] = list(parts)
            payload["task"] += (" Return one object with only the queries array containing exactly two "
                                "objects in part order. Each has tables, sql, params, answer_kind and label. "
                                "Apply constraints and the company name only to the part requesting them.")
        limits = [ranking_limit(part) for part in parts]
        if any(limit is not None for limit in limits):
            payload["ranking_limits"] = limits
            payload["task"] += " For a customer ranking use TOP exactly as supplied in ranking_limits."
        if any(CUSTOMER_RANK.search(normalize_text(part)) or CUSTOMER_GROUP.search(normalize_text(part))
               for part in parts):
            codes = self.installation.sources.get("incident", {}).get("codes", {}).get("CustomerIdType", {})
            if len(codes) == 2:
                payload["customer_group_contract"] = {
                    "columns": ["CustomerId", "CustomerIdType"], "approved_types": [int(code) for code in codes],
                    "where": "CustomerId IS NOT NULL AND CustomerIdType IN (@type_a, @type_b)",
                    "aggregate": "COUNT_BIG(*) AS TicketCount",
                }
                payload["task"] += (" Preserve the exact spelling CustomerIdType and use the customer_group_contract "
                                    "WHERE rather than HAVING. Add the required StateCode only for an open-ticket part.")
        periods = []
        for part in parts:
            try:
                bounds, sources = self._date_fields(part)
            except StopTurn:
                periods.append(None)
                continue
            periods.append({"sources": sources, "column": "CreatedOn", "period_start": bounds[0],
                            "period_end": bounds[1]} if bounds else None)
        if any(periods):
            payload["periods"] = periods
            payload["task"] += (" Use the supplied UTC period for its part only. For that part query an approved "
                                "source directly and use CreatedOn >= @period_start AND CreatedOn < @period_end. "
                                "Omit period_start and period_end from output params; the server binds them.")
        if repair is not None:
            payload["repair"] = repair
            payload["task"] += " Repair only these same tables and use no params.company; the identity is already bound."
        try:
            value = self._model(model, payload, "engine", trace)
        except InvalidQuery:
            raise StopTurn("validation") from None
        fields = FIELDS if repair is not None or len(parts) == 1 else {"queries"}
        if not isinstance(value, dict) or set(value) != fields:
            raise StopTurn("validation")
        return value

    def _plan(self, model, question, current, trace):
        from app.sql_agent.unified_chat import analytics_request, compound_metrics

        metrics = compound_metrics(question)
        if metrics:
            return self._compound_plan(metrics)
        analytics = analytics_request(question, MAX_ROWS)
        if analytics:
            return self._analytics_plan(*analytics)
        context = self.installation.engine_context(question)
        text = normalize_text(question)
        if not self._date_fields(question)[0]:
            typed = (self._open_customer_plan(text, context["columns"])
                     or self._company_total_plan(text, context["columns"]))
            if typed:
                return typed
        proposal = self._proposal(model, question, context, current, trace)
        if "queries" not in proposal:
            return self._parse_plan(question, current, context, proposal)
        values = proposal["queries"]
        if not isinstance(values, list) or len(values) != 2:
            raise StopTurn("validation")
        parts = []
        for question_part, value in zip(self._question_parts(question), values):
            try:
                super()._check_question(question_part)
                self._check_owner(question_part)
                if (not isinstance(value, dict) or set(value) != FIELDS | {"label"}
                        or not isinstance(value["label"], str) or not value["label"].strip()
                        or len(value["label"]) > 100):
                    raise StopTurn("validation")
                item = self._parse_plan(question_part, current, context, value)
            except StopTurn as exc:
                item = exc
            # Use the owner's own sub-question as the safe display label.
            label = value.get("label", "") if isinstance(value, dict) else ""
            from app.providers.json_output import safe_model_excerpt
            parts.append((safe_model_excerpt(label) if isinstance(label, str) and 0 < len(label) <= 100
                          else question_part, question_part, item))
        return {"parts": parts}

    def _compound_plan(self, metrics):
        parts = []
        for label, entity, operation, company in metrics:
            spec = self.installation.sources.get(entity, {})
            columns = spec.get("columns", {})
            if not spec.get("company") or (operation == "sum" and not {"TotalAmount", "TransactionCurrencyId"} <= columns.keys()):
                parts.append((label, label, StopTurn("reference_scope_unavailable")))
                continue
            table = f"[{spec['schema']}].[{spec['table']}]"
            sql = (f"SELECT COUNT_BIG(*) AS [TotalCount] FROM {table}" if operation == "count" else
                   f"SELECT [TransactionCurrencyId], SUM([TotalAmount]) AS [TotalAmount] FROM {table} "
                   "GROUP BY [TransactionCurrencyId]")
            parts.append((label, label, dict(sources=[entity], scope="named", company_name=company,
                         purpose="query", sql=sql, params={}, kind="count" if operation == "count" else "aggregate",
                         bounds=())))
        return {"parts": parts}

    def _analytics_plan(self, operation, company, limit):
        if operation == "invoice_without_incident":
            names = ("account", "invoice", "incident")
            sources = self.installation.sources
            edges = {edge["from"]: edge for edge in self.installation.edges(names)
                     if edge["to"] == "account" and edge["from_column"] == "CustomerId"
                     and edge["to_column"] == "AccountId"}
            if not set(names) <= sources.keys() or not {"invoice", "incident"} <= edges.keys():
                raise StopTurn("reference_scope_unavailable")
            tables = {key: f"[{sources[key]['schema']}].[{sources[key]['table']}]" for key in names}
            types = {key: edges[key].get("polymorphic", {}) for key in ("invoice", "incident")}
            if any(item.get("from_type_column") != "CustomerIdType" or
                   type(item.get("to_type_value")) is not int for item in types.values()):
                raise StopTurn("reference_scope_unavailable")
            invoice_type, incident_type = (types[key]["to_type_value"] for key in ("invoice", "incident"))
            sql = (f"SELECT DISTINCT TOP ({limit}) a.[Name], a.[AccountId] FROM {tables['account']} a "
                   f"JOIN {tables['invoice']} f ON f.[CustomerId] = a.[AccountId] AND f.[CustomerIdType] = {invoice_type} "
                   f"LEFT JOIN {tables['incident']} i ON i.[CustomerId] = a.[AccountId] AND i.[CustomerIdType] = {incident_type} "
                   "WHERE i.[CustomerId] IS NULL ORDER BY a.[Name], a.[AccountId]")
            return dict(sources=list(names), scope="global", company_name=None, purpose="query",
                        sql=sql, params={}, kind="list", bounds=())
        entity = "invoice" if operation == "invoice_rank" else "incident"
        spec = self.installation.sources.get(entity, {})
        columns = spec.get("columns", {})
        required = {
            "invoice_rank": {"CustomerId", "CustomerIdType", "TransactionCurrencyId", "TotalAmount"},
            "latest_owner": {"OwnerIdName", "CreatedOn", "TicketNumber", spec.get("key")},
            "owner_rank": {"OwnerId", "StateCode"},
        }[operation]
        if not required <= columns.keys() or (company and not spec.get("company")):
            raise StopTurn("reference_scope_unavailable")
        source = f"[{spec['schema']}].[{spec['table']}]"
        params = {}
        if operation == "owner_rank":
            states = [int(code) for code, name in spec.get("codes", {}).get("StateCode", {}).items() if name == "باز"]
            if len(states) != 1:
                raise StopTurn("reference_scope_unavailable")
            params["state"] = states[0]
            sql = (f"SELECT TOP ({limit}) [OwnerId], COUNT_BIG(*) AS [TicketCount] FROM {source} "
                   "WHERE [StateCode] = @state AND [OwnerId] IS NOT NULL GROUP BY [OwnerId] "
                   "ORDER BY COUNT_BIG(*) DESC, [OwnerId]")
        elif operation == "latest_owner":
            sql = (f"SELECT TOP ({limit}) [TicketNumber], [OwnerIdName] FROM {source} "
                   f"ORDER BY [CreatedOn] DESC, [{spec['key']}] DESC")
        else:
            types = sorted(int(code) for code in self.entity_codes)
            if len(types) != 2:
                raise StopTurn("reference_scope_unavailable")
            params = dict(type_a=types[0], type_b=types[1])
            sql = (f"SELECT TOP ({limit}) [CustomerId], [CustomerIdType], [TransactionCurrencyId], "
                   f"SUM([TotalAmount]) AS [TotalAmount] FROM {source} WHERE [CustomerId] IS NOT NULL "
                   "AND [CustomerIdType] IN (@type_a, @type_b) AND [TotalAmount] IS NOT NULL "
                   "GROUP BY [CustomerId], [CustomerIdType], [TransactionCurrencyId] "
                   "ORDER BY SUM([TotalAmount]) DESC, [CustomerId], [CustomerIdType], [TransactionCurrencyId]")
        return dict(sources=[entity], scope="named" if company else "global", company_name=company,
                    purpose="query", sql=sql, params=params, kind="list" if operation == "latest_owner" else "aggregate",
                    bounds=(), require_single_currency=operation == "invoice_rank")

    def _source_keys(self, values, permitted):
        if not isinstance(values, list) or not all(isinstance(name, str) for name in values):
            raise StopTurn("validation")
        physical = {}
        for name in permitted:
            spec = self.installation.sources[name]
            physical[name.casefold()] = name
            physical[f"{spec['schema']}.{spec['table']}".casefold()] = name
        keys = [physical.get(name.replace("[", "").replace("]", "").casefold()) for name in values]
        if None in keys or len(set(keys)) != len(keys):
            raise StopTurn("validation")
        return keys

    def _open_customer_plan(self, text, permitted):
        words = re.sub(r"[؟?!.،,]", "", text).split()
        # A typed group query may omit spelling/word-order variants, never a
        # requested date, identity, limit, priority or other extra qualifier.
        vocabulary = {"تیکت", "تیکتهای", "تیکتها", "های", "ها", "باز", "هر", "مشتری", "برای",
                      "با", "اسم", "نام", "تعداد", "شمارش", "چند", "تاست", "دارد",
                      "را", "نشان", "بده", "نمایش", "کن", "به", "تفکیک"}
        if (not CUSTOMER_GROUP.search(text) or not OPEN_TICKET.search(text)
                or not set(words) <= vocabulary or "incident" not in permitted):
            return None
        spec = self.installation.sources["incident"]
        if not {"CustomerId", "CustomerIdType", "StateCode"} <= spec["columns"].keys():
            return None
        codes = spec.get("codes", {})
        types = sorted(int(code) for code in codes.get("CustomerIdType", {}))
        states = [int(code) for code, label in codes.get("StateCode", {}).items() if label == "باز"]
        if len(types) != 2 or len(states) != 1:
            return None
        source = f"[{spec['schema']}].[{spec['table']}]"
        return dict(sources=["incident"], scope="global", company_name=None, purpose="query",
                    sql=(f"SELECT [CustomerId], [CustomerIdType], COUNT_BIG(*) AS [TicketCount] FROM {source} "
                         "WHERE [CustomerId] IS NOT NULL AND [CustomerIdType] IN (@type_a, @type_b) "
                         "AND [StateCode] = @open_state GROUP BY [CustomerId], [CustomerIdType]"),
                    params=dict(type_a=types[0], type_b=types[1], open_state=states[0]),
                    kind="aggregate", bounds=())

    def _company_total_plan(self, text, permitted):
        match = COMPANY_TOTAL.search(text)
        if not match or text[match.end():].strip(" ؟?!.،,") or "incident" not in permitted:
            return None
        name = re.sub(r"^(?:شرکت|مشتری)\s+", "", text[:match.start()].strip())
        if (not 2 <= len(name) <= 100 or re.search(
                r"\b(?:باز|بسته|فعال|همه|هر|چند|بیشترین|کمترین|از|تا|در|و|یا|اولویت|فقط)\b", name)):
            return None
        spec = self.installation.sources["incident"]
        if not spec.get("company"):
            return None
        return dict(sources=["incident"], scope="named", company_name=name, purpose="query",
                    sql=f"SELECT COUNT_BIG(*) AS [TicketCount] FROM [{spec['schema']}].[{spec['table']}]",
                    params={}, kind="count", bounds=())

    def _parse_plan(self, question, current, context, proposal):
        text = normalize_text(question)
        bounds, date_sources = self._date_fields(question)
        self._check_owner(question)
        names, sql, params, kind = (proposal[k] for k in ("tables", "sql", "params", "answer_kind"))
        names = self._source_keys(names, context["columns"])
        if not isinstance(kind, str) or kind not in KINDS or not isinstance(params, dict):
            raise StopTurn("validation")
        if not names or sql is None:
            raise StopTurn("reference_scope_unavailable")
        if bounds and (len(names) != 1 or names[0] not in date_sources):
            raise StopTurn("date_basis")
        name = params.get("company")
        if "company" in params and (not isinstance(name, str) or not 2 <= len(name) <= 100
                                   or normalize_company(name) not in normalize_company(question)):
            raise StopTurn("company_name")
        scope = "named" if name else "current" if REFERENCE.search(question) else "global"
        if scope == "global" and (current and not GLOBAL.search(question) or NAMED_REQUEST.search(text) or OPEN_NAMED.search(text)):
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
                    sql=sql, params={key: val for key, val in params.items() if key != "company"}, kind=kind, bounds=bounds)

    def _generate_and_read(self, model, principal, question, plan, company, trace):
        names = plan["sources"]
        self._permit(principal, names)
        text = normalize_text(question)
        if plan.get("require_single_currency") or INVOICE_MAX.search(text) or INVOICE_SUM.search(text):
            self._check_invoice_currency(principal, trace, company if INVOICE_SUM.search(text) else None)
        sql, params = plan["sql"], plan["params"]
        limit = requested_limit(question, MAX_ROWS)
        for attempt in range(2):
            try:
                values = params
                if plan.get("bounds"):
                    if not isinstance(params, dict) or {"period_start", "period_end"} & params.keys():
                        raise InvalidQuery("date_parameter")
                    values = {**params, **dict(zip(("period_start", "period_end"), plan["bounds"]))}
                query = compile_engine(sql, values, self.installation, names, company, plan["purpose"],
                                       ordered_list=plan["kind"] == "list", row_limit=limit[0] if limit else None)
                if plan["kind"] == "list" and len(names) == 1 and plan["purpose"] == "query":
                    from app.text2sql.entity_display import detail_projection

                    detailed = detail_projection(sql, names[0], self.installation.sources[names[0]])
                    if detailed != sql:
                        query = compile_engine(detailed, values, self.installation, names, company, plan["purpose"],
                                               ordered_list=True, row_limit=limit[0] if limit else None)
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
                revised = self._source_keys(updated["tables"], names)
                if not revised or updated["answer_kind"] != plan["kind"] or updated["sql"] is None:
                    raise StopTurn("validation")
                names = revised
                sql, params = updated["sql"], updated["params"]
                if isinstance(params, dict) and company and params.get("company") == plan.get("company_name"):
                    params = {key: value for key, value in params.items() if key != "company"}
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

    def _check_invoice_currency(self, principal, trace, company=None):
        name = "invoice"
        spec = self.installation.sources.get(name, {})
        columns = spec.get("columns", {})
        if not {"TotalAmount", "TransactionCurrencyId"} <= columns.keys():
            raise StopTurn("reference_scope_unavailable")
        self._permit(principal, (name,))
        sql = (f"SELECT TOP (2) [TransactionCurrencyId] FROM [{spec['schema']}].[{spec['table']}] "
               "WHERE [TotalAmount] IS NOT NULL GROUP BY [TransactionCurrencyId]")
        query = compile_query(sql, {}, self.installation, (name,), company_id=company)
        _record_sql(trace, "currency_check", query)
        result = self.reader.execute(query, trace["request_id"], stage="currency_check", limit=2)
        if len(result.rows) != 1 or result.rows[0][0] is None or result.capped:
            raise StopTurn("definition")

    def _verify_intent(self, question, query, plan):
        from app.sql_agent.semantic_request import Predicate, SemanticRequest, validate_date_range, validate_semantics
        from app.sql_agent.validator import SqlValidationError

        tree = parse_one(query.sql, read="tsql")
        if plan.get("bounds"):
            if len(list(tree.find_all(exp.Table))) != 1 or tree.args.get("with_") or tree.args.get("joins"):
                raise InvalidQuery("date_scope")
            try:
                validate_date_range(tree, "CreatedOn", *plan["bounds"], parameters=query.params)
            except SqlValidationError:
                raise InvalidQuery("date_parameter") from None
        if plan["kind"] == "count":
            measures = [part.unalias() for part in tree.expressions]
            if len(measures) != 1 or not isinstance(measures[0], exp.Count) or tree.args.get("group"):
                raise InvalidQuery("count_shape")
        text = normalize_text(question)
        if owner_state_breakdown(question):
            if plan["sources"] != ["incident"] or plan["kind"] != "aggregate":
                raise InvalidQuery("owner_state_breakdown")
            verify_owner_state_breakdown(query, self.installation.sources["incident"])
            return
        if INVOICE_AVERAGE.search(text):
            if plan["sources"] != ["invoice"] or plan["kind"] != "aggregate":
                raise InvalidQuery("invoice_average_scope")
            verify_invoice_average(query, self.installation.sources["invoice"])
            return
        if COMPANY_TOTAL.search(text) and not OPEN_TICKET.search(text) and not owner_record_count(question):
            where = tree.args.get("where")
            columns = {column.name.casefold() for column in where.find_all(exp.Column)} if where else set()
            if (plan.get("scope") != "named" or plan["kind"] != "count"
                    or "incident" not in plan["sources"] or tree.args.get("joins") or tree.args.get("with_")
                    or columns != {"customerid", "customeridtype"}):
                raise InvalidQuery("company_total_scope")
        ranking = CUSTOMER_RANK.search(text)
        owner_group = OWNER_GROUP.search(text)
        customer_group = CUSTOMER_GROUP.search(text)
        opened = OPEN_TICKET.search(text)
        if not ranking and not opened and not owner_group and not customer_group:
            return
        names = plan["sources"]
        catalog = self.installation.sources.get("incident", {})
        if "incident" not in names or tree.args.get("joins") or tree.args.get("with_"):
            raise InvalidQuery("incident_scope")
        if owner_group:
            group = tree.args.get("group")
            groups = group.expressions if group else ()
            projections = [part.unalias() for part in tree.expressions]
            if (len(groups) != 1 or not isinstance(groups[0], exp.Column)
                    or groups[0].name.casefold() != "ownerid"
                    or sum(isinstance(part, exp.Count) for part in projections) != 1
                    or not any(isinstance(part, exp.Column) and part.name.casefold() == "ownerid"
                               for part in projections)):
                raise InvalidQuery("owner_group")
            if not opened:
                where = tree.args.get("where")
                fields = {col.name.casefold() for col in where.find_all(exp.Column)} if where else set()
                if fields & {"statecode", "statuscode"} or owner_record_count(question) and fields - {"createdon", "ownerid"}:
                    raise InvalidQuery("owner_group")
                return
        predicates = []
        if ranking or customer_group:
            group = tree.args.get("group")
            columns = {col.name.casefold() for col in group.expressions if isinstance(col, exp.Column)} if group else set()
            codes = tuple(int(code) for code in catalog.get("codes", {}).get("CustomerIdType", {}))
            if columns != {"customerid", "customeridtype"} or len(codes) != 2:
                raise InvalidQuery("customer_type_scope")
            projected = {col.name.casefold() for part in tree.expressions if isinstance((col := part.unalias()), exp.Column)}
            if not {"customerid", "customeridtype"} <= projected or not any(
                    isinstance(part.unalias(), exp.Count) for part in tree.expressions):
                raise InvalidQuery("customer_group")
            limit = tree.args.get("limit")
            expected = ranking_limit(question)
            if expected is not None and (not limit or not isinstance(limit.expression, exp.Literal)
                                         or limit.expression.this != str(expected)):
                raise InvalidQuery("ranking_limit")
            predicates.append(Predicate("CustomerIdType", "in", codes))
        count = False
        if opened:
            codes = catalog.get("codes", {}).get("StateCode", {})
            open_codes = tuple(int(code) for code, label in codes.items() if label == "باز")
            if len(open_codes) != 1:
                raise InvalidQuery("open_state")
            count = not owner_group and not customer_group and bool(re.search(r"\b(?:چند|تعداد)\b", text))
            if count and plan["kind"] != "count":
                raise InvalidQuery("count_shape")
            predicates.append(Predicate("StateCode", "in", open_codes))
        values = iter(query.params)
        def bound(node):
            if isinstance(node, exp.Placeholder):
                value = next(values)
                return exp.Literal.number(value) if type(value) is int else exp.Literal.string(str(value))
            return node
        request = SemanticRequest("incident", "count" if count else "list", tuple(predicates))
        try:
            validate_semantics(tree.transform(bound).sql(dialect="tsql"), request, self.installation.snapshot(names))
        except SqlValidationError:
            raise InvalidQuery("customer_type_scope" if ranking or customer_group else "open_state") from None
