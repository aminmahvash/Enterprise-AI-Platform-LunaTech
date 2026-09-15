"""Filter-coverage validator for the deterministic count/list routes.

A deterministic single-table tool must never silently drop a condition the
user asked for (that would answer a *simplified* question with a confident
wrong number). This module counts condition signals in the question and
compares them with what the planned SQL actually applies:

    extracted > applied  -> NOT ok (a condition would be lost -> CLARIFY)
    extracted <= applied -> ok (fail-open on counting, fail-closed on exec)

All term lists are REUSED from the existing modules (never duplicated here):

- entity extraction: ``IncidentSqlService.extract_entity_candidate``
- status words: opportunity/lead phrases (via ``chat_service``, lazy import
  to avoid a circular import) matched with ``question_router._contains_word``
- date/time ranges: ``timefilter.text_range`` (+ router relative-date regex)
- semantic-filter terms: ``question_router._SEMANTIC_FILTER_TERMS``

Only HIGH-CONFIDENCE signals are counted: when the extractor is unsure
whether a token is a condition, it is NOT counted (fail-open on counting).
"""

from __future__ import annotations

import logging

from app.services import timefilter
from app.services.incident_sql import (
    _DATE_MONTH_RE,
    IncidentSqlService,
    is_plausible_entity_name,
)
from app.services.question_router import (
    _contains_word,
    _norm,
    _RELATIVE_DATE_RE,
    _SEMANTIC_FILTER_TERMS,
)

logger = logging.getLogger(__name__)


def _opportunity_lead_status_present(question_norm: str) -> bool:
    """True when a known opportunity/lead status word is present.

    The phrase lists live in ``chat_service`` (table-aware slot-fill path);
    they are imported lazily because ``chat_service`` imports this module
    for the handler wiring (a top-level import would be circular).
    """
    from app.services import chat_service as _chat_service

    phrases = (
        *_chat_service._OPPORTUNITY_STATUS_PHRASES,
        *_chat_service._LEAD_STATUS_PHRASES,
    )
    return any(_contains_word(question_norm, phrase) for phrase in phrases)


def count_question_conditions(question: str) -> int:
    """Count HIGH-CONFIDENCE condition signals in the question (0-4)."""
    q = _norm(question or "")
    if not q:
        return 0
    count = 0

    # +1 if an entity/company/person name is extracted (high-confidence only;
    # a date-word candidate is a time condition, counted by the date signal).
    if _high_confidence_name(question or ""):
        count += 1

    # +1 if a known opportunity/lead status word is present (whole-token, so
    # «باز» never matches inside «بازنده»).
    if _opportunity_lead_status_present(q):
        count += 1

    # +1 if a date/time range is present.
    try:
        if timefilter.text_range(question or "").start is not None:
            count += 1
        elif _RELATIVE_DATE_RE.search(q):
            count += 1
    except Exception:  # noqa: BLE001 - fail-open on counting
        pass

    # +1 if a semantic-filter term is present (بی جواب/یادداشت/فسخ...).
    if any(term in q for term in _SEMANTIC_FILTER_TERMS):
        count += 1

    return count


def _high_confidence_name(question: str) -> str:
    """Pure-extract entity name, or ``""`` when the extractor is unsure."""
    extracted = IncidentSqlService.extract_entity_candidate(question or "")
    if extracted is None or not extracted[1]:
        return ""
    name = str(extracted[1]).strip()
    if not name or not is_plausible_entity_name(name):
        return ""
    if _DATE_MONTH_RE.search(name):
        return ""
    return name


def planned_name(question: str, name_param: str | None) -> str:
    """The name filter the handler will apply: explicit param wins, else the
    high-confidence pure extract (mirrors the resolve_entity fallback without
    touching the DB, so the guard runs BEFORE any SQL executes)."""
    if name_param and str(name_param).strip():
        return str(name_param).strip()
    return _high_confidence_name(question)


def count_applied_conditions(
    *,
    name_param: str | None,
    statuses: list[int] | None,
    effective_range=None,
    semantic_filter_applied: bool = False,
) -> int:
    """Count what the planned SQL actually applies (0-4)."""
    count = 0
    if name_param and str(name_param).strip():
        count += 1
    if statuses:
        count += 1
    try:
        if effective_range is not None and getattr(effective_range, "start", None) is not None:
            count += 1
    except Exception:  # noqa: BLE001 - fail-open on counting
        pass
    if semantic_filter_applied:
        count += 1
    return count


def coverage_ok(extracted: int, applied: int) -> bool:
    """Fail-open on counting, fail-closed on execution."""
    ok = not (extracted > applied)
    logger.info(
        "[FILTER_COVERAGE] extracted=%d applied=%d ok=%s",
        extracted,
        applied,
        ok,
    )
    return ok
