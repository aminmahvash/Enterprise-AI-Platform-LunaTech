"""SQL-Agent: multi-intent Text-to-SQL with a bounded error-repair loop.

Prompt contract (see prompts.py -- the approved spec):
    1. Persian question + session_id in.
    2. LLM call #1 -> exactly one JSON object:
         {"intent":"DATA|DOCS|CHAT","answer_type":"count|list|single_record|
          single_value|general","answer_fields":[...],"sql":[<=3],"clarify":null}
       Runtime context injected into the system prompt: TODAY_GREGORIAN,
       TODAY_JALALI and HISTORY (previous turn's intent/entities, per session).
    3. intent=CHAT/DOCS or empty sql -> no SQL is executed at all; the meta
       carries the detected intent so the chat layer can route to normal chat
       or the docs handler.
    4. intent=DATA -> every query of the array is validated (fail-closed) and
       executed (bounded, read-only); the answers of ALL result sets are
       formatted in code (formatter.format_results) -- never by an LLM.
    5. Execution error -> exactly one repair LLM call with the previous SQL
       + error -> a new validated array -> one more execution round.
    6. clarify -> returned to the caller (also used by rule R12 for
       out-of-schema data: "این داده در CRM موجود نیست").

Hard ceilings enforced everywhere below:
    - per-request "correction slot" (reset for every question), spent on
      exactly ONE corrective LLM call: a JSON regeneration retry OR a repair
      after an execution error -- never both;
    - at most 2 LLM calls per question (generation + at most one correction);
    - at most 3 queries per generation (prompt contract) and at most 2
      execution rounds (initial + one repair); a rejected (malicious) batch
      never executes at all;
    - no loop: every branch below returns, nothing re-enters step 2.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.core.config import Settings, get_settings
from app.services.gates import (
    ProviderBusy,
    ProviderCancelled,
    ProviderWaitTimeout,
    provider_call,
)


def _is_cancelled(cancel_event) -> bool:
    try:
        return bool(cancel_event is not None and cancel_event.is_set())
    except Exception:  # noqa: BLE001 - foreign event objects must not break staging
        return False
from app.services.hybrid_router import HybridRouter, TaskCategory
from app.sql_agent import prompts
from app.sql_agent.executor import ExecutionResult, SqlExecutor
from app.sql_agent.formatter import format_results
from app.sql_agent.log import SqlAgentRunLog, write_run_log
from app.sql_agent.validator import SqlValidationError, validate_and_bound

logger = logging.getLogger(__name__)

_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)

_FAILURE_MESSAGE = (
    "متأسفانه این سؤال با پرس‌وجوی امن قابل پاسخ‌گویی نبود. لطفاً سؤال را "
    "واضح‌تر یا با جزئیات بیشتر مطرح کنید."
)

# Per the prompt contract: "sql": ["حداکثر ۳ کوئری ..."].
MAX_QUERIES = 3


@dataclass
class SqlAgentResult:
    answer: str
    clarify: str | None
    meta: dict[str, Any]


def _extract_json(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    # Try direct parse first (Ollama format=json returns a bare JSON object).
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = _JSON_RE.search(text)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def _gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Standard Gregorian -> Jalali conversion (jdf algorithm; only used for the prompt).

    Anchors from the approved spec: 2026-09-02 -> 1405/06/11, 2026-08-23 -> 1405/06/01.
    """
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy = 979
        gy -= 1600
    else:
        jy = 0
        gy -= 621
    gy2 = (gm > 2) and (gy + 1) or gy
    days = (365 * gy) + ((gy2 + 3) // 4) - ((gy2 + 99) // 100) + ((gy2 + 399) // 400) - 80 + gd + g_d_m[gm - 1]
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + (days // 31), 1 + (days % 31)
    else:
        jm, jd = 7 + ((days - 186) // 30), 1 + ((days - 186) % 30)
    return jy, jm, jd


def _today_context() -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    today_g = now.date().isoformat()
    jy, jm, jd = _gregorian_to_jalali(now.year, now.month, now.day)
    return today_g, f"{jy}/{jm:02d}/{jd:02d}"


class SqlAgent:
    """Orchestrates the generate -> validate -> execute -> repair pipeline."""

    def __init__(
        self,
        settings: Settings | None = None,
        router: HybridRouter | None = None,
        executor: SqlExecutor | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._router = router or HybridRouter(self._settings)
        self._executor = executor or SqlExecutor(self._settings)
        # session_id -> "نیت: ... | سؤال قبل: ..." (in-memory; resets on restart)
        self._history: dict[str, str] = {}

    def _provider(self, provider_mode: str, question: str):
        mode = provider_mode or self._settings.sql_agent_provider_mode
        return self._router.get_selected_provider(mode, TaskCategory.DEFAULT, question=question, file_count=0)

    # ------------------------------------------------------------ LLM calls
    def _history_text(self, session_id: str, history: list[dict[str, str]] | None) -> str:
        """Content for the prompt's HISTORY placeholder.

        An explicit client conversation transcript (oldest first) wins; the
        agent's internal one-line memory of the previous DATA answer is the
        fallback. Either way, a follow-up like «توضیح بده» reaches the model
        with the previous turn instead of an empty context.
        """
        if history:
            turns: list[str] = []
            for m in history[-4:]:
                if not isinstance(m, dict):
                    continue
                role = "کاربر" if (str(m.get("role") or "user")) == "user" else "دستیار"
                text = " ".join(str(m.get("content") or "").split())
                if text:
                    turns.append(f"{role}: {text[:300]}")
            if turns:
                return " | ".join(turns)
        return self._history.get(session_id or "", "ندارد")

    def _call_generate(
        self,
        provider,
        question: str,
        session_id: str,
        run_log: SqlAgentRunLog,
        history: list[dict[str, str]] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        cancel_event=None,
    ) -> dict[str, Any] | None:
        today_g, today_j = _today_context()
        history_text = self._history_text(session_id, history)
        system = prompts.build_system_prompt(today_g, today_j, history_text)
        if start_date and end_date:
            system += (
                "\nMANDATORY_EFFECTIVE_RANGE: every SQL query against incident MUST include "
                f"CreatedOn >= '{start_date}' AND CreatedOn < '{end_date}'. "
                "Apply this predicate inside every query/subquery; do not omit it."
            )
        started = time.perf_counter()
        logger.info(
            "[SQL_AGENT] generation_started request_id=%s stage=generate provider=%s model=%s",
            run_log.request_id or "-", getattr(provider, "name", "-") or "-",
            getattr(provider, "model", "") or "-",
        )
        if _is_cancelled(cancel_event):
            logger.info(
                "[SQL_AGENT] cancel_requested request_id=%s stage=generate outcome=cancelled",
                run_log.request_id or "-",
            )
            raise ProviderCancelled()
        try:
            with provider_call("sql-agent-generate", cancel_event=cancel_event):
                resp = provider.generate(
                    question,
                    system=system,
                    max_tokens=self._settings.sql_agent_sql_max_tokens,
                    json_mode=True,
                )
        except (ProviderBusy, ProviderWaitTimeout, ProviderCancelled):
            raise
        except Exception as exc:  # noqa: BLE001
            # Safe log: request/stage/outcome/type/timing only. Never the
            # question, prompt, SQL text or raw model content.
            logger.error(
                "[SQL_AGENT] stage_failed request_id=%s stage=generate outcome=generation_failed "
                "exc_type=%s elapsed_ms=%d",
                run_log.request_id or "-", type(exc).__name__,
                int((time.perf_counter() - started) * 1000),
            )
            run_log.add_llm_call()
            return None
        parsed = _extract_json(resp.content or "")
        logger.info(
            "[SQL_AGENT] generation_completed request_id=%s stage=generate outcome=%s "
            "elapsed_ms=%d raw_chars=%d",
            run_log.request_id or "-",
            "parsed" if parsed is not None else "unparsable",
            int((time.perf_counter() - started) * 1000),
            len(resp.content or ""),
        )
        run_log.add_llm_call(resp.usage)
        if parsed is None:
            # Shape only: raw model text never reaches logs.
            logger.warning(
                "[SQL_AGENT] generation_unparsable request_id=%s stage=generate outcome=parse_failure raw_chars=%d",
                run_log.request_id or "-", len(resp.content or ""),
            )
        return parsed

    def _call_repair(self, provider, sql_text: str, error: str, run_log: SqlAgentRunLog,
                     cancel_event=None) -> dict[str, Any] | None:
        prompt = prompts.build_repair_prompt(sql_text, error)
        started = time.perf_counter()
        if _is_cancelled(cancel_event):
            logger.info(
                "[SQL_AGENT] cancel_requested request_id=%s stage=repair outcome=cancelled",
                run_log.request_id or "-",
            )
            raise ProviderCancelled()
        try:
            with provider_call("sql-agent-repair", cancel_event=cancel_event):
                resp = provider.generate(
                    prompt,
                    system=None,
                    max_tokens=self._settings.sql_agent_repair_max_tokens,
                    json_mode=True,
                )
        except (ProviderBusy, ProviderWaitTimeout, ProviderCancelled):
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "[SQL_AGENT] stage_failed request_id=%s stage=repair outcome=generation_failed "
                "exc_type=%s elapsed_ms=%d",
                run_log.request_id or "-", type(exc).__name__,
                int((time.perf_counter() - started) * 1000),
            )
            run_log.add_llm_call()
            return None
        run_log.add_llm_call(resp.usage)
        parsed = _extract_json(resp.content or "")
        if parsed is None:
            logger.warning(
                "[SQL_AGENT] generation_unparsable request_id=%s stage=repair outcome=parse_failure raw_chars=%d",
                run_log.request_id or "-", len(resp.content or ""),
            )
        return parsed

    # ------------------------------------------------------------ validation
    @staticmethod
    def _extract_queries(parsed: Any) -> list[str]:
        if not isinstance(parsed, dict):
            return []
        raw = parsed.get("sql") or []
        if isinstance(raw, str):
            raw = [raw]
        if not isinstance(raw, list):
            return []
        queries = [str(s).strip() for s in raw if s and str(s).strip()]
        return queries[:MAX_QUERIES]

    @staticmethod
    def _extract_entity_name(question: str) -> str | None:
        """Best-effort entity name to label a scalar answer (candidate only).

        The full resolved name is not available here; the deterministic paths
        label with the resolved full name via their own formatters.
        """
        try:
            from app.services.incident_sql import IncidentSqlService

            extracted = IncidentSqlService.extract_entity_candidate(question or "")
            if extracted and extracted[1]:
                return extracted[1]
        except Exception:  # noqa: BLE001
            return None
        return None

    def _validate_batch(self, queries: list[str], run_log: SqlAgentRunLog) -> list[str] | None:
        """Fail-closed: the WHOLE batch is rejected if any query is unsafe.

        A rejected (malicious/structural) batch never reaches the executor.
        Returns the bounded SQL list, or ``None`` when rejected.
        """
        bounded: list[str] = []
        for query in queries:
            try:
                bounded.append(validate_and_bound(
                    query,
                    max_rows=self._settings.sql_agent_max_rows,
                    max_length=self._settings.sql_agent_max_sql_length,
                ))
            except SqlValidationError as exc:
                run_log.add_attempt(sql=query, ok=False, error=str(exc), rows=0, latency_ms=0)
                # Phase 3: ordinary logs carry no raw question/SQL (identifiers
                # and literals must not reach backend.log). Shape metadata only;
                # the full record stays in the structured JSONL run log.
                logger.warning(
                    "[SQL_AGENT] validator_rejected request_id=%s qlen=%d sql_len=%d",
                    run_log.request_id or "-",
                    len(run_log.question or ""),
                    len(query or ""),
                )
                return None
        return bounded

    @staticmethod
    def _bind_effective_range(sql: str, start_date: str | None, end_date: str | None) -> tuple[str, list[str]]:
        """Replace only the authoritative generated date literals with ODBC params."""
        if not start_date or not end_date:
            return sql, []
        created = r"(?:(?:\[[^\]]+\]|[A-Za-z_]\w*)\.)?\[?CreatedOn\]?"
        pattern = re.compile(
            rf"(?i)({created}\s*(?:>=|<)\s*)N?'\s*({re.escape(start_date)}|{re.escape(end_date)})\s*'"
        )
        params: list[str] = []
        seen: set[str] = set()

        def replace(match):
            value = match.group(2)
            seen.add(value)
            params.append(value)
            return match.group(1) + "?"

        bound = pattern.sub(replace, sql)
        if seen != {start_date, end_date}:
            raise SqlValidationError("فیلتر بازه مؤثر باید به‌صورت کامل در SQL incident باشد.")
        return bound, params

    def _execute_batch(self, bounded_sql: list[str], run_log: SqlAgentRunLog, start_date=None, end_date=None,
                       cancel_event=None) -> list[ExecutionResult]:
        if _is_cancelled(cancel_event):
            logger.info(
                "[SQL_AGENT] cancel_requested request_id=%s stage=execute outcome=cancelled",
                run_log.request_id or "-",
            )
            raise ProviderCancelled()
        executable = [self._bind_effective_range(sql, start_date, end_date) for sql in bounded_sql]
        # Keep compatibility with existing executor implementations/test fakes
        # when no range parameters are needed.
        results = [self._executor.execute(sql, params) if params else self._executor.execute(sql) for sql, params in executable]
        for sql, result in zip(bounded_sql, results):
            run_log.add_attempt(sql=sql, ok=result.ok, error=result.error, rows=len(result.rows), latency_ms=result.elapsed_ms)
        return results

    # -------------------------------------------------------------- pipeline
    def answer(
        self,
        question: str,
        session_id: str = "",
        provider_mode: str = "auto",
        request_id: str = "",
        history: list[dict[str, str]] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        cancel_event=None,
    ) -> dict[str, Any]:
        """Run the full bounded pipeline for one free-form question.

        ``history`` is the recent conversation (oldest first, user/assistant
        dicts) forwarded from the chat layer so follow-up questions are
        interpreted against the previous turn, not as a brand-new request.

        ``cancel_event`` (optional threading.Event, shared with the HTTP/SSE
        layer): checked before every stage (generate/retry/validate/execute/
        repair). After cancellation no new provider or SQL work starts; the
        result carries ``status="cancelled"`` (never the secure-query
        failure message) so callers can skip fallbacks and history writes.

        Returns ``{"answer": str, "clarify": Optional[str], "meta": {...}}``.
        Capacity/cancellation paths raise nothing but are NEVER mapped to
        the secure-query failure message: busy/wait-timeout/cancelled each
        carry their own status and user text.
        """
        rid = request_id or ""
        run_log = SqlAgentRunLog(question=question, session_id=session_id, request_id=rid)

        if _is_cancelled(cancel_event):
            logger.info(
                "[SQL_AGENT] cancel_requested request_id=%s stage=entry outcome=cancelled",
                rid or "-",
            )
            record = run_log.finish(answer="", status="cancelled")
            write_run_log(record, self._settings)
            return self._result("", None, rid, status="cancelled")

        if not self._settings.sql_agent_enabled:
            record = run_log.finish(answer=_FAILURE_MESSAGE, status="disabled")
            write_run_log(record, self._settings)
            return {"answer": _FAILURE_MESSAGE, "clarify": None, "meta": {"source_type": "sql_agent", "enabled": False}}

        provider = self._provider(provider_mode, question)

        # ---- LLM call #1 ----------------------------------------------------------------
        # The per-request "correction slot" (reset for every question) covers
        # exactly ONE corrective LLM call, with this priority:
        #   a) unparsable JSON here  -> the slot is spent on one regeneration retry;
        #   b) valid JSON, execution error -> the slot is spent on one repair call;
        # If the slot is already spent and the error persists, no third call is
        # made -- the user gets the clean Persian failure message. Final ceiling:
        # 2 LLM calls total; at most 2 execution rounds of <=3 queries each.
        # Cancellation or capacity errors never consume the correction slot
        # and never fall through to a second call: they return immediately.
        try:
            parsed = self._call_generate(provider, question, session_id, run_log, history=history, start_date=start_date, end_date=end_date, cancel_event=cancel_event)
        except ProviderCancelled:
            record = run_log.finish(answer="", status="cancelled")
            write_run_log(record, self._settings)
            return self._result("", None, rid, status="cancelled")
        except ProviderBusy:
            record = run_log.finish(answer="", status="provider_busy")
            write_run_log(record, self._settings)
            return self._result(ProviderBusy.message, None, rid, status="provider_busy")
        except ProviderWaitTimeout:
            record = run_log.finish(answer="", status="provider_wait_timeout")
            write_run_log(record, self._settings)
            return self._result(ProviderWaitTimeout.message, None, rid, status="provider_wait_timeout")
        correction_used = False
        if parsed is None:
            if _is_cancelled(cancel_event):
                record = run_log.finish(answer="", status="cancelled")
                write_run_log(record, self._settings)
                return self._result("", None, rid, status="cancelled")
            correction_used = True
            logger.info("[SQL_AGENT] malformed JSON on generation; spending correction slot on retry request_id=%s", rid or "-")
            try:
                parsed = self._call_generate(provider, question, session_id, run_log, history=history, start_date=start_date, end_date=end_date, cancel_event=cancel_event)
            except ProviderCancelled:
                record = run_log.finish(answer="", status="cancelled")
                write_run_log(record, self._settings)
                return self._result("", None, rid, status="cancelled")
            except ProviderBusy:
                record = run_log.finish(answer="", status="provider_busy")
                write_run_log(record, self._settings)
                return self._result(ProviderBusy.message, None, rid, status="provider_busy")
            except ProviderWaitTimeout:
                record = run_log.finish(answer="", status="provider_wait_timeout")
                write_run_log(record, self._settings)
                return self._result(ProviderWaitTimeout.message, None, rid, status="provider_wait_timeout")
        if parsed is None or not isinstance(parsed, dict):
            answer = _FAILURE_MESSAGE
            record = run_log.finish(answer=answer, status="generation_failed")
            write_run_log(record, self._settings)
            return self._result(answer, None, rid, status="generation_failed")

        clarify = str(parsed.get("clarify") or "").strip()
        if clarify:
            record = run_log.finish(answer="", clarify=clarify, status="clarify")
            write_run_log(record, self._settings)
            return self._result("", clarify, rid, status="clarify")

        intent = str(parsed.get("intent") or "DATA").strip().upper()
        answer_type = str(parsed.get("answer_type") or "general").strip().lower()
        queries = self._extract_queries(parsed)

        # ---- CHAT / DOCS (or no SQL): never execute anything ----------------------------
        if intent in ("CHAT", "DOCS") or not queries:
            if intent == "DATA" and not queries:
                # A DATA question with no SQL and no clarify cannot be answered.
                answer = _FAILURE_MESSAGE
                record = run_log.finish(answer=answer, status="empty_sql")
                write_run_log(record, self._settings)
                return self._result(answer, None, rid, status="empty_sql", intent=intent, answer_type=answer_type)
            record = run_log.finish(answer="", status=f"routed_{intent.lower()}")
            write_run_log(record, self._settings)
            self._remember(session_id, intent, answer_type, question)
            return self._result("", None, rid, status=f"routed_{intent.lower()}", intent=intent, answer_type=answer_type)

        # ---- validate + execute (round 1) -----------------------------------------------
        # Cancellation is checked before validation/execution so a Stop or
        # disconnect never starts new SQL work.
        if _is_cancelled(cancel_event):
            logger.info(
                "[SQL_AGENT] cancel_requested request_id=%s stage=validate outcome=cancelled",
                rid or "-",
            )
            record = run_log.finish(answer="", status="cancelled")
            write_run_log(record, self._settings)
            return self._result("", None, rid, status="cancelled", intent=intent, answer_type=answer_type)
        bounded_sql = self._validate_batch(queries, run_log)
        if bounded_sql is None:
            answer = _FAILURE_MESSAGE
            record = run_log.finish(answer=answer, status="validation_rejected")
            write_run_log(record, self._settings)
            return self._result(answer, None, rid, status="validation_rejected", intent=intent, answer_type=answer_type)

        try:
            results = self._execute_batch(bounded_sql, run_log, start_date, end_date, cancel_event=cancel_event)
        except ProviderCancelled:
            record = run_log.finish(answer="", status="cancelled")
            write_run_log(record, self._settings)
            return self._result("", None, rid, status="cancelled", intent=intent, answer_type=answer_type, generated_sqls=bounded_sql)

        # ---- execution error -> repair only if the correction slot is free ----
        if any(not r.ok for r in results):
            if correction_used:
                # Slot was spent on the JSON retry: no third LLM call.
                answer = _FAILURE_MESSAGE
                record = run_log.finish(answer=answer, status="execution_failed")
                write_run_log(record, self._settings)
                return self._result(answer, None, rid, status="execution_failed", intent=intent, answer_type=answer_type, generated_sqls=bounded_sql)
            if _is_cancelled(cancel_event):
                record = run_log.finish(answer="", status="cancelled")
                write_run_log(record, self._settings)
                return self._result("", None, rid, status="cancelled", intent=intent, answer_type=answer_type, generated_sqls=bounded_sql)
            failed = next(r for r in results if not r.ok)
            try:
                answer, results, bounded_sql, status = self._repair_round(
                    provider, bounded_sql, failed, run_log, rid, intent, answer_type,
                    start_date, end_date, cancel_event=cancel_event,
                )
            except ProviderCancelled:
                record = run_log.finish(answer="", status="cancelled")
                write_run_log(record, self._settings)
                return self._result("", None, rid, status="cancelled", intent=intent, answer_type=answer_type, generated_sqls=bounded_sql)
            except ProviderBusy:
                record = run_log.finish(answer="", status="provider_busy")
                write_run_log(record, self._settings)
                return self._result(ProviderBusy.message, None, rid, status="provider_busy", intent=intent, answer_type=answer_type, generated_sqls=bounded_sql)
            except ProviderWaitTimeout:
                record = run_log.finish(answer="", status="provider_wait_timeout")
                write_run_log(record, self._settings)
                return self._result(ProviderWaitTimeout.message, None, rid, status="provider_wait_timeout", intent=intent, answer_type=answer_type, generated_sqls=bounded_sql)
            if status:
                return self._result(answer, None, rid, status=status, intent=intent, answer_type=answer_type, generated_sqls=bounded_sql)

        # ---- success: format ALL result sets in code (never an LLM) ---------------------
        entity = self._extract_entity_name(question)
        answer = format_results(
            answer_type,
            [{"columns": r.columns, "rows": r.rows, "truncated": r.truncated} for r in results],
            entity=entity,
        )
        row_count = sum(len(r.rows) for r in results)
        truncated = any(r.truncated for r in results)
        record = run_log.finish(answer=answer, status="done")
        write_run_log(record, self._settings)
        self._remember(session_id, intent, answer_type, question)
        return self._result(
            answer, None, rid, status="done", intent=intent, answer_type=answer_type,
            generated_sqls=bounded_sql, row_count=row_count, truncated=truncated,
        )

    def _repair_round(
        self,
        provider,
        previous_sql: list[str],
        failed_result: ExecutionResult,
        run_log: SqlAgentRunLog,
        rid: str,
        intent: str,
        answer_type: str,
        start_date: str | None = None,
        end_date: str | None = None,
        cancel_event=None,
    ) -> tuple[str, list[ExecutionResult], list[str], str]:
        """Exactly one repair round: LLM call #2 + one more execution round.

        Capacity/cancellation errors propagate (never swallowed into
        execution_failed) so the caller maps them to distinct outcomes.
        """
        repair_error = failed_result.error
        if start_date and end_date:
            repair_error += f"; preserve mandatory CreatedOn range [{start_date}, {end_date})"
        repaired = self._call_repair(provider, "\n".join(previous_sql), repair_error, run_log, cancel_event=cancel_event)
        queries = self._extract_queries(repaired)
        if not queries:
            answer = _FAILURE_MESSAGE
            record = run_log.finish(answer=answer, status="execution_failed")
            write_run_log(record, self._settings)
            return answer, [], previous_sql, "execution_failed"

        bounded_sql = self._validate_batch(queries, run_log)
        if bounded_sql is None:
            answer = _FAILURE_MESSAGE
            record = run_log.finish(answer=answer, status="validation_rejected")
            write_run_log(record, self._settings)
            return answer, [], previous_sql, "validation_rejected"

        results = self._execute_batch(bounded_sql, run_log, start_date, end_date, cancel_event=cancel_event)
        if any(not r.ok for r in results):
            answer = _FAILURE_MESSAGE
            record = run_log.finish(answer=answer, status="execution_failed")
            write_run_log(record, self._settings)
            return answer, [], bounded_sql, "execution_failed"
        return "", results, bounded_sql, ""

    def _remember(self, session_id: str, intent: str, answer_type: str, question: str) -> None:
        if not session_id:
            return
        short_q = " ".join((question or "").split())[:200]
        self._history[session_id] = f"نیت: {intent} ({answer_type}) | سؤال قبل: {short_q}"

    @staticmethod
    def _result(
        answer: str,
        clarify: str | None,
        request_id: str,
        status: str,
        intent: str = "",
        answer_type: str = "",
        generated_sqls: list[str] | None = None,
        row_count: int = 0,
        truncated: bool = False,
    ) -> dict[str, Any]:
        sqls = generated_sqls or []
        return {
            "answer": answer,
            "clarify": clarify,
            "meta": {
                "source_type": "sql_agent",
                "request_id": request_id,
                "status": status,
                "intent": intent,
                "answer_type": answer_type,
                "generated_sql": " || ".join(sqls),
                "generated_sqls": sqls,
                "row_count": row_count,
                "truncated": truncated,
                "query_executed": bool(sqls),
            },
        }
