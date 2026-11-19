"""Two model steps, a single corrective attempt, and server-owned dialogue."""
from __future__ import annotations

import json
import re
from copy import deepcopy
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from time import monotonic, perf_counter
from uuid import UUID, uuid4

from app.providers.base import ModelServiceError
from app.core.request_lifetime import Lifetime, TurnEnded, active_lifetime, current
from app.core.text_normalization import normalize_text
from app.sql_agent.catalog import PersonalSqlGrant
from app.sql_agent.company_resolution import CHOICE_LIMIT, rank_company_candidates
from app.sql_agent.concept_scope import MISSING_REFERENCE, missing_reference
from app.sql_agent.pending_company import REASONS, replace_company, reply_name
from app.sql_agent.readonly_policy import policy_reason
from app.text2sql.ledger import BudgetError
from app.text2sql.reader import LOOKUP_TIMEOUT, ReadError, company_query, normalize_company
from app.text2sql.validation import InvalidQuery, MAX_ROWS, compile_query

MESSAGES = {
    "ambiguity": "لطفاً مشخص کنید کدام شرکت، دوره یا معیار را در نظر دارید.",
    "definition": "معنی فیلد، کد یا معیار محاسبه برای این نصب تأیید نشده است.",
    "source": "منبع، ستون یا رابطهٔ لازم در کاتالوگ این نصب فعال نیست.",
    "reference_scope_unavailable": MISSING_REFERENCE,
    "opportunity_state_unavailable": "وضعیت فرصت‌ها هنوز در دادهٔ مجاز نیست.",
    "date_basis": "مبنای زمانی این فیلد تأیید نشده است. بازهٔ زمانی بر اساس مقدار ذخیره‌شده را مشخص کنید.",
    "closed_date_unavailable": "تاریخ بسته‌شدن در دادهٔ مجاز نیست؛ تیکت‌های بستهٔ ثبت‌شده در آبان را بیاورم؟",
    "phone_contract": "فهرست کامل تلفن و فکس شرکت و تلفن‌های مخاطبان یا رابطهٔ لازم تأیید نشده است.",
    "company_missing": "شرکتی مطابق نام واردشده در محدودهٔ مجاز پیدا نشد.",
    "company_name": "لطفاً نام دقیق‌تری برای شرکت وارد کنید.",
    "entity_name": "لطفاً نام یا نام خانوادگی دقیق‌تری وارد کنید.",
    "company_context": "ابتدا نام شرکت را مشخص کنید یا از گزینه‌های همین گفتگو انتخاب کنید.",
    "company_many": "شرکت‌های بیشتری منطبق‌اند. لطفاً نام دقیق‌تری وارد کنید.",
    "company_choose": "چند شرکت منطبق‌اند. یک گزینه را انتخاب کنید.",
    "company_unavailable": "هویت شرکت این گفتگو دیگر در محدودهٔ Reader تأیید نمی‌شود.",
    "permission": "مجوز خواندن دادهٔ درخواستی در این نصب تأیید نشده است.",
    "connection": "اتصال Reader به پایگاه داده برقرار یا تأیید نشد.",
    "timeout": "خواندن SQL در مهلت تعیین‌شده تمام نشد.",
    "execution": "اجرای SQL پس از تلاش مجاز به نتیجه نرسید.",
    "company_lookup_error": "جست‌وجوی نام یا بررسی دوبارهٔ هویت شرکت انجام نشد.",
    "reader_error": "خواندن نتیجه از Reader ناموفق بود.",
    "validation": "SQL تولیدشده با شکل یا دامنهٔ مجاز سازگار نبود.",
    "COLUMN_NOT_ALLOWED": "SQL به ستونی خارج از فهرست مجاز اشاره می‌کند. پرس‌وجو اجرا نشد.",
    "PROJECTION_STAR": "SELECT * مجاز نیست. ستون‌های مجاز باید صریح انتخاب شوند.",
    "provider": "مدل پاسخ قابل استفاده‌ای برای این مرحله برنگرداند.",
    "provider_temporary": "سرویس هوش مصنوعی الان شلوغ است",
    "understanding_invalid": "این نوع پرسش هنوز با داده‌های فعلی پشتیبانی نمی‌شود و در فاز بعد اضافه می‌شود.",
    "unsupported_concept": "این نوع پرسش هنوز با داده‌های فعلی پشتیبانی نمی‌شود و در فاز بعد اضافه می‌شود.",
    "previous_scope": "این پیگیری به فهرست یا شمارش قابل‌استفاده‌ای وصل نشد. لطفاً دامنه را مشخص کنید.",
    "conflicting_followup": "شرط جدید با فیلتر فعلی ناسازگار است. مشخص کنید کدام فیلتر باید اعمال شود.",
    "cancelled": "درخواست متوقف شد.",
    "model_timeout": "مدل دیر جواب داد، دوباره بپرسید.",
    "model_selection": "مدل انتخاب‌شده در پروفایل‌های فعلی مالک برای این مسیر تأیید نشده است.",
    "budget_exhausted": "سقف عملیات SQL یا درخواست مدل برای این مأموریت به پایان رسید.",
    "budget_unavailable": "دفتر بودجهٔ این مأموریت قابل تأیید نیست.",
    "session": "نشست حالت SQL آزاد منقضی شده است. گفتگوی تازه را آغاز کنید.",
    "busy": "یک درخواست SQL آزاد در حال پردازش است.",
    "policy": "این حالت فقط پرس‌وجوی دادهٔ مجاز را پشتیبانی می‌کند.",
    "unavailable": "اتصال و محدودهٔ مجاز برای حالت SQL آزاد تنظیم نشده است.",
}
REFUSALS = {"ambiguity", "definition", "source", "date_basis", "phone_contract"}
CLARIFICATIONS = REFUSALS | {"unsupported_concept", "reference_scope_unavailable", "opportunity_state_unavailable",
                           "company_missing", "company_name", "company_context",
                           "company_many", "company_choose", "company_unavailable", "entity_choose",
                           "entity_missing", "entity_name", "entity_filter", "closed_date_unavailable", "understanding_invalid",
                           "previous_scope", "conflicting_followup"}
REFERENCE = re.compile(r"(?:این|آن|همین|همان|اون)\s*(?:شرکت|مشتری)|"
                       r"(?:شماره|مخاطب|فاکتور|تیکت)(?:‌?ها)?(?:یش|ش)(?:\W|$)")
GLOBAL = re.compile(r"(?:همه[ٔ‌ی\s]+|تمام\s+|کل\s+)(?:شرکت|مشتری|تیکت|فرصت|فاکتور|مخاطب)|"
                    r"(?:بدون\s+محدودیت\s+شرکت|در\s+کل)")
PHONE = re.compile(r"(?:شماره(?:‌?ها)?(?:ی|ش)?|تلفن(?:‌?ها)?|فکس)(?:\s|\W)+"
                   r"(?:این\s+|اون\s+|آن\s+)?شرکت|شماره(?:‌?ها)?ش\b")
PRIMARY_PHONE = re.compile(r"\bتلفن\s+(?:اصلی|اول)\b")
RELATIVE = re.compile(r"امروز|دیروز|پریروز|(?:این|گذشته|قبل|جاری)\s*(?:هفته|ماه|سال)|"
                      r"(?:هفته|ماه|سال|روز)\s*(?:قبل|گذشته|جاری|اخیر|شمسی|جلالی)|تهران|شمسی|جلالی|"
                      r"(?:1[34]|۱[۳۴]|١[٣٤])\d{2}[/.-]\d{1,2}[/.-]\d{1,2}")


@dataclass
class Session:
    owner: tuple
    touched: float
    current_id: str | None = None
    pending: dict = field(default_factory=dict)
    options: tuple = ()
    question: str = ""
    plan: dict = field(default_factory=dict)
    entity_pending: dict = field(default_factory=dict)
    named_request: object = None
    previous_result: object = None
    understood_result: object = None
    understood_list: object = None
    understood_pending: object = None
    pending_source: object = None
    understood_choices: dict = field(default_factory=dict)
    understood_rows: dict = field(default_factory=dict)
    understood_company: object = None
    understood_history: list = field(default_factory=list)


class StopTurn(Exception):
    def __init__(self, code):
        self.code = code


def _usage(response):
    raw = response.usage or {}
    return {key: raw[key] for key in ("input_tokens", "output_tokens", "total_tokens")
            if type(raw.get(key)) is int and raw[key] >= 0} or None


def _approved(installation, principal, names):
    if installation.environment == "fixture":
        return principal.auth_source == "synthetic_identity"
    grant = getattr(principal, "sql_grant", None)
    if (not isinstance(grant, PersonalSqlGrant) or grant.database != installation.database
            or grant.catalog_version != installation.name or grant.expires_at.tzinfo is None
            or grant.expires_at <= datetime.now(timezone.utc)):
        return False
    approved = dict(grant.sources)
    for key in names:
        spec = installation.sources[key]
        if not set(spec["columns"]) <= set(approved.get(f"{spec['schema']}.{spec['table']}", ())):
            return False
    return True


def _planning_prompt(installation, question, current):
    return {
        "task": (
            "Interpret the Persian question using the installation source index. Select only the necessary "
            "source keys. Resolve ambiguity explicitly. A company referenced by this/its is current, a "
            "company specified in the question is named, a population is global. Keep current company "
            "scope unless the user clearly requests a population. If there is no company reference, "
            "select global; a count or list does not require a time period. A main phone is Account.Telephone1 "
            "and uses query, not company_phones. Use company_phones only for the full phone and fax request. "
            "For a question about tickets select incident, and for invoices select invoice. "
            "Return reason null for questions answerable by the active index. Do not guess an unknown "
            "field, status, relation, currency or date basis."
        ),
        "schema": {"sources": ["active key"], "scope": "global|named|current",
                   "company_name": "verbatim user phrase or null", "purpose": "query|company_phones",
                   "reason": "null|ambiguity|definition|source|date_basis|phone_contract"},
        "index": installation.index(), "question": question, "has_current_company": current,
    }


def _generation_prompt(installation, question, plan, repair):
    return {
        "task": (
            "Generate one fresh T-SQL SELECT or nonrecursive WITH SELECT for the question. Use "
            "only physical sources, columns, and joins shown. Return JSON with exactly sql, "
            "parameters, reason. Use unique named bind markers :p1, :p2, etc for all values, "
            "including statuses, except an exact relationship discriminator may be a SQL integer. "
            "Fields marked display_only may be projected directly from Account with no aggregation, "
            "grouping, CTE, JOIN, filtering or ordering by that field or its alias. "
            "No literals in SELECT, SELECT *, comments, semicolons, system functions, subqueries, "
            "hints, OFFSET, or derived tables. Alias aggregate or computed projections. Only INNER "
            "JOIN or LEFT JOIN along an approved edge, with its discriminator in ON. Never compare "
            "or sum mixed currencies as one amount. If meaning or date basis is missing, set reason "
            "and leave sql empty. Raw dates may be returned as stored. Do not convert dates. "
            "For named/current scope choose an anchor with a reviewed company mapping and leave "
            "its company restriction to the server. Do not include the company name as a filter. "
            "For open tickets filter Incident.StateCode using the approved open code in the catalog. "
            "An open-ticket list must include TicketNumber. For primary_phone project only Account.Telephone1 "
            "and omit WHERE and JOIN; the server supplies the authorized AccountId. "
            "For a customer ticket ranking group Incident by CustomerId and CustomerIdType, exclude null "
            "CustomerId and unapproved customer types, and order by COUNT_BIG descending. Return CustomerId, "
            "CustomerIdType and TicketCount. A list of invoices includes InvoiceNumber. "
            "For company_phones use Account as anchor and LEFT JOIN Contact, including all approved "
            "phone fields from both sources and Account.Fax. Give every output a distinct ASCII alias."
        ),
        "schema": {"sql": "T-SQL or empty", "parameters": {"p1": "value"},
                   "reason": "null|ambiguity|definition|source|date_basis|phone_contract"},
        "catalog": installation.prompt_card(plan["sources"]), "question": question,
        "scope": plan["scope"], "purpose": plan["purpose"], "previous_failure": repair,
    }


class Service:
    def __init__(self, installation, model, reader, ledger, audit_path, *, authorization_check=None,
                 select_model=None):
        if (installation.environment == "live") != reader.live:
            raise ValueError("Catalog and Reader environment differ")
        if reader.live and authorization_check is None:
            raise ValueError("The existing live authorization check is required")
        self.authorization_check = authorization_check
        self.select_model = select_model
        self.installation, self.model, self.reader = installation, model, reader
        self._turn_installation = ContextVar("text2sql_turn_installation", default=None)
        self.ledger, self.audit_path = ledger, audit_path
        self.sessions = {}
        self.lock = Lock()
        self._session_guard = Lock()
        self._active_turns = {}
        self._audit_guard = Lock()

    @property
    def installation(self):
        context = getattr(self, "_turn_installation", None)
        return (context.get() if context is not None else None) or self._installation

    @installation.setter
    def installation(self, value):
        self._installation = value

    def _permit(self, principal, names):
        if not _approved(self.installation, principal, names):
            raise StopTurn("permission")
        if self.authorization_check is not None and self.authorization_check(principal) is not True:
            raise StopTurn("permission")
        self.ledger.usage()

    def _model(self, model, payload, stage, trace):
        trace["model_calls"] += 1
        started = perf_counter()
        usage = None
        try:
            response = model.generate(payload, stage, trace["request_id"])
            if self.select_model is not None:
                trace["executed_model"] = response.model
                trace["executed_provider"] = response.provider
            usage = _usage(response)
            if len(response.content) > 12000:
                raise ValueError()
            if stage in ("engine", "understood_sql"):
                from app.providers.json_output import first_object, safe_model_excerpt

                trace.setdefault("model_output", []).append(safe_model_excerpt(response.content))
                return first_object(response.content)
            return json.loads(response.content)
        except (BudgetError, TurnEnded):
            raise
        except (ValueError, TypeError, AttributeError):
            if stage == "plan":
                raise StopTurn("provider") from None
            raise InvalidQuery("model_json") from None
        except ModelServiceError as exc:
            safe_code = exc.code if exc.code in {
                "GEMINI_SERVICE_ERROR", "GEMINI_TIMEOUT", "GEMINI_UNAVAILABLE", "GEMINI_INCOMPLETE",
                "GEMINI_INVALID_JSON", "GEMINI_REQUEST_REJECTED", "GEMINI_EMPTY", "GEMINI_QUOTA",
            } else "provider_error"
            trace["provider_error"] = safe_code
            from app.text2sql.model_retry import transient
            temporary = transient(exc)
            raise StopTurn("provider_temporary" if temporary else "provider") from None
        except Exception:
            raise StopTurn("provider") from None
        finally:
            trace["steps"].append({"stage": stage, "ms": _ms(started), "tokens": usage})

    def _plan(self, model, question, current, trace):
        plan = self._model(model, _planning_prompt(self.installation, question, bool(current)), "plan", trace)
        if not isinstance(plan, dict) or set(plan) != {"sources", "scope", "company_name", "purpose", "reason"}:
            raise StopTurn("provider")
        if plan["reason"] is not None:
            raise StopTurn(plan["reason"] if isinstance(plan["reason"], str)
                           and plan["reason"] in REFUSALS else "provider")
        sources, scope, name, purpose = (plan[k] for k in ("sources", "scope", "company_name", "purpose"))
        if (not isinstance(sources, list) or not 1 <= len(sources) <= 5
                or not all(isinstance(key, str) and key in self.installation.sources for key in sources)
                or len(set(sources)) != len(sources)):
            raise StopTurn("source")
        if scope not in ("global", "named", "current") or purpose not in ("query", "company_phones"):
            raise StopTurn("provider")
        if (REFERENCE.search(question) and scope != "current"
                or current and scope == "global" and not GLOBAL.search(question)):
            raise StopTurn("company_context")
        if scope == "named":
            if (not isinstance(name, str) or not 2 <= len(name) <= 100
                    or normalize_company(name) not in normalize_company(question)):
                raise StopTurn("company_name")
        elif name is not None:
            raise StopTurn("provider")
        if PRIMARY_PHONE.search(normalize_text(question)):
            if scope == "global" or "Telephone1" not in self.installation.sources.get("account", {}).get("columns", {}):
                raise StopTurn("source")
            sources, purpose = ["account"], "primary_phone"
        elif purpose == "company_phones" or PHONE.search(question):
            if scope == "global":
                raise StopTurn("company_name")
            if not self.installation.company_phones_enabled:
                raise StopTurn("phone_contract")
            sources = ["account", "contact"]
            purpose = "company_phones"
        if RELATIVE.search(question):
            raise StopTurn("date_basis")
        return dict(sources=sources, scope=scope, company_name=name, purpose=purpose)

    def _account(self, session, principal, plan, request_id, trace, *, chosen=None):
        scope = plan["scope"]
        if scope == "global":
            return None, None, None
        if "account" not in self.installation.sources:
            raise StopTurn("source")
        self._permit(principal, (*plan["sources"], "account"))
        existing = chosen or (session.current_id if scope == "current" else None)
        if scope == "current" and not existing:
            raise StopTurn("company_context")
        started = perf_counter()
        stage = "company_recheck" if existing else "company_lookup"
        try:
            query, limit = company_query(self.installation, company_id=existing, name=plan["company_name"])
            _record_sql(trace, stage, query)
            result = self.reader.execute(query, request_id, stage=stage, timeout=LOOKUP_TIMEOUT, limit=limit)
        except ReadError as exc:
            if exc.code == "execution":
                raise ReadError("company_lookup_error") from None
            raise
        finally:
            trace["steps"].append({"stage": stage, "ms": _ms(started)})
        if result.capped or not existing and len(result.rows) >= limit:
            session.current_id = None
            raise StopTurn("company_many")
        rows = result.rows if existing else rank_company_candidates(plan["company_name"], result.rows)
        if not rows:
            session.current_id = None
            raise StopTurn("company_unavailable" if existing else "company_missing")
        if existing and (len(result.rows) != 1 or str(result.rows[0][0]).casefold() != existing.casefold()):
            session.current_id = None
            raise StopTurn("company_unavailable")
        try:
            candidates = [(str(UUID(str(row[0]))), str(row[1])) for row in rows]
        except (ValueError, TypeError, IndexError):
            raise StopTurn("company_unavailable") from None
        if len(candidates) > 1:
            session.current_id = None
            return None, None, candidates[:CHOICE_LIMIT]
        identity, label = candidates[0]
        return identity, label, None

    def _generate_and_read(self, model, principal, question, plan, company, trace):
        repair = None
        for attempt in range(2):
            stage = "generate" if attempt == 0 else "repair"
            try:
                payload = self._model(model, _generation_prompt(self.installation, question, plan, repair), stage, trace)
                if not isinstance(payload, dict) or set(payload) != {"sql", "parameters", "reason"}:
                    raise InvalidQuery("model_json")
                reason = payload["reason"]
                if reason is not None:
                    if not isinstance(reason, str) or reason not in REFUSALS:
                        raise InvalidQuery("model_json")
                    raise StopTurn(reason)
                started = perf_counter()
                try:
                    query = compile_query(payload["sql"], payload["parameters"], self.installation,
                                          plan["sources"], company_id=company, purpose=plan["purpose"])
                finally:
                    trace["steps"].append({"stage": "validate", "ms": _ms(started)})
                self._permit(principal, plan["sources"])
                _record_sql(trace, "query", query)
                started = perf_counter()
                try:
                    result = self.reader.execute(query, trace["request_id"])
                finally:
                    trace["steps"].append({"stage": "query", "ms": _ms(started)})
                self._permit(principal, plan["sources"])
                if query.masked_positions:
                    from app.services.incident_sql import mask_secrets
                    from app.sql_agent.record_analysis import clean_text

                    for row in result.rows:
                        for position in query.masked_positions:
                            if row[position] is not None:
                                row[position] = clean_text(mask_secrets(row[position]))
                return query, result
            except InvalidQuery as exc:
                repair = exc.code
                trace["steps"][-1]["rejection"] = repair
                if attempt:
                    raise StopTurn("validation") from None
            except ReadError as exc:
                if exc.code != "execution" or attempt:
                    raise
                repair = "query_compilation"
                trace["steps"][-1]["rejection"] = repair
        raise StopTurn("execution")

    def turn(self, principal, question, session_id, choice, *, selection=None, request_id=None,
             history=(), is_current=None, conversation_id=None):
        trace = {"request_id": request_id or str(uuid4()), "environment": self.installation.environment,
                 "model_calls": 0, "steps": [], "sql_attempts": []}
        from app.text2sql.runtime_flags import effective_flags
        trace["feature_flags"] = effective_flags(getattr(self, "features", object())) if hasattr(self, "features") else {}
        started = perf_counter()
        online = getattr(self, "model_first", False)
        key = (principal.organization_id, principal.user_id, principal.auth_source,
               conversation_id or session_id or trace["request_id"])
        outer = current()
        local = bool(selection and selection[0] == 'local')
        lifetime = Lifetime(is_current, deadline=outer.deadline if outer is not None else None,
                            local=local) if online else None
        if online:
            with self._session_guard:
                previous = self._active_turns.get(key)
                if previous is not None and not previous.reason():
                    return self._reply(trace, "busy", session_id)
                self._active_turns[key] = lifetime
        elif not self.lock.acquire(blocking=False):
            return self._reply(trace, "busy", session_id)
        installation_token = None
        try:
            with active_lifetime(lifetime or outer):
                try:
                    if lifetime:
                        lifetime.check()
                    manager = getattr(self, "schema_manager", None)
                    if manager is not None:
                        if not self.authorization_check(principal):
                            raise StopTurn("permission")
                        try:
                            selected = manager.installation_for(self._installation, trace["request_id"])
                        except PermissionError:
                            raise StopTurn("permission") from None
                        if getattr(getattr(self, "features", None), "default_time_createdon", False):
                            from app.text2sql.time_defaults import creation_time_projection
                            selected = creation_time_projection(selected)
                        installation_token = self._turn_installation.set(selected)
                    reply = self._turn(principal, question, session_id, choice, trace, selection,
                                       history=history, is_current=is_current)
                    if lifetime:
                        lifetime.check()
                except (StopTurn, ReadError, TurnEnded) as exc:
                    reply = self._reply(trace, exc.code, trace.get("session_id", session_id))
                except BudgetError as exc:
                    reply = self._reply(trace, str(exc), trace.get("session_id", session_id))
            proposed_session = trace.pop("_session", None)
            keep_context = session_id is None or reply["code"] != "provider_temporary"
            if online and proposed_session is not None and keep_context and not lifetime.reason():
                with self._session_guard:
                    if self._active_turns.get(key) is lifetime and not lifetime.reason():
                        self.sessions[trace["session_id"]] = proposed_session
            trace.update(status=reply["status"], code=reply["code"], elapsed_ms=_ms(started), utc=datetime.now(timezone.utc).isoformat())
            if reply.get("table") is not None:
                trace["returned_rows"] = len(reply["table"]["rows"])
            with self._audit_guard, self.audit_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(trace, ensure_ascii=False) + "\n")
            if reply["code"] == "done":
                parts = reply.get("queries", (reply,))
                reply["executed_sql"] = [part["sql"] for part in parts if part["code"] == "done" and part.get("sql")]
                reply["executed_sql"] += [attempt["sql"] for attempt in trace["sql_attempts"]
                                          if attempt["stage"] == "query_total"]
            reply["elapsed_ms"] = trace["elapsed_ms"]
            return reply
        finally:
            if installation_token is not None:
                self._turn_installation.reset(installation_token)
            if online:
                with self._session_guard:
                    if self._active_turns.get(key) is lifetime:
                        del self._active_turns[key]
            else:
                self.lock.release()

    def _open_turn(self, principal, session_id, choice, trace, selection):
        # Only include a reviewed installation whose full active projection
        # is covered by this grant. Avoid exposing metadata of other scopes.
        self._permit(principal, tuple(self.installation.sources))
        if not self.installation.sources:
            raise StopTurn("unavailable")
        try:
            model = self.select_model(selection) if self.select_model is not None else self.model
        except (ModelServiceError, PermissionError):
            raise StopTurn("model_selection") from None
        owner = (principal.organization_id, principal.user_id, principal.auth_source)
        now = monotonic()
        with self._session_guard:
            self.sessions = {key: value for key, value in self.sessions.items() if now - value.touched < 1800}
            if session_id:
                session = self.sessions.get(session_id)
                if not session or session.owner != owner:
                    raise StopTurn("session")
            elif choice:
                raise StopTurn("session")
            else:
                if len(self.sessions) >= 128:
                    oldest = min(self.sessions, key=lambda key: self.sessions[key].touched)
                    del self.sessions[oldest]
                session_id = str(uuid4())
                session = Session(owner, now)
                if not getattr(self, "model_first", False):
                    self.sessions[session_id] = session
            if getattr(self, "model_first", False):
                session = deepcopy(session)
                trace["_session"] = session
        session.touched = now
        trace["session_id"] = session_id
        return model, session

    def _turn(self, principal, question, session_id, choice, trace, selection, *, history=(), is_current=None):
        model, session = self._open_turn(principal, session_id, choice, trace, selection)
        session_id = trace["session_id"]
        named_reply = self._named_turn(model, principal, question, choice, session, trace)
        if named_reply is not None:
            return named_reply
        chosen = None
        if choice:
            chosen = session.pending.get(choice)
            if not chosen:
                raise StopTurn("company_context")
            question, plan = session.question, session.plan
            session.pending, session.question, session.plan = {}, "", {}
            session.options = ()
        else:
            pending = session.question
            pending_plan = session.plan
            name = reply_name(question, session.options) if pending else None
            session.pending, session.question, session.plan = {}, "", {}
            session.options = ()
            if name:
                original_name = pending_plan.get("company_name")
                question = replace_company(pending, name, original_name)
            self._check_question(question)
            try:
                if name and pending_plan.get("scope") in ("named", "current"):
                    plan = {**pending_plan, "scope": "named", "company_name": name}
                else:
                    plan = self._plan(model, question, session.current_id, trace)
            except StopTurn as exc:
                if exc.code in REASONS:
                    session.question = question
                raise
        try:
            return self._complete_turn(model, principal, question, plan, session, chosen, trace)
        except (StopTurn, ReadError) as exc:
            if exc.code in REASONS:
                session.question, session.plan = question, plan
            raise

    def _check_question(self, question):
        if policy_reason(question):
            raise StopTurn("policy")
        if missing_reference(question, self.installation.sources, self.installation.relationships):
            raise StopTurn("reference_scope_unavailable")
        if (not self.installation.company_phones_enabled
                and re.search(r"\bشماره(?:\s*ها(?:ی)?)?\s+کامل\s+شرکت\b", normalize_text(question))):
            raise StopTurn("phone_contract")

    def _named_turn(self, model, principal, question, choice, session, trace):
        return None

    def _complete_turn(self, model, principal, question, plan, session, chosen, trace):
        session_id = trace["session_id"]
        if plan["scope"] == "named" and not chosen:
            session.current_id = None
        company, company_name, candidates = self._account(session, principal, plan, trace["request_id"], trace, chosen=chosen)
        if candidates is not None:
            session.pending = {str(uuid4()): account_id for account_id, _ in candidates}
            session.options = tuple(label for _, label in candidates)
            session.question, session.plan = question, plan
            return self._reply(trace, "company_choose", session_id, choices=[
                {"id": token, "label": candidate[1]} for token, candidate in zip(session.pending, candidates)])
        query, result = self._generate_and_read(model, principal, question, plan, company, trace)
        self._remember_result(session, plan, query, result)
        session.current_id = company
        count = len(result.rows)
        if not count:
            answer = "پرس‌وجوی اجراشده ردیفی برنگرداند."
        elif result.capped or count == MAX_ROWS:
            answer = "جدول به سقف ۲۰۰ ردیف نمایش رسیده است. ممکن است ردیف‌های دیگری وجود داشته باشد."
        else:
            answer = f"پرس‌وجو {count} ردیف برگرداند. مقادیر محاسبه‌شده در جدول آمده‌اند."
        if company_name:
            answer = f"برای {company_name}: {answer}"
        return self._reply(trace, "done", session_id, table={"columns": result.columns, "rows": result.rows},
                           sql=query.sql, answer=answer)

    def _remember_result(self, session, plan, query, result):
        pass

    def _reply(self, trace, code, session_id, **fields):
        state = "done" if code == "done" else "clarification" if code in CLARIFICATIONS else "error"
        return {"request_id": trace["request_id"], "session_id": session_id, "status": state,
                "code": code, "answer": MESSAGES.get(code, ""), "environment": self.installation.environment,
                **{key: trace[key] for key in ("executed_model", "executed_provider") if trace.get(key)}, **fields}


def _record_sql(trace, stage, query):
    trace["sql_attempts"].append({
        "stage": stage, "sql": query.sql,
        "parameters": [{"name": name, "type": type(value).__name__}
                       for name, value in zip(query.names, query.params)],
    })


def _ms(start):
    return round((perf_counter() - start) * 1000, 2)
