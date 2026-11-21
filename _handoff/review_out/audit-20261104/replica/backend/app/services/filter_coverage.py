"""Filter-coverage validator for the deterministic count/list routes (P2.2).

A deterministic single-table tool must never silently drop a condition the
user asked for (that would answer a *simplified* question with a confident
wrong number). Conditions are compared per DIMENSION as sets of VALUES --
not as bare counts, which could hide a swapped dimension (question carries
status+entity, plan applies date+entity: both "2", yet the status is lost):

    missing = {dim: extracted_values - applied_values}
    missing non-empty -> NOT ok (a condition would be lost -> CLARIFY)

Dimensions: ``entity`` (the name string), ``status`` (namespaced canonicals,
``opp:won`` / ``lead:new``), ``date`` (``start:end`` ISO range, or the
symbolic ``relative`` marker), ``semantic`` (matched unexecutable terms).

Term lists are REUSED from the existing modules (never duplicated here):

- entity extraction: ``IncidentSqlService.extract_entity_candidate``
- status words: ``crm_vocabulary`` (the one shared module -- no lazy
  ``chat_service`` import anymore; vocabulary has no dependencies)
- date/time ranges: ``timefilter.text_range`` (+ router relative-date regex)
- semantic-filter terms: ``question_router._SEMANTIC_FILTER_TERMS``

Only HIGH-CONFIDENCE signals are counted: when the extractor is unsure
whether a token is a condition, it is NOT counted (fail-open on counting).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app.services import crm_vocabulary, timefilter
from app.services.incident_sql import (
    _DATE_MONTH_RE,
    IncidentSqlService,
    is_plausible_entity_name,
)
from app.services.question_router import (
    _norm,
    _RELATIVE_DATE_RE,
    _SEMANTIC_FILTER_TERMS,
)

logger = logging.getLogger(__name__)


@dataclass
class FilterSet:
    """Condition values per dimension (sets of VALUES, not counts)."""

    entity: set[str] = field(default_factory=set)
    status: set[str] = field(default_factory=set)
    date: set[str] = field(default_factory=set)
    semantic: set[str] = field(default_factory=set)

    def as_dict(self) -> dict[str, set[str]]:
        return {
            "entity": set(self.entity),
            "status": set(self.status),
            "date": set(self.date),
            "semantic": set(self.semantic),
        }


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
    # Latest/ordering words are not entity names («3 فرصت آخر» extracts
    # «اخر»; «آخرین تیکت آلفا» may carry «آخرین»). Referential determiners
    # and bare scope markers («همین», «مشتری») are not names either: they
    # resolve against session context, never against the database.
    tokens = name.split()
    while tokens and tokens[0].replace("آ", "ا") in _LATEST_NAME_STOPWORDS:
        tokens.pop(0)
    return " ".join(tokens).replace("آ", "ا")


# Ordering words that must never count as (part of) an entity name.
_LATEST_NAME_STOPWORDS = frozenset({
    "آخر", "اخر", "آخرین", "اخرین", "جدیدترین", "جدید",
    "همین", "این", "آن", "اون", "فعلی", "قبلی",
    "مشتری", "شرکت", "customer",
})

def _question_statuses(question_norm: str, route: str | None = None) -> set[str]:
    """Namespaced canonical statuses in the question (H4/H6).

    The ROUTE is authoritative for the status namespace: OPPORTUNITY_*
    routes read Opportunity vocabulary only, LEAD_* routes Lead vocabulary
    only, so a status word is never accidentally extracted with foreign
    semantics (e.g. a Lead follow-up fragment carrying no سرنخ token still
    resolves its Lead status). The shared greedy-overlap resolver
    (:func:`crm_vocabulary.resolve_statuses`) is the same logic the router
    uses: overlapping spellings of one intent collapse to the precedence
    winner, disjoint intents are all kept.
    With ``route=None`` (low-level utility calls) both namespaces are
    scanned explicitly -- a documented superset that may over-extract
    (fail-closed toward clarification), never under-extract.
    """
    route_name = str(route or "")
    namespaces: list[tuple[str, dict[str, str], tuple[str, ...]]]
    if route_name.startswith("OPPORTUNITY_"):
        namespaces = [("opp", crm_vocabulary.OPPORTUNITY_STATUS_ALIASES, crm_vocabulary.OPPORTUNITY_PRECEDENCE)]
    elif route_name.startswith("LEAD_"):
        # Full aliases (not the router subset): a variant the router does
        # not map (e.g. «نکردیم») is still a question-side condition no plan
        # covers, so it must surface as missing, never be silently ignored.
        namespaces = [("lead", crm_vocabulary.LEAD_STATUS_ALIASES, crm_vocabulary.LEAD_PRECEDENCE)]
    elif route_name.startswith("INCIDENT_"):
        # Own namespace: dropping an Incident state must fail closed.
        from app.sql_agent.incident_states import requested
        return {'incident:' + key for key in requested(question_norm)}
    else:
        namespaces = [
            ("opp", crm_vocabulary.OPPORTUNITY_STATUS_ALIASES, crm_vocabulary.OPPORTUNITY_PRECEDENCE),
            ("lead", crm_vocabulary.LEAD_STATUS_ALIASES, crm_vocabulary.LEAD_PRECEDENCE),
        ]
    found: set[str] = set()
    for prefix, aliases, precedence in namespaces:
        for _phrase, canon in crm_vocabulary.resolve_statuses(
            question_norm, aliases.items(), precedence
        ):
            found.add(f"{prefix}:{canon}")
    return found


def _question_date(question: str, question_norm: str) -> set[str]:
    """Date values asked for: the concrete ``start:end`` range, or the
    symbolic ``relative`` marker when only a relative phrase is present.

    A date-parser failure is an ``unresolved`` condition (fail-closed toward
    clarification), never silent "no filter".
    """
    try:
        text_range = timefilter.text_range(question or "")
        if text_range is not None and getattr(text_range, "start", None) is not None:
            return {f"{text_range.start_iso}:{text_range.end_iso}"}
    except Exception:  # noqa: BLE001 - parser failure stays visible below
        return {"unresolved"}
    try:
        if _RELATIVE_DATE_RE.search(question_norm or ""):
            return {"relative"}
    except Exception:  # noqa: BLE001 - fail-open on counting
        pass
    return set()


def _question_semantic(question_norm: str) -> set[str]:
    """Unexecutable semantic-filter terms present in the question."""
    return {term for term in _SEMANTIC_FILTER_TERMS if term in (question_norm or "")}


def extract_question_conditions(question: str, *, route: str | None = None) -> FilterSet:
    """High-confidence condition VALUES in the question, per dimension.

    ``route`` is authoritative for the status namespace (H4): pass the
    effective route so a subject-less follow-up on a LEAD_* route still
    resolves its Lead status. With ``route=None`` both CRM namespaces are
    scanned explicitly (documented superset -- see :func:`_question_statuses`).
    """
    question_norm = _norm(question or "")
    if not question_norm:
        return FilterSet()
    entity: set[str] = set()
    # A date-word candidate is a time condition, counted by the date signal.
    name = _high_confidence_name(question or "")
    if name:
        entity = {name}
    return FilterSet(
        entity=entity,
        status=_question_statuses(question_norm, route=route),
        date=_question_date(question or "", question_norm),
        semantic=_question_semantic(question_norm),
    )


def _plan_statuses(
    route: str | None,
    statuses: list[int] | None,
    status_canonicals: list[str] | None = None,
) -> set[str]:
    """Canonical statuses the planned SQL actually filters by (Phase 3V).

    Canonical identity is NEVER reverse-inferred from codes alone: code sets
    overlap (open=[1,2,5] contains onhold's [2]), so the same codes do not
    imply the same intent. When the router propagates explicit
    ``status_canonicals``, both must hold:

    1. the codes are exactly the union for those canonicals
       (``expected_codes_for_applied == actual_plan_codes``), otherwise the
       plan covers NOTHING (fail-closed);
    2. the caller then compares requested ⊆ applied on canonical values.

    Without explicit canonicals (legacy numeric ``وضعیت N`` filters) the
    historical code-subset rule applies unchanged.
    """
    route_name = str(route or "")
    if route_name.startswith("LEAD_"):
        codes_map: dict[str, list[int]] = crm_vocabulary.LEAD_STATUS_CODES
        prefix = "lead"
    elif route_name.startswith("OPPORTUNITY_"):
        codes_map = crm_vocabulary.OPPORTUNITY_STATUS_CODES
        prefix = "opp"
    elif route_name.startswith('INCIDENT_'):
        from app.sql_agent.catalog import get_active_sources
        from app.sql_agent.incident_states import resolve
        intents=set(status_canonicals or [])
        try:expected=resolve(get_active_sources().sources['incident'],intents)
        except Exception:return set()
        if not intents or tuple(sorted(statuses or []))!=expected:return set()
        return {'incident:' + c for c in intents}
    else:
        key = tuple(sorted(int(s) for s in (statuses or [])))
        return {f"codes:{'.'.join(str(s) for s in key)}"} if key else set()
    if status_canonicals:
        canonicals = [str(c) for c in status_canonicals]
        if any(canon not in codes_map for canon in canonicals):
            return set()
        expected: list[int] = []
        for canon in canonicals:
            for code in codes_map[canon]:
                if code not in expected:
                    expected.append(code)
        if sorted(expected) != sorted(int(s) for s in (statuses or [])):
            return set()
        return {f"{prefix}:{canon}" for canon in canonicals}
    if not statuses:
        return set()
    covered = crm_vocabulary.codes_cover_canonicals(
        statuses, codes_map, crm_vocabulary.LEAD_PRECEDENCE if prefix == "lead" else crm_vocabulary.OPPORTUNITY_PRECEDENCE
    )
    return {f"{prefix}:{canon}" for canon in covered}


def _plan_date(effective_range) -> set[str]:
    """Date range the planned SQL actually applies (``start:end``)."""
    try:
        if effective_range is not None and getattr(effective_range, "start", None) is not None:
            return {f"{effective_range.start_iso}:{effective_range.end_iso}"}
    except Exception:  # noqa: BLE001 - fail-open on counting
        pass
    return set()


def conditions_from_query_plan(
    *,
    route: str | None = None,
    name_param: str | None = None,
    statuses: list[int] | None = None,
    status_canonicals: list[str] | None = None,
    effective_range=None,
    semantic_terms_applied: frozenset[str] | None = None,
) -> FilterSet:
    """Condition VALUES the planned SQL actually applies, per dimension.

    Built ONLY from the actual plan values (``name_param`` / ``statuses`` /
    ``status_canonicals`` / ``effective_range``). It NEVER re-derives a name
    from the question text: if the name didn't reach the plan parameters, it
    is NOT applied -- that is exactly the dropped-condition bug this guard
    exists to catch. ``status_canonicals`` is the router's explicit intent;
    when present the codes must match it exactly (see :func:`_plan_statuses`).
    Semantic coverage requires the EXPLICIT applied term list; there is no
    wildcard shortcut (a bare ``True`` never certifies arbitrary terms).
    """
    entity: set[str] = set()
    if name_param and str(name_param).strip():
        entity = {str(name_param).strip().replace("آ", "ا")}
    semantic: set[str] = set(semantic_terms_applied or ())
    return FilterSet(
        entity=entity,
        status=_plan_statuses(route, statuses, status_canonicals),
        date=_plan_date(effective_range),
        semantic=semantic,
    )


def missing_conditions(extracted: FilterSet, applied: FilterSet) -> dict[str, set[str]]:
    """Per-dimension dropped values: ``{dimension: {values}}`` (empty == ok)."""
    missing: dict[str, set[str]] = {}
    for dimension, values in extracted.as_dict().items():
        applied_values = set(getattr(applied, dimension, set()))
        dropped = set(values) - applied_values
        if dropped:
            missing[dimension] = dropped
    if missing:
        # Safe diagnostics only: dimension names, dropped-value counts and a
        # stable rule id. Raw values (customer names, dates, phrases) must
        # never reach logs at any level.
        logger.info(
            "[FILTER_COVERAGE] rule=%s missing_dimensions=%s dropped_counts=%s",
            "filter_coverage_v1",
            sorted(missing),
            {dim: len(values) for dim, values in missing.items()},
        )
    else:
        logger.info("[FILTER_COVERAGE] ok (no missing conditions)")
    return missing


def extra_conditions(
    applied: FilterSet, extracted: FilterSet, *, check_status: bool = True,
) -> dict[str, set[str]]:
    """Plan values with no question-side basis: ``{dimension: {values}}``.

    Catches unexplained additions (e.g. a customer injected by a stale
    template). Entity comparison uses canonical normalization plus the
    approved fuzzy tolerance, so typo resolution with disclosure is not
    flagged; date is exempt (session-default ranges are authorized
    documented defaults, not user filters). Status additions are checked
    only with explicit canonical intent (``check_status``); the legacy
    numeric «وضعیت N» path carries no question-side canonical to compare
    against.
    """
    from app.services.incident_sql import _fuzzy_distance, _normalize_for_match

    extra: dict[str, set[str]] = {}
    extracted_norm = {_normalize_for_match(v) for v in extracted.entity if v}
    unexplained: set[str] = set()
    for raw in applied.entity:
        norm = _normalize_for_match(raw)
        if not norm:
            continue
        if norm in extracted_norm:
            continue
        if any(
            _fuzzy_distance(other, norm) is not None
            for other in extracted_norm if other
        ):
            continue
        unexplained.add(raw)
    if unexplained:
        extra["entity"] = unexplained
    if not check_status:
        return extra
    applied_status = set(applied.status or set())
    extracted_status = set(extracted.status or set())
    added_status = applied_status - extracted_status
    if added_status:
        extra["status"] = added_status
    return extra


def status_codes_match_canonicals(
    route: str | None,
    statuses: list[int] | None,
    status_canonicals: list[str] | None,
) -> bool:
    """True when applied codes agree with the canonical intent (no superset).

    With explicit canonicals the applied codes must equal exactly the mapped
    union (a broader set would silently widen the filter). Without
    canonicals (numeric «وضعیت N» path) every code must at least belong to
    the domain's known code universe.
    """
    route_name = str(route or "")
    if route_name.startswith("OPPORTUNITY_"):
        code_map = crm_vocabulary.OPPORTUNITY_STATUS_CODES
    elif route_name.startswith("LEAD_"):
        code_map = crm_vocabulary.LEAD_STATUS_CODES
    else:
        return True
    applied = {int(s) for s in (statuses or [])}
    if not applied:
        return True
    canonicals = [str(c) for c in (status_canonicals or [])]
    if canonicals:
        expected: set[int] = set()
        for canon in canonicals:
            expected.update(int(c) for c in code_map.get(canon, ()))
        return applied == expected
    universe: set[int] = set()
    for codes in code_map.values():
        universe.update(int(c) for c in codes)
    return applied <= universe
