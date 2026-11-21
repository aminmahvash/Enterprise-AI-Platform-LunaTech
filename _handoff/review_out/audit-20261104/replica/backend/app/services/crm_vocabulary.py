"""Shared CRM vocabulary: the ONE place status words live (P2.1).

Every consumer -- the router's real status mapping, the entity extractor's
leading-qualifier stripping, the slot-fill status phrases, and the
filter-coverage guard -- imports from this file. It has NO dependencies
(only stdlib ``re``), so the old lazy ``chat_service`` import inside
``filter_coverage`` (a circular-import symptom) is gone.

Conventions:
- Keys are matched against ``question_router._norm`` text (ZWNJ folded to a
  space, ي/ك normalized), whole-token only, longest phrase first -- so both
  spellings of a compound (``پیش‌فروش``/``پیش فروش``) are listed and the
  compound always wins over its parts.
- ``*_ALIASES`` map surface phrase -> canonical dimension value.
- ``*_STATUS_CODES`` map canonical -> Dynamics StatusCode filter.
- Subsets that must stay byte-identical to legacy behavior (router-known
  words, slot phrases, extractor strip words) are explicit constants with
  the reason documented -- unifying them further would change live answers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# --------------------------------------------------------------------------
# Word-boundary rule (H3): the single behavioral implementation shared by
# every consumer. A "word character" is a Unicode LETTER -- ``[^\W\d_]``
# (valid on all supported Pythons; ``re.UNICODE`` is the default for str).
# The old ``[\u0600-\u06FF]`` class wrongly contains Persian punctuation
# (؟ ، ء …), so a status next to «؟»/«،» failed to match; it also treated
# ZWNJ as a letter. Digits/underscore keep their historical (non-letter)
# behavior, so Latin matching is unchanged.
# --------------------------------------------------------------------------

_UNICODE_LETTER = r"[^\W\d_]"


def contains_word(text: str, word: str) -> bool:
    """True when ``word`` appears as a whole token, not inside a larger word."""
    return bool(
        re.search(
            rf"(?<!{_UNICODE_LETTER}){re.escape(word)}(?!{_UNICODE_LETTER})",
            text or "",
        )
    )


def any_status_present(question_norm: str, phrases) -> bool:
    """True when any of ``phrases`` is present as a whole token."""
    return any(contains_word(question_norm, phrase) for phrase in phrases)


def resolve_statuses(
    text: str,
    phrase_canons,
    precedence: tuple[str, ...],
) -> list[tuple[str, str]]:
    """Resolve status aliases consistently for router and coverage.

    Resolution rules:

    1. Match aliases only as whole tokens.
    2. Prefer the longest overlapping phrase, so a compound such as
       ``موقتا متوقف`` wins over its inner alias ``متوقف``.
    3. Use canonical precedence only when overlapping matches have the
       same length.
    4. Keep at most one phrase for each canonical status.
    5. Keep disjoint statuses from different canonicals, allowing the
       coverage guard to detect and clarify multi-status questions.

    Returns ``(phrase, canonical)`` pairs ordered by canonical precedence.
    """
    rank = {
        canonical: index
        for index, canonical in enumerate(precedence)
    }

    hits: list[tuple[int, int, str, str]] = []

    for phrase, canonical in phrase_canons:
        if canonical not in rank:
            continue

        pattern = (
            rf"(?<!{_UNICODE_LETTER})"
            rf"{re.escape(phrase)}"
            rf"(?!{_UNICODE_LETTER})"
        )

        for match in re.finditer(pattern, text or ""):
            hits.append(
                (
                    match.start(),
                    match.end(),
                    phrase,
                    canonical,
                )
            )

    # Most-specific phrase wins for overlapping matches.
    #
    # Example:
    #   موقتا متوقف -> onhold
    #          متوقف -> onhold
    #
    # The complete phrase is selected before the inner phrase.
    hits.sort(
        key=lambda item: (
            -(item[1] - item[0]),  # longest phrase first
            rank[item[3]],         # canonical precedence for equal lengths
            item[0],               # earliest occurrence for determinism
            item[2],               # stable lexical tie-breaker
        )
    )

    kept: list[tuple[int, int, str, str]] = []

    for start, end, phrase, canonical in hits:
        overlaps_existing = any(
            start < kept_end and kept_start < end
            for kept_start, kept_end, _, _ in kept
        )
        if overlaps_existing:
            continue

        canonical_already_kept = any(
            canonical == kept_canonical
            for _, _, _, kept_canonical in kept
        )
        if canonical_already_kept:
            continue

        kept.append(
            (
                start,
                end,
                phrase,
                canonical,
            )
        )

    # Public result order follows the historical canonical precedence,
    # regardless of where each phrase appeared in the question.
    kept.sort(
        key=lambda item: (
            rank[item[3]],
            item[0],
        )
    )

    return [
        (phrase, canonical)
        for _, _, phrase, canonical in kept
    ]

# --------------------------------------------------------------------------
# Opportunity (فرصت) statuses.
# Dynamics standard: StateCode 0=Open (StatusCode 1=In Progress, 2=On Hold),
# StateCode 1=Won (StatusCode 3=Won), StateCode 2=Lost (StatusCode 4=Canceled, 5=Out-Sold).
# StatusCode 5 belongs to Lost (Out-Sold) and is strictly excluded from Open.
# --------------------------------------------------------------------------

OPPORTUNITY_STATUS_ALIASES: dict[str, str] = {
    "در جریان": "in_progress",
    "باز": "open",
    "بازها": "open",
    "باز ها": "open",
    "برنده": "won",
    "برنده‌ها": "won",
    "برنده ها": "won",
    "موفق": "won",
    "برده": "won",
    "موقتا متوقف": "onhold",
    "معلق": "onhold",
    "معلق‌ها": "onhold",
    "معلق ها": "onhold",
    "متوقف": "onhold",
    "متوقف‌ها": "onhold",
    "متوقف ها": "onhold",
    "از دست رفته": "lost",
    "بازنده": "lost",
    "باخته": "lost",
    # Legacy: stripped as question vocabulary by the extractor but never a
    # StatusCode filter (router keeps the historical no-filter behavior).
    # «لغوشده» is the glued spelling of «لغو شده»; same unsupported canonical.
    "لغو": "cancelled",
    "لغوشده": "cancelled",
    "کنسل": "cancelled",
    "باطل": "cancelled",
    # Foreign-namespace word: a Lead status under an Opportunity subject.
    # Never a StatusCode filter; it exists so the coverage guard sees the
    # condition and clarifies instead of executing an unfiltered query.
    "جدید": "foreign",
}

OPPORTUNITY_STATUS_CODES: dict[str, list[int]] = {
    "in_progress": [1],
    "open": [1, 2],
    "won": [3],
    "onhold": [2],
}

# Router precedence, mirroring the historical elif chain (onhold > open >
# won); "lost" overrides everything (unknown-status message); "cancelled"
# applies no filter (legacy); "foreign" (Lead words under Opportunity) also
# applies no filter and is always uncovered by any plan (fail-closed).
OPPORTUNITY_PRECEDENCE: tuple[str, ...] = ("lost", "onhold", "in_progress", "open", "won", "cancelled", "foreign")

# Words that count as a KNOWN status for the unknown-status honesty check.
# "cancelled" words are deliberately excluded: «چند فرصت لغو داریم؟» keeps
# its historical honest unknown-status message instead of silently counting.
# "foreign" words are excluded for the same reason.
OPPORTUNITY_KNOWN_WORDS: tuple[str, ...] = tuple(
    phrase for phrase, canon in OPPORTUNITY_STATUS_ALIASES.items() if canon not in ("cancelled", "foreign")
)

# Reverse map for the coverage guard: actual SQL plan codes -> canonical.
OPPORTUNITY_CODES_TO_CANONICAL: dict[tuple[int, ...], str] = {
    tuple(sorted(codes)): canon for canon, codes in OPPORTUNITY_STATUS_CODES.items()
}

# --------------------------------------------------------------------------
# Lead (سرنخ/لید) statuses (StringMap object_type=4):
# 1=جدید، 2=تماس گرفته شد، 3=قابل پذیرش، 4=از دیگری خرید کرد،
# 5=موفق به تماس نشدم، 6=دیگر علاقمند نیستند، 7=لغو شد.
# --------------------------------------------------------------------------

LEAD_STATUS_ALIASES: dict[str, str] = {
    "جدید": "new",
    "تماس گرفته شده": "contacted",
    "تماس گرفته شد": "contacted",
    "قابل پذیرش": "accepted",
    "از دیگری خرید کرده": "bought_elsewhere",
    "از دیگری خرید کرد": "bought_elsewhere",
    "موفق به تماس نشدم": "contact_failed",
    "موفق به تماس نشدیم": "contact_failed",
    "موفق به تماس نکردیم": "contact_failed",
    "دیگر علاقمند نیستند": "not_interested",
    "لغو شده": "cancelled",
    "لغو شد": "cancelled",
    # Glued spelling of «لغو شده»; same existing canonical (alias
    # normalization, not a new mapping). Flows into LEAD_ROUTER_PHRASES
    # automatically so «جدید و لغوشده» unions to [1,7].
    "لغوشده": "cancelled",
}

LEAD_STATUS_CODES: dict[str, list[int]] = {
    "new": [1],
    "contacted": [2],
    "accepted": [3],
    "bought_elsewhere": [4],
    "contact_failed": [5],
    "not_interested": [6],
    "cancelled": [7],
}

# Router precedence, mirroring the historical elif chain (new first).
LEAD_PRECEDENCE: tuple[str, ...] = (
    "new", "contacted", "accepted", "bought_elsewhere",
    "contact_failed", "not_interested", "cancelled",
)

# Exact historical router variants: the router elif chain never recognized
# «موفق به تماس نکردیم», so it stays out of router matching AND of the
# known-words check (otherwise «... نکردیم ...» would stop producing its
# historical unknown-status message and start executing a filter).
LEAD_ROUTER_PHRASES: tuple[tuple[str, str], ...] = tuple(
    (phrase, canon)
    for canon in LEAD_PRECEDENCE
    for phrase in sorted(
        (p for p, c in LEAD_STATUS_ALIASES.items() if c == canon and p != "موفق به تماس نکردیم"),
        key=len,
        reverse=True,
    )
)
LEAD_KNOWN_WORDS: tuple[str, ...] = (
    "جدید", "تماس گرفته شد", "قابل پذیرش", "از دیگری خرید کرد",
    "موفق به تماس نشدم", "دیگر علاقمند نیستند", "لغو شد",
)

LEAD_CODES_TO_CANONICAL: dict[tuple[int, ...], str] = {
    tuple(sorted(codes)): canon for canon, codes in LEAD_STATUS_CODES.items()
}

# --------------------------------------------------------------------------
# Multi-status plans (Phase 3): ONE shared representation for requested
# statuses, reused by the router, the coverage guard, the count/list
# handlers, the contextual follow-up logic, and the answer formatter.
#
# A plan retains BOTH the canonical requested intents (["open", "won"]) AND
# the deduplicated SQL status codes ([1, 2, 3, 5]). Multi-status conditions
# are OR/union semantics: open=[1,2,5] OR won=[3] -> [1,2,3,5], executed as
# ONE parameterized ``StatusCode IN (?, ?, ...)`` query. Overlapping aliases
# of one mention collapse (greedy resolver); disjoint statuses stay separate;
# codes are deduplicated with deterministic (sorted) ordering. No status is
# silently discarded: an unsupported canonical (lost/cancelled) contributes
# no codes, so the coverage guard still clarifies instead of executing a
# simplified filter.
# --------------------------------------------------------------------------

OPPORTUNITY_CANONICAL_LABELS: dict[str, str] = {
    "in_progress": "در جریان",
    "open": "باز",
    "won": "برنده",
    "onhold": "معلق",
}

LEAD_CANONICAL_LABELS: dict[str, str] = {
    "new": "جدید",
    "contacted": "تماس گرفته شده",
    "accepted": "قابل پذیرش",
    "bought_elsewhere": "از دیگری خرید کرده",
    "contact_failed": "موفق به تماس نشدیم",
    "not_interested": "دیگر علاقمند نیستند",
    "cancelled": "لغو شده",
}


@dataclass(frozen=True)
class StatusPlan:
    """Requested statuses + deduplicated SQL codes (Phase 3 shared plan)."""

    requested_phrases: tuple[str, ...] = ()
    canonical_statuses: tuple[str, ...] = ()
    status_codes: tuple[int, ...] = ()
    display_labels: tuple[str, ...] = ()

    @property
    def display(self) -> str:
        """Persian «باز و برنده» label for multi-status answers."""
        return " و ".join(self.display_labels)


def _build_status_plan(
    resolved: list[tuple[str, str]] | None,
    codes_map: dict[str, list[int]],
    labels_map: dict[str, str],
    precedence: tuple[str, ...],
) -> StatusPlan:
    """Build a plan from shared-resolver output (never from raw wording).

    ``canonical_statuses`` keeps ONLY code-contributing canonicals, so the
    propagated plan can never claim an unsupported canonical (e.g.
    opportunity lost/cancelled) as applied: with codes [3] for a won-only
    filter, ``canonical_statuses`` is ("won",) even when the question also
    mentioned a cancelled word, and coverage still reports the cancelled
    condition as missing (fail-closed). ``requested_phrases`` retains every
    distinct mention for audit.
    """
    rank = {canon: index for index, canon in enumerate(precedence)}
    seen: list[str] = []
    phrases: list[str] = []
    for phrase, canon in resolved or []:
        if canon not in seen:
            seen.append(canon)
            phrases.append(phrase)
    supported = [canon for canon in seen if canon in codes_map]
    supported.sort(key=lambda c: rank.get(c, len(rank)))
    codes: list[int] = []
    for canon in supported:
        for code in codes_map.get(canon, []):
            if code not in codes:
                codes.append(code)
    codes.sort()
    labels = tuple(labels_map[c] for c in supported if c in labels_map)
    return StatusPlan(
        requested_phrases=tuple(phrases),
        canonical_statuses=tuple(supported),
        status_codes=tuple(codes),
        display_labels=labels,
    )


def build_opportunity_status_plan(
    resolved: list[tuple[str, str]] | None,
) -> StatusPlan:
    """Multi-status plan for Opportunity (open/won/onhold union)."""
    return _build_status_plan(
        resolved, OPPORTUNITY_STATUS_CODES, OPPORTUNITY_CANONICAL_LABELS, OPPORTUNITY_PRECEDENCE
    )


def build_lead_status_plan(
    resolved: list[tuple[str, str]] | None,
) -> StatusPlan:
    """Multi-status plan for Lead (disjoint singleton codes union)."""
    return _build_status_plan(
        resolved, LEAD_STATUS_CODES, LEAD_CANONICAL_LABELS, LEAD_PRECEDENCE
    )


def codes_cover_canonicals(
    statuses: list[int] | None,
    codes_map: dict[str, list[int]],
    precedence: tuple[str, ...],
) -> set[str]:
    """Canonicals whose full code set is contained in ``statuses``.

    OR/union coverage: plan codes [1,2,3,5] cover open ({1,2,5}), won ({3})
    AND onhold ({2}) because every group's codes are present. A single-group
    plan covers exactly its own canonical(s).
    """
    if not statuses:
        return set()
    have = {int(s) for s in statuses}
    covered = {
        canon
        for canon in precedence
        if codes_map.get(canon) and set(codes_map[canon]) <= have
    }
    return covered

# --------------------------------------------------------------------------
# Slot-fill phrases (table-aware follow-up path). Byte-identical to the
# historical tuples; whole-token matched so «باز» never fires inside «بازنده».
# --------------------------------------------------------------------------

OPPORTUNITY_SLOT_PHRASES: tuple[str, ...] = (
    "در جریان", "موقتا متوقف", "پیش فروش", "پیش‌فروش", "از دست رفته",
    "برنده", "بازنده", "باخته", "معلق", "متوقف", "باز",
)
LEAD_SLOT_PHRASES: tuple[str, ...] = (
    "تماس گرفته شده", "تماس گرفته شد", "از دیگری خرید کرد", "موفق به تماس نشدم",
    "دیگر علاقمند نیستند", "قابل پذیرش", "لغو شده", "لغو شد", "جدید",
)

# --------------------------------------------------------------------------
# Extractor leading-qualifier strip words. Byte-identical to the historical
# strip sets: a status adjective before the name («فرصت‌های باز X») is
# question vocabulary, never part of the name.
# --------------------------------------------------------------------------

OPPORTUNITY_STRIP_WORDS: tuple[str, ...] = (
    "در جریان", "موقتا متوقف", "پیش فروش",
    "باز", "برنده", "برده", "موفق", "لغو", "لغوشده", "کنسل", "باطل", "معلق", "متوقف",
)
LEAD_STRIP_WORDS: tuple[str, ...] = (
    "تماس گرفته شده", "تماس گرفته شد", "از دیگری خرید کرده", "از دیگری خرید کرد",
    "موفق به تماس نکردیم", "موفق به تماس نشدم", "موفق به تماس نشدیم",
    "دیگر علاقمند نیستند", "قابل پذیرش", "لغو شده", "لغو شد", "لغوشده", "جدید",
)


_WS = "[\\s\u200c]*"


def _phrase_alternation(phrases) -> str:
    """Longest-first regex alternation; spaces/ZWNJ inside a phrase match any."""
    parts = []
    for phrase in sorted(set(phrases), key=len, reverse=True):
        # re.escape turns " " into "\ " (dangling backslash): replace the
        # escaped space FIRST, then any residual plain space or ZWNJ.
        escaped = re.escape(phrase).replace(chr(92) + " ", _WS).replace(" ", _WS).replace(chr(0x200C), _WS)
        parts.append(escaped)
    return "|".join(parts)


def leading_strip_pattern(words, extra: str = "") -> re.Pattern:
    """Leading status-qualifier strip: ``^(?:WORDS)(?:شده)?(?:space|$)``.

    Reproduces the historical extractor shape exactly (optional «شده»,
    match at end-of-string too so verb-less «فرصت‌های باز» leaves no residue).
    ``extra`` is a raw alternation fragment for spellings the word list
    cannot express (e.g. موقت/موقتا/موقتاً متوقف).
    """
    alt = _phrase_alternation(words)
    if extra:
        alt += "|" + extra
    return re.compile(
        r"^(?:" + alt + r")(?:[\s‌]+شده)?(?:[\s‌]+|$)",
        re.IGNORECASE,
    )


# H5: spellings not expressible by the historical strip-word list:
# موقت متوقف / موقتا متوقف / موقتاً متوقف.
OPPORTUNITY_STRIP_EXTRA: str = r"موقت(?:ا(?:\u064b)?)?\s*متوقف"

# Leading qualifier inside normalize_customer_name (historical subset: no
# معلق/متوقف there -- preserved verbatim).
OPPORTUNITY_NAME_PREFIX_ALT: str = (
    r"باز|برنده|برده|موفق|لغو|لغوشده|کنسل|باطل|در\s*جریان|"
    + OPPORTUNITY_STRIP_EXTRA + r"|پیش[\s\u200c]*فروش"
)


# Prebuilt alternations for the functional-noise regex (historical \s* joins
# preserved verbatim so behavior cannot drift).
OPPORTUNITY_NOISE_ALT: str = (
    r"برنده|موفق|برده|باز|لغو|لغوشده|کنسل|باطل|معلق|متوقف|در\s*جریان|پیش[\s‌]*فروش"
)
LEAD_NOISE_ALT: str = (
    r"جدید|تماس\s*گرفته\s*(?:شده|شد)|قابل\s*پذیرش|"
    r"از\s*دیگری\s*خرید\s*(?:کرد|کرده)|"
    r"موفق\s*به\s*تماس\s*(?:نکردیم|نشدم|نشدیم)|"
    r"دیگر\s*علاقمند\s*نیستند|لغو\s*(?:شده|شد)"
)

# --------------------------------------------------------------------------
# Table-subject detectors: whole-token, spelling-tolerant.
#
# Callers match against ``question_router._norm`` text (ZWNJ already folded
# to a space), so spaced forms cover the ZWNJ spellings and the glued forms
# below cover raw concatenations such as ``فرصتهای``. Whole-token matching
# (never raw substring) so a subject can never match inside an unrelated
# larger word. Namespaces stay separate: Opportunity subjects never fire on
# Lead text and vice versa.
# --------------------------------------------------------------------------

OPPORTUNITY_SUBJECTS: tuple[str, ...] = (
    "فرصت", "فرصت ها", "فرصت هایی", "فرصت های",
    "فرصتها", "فرصتهای", "فرصتهایی",
)
OPPORTUNITY_PLURALS: tuple[str, ...] = (
    "فرصت ها", "فرصت هایی", "فرصت های",
    "فرصتها", "فرصتهای", "فرصتهایی",
)
LEAD_SUBJECTS: tuple[str, ...] = (
    "سرنخ", "سرنخ ها", "سرنخ هایی", "سرنخ های",
    "سرنخها", "سرنخهای", "سرنخهایی",
    "لید", "لید ها", "لید هایی", "لید های",
    "لیدها", "لیدهای", "لیدهایی",
)
LEAD_PLURALS: tuple[str, ...] = (
    "سرنخ ها", "سرنخ هایی", "سرنخ های",
    "سرنخها", "سرنخهای", "سرنخهایی",
    "لید ها", "لید هایی", "لید های",
    "لیدها", "لیدهای", "لیدهایی",
)


def is_table_subject(text_norm: str, subjects) -> bool:
    """True when any subject spelling occurs as a whole token."""
    return any(contains_word(text_norm or "", subject) for subject in subjects)
