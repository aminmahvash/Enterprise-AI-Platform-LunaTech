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

# --------------------------------------------------------------------------
# Matching helper (whole-token, longest-first). Duplicated from
# question_router._contains_word on purpose: this module must stay
# dependency-free; both helpers implement the same Persian-letter lookaround.
# --------------------------------------------------------------------------

_PERSIAN_LETTER = r"[\u0600-\u06FF]"


def contains_word(text: str, word: str) -> bool:
    """True when ``word`` appears as a whole token, not inside a larger word."""
    return bool(re.search(rf"(?<!{_PERSIAN_LETTER}){re.escape(word)}(?!{_PERSIAN_LETTER})", text or ""))


def match_status(question_norm: str, aliases: dict[str, str]) -> tuple[str, str] | None:
    """Longest-first whole-token status match: ``(phrase, canonical)`` or None."""
    for phrase in sorted(aliases, key=len, reverse=True):
        if contains_word(question_norm, phrase):
            return phrase, aliases[phrase]
    return None


def any_status_present(question_norm: str, phrases) -> bool:
    """True when any of ``phrases`` is present as a whole token."""
    return any(contains_word(question_norm, phrase) for phrase in phrases)


# --------------------------------------------------------------------------
# Opportunity (فرصت) statuses.
# Tenant truth: StatusCode 1=در جریان، 2=متوقف، 3=برنده، 4=لغو، 5=پیش‌فروش.
# There is NO "lost" value: بازنده/باخته/از دست رفته map to the honest
# unknown-status message (router), never to a filter.
# --------------------------------------------------------------------------

OPPORTUNITY_STATUS_ALIASES: dict[str, str] = {
    "در جریان": "open",
    "موقتا متوقف": "open",
    "پیش فروش": "open",
    "پیش‌فروش": "open",
    "باز": "open",
    "برنده": "won",
    "موفق": "won",
    "برده": "won",
    "وعده": "won",
    "معلق": "onhold",
    "متوقف": "onhold",
    "از دست رفته": "lost",
    "بازنده": "lost",
    "باخته": "lost",
    # Legacy: stripped as question vocabulary by the extractor but never a
    # StatusCode filter (router keeps the historical no-filter behavior).
    "لغو": "cancelled",
    "کنسل": "cancelled",
    "باطل": "cancelled",
}

OPPORTUNITY_STATUS_CODES: dict[str, list[int]] = {
    "open": [1, 2, 5],
    "won": [3],
    "onhold": [2],
}

# Router precedence, mirroring the historical elif chain (onhold > open >
# won); "lost" overrides everything (unknown-status message); "cancelled"
# applies no filter (legacy).
OPPORTUNITY_PRECEDENCE: tuple[str, ...] = ("lost", "onhold", "open", "won", "cancelled")

# Words that count as a KNOWN status for the unknown-status honesty check.
# "cancelled" words are deliberately excluded: «چند فرصت لغو داریم؟» keeps
# its historical honest unknown-status message instead of silently counting.
OPPORTUNITY_KNOWN_WORDS: tuple[str, ...] = tuple(
    phrase for phrase, canon in OPPORTUNITY_STATUS_ALIASES.items() if canon != "cancelled"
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
    "باز", "برنده", "برده", "موفق", "لغو", "کنسل", "باطل", "معلق", "متوقف",
)
LEAD_STRIP_WORDS: tuple[str, ...] = (
    "تماس گرفته شده", "تماس گرفته شد", "از دیگری خرید کرده", "از دیگری خرید کرد",
    "موفق به تماس نکردیم", "موفق به تماس نشدم", "موفق به تماس نشدیم",
    "دیگر علاقمند نیستند", "قابل پذیرش", "لغو شده", "لغو شد", "جدید",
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


# Historical spelling the strip-word list cannot express: موقت/موقتا/موقتاً.
OPPORTUNITY_STRIP_EXTRA: str = r"موقت[اً]?\s*متوقف"

# Leading qualifier inside normalize_customer_name (historical subset: no
# معلق/متوقف there -- preserved verbatim).
OPPORTUNITY_NAME_PREFIX_ALT: str = (
    r"باز|برنده|برده|موفق|لغو|کنسل|باطل|در\s*جریان|موقت[اً]?\s*متوقف|پیش[\s‌]*فروش"
)


# Prebuilt alternations for the functional-noise regex (historical \s* joins
# preserved verbatim so behavior cannot drift).
OPPORTUNITY_NOISE_ALT: str = (
    r"برنده|موفق|برده|باز|لغو|کنسل|باطل|معلق|متوقف|در\s*جریان|پیش[\s‌]*فروش"
)
LEAD_NOISE_ALT: str = (
    r"جدید|تماس\s*گرفته\s*(?:شده|شد)|قابل\s*پذیرش|"
    r"از\s*دیگری\s*خرید\s*(?:کرد|کرده)|"
    r"موفق\s*به\s*تماس\s*(?:نکردیم|نشدم|نشدیم)|"
    r"دیگر\s*علاقمند\s*نیستند|لغو\s*(?:شده|شد)"
)
