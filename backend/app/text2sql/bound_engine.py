"""Named requests share one resolver and one guarded Reader path."""
from uuid import uuid4

from sqlglot.errors import SqlglotError

from app.text2sql.engine import BIND, FIELDS, KINDS, Engine, compile_engine
from app.core.text_normalization import normalize_text
from app.text2sql.entity_guard import binding, prove_entity_filter, prove_named_parameters
from app.text2sql.entity_names import candidates, choice_index, named_request
from app.text2sql.service import StopTurn, _record_sql
from app.text2sql.validation import InvalidQuery


FILTER_REFUSAL = "این سؤال را نتوانستم با فیلتر درست اجرا کنم."


class BoundEngine(Engine):
    def _named_turn(self, model, principal, question, choice, session, trace):
        pending = session.entity_pending
        session.entity_pending = {}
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

            def read(query, source, timeout):
                self._permit(principal, (source,))
                _record_sql(trace, "entity_lookup", query)
                return self.reader.execute(query, trace["request_id"], stage="entity_lookup", timeout=timeout)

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
            reply = self._entity_query(model, principal, question, request, identity, trace)
        except InvalidQuery:
            return self._reply(trace, "entity_filter", trace["session_id"], answer=FILTER_REFUSAL)
        if reply["code"] == "done":
            session.named_request = request
        return reply

    def _complete_turn(self, model, principal, question, plan, session, chosen, trace):
        # Legacy name proposals must never reach the compiler that adds a
        # predicate on behalf of the model.
        if plan.get("scope") in ("named", "current"):
            return self._reply(trace, "entity_filter", trace["session_id"], answer=FILTER_REFUSAL)
        return super()._complete_turn(model, principal, question, plan, session, chosen, trace)

    def _bound_query(self, sql, params, request, identity, *, ordered_list=False):
        fixed = binding(identity)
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
        prove_entity_filter(query, source, identity)
        return query

    def _entity_query(self, model, principal, question, request, identity, trace):
        clauses = " AND ".join(f"[{field}] = @{name}" for name, (field, _) in binding(identity).items())
        request_for_model = normalize_text(question).replace(request.name, identity.role, 1)
        previous = None
        for _ in range(2):
            payload = {
                "task": ("Return exactly tables, sql, params, answer_kind as JSON. Produce a single T-SQL SELECT "
                         "on the supplied source. The outer WHERE must include the following exact bind predicates: "
                         f"{clauses}. Do not supply values for these server parameters. Bind other values with "
                         "@name, provide them in params, and use TOP for lists. Use only the allowed columns."),
                "question": request_for_model,
                "catalog": self.installation.engine_context(question, (request.source,)),
                "previous_failure": previous,
            }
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
                query = self._bound_query(sql, proposal["params"], request, identity,
                                          ordered_list=proposal["answer_kind"] == "list")
            except (InvalidQuery, SqlglotError) as exc:
                from app.sql_agent.record_analysis import clean_text

                previous = {"reason": getattr(exc, "code", "parse"),
                            "sql": clean_text(sql[:4000]) if isinstance(sql, str) else ""}
                continue
            _record_sql(trace, "query", query)
            result = self.reader.execute(query, trace["request_id"])
            self._permit(principal, (request.source,))
            return self._named_reply(trace, query, result, identity, path="text2sql")
        raise InvalidQuery("entity_filter")

    def _named_reply(self, trace, query, result, identity, *, path, total=None):
        return self._reply(trace, "done", trace["session_id"],
            table={"columns": result.columns, "rows": result.rows}, sql=query.sql,
            answer=f"برای {identity.label}، {len(result.rows)} ردیف برگشت.",
            execution_path=path)
