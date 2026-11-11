"""Named requests share one resolver and one guarded Reader path."""
from dataclasses import replace
from uuid import uuid4

from sqlglot.errors import SqlglotError

from app.text2sql.engine import BIND, FIELDS, KINDS, Engine, compile_engine
from app.core.text_normalization import normalize_text
from app.text2sql.entity_guard import binding, prove_entity_filter, prove_named_parameters
from app.text2sql.display_labels import display_table
from app.text2sql.entity_display import count_answer, detail_fields, detail_projection, filtered_title, presentation
from app.text2sql.entity_names import candidates, choice_index, named_request
from app.text2sql.list_followup import followup, remember, replay
from app.text2sql.service import StopTurn, _record_sql
from app.text2sql.validation import InvalidQuery, MAX_ROWS


FILTER_REFUSAL = "این سؤال را نتوانستم با فیلتر درست اجرا کنم."


class BoundEngine(Engine):
    def __init__(self, *args, list_limit=MAX_ROWS, **kwargs):
        super().__init__(*args, **kwargs)
        self.list_limit = min(list_limit, MAX_ROWS)

    def _named_turn(self, model, principal, question, choice, session, trace):
        from app.sql_agent.unified_chat import analytics_request, basic_ticket_request

        pending = session.entity_pending
        session.entity_pending = {}
        previous = session.previous_result
        session.previous_result = None
        if question and (action := followup(question)):
            self._check_question(question)
            return self._follow_previous(action, previous, session, principal, trace)
        if question and not choice:
            if basic := basic_ticket_request(question):
                self._check_question(question)
                session.named_request = None
                return self._basic_ticket(basic, principal, session, trace)
            analytics = analytics_request(question, self.list_limit)
            prepared = self._open_customer_plan(normalize_text(question), self.installation.sources)
            if prepared or analytics and analytics[1] is None:
                self._check_question(question)
                session.named_request = None
                plan = prepared or self._analytics_plan(*analytics)
                reply = self._complete_turn(model, principal, question, plan, session, None, trace)
                reply["execution_path"] = "text2sql" if trace["model_calls"] else "prepared"
                if analytics and analytics[0] == "owner_rank" and (table := reply.get("display_table")):
                    if len(table["rows"]) == 1:
                        row = dict(zip(table["columns"], table["rows"][0]))
                        name, count = row.get("نام مالک"), row.get("تعداد تیکت")
                        if isinstance(name, str) and name != "نام در دسترس نیست" and type(count) is int:
                            reply["answer"] = f"{name} با {count:,} تیکت باز در رتبهٔ اول است."
                return reply
        index = choice_index(question) if question else None
        selected = pending.get(choice) if choice else None
        if index is not None and pending:
            selected = next((item for i, item in enumerate(pending.values()) if i == index), None)
        if selected:
            question, request, identity = selected
            self._check_question(question)
        elif choice or index is not None:
            return self._reply(trace, "entity_choose", trace["session_id"], answer="گزینهٔ معتبر را انتخاب کنید.")
        else:
            request = named_request(question, session.named_request) if question else None
            if request is None:
                return None
            self._check_question(question)
            session.named_request = None
            types = {source: int(code) for code, source in self.entity_codes.items()}

            def read(query, sources, timeout, limit):
                self._permit(principal, sources)
                _record_sql(trace, "entity_lookup", query)
                return self.reader.execute(query, trace["request_id"], stage="entity_lookup", timeout=timeout, limit=limit)

            found, incomplete = candidates(request, self.installation, types, read)
            if incomplete:
                return self._reply(trace, "entity_choose", trace["session_id"],
                                   answer="جست‌وجوی نام به سقف رسید. نام کامل‌تری وارد کنید.")
            if not found:
                return self._reply(trace, "entity_missing", trace["session_id"],
                    answer=f"مشتری یا کارشناسی با نام «{request.name}» در محدودهٔ مجاز پیدا نشد.")
            if len(found) > 1:
                session.entity_pending = {str(uuid4()): (question, request, item) for item in found}
                return self._reply(trace, "entity_choose", trace["session_id"],
                    answer="چند مشتری یا کارشناس پیدا شد. یک گزینه را انتخاب کنید.",
                    choices=[{"id": token, "label": item.label, "role": item.role}
                             for token, (_, _, item) in session.entity_pending.items()])
            identity = found[0]
        if not request.source:
            return self._reply(trace, "entity_choose", trace["session_id"],
                               answer=f"برای {identity.label} چه اطلاعاتی می‌خواهید؟")
        if request.source not in self.installation.sources:
            raise StopTurn("reference_scope_unavailable")
        self._permit(principal, (request.source,))
        try:
            reply = self._entity_query(model, principal, question, request, identity, trace, session=session)
        except InvalidQuery:
            return self._reply(trace, "entity_filter", trace["session_id"], answer=FILTER_REFUSAL)
        if reply["code"] == "done":
            session.named_request = request
        return reply

    def _basic_ticket(self, basic, principal, session, trace):
        from app.text2sql.entity_display import _state_labels

        operation, state = basic
        source = "incident"
        if source not in self.installation.sources:
            raise StopTurn("reference_scope_unavailable")
        self._permit(principal, (source,))
        spec = self.installation.sources[source]
        table = f"[{spec['schema']}].[{spec['table']}]"
        where, params = "", {}
        if state:
            states = [int(code) for code, label in _state_labels(spec.get("codes", {}).get("StateCode")).items()
                      if label == state]
            if len(states) != 1:
                raise StopTurn("reference_scope_unavailable")
            where = " WHERE [StateCode] = @state"
            params["state"] = states[0]
        count_sql = f"SELECT COUNT_BIG(*) AS [TotalCount] FROM {table}{where}"
        if operation == "list":
            fields = ", ".join(f"[{field}]" for field in detail_fields(source, spec["columns"]))
            sql = f"SELECT TOP ({self.list_limit}) {fields} FROM {table}{where}"
        else:
            sql = count_sql
        query = compile_engine(sql, params, self.installation, (source,), None, "query",
                               ordered_list=operation == "list")
        _record_sql(trace, "query", query)
        result = self.reader.execute(query, trace["request_id"])
        if operation == "list":
            count = compile_engine(count_sql, params, self.installation, (source,), None, "query")
            _record_sql(trace, "query_total", count)
            tally = self.reader.execute(count, trace["request_id"], stage="query_total")
            title = f"تیکت‌های {state or 'ثبت‌شده'} (نمایش {len(result.rows):,} از {tally.rows[0][0]:,})"
        else:
            title = count_answer(source, result.rows[0][0], state=state)
        self._permit(principal, (source,))
        session.previous_result = remember(source, spec, query, result, operation)
        display = self._present_result(query, result, principal, trace, source)
        return self._reply(trace, "done", trace["session_id"], table=display, sql=query.sql,
                           execution_path="prepared", answer=title)

    def _remember_result(self, session, plan, query, result):
        if len(plan.get("sources", ())) == 1 and plan.get("scope") == "global":
            source = plan["sources"][0]
            session.previous_result = remember(source, self.installation.sources[source],
                                               query, result, plan.get("kind"))

    def _follow_previous(self, action, previous, session, principal, trace):
        session_id = trace["session_id"]
        if previous is None:
            return self._reply(trace, "entity_choose", session_id,
                               answer="ابتدا فهرست یا شمارش موردنظر را مشخص کنید.")
        self._permit(principal, (previous.source,))
        if action[0] == "owner":
            if not previous.first_owner:
                return self._reply(trace, "entity_choose", session_id,
                                   answer="نام مالک مورد اول در فهرست قبلی در دسترس نیست.")
            session.previous_result = previous
            return self._reply(trace, "done", session_id, answer=f"مالک مورد اول: {previous.first_owner}",
                               execution_path="prepared")
        digits = (action[1] or "").lstrip("0۰٠")
        if action[1] and not digits:
            return self._reply(trace, "entity_choose", session_id, answer="تعداد ردیف‌ها باید بیشتر از صفر باشد.")
        limit = self.list_limit
        if digits and len(digits) <= len(str(limit)):
            limit = min(limit, int(digits))
        spec = self.installation.sources[previous.source]
        try:
            sql, params = replay(previous, spec, limit)
            query = compile_engine(sql, params, self.installation, (previous.source,), None,
                                   "query", ordered_list=True)
            if previous.identity:
                fixed = self._bindings(previous.request, previous.identity)
                extra = tuple(fixed[key] for key in ("OpenState", "ClosedState") if key in fixed)
                prove_entity_filter(query, spec, previous.identity, extra=extra)
        except (InvalidQuery, SqlglotError):
            return self._reply(trace, "entity_filter", session_id, answer=FILTER_REFUSAL)
        _record_sql(trace, "query", query)
        result = self.reader.execute(query, trace["request_id"])
        self._permit(principal, (previous.source,))
        request = replace(previous.request, operation="list") if previous.request else None
        session.previous_result = remember(previous.source, spec, query, result, "list",
                                           request=request, identity=previous.identity)
        if request and previous.identity:
            return self._named_reply(trace, query, result, previous.identity, request, principal, path="prepared")
        table = self._present_result(query, result, principal, trace, previous.source)
        return self._reply(trace, "done", session_id, table=table, sql=query.sql, execution_path="prepared",
                           answer=f"{len(result.rows):,} مورد از نتیجهٔ قبلی نمایش داده شد.")

    def _complete_turn(self, model, principal, question, plan, session, chosen, trace):
        # Legacy name proposals must never reach the compiler that adds a
        # predicate on behalf of the model.
        if plan.get("scope") in ("named", "current"):
            return self._reply(trace, "entity_filter", trace["session_id"], answer=FILTER_REFUSAL)
        reply = super()._complete_turn(model, principal, question, plan, session, chosen, trace)
        if table := (reply.get("display_table") or reply.get("table")):
            source = plan["sources"][0] if len(plan.get("sources", ())) == 1 else None
            reply["display_table"] = presentation(table, source=source, spec=self.installation.sources.get(source),
                                                  sql=reply.get("sql"))
            rows = table["rows"]
            if plan.get("kind") == "count" and len(rows) == 1 and len(rows[0]) == 1 and type(rows[0][0]) is int:
                words = normalize_text(question).split()
                state = next((name for name in ("باز", "بسته") if name in words), None)
                reply["answer"] = count_answer(source, rows[0][0], state=state)
        return reply

    def _bound_query(self, sql, params, request, identity, *, ordered_list=False):
        fixed = self._bindings(request, identity)
        if not isinstance(sql, str) or not isinstance(params, dict) or any(
                key.casefold() in {name.casefold() for name in fixed} for key in params):
            raise InvalidQuery("entity_filter")
        source = self.installation.sources[request.source]
        if any(field not in source["columns"] or value is None for field, value in fixed.values()):
            raise InvalidQuery("entity_filter")
        prove_named_parameters(sql, source, fixed)
        values = {key: value for key, (_, value) in fixed.items() if key in BIND.findall(sql)}
        query = compile_engine(sql, {**params, **values}, self.installation, (request.source,), None,
                               "query", ordered_list=ordered_list)
        if ordered_list:
            detailed = detail_projection(sql, request.source, source)
            if detailed != sql:
                query = compile_engine(detailed, {**params, **values}, self.installation, (request.source,), None,
                                       "query", ordered_list=True)
        extra = tuple(fixed[key] for key in ("OpenState", "ClosedState") if key in fixed)
        prove_entity_filter(query, source, identity, extra=extra)
        return query

    def _bindings(self, request, identity):
        fixed = binding(identity)
        if request.opened or request.closed:
            from app.text2sql.entity_display import _state_labels

            spec = self.installation.sources[request.source]
            choices = spec.get("codes", {}).get("StateCode", {})
            if request.source == "incident":
                choices = _state_labels(choices)
            status = "باز" if request.opened else "بسته"
            codes = [int(code) for code, label in choices.items() if label == status]
            if "StateCode" not in spec["columns"] or len(codes) != 1:
                raise StopTurn("reference_scope_unavailable")
            fixed["OpenState" if request.opened else "ClosedState"] = ("StateCode", codes[0])
        return fixed

    def _fast_query(self, request, identity, trace):
        source = self.installation.sources[request.source]
        columns = source["columns"]
        if not request.simple or request.source not in ("incident", "invoice"):
            return None
        if request.operation == "sum" and not {"TotalAmount", "TransactionCurrencyId"} <= columns.keys():
            return None
        table = f"[{source['schema']}].[{source['table']}]"
        predicates = " AND ".join(f"[{field}] = @{key}" for key, (field, _) in self._bindings(request, identity).items())
        base = f"FROM {table} WHERE {predicates}"
        count_sql = f"SELECT COUNT_BIG(*) AS [TotalCount] {base}"
        total = None
        if request.operation == "count":
            sql = count_sql
        elif request.operation == "sum":
            sql = (f"SELECT [TransactionCurrencyId], SUM([TotalAmount]) AS [TotalAmount] {base} "
                   "GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId]")
        else:
            projection = ", ".join(f"[{field}]" for field in detail_fields(request.source, columns))
            if not projection:
                return None
            order = (["[CreatedOn] DESC"] if "CreatedOn" in columns else []) + [f"[{source['key']}] DESC"]
            sql = f"SELECT TOP ({self.list_limit}) {projection} {base} ORDER BY " + ", ".join(order)
        query = self._bound_query(sql, {}, request, identity)
        _record_sql(trace, "query", query)
        result = self.reader.execute(query, trace["request_id"])
        if request.operation == "list":
            count = self._bound_query(count_sql, {}, request, identity)
            _record_sql(trace, "query_total", count)
            tally = self.reader.execute(count, trace["request_id"], stage="query_total")
            if len(tally.rows) == 1 and len(tally.rows[0]) == 1 and type(tally.rows[0][0]) is int:
                total = tally.rows[0][0]
        return query, result, total

    def _entity_query(self, model, principal, question, request, identity, trace, *, session=None):
        prepared = self._fast_query(request, identity, trace)
        if prepared is not None:
            query, result, total = prepared
            self._permit(principal, (request.source,))
            if session is not None:
                session.previous_result = remember(request.source, self.installation.sources[request.source],
                    query, result, request.operation, request=request, identity=identity)
            return self._named_reply(trace, query, result, identity, request, principal, path="prepared", total=total)
        clauses = " AND ".join(f"[{field}] = @{name}" for name, (field, _) in self._bindings(request, identity).items())
        request_for_model = normalize_text(question).replace(request.name, identity.role, 1)
        bounds, date_sources = self._date_fields(question)
        if bounds and request.source not in date_sources:
            raise StopTurn("date_basis")
        previous = None
        for _ in range(2):
            payload = {
                "task": ("Return exactly tables, sql, params, answer_kind as JSON. Produce a single T-SQL SELECT "
                         "on the supplied source. The outer WHERE must include the following exact bind predicates: "
                         f"{clauses}. Do not supply values for these server parameters. Bind other values with "
                         "@name, provide them in params, and use TOP for lists. For record lists, include the "
                         "approved descriptive columns in list_fields. Use only the allowed columns."),
                "question": request_for_model,
                "catalog": self.installation.engine_context(question, (request.source,)),
                "list_fields": detail_fields(request.source, self.installation.sources[request.source]["columns"]),
                "previous_failure": previous,
            }
            if bounds:
                payload["period"] = dict(zip(("period_start", "period_end"), bounds))
                payload["task"] += (" Require CreatedOn >= @period_start AND CreatedOn < @period_end "
                                    "and omit those keys from params because the server binds them.")
            sql = None
            try:
                proposal = self._model(model, payload, "engine", trace)
                if (not isinstance(proposal, dict) or set(proposal) != FIELDS
                        or not isinstance(proposal["answer_kind"], str) or proposal["answer_kind"] not in KINDS):
                    raise InvalidQuery("entity_filter")
                try:
                    names = self._source_keys(proposal["tables"], (request.source,))
                except StopTurn:
                    raise InvalidQuery("entity_filter") from None
                if names != [request.source]:
                    raise InvalidQuery("entity_filter")
                sql = proposal["sql"]
                params = proposal["params"]
                if bounds:
                    if not isinstance(params, dict) or params.keys() & payload["period"].keys():
                        raise InvalidQuery("date_parameter")
                    params = {**params, **payload["period"]}
                query = self._bound_query(sql, params, request, identity,
                                          ordered_list=proposal["answer_kind"] == "list")
                if bounds:
                    from app.sql_agent.semantic_request import validate_date_range
                    from app.sql_agent.validator import SqlValidationError
                    from sqlglot import parse_one

                    try:
                        validate_date_range(parse_one(query.sql, read="tsql"), "CreatedOn", *bounds, parameters=query.params)
                    except SqlValidationError:
                        raise InvalidQuery("date_parameter") from None
            except (InvalidQuery, SqlglotError) as exc:
                from app.sql_agent.record_analysis import clean_text

                previous = {"reason": getattr(exc, "code", "parse"),
                            "sql": clean_text(sql[:4000]) if isinstance(sql, str) else ""}
                continue
            _record_sql(trace, "query", query)
            result = self.reader.execute(query, trace["request_id"])
            self._permit(principal, (request.source,))
            if session is not None:
                session.previous_result = remember(request.source, self.installation.sources[request.source],
                    query, result, proposal["answer_kind"], request=request, identity=identity)
            return self._named_reply(trace, query, result, identity, request, principal, path="text2sql")
        raise InvalidQuery("entity_filter")

    def _named_reply(self, trace, query, result, identity, request, principal, *, path, total=None):
        title = filtered_title(request, identity, len(result.rows), total)
        table = self._present_result(query, result, principal, trace, request.source, identity=identity, title=title)
        answer = title
        if (request.operation == "count" and len(result.rows) == 1 and len(result.rows[0]) == 1
                and type(result.rows[0][0]) is int):
            answer = count_answer(request.source, result.rows[0][0], identity=identity,
                                  state="باز" if request.opened else "بسته" if request.closed else None)
        return self._reply(trace, "done", trace["session_id"],
            table=table, sql=query.sql, answer=answer,
            execution_path=path)

    def _present_result(self, query, result, principal, trace, source, *, identity=None, title=None):
        table = {"columns": result.columns, "rows": result.rows}
        if self.labels is not None:
            table = display_table(query, result, self.labels, principal, self.reader, trace, self.entity_codes,
                                  identity=identity)
        return presentation(table, spec=self.installation.sources[source], source=source,
                            sql=query.sql, identity=identity, title=title,
                            whole_amounts=getattr(self, "model_first", False))
