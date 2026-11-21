"""Deterministic, read-only Incident tools for exact CRM questions.

These tools intentionally do not use an LLM or vector retrieval. Exact ticket
numbers, counts, and "latest" requests need SQL Server as the source of truth.
All user input is passed as an ODBC parameter; identifiers come only from the
actual schema discovered through :class:`SqlClient`.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import date, timedelta
from typing import Any

from app.core.config import Settings, get_settings
from app.services import crm_vocabulary
from app.sql.client import SqlClient
from app.sql_agent import catalog
from app.services.timefilter import JALALI_MONTHS


# P2.1: leading status-qualifier stripping is built from the shared
# vocabulary (same strip sets the router/slot-fill/coverage use), with the
# historical spelling extras preserved.
_OPP_STRIP_RE = crm_vocabulary.leading_strip_pattern(
    crm_vocabulary.OPPORTUNITY_STRIP_WORDS, extra=crm_vocabulary.OPPORTUNITY_STRIP_EXTRA
)
_LEAD_STRIP_RE = crm_vocabulary.leading_strip_pattern(crm_vocabulary.LEAD_STRIP_WORDS)

# Leading conjunction joining status qualifiers («باز و برنده …»). Stripped
# only at the very start and only with a following space, so a legitimate
# «و» inside a company name is never touched.
_LEADING_CONJ_RE = re.compile(r"^(?:و|يا|یا)[\s\u200c]+", re.IGNORECASE)


def _strip_leading_statuses(rest: str, strip_re: re.Pattern) -> str:
    """Remove ALL leading status qualifiers plus their joining «و».

    A single substitution handles «برنده ساتین» but leaves «و برنده ساتین»
    behind for «باز و برنده ساتین», losing the company. Repeating to a fixed
    point keeps single-status behavior identical while supporting unions.
    """
    rest = (rest or "").strip()
    while True:
        updated = strip_re.sub("", rest).strip()
        updated = _LEADING_CONJ_RE.sub("", updated).strip()
        if updated == rest:
            return rest
        rest = updated


_TICKET_RE = re.compile(r"\b(CAS-\d{5}(?:-[A-Z0-9]{6})?)\b", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\b(\d{1,2})\b")

import uuid

_GUID_REGEX = re.compile(r"^(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9a-fA-F]{32})$")


def normalize_canonical_guid(val: Any) -> str | None:
    """Normalize input to standard lowercase 36-char GUID string (8-4-4-4-12) or None if invalid.

    Accepts:
    - uuid.UUID instances
    - 36-char hyphenated strings (case-insensitive)
    - 36-char hyphenated strings enclosed in braces {...}
    - 32-char hex strings (without hyphens)

    Rejects:
    - None or empty string
    - Legacy prefixes like 'ACC-*'
    - Non-hex strings or invalid lengths
    """
    if val is None:
        return None
    if isinstance(val, uuid.UUID):
        return str(val).lower()
    if isinstance(val, str):
        s = val.strip().strip("{}")
        if not s:
            return None
        try:
            parsed = uuid.UUID(s)
            return str(parsed).lower()
        except (ValueError, AttributeError):
            return None
    return None


def is_valid_guid(val: Any) -> bool:
    """Validate standard UUID/GUID representation."""
    return normalize_canonical_guid(val) is not None

# Persian/Arabic-Indic digits -> ASCII, so every extractor below sees one form.
_DIGIT_TRANSLATE = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# Process-wide TTL cache for DISTINCT owner/customer name lists, used only to
# disambiguate a bare entity candidate (owner vs customer). Names change rarely,
# so a multi-hour TTL avoids a DISTINCT scan on every chat turn.
_ENTITY_LIST_CACHE: dict[str, tuple[float, tuple[list[str], list[str]]]] = {}
_ENTITY_LIST_CACHE_LOCK = threading.Lock()
_ENTITY_LIST_TTL_SECONDS = 6 * 3600  # 6 hours

# Process-wide TTL cache for approved StringMap option mappings, loaded once
# per (datasource/database, domain, ObjectTypeCode, attribute, languages).
# The key separates every scope the application supports, so an Incident
# label can never satisfy an Opportunity code and one organization's mapping
# can never satisfy another's. No raw connection strings or secrets appear
# in keys. Tests clear/inject deterministically (see below); a known
# catalog/configuration change must clear this cache.
_OPTIONSET_CACHE: dict[tuple, tuple[float, dict[str, str]]] = {}
_OPTIONSET_CACHE_LOCK = threading.Lock()
_OPTIONSET_CACHE_TTL_SECONDS = 6 * 3600  # 6 hours


def clear_optionset_cache() -> None:
    """Drop all cached StringMap mappings (tests + catalog refresh)."""
    with _OPTIONSET_CACHE_LOCK:
        _OPTIONSET_CACHE.clear()


def inject_optionset_mapping(key: tuple, mapping: dict[str, str], ttl_seconds: float = 3600) -> None:
    """Deterministically inject one cached mapping (tests only)."""
    with _OPTIONSET_CACHE_LOCK:
        _OPTIONSET_CACHE[tuple(key)] = (time.monotonic() + float(ttl_seconds), dict(mapping))

# ---- "latest" request shape -------------------------------------------------
# "آخرین تیکت" (singular, no number) must be TOP 1; "آخرین N تیکت" must be TOP N.
# Only a number tied to the latest-term or to the subject counts as N, so a
# stray digit elsewhere in the sentence can never inflate the limit.
_LATEST_TERMS_RE = re.compile(r"(?:آخرین|اخرین|جدیدترین|جدید ترین|latest|newest)", re.IGNORECASE)
_LATEST_COUNT_RE = re.compile(
    r"(?:آخرین|اخرین|جدیدترین|جدید ترین|latest|newest)\s*(\d{1,2})\b", re.IGNORECASE
)
_COUNT_SUBJECT_RE = re.compile(r"\b(\d{1,2})\s*(?:تا\s*)?(?:تیکت|کیس|case|مورد|رکورد)", re.IGNORECASE)

# ---- Bounded retrieval-count contract (ticket/context patch) ----------------
# Approved hard bound for deterministic TOP-N ticket lists.
N_LATEST_MAX = 50

# Documented bounded default for a plural latest shape without an explicit
# count («فرصت‌های آخر X» -> latest_list, limit 3).
DOMAIN_LATEST_DEFAULT_LIMIT = 3


def _domain_qualifier_tables() -> dict[str, frozenset]:
    """Single-token status words per domain, from the domain's own namespace.

    Built from each domain's alias phrases (multi-word phrases are checked
    separately); tokens of length ≤ 2 (prepositions such as «در») never
    qualify. Never borrowed across domains.
    """
    tables: dict[str, frozenset] = {}
    for domain, aliases in (
        ("opportunity", crm_vocabulary.OPPORTUNITY_STATUS_ALIASES),
        ("lead", dict(crm_vocabulary.LEAD_ROUTER_PHRASES)),
    ):
        words = set()
        for phrase in aliases:
            for token in re.split(r"[\s\u200c]+", str(phrase).strip()):
                if len(token) > 2:
                    words.add(token)
        tables[domain] = frozenset(words)
    return tables


_DOMAIN_QUALIFIER_WORDS = _domain_qualifier_tables()
_DOMAIN_QUALIFIER_PHRASES = {
    "opportunity": tuple(crm_vocabulary.OPPORTUNITY_STATUS_ALIASES.items()),
    "lead": tuple(crm_vocabulary.LEAD_ROUTER_PHRASES),
}

# Persian cardinal number words usable as a retrieval count. Cardinals ONLY:
# ordinal words («اول/دوم/سوم») never count as a limit, so «تیکت سوم» stays
# an ordinal reference and never becomes limit 3.
_COUNT_WORDS = {
    "یک": 1, "دو": 2, "سه": 3, "سه": 3, "چهار": 4, "پنج": 5,
    "شش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10,
}
_COUNT_TOKEN_RE = (
    r"(?:-?\d+(?:[./]\d+)?|یک|دو|سه|سه|چهار|پنج|شش|هفت|هشت|نه|ده)"
)
# Generic Persian state words that may qualify a ticket subject. These are
# plain words, NOT borrowed Opportunity/Lead code mappings: they only mark a
# filtered N-latest shape («۳ تیکت باز آخر X») as unsupported so it clarifies
# instead of silently dropping the filter.
_N_LATEST_QUALIFIER_WORDS = frozenset({
    "باز", "بسته", "فعال", "غیرفعال", "حلشده", "حل", "بررسی",
})
_N_LATEST_MULTIWORD_QUALIFIERS = ("در حال بررسی", "حل شده")

# Field-of-the-latest-record questions ("شرکتِ آخرین تیکت"، "مالک آخرین تیکت").
# The field word must appear BEFORE the latest-term (Persian genitive order),
# otherwise "آخرین ۳ تیکت را با عنوان و تاریخ بگو" would collapse to one field.
_LATEST_FIELD_TERMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("customer", ("شرکت", "مشتری", "customer", "company")),
    ("owner", ("مالک", "مسئول", "مسعول", "مسئوول", "کارشناس", "owner", "اونر")),
    ("title", ("عنوان", "موضوع", "title", "subject")),
    ("created", ("تاریخ ثبت", "زمان ثبت", "تاریخ")),
    ("ticket", ("شماره", "کد تیکت")),
)

# Shared domain field vocabulary for explicit latest-field requests
# («مالک/وضعیت/تاریخ آخرین فرصت B»). Bounded feature extraction, not a
# full-sentence allowlist: whole-token stems with ZWNJ/spacing/punctuation
# normalization. Owner/creator/modifier stay distinct — «کی زده» is NOT
# mapped here (ambiguous person/time, must clarify).
_DOMAIN_FIELD_TERMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("owner", ("مالک", "مالکش", "مسئول", "مسعول", "مسئوول", "اونر", "اونرش", "owner")),
    ("status", ("وضعیت", "وضعیتش", "status")),
    ("date", ("تاریخ", "تاریخش", "تاریخ ثبت", "تاریخ ثبتش", "زمان ثبت", "زمان ثبتش",
               "ساعت", "ساعتش", "ساعت ثبت", "ساعت ثبتش", "چه تاریخی", "چه ساعتی",
               "چه روزی", "چه روز", "کی ثبت")),
    ("title", ("عنوان", "عنوانش", "موضوع", "موضوعش", "title", "subject")),
    ("summary", ("خلاصه", "خلاصه‌اش", "خلاصه اش", "summary")),
)


def extract_domain_field(text: str) -> str | None:
    """Shared field-feature extraction for domain latest-field requests.

    Whole-token matching on normalized text (ZWNJ folded, ي/ك folded).
    Returns ``owner``/``status``/``date``/``title``/``summary`` or None.
    Does NOT map ambiguous «کی زده/کی ایجاد کرده» (person vs time) and
    does NOT strip suffixes from customer names/titles/IDs.
    """
    from app.services import crm_vocabulary as _vocab

    norm = (text or "").replace("\u200c", " ")
    norm = norm.replace("ي", "ی").replace("ك", "ک").replace("آ", "ا").lower()
    for key, terms in _DOMAIN_FIELD_TERMS:
        for term in terms:
            t = term.replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک").lower()
            if _vocab.contains_word(norm, t):
                return key
    return None


def _strip_leading_domain_field(text: str) -> tuple[str | None, str]:
    """Split a leading field intent from a domain latest question.

    Returns ``(field, remainder)`` where remainder is the question without
    the leading field words. Only strips recognized field stems at the very
    start (with optional clitics), so customer names/titles keep their
    suffixes. ``(None, text)`` when no leading field is present.
    """
    work = (text or "").strip()
    # Normalize ZWNJ to space for prefix matching, keep original for remainder.
    norm = work.replace("\u200c", " ")
    field = extract_domain_field(norm.split("فرصت")[0] if "فرصت" in norm else norm.split("سرنخ")[0] if "سرنخ" in norm else norm.split("لید")[0] if "لید" in norm else norm)
    if field is None:
        # Also try فرصت/سرنخ/لید prefix order («فرصت آخر ... مالک» is not
        # leading-field; only true leading field counts).
        return None, work
    # Remove the field words from the start only.
    patterns = {
        "owner": r"^(?:مالک|مسئول|مسعول|مسئوول|اونر|owner)(?:ش|ش?)?[\s\u200c]+",
        "status": r"^(?:وضعیت)(?:ش)?[\s\u200c]+",
        "date": r"^(?:تاریخ(?:[\s\u200c]+ثبت(?:ش)?)?|زمان(?:[\s\u200c]+ثبت(?:ش)?)?|ساعت(?:[\s\u200c]+ثبت(?:ش)?)?)(?:ش)?[\s\u200c]+",
        "title": r"^(?:عنوان|موضوع)(?:ش)?[\s\u200c]+",
        "summary": r"^(?:خلاصه)[\s\u200c]+",
    }
    pat = patterns.get(field)
    if pat:
        stripped = re.sub(pat, "", work, flags=re.IGNORECASE).strip()
        if stripped and stripped != work:
            return field, stripped
    return field, work

# Two-owner comparison: "بین A و B چه کسی تیکت بیشتری دارد؟"
_COMPARE_RE = re.compile(
    r"(?:بین|مقایسه[\s\u200c]*(?:کن|between)?)\s+(.+?)\s+(?:و|با)\s+(.+?)"
    r"(?:\s+(?:çe|کدام|کی|کدوم)|\s*[؟?]|$)",
    re.IGNORECASE,
)

# ---- Secret masking --------------------------------------------------------
# CRM Description fields sometimes carry credentials pasted by a requester.
# Those must never be echoed back verbatim in an answer.
# Shared whitespace includes ZWNJ so «رمز‌عبور: X» and «یوزر‌X» are covered.
_SECRET_KEYS = r"(?:password|passwd|pass|pwd|secret|api[\s\u200c_-]?key|token|رمز(?:[\s\u200c]*عبور)?|پسورد|پسوورد|کلمه[\s\u200c]*عبور|گذرواژه)"
# A username is half a credential even without a password, so it is masked too.
_USERNAME_KEYS = r"(?:username|user[\s\u200c]*name|user|نام[\s\u200c]*کاربری|یوزر)"
# "password: X" / "رمز عبور = X" / "pwd -> X": the value follows a separator.
# This also covers "username: X" / "user name: X" (explicit key:value is always
# a credential, regardless of whether a password is present).
_SECRET_KV_RE = re.compile(rf"((?:{_SECRET_KEYS}|{_USERNAME_KEYS})[\s\u200c]*(?:[:=]|->|-|است)[\s\u200c]*)(\S+)", re.IGNORECASE)
# Attached form with no separator («passwordXy123», «یوزرshayan»): only a
# credential-looking token is masked so ordinary prose is preserved.
_SECRET_ATTACHED_RE = re.compile(
    rf"((?:{_SECRET_KEYS}|{_USERNAME_KEYS}))"
    r"(?![\u0600-\u06FF])((?=[^\s\u200c،,؛;]*\d)(?=[^\s\u200c،,؛;]*[A-Za-z@#$%!*_.-])[^\s\u200c،,؛;]{5,})",
    re.IGNORECASE,
)
# Value-before-label («Xy12345 password:», «Shayan123 رمز عبور»): the
# credential-looking token precedes the label. Covered so a pasted
# «user pass» dump is redacted regardless of order.
_SECRET_REV_RE = re.compile(
    rf"(?<!\S)(?![\u0600-\u06FF])((?=[^\s\u200c،,؛;]*\d)(?=[^\s\u200c،,؛;]*[A-Za-z@#$%!*_.-])[^\s\u200c،,؛;]{{5,}})([\s\u200c]+(?:{_SECRET_KEYS}|{_USERNAME_KEYS}))",
    re.IGNORECASE,
)
# Bare form: "پسورد کاربر Xy12345 است" — a credential-looking token appears a
# few words after the label. Only tokens that actually look like a secret
# (mixed case/digits/symbols, no Persian letters) are masked, so ordinary
# Persian prose after the word "رمز" is left alone.
_SECRET_NEAR_RE = re.compile(
    rf"({_SECRET_KEYS})((?:[\s\u200c]+[^\s\u200c،,؛;]+){{0,3}}?[\s\u200c]+)"
    r"(?![\u0600-\u06FF])((?=[^\s\u200c،,؛;]*\d)(?=[^\s\u200c،,؛;]*[A-Za-z@#$%!*_.-])[^\s\u200c،,؛;]{5,})",
    re.IGNORECASE,
)
# Bare username without a separator («یوزر shayan») is masked ONLY when a
# password/secret is present in the same text, so «این یوزر دسترسی ندارد» is
# never over-masked.
#
# The value must additionally *look* like an identifier (contains a Latin letter
# or a digit) and must not be a plain Persian word. Without this guard the rule
# ate ordinary prose: «یوزر با تمام دسترسی» became «یوزر *** تمام دسترسی»,
# corrupting a legitimate sentence while protecting nothing.
_USERNAME_BARE_RE = re.compile(
    rf"({_USERNAME_KEYS})([\s\u200c]+)((?=[^\s\u200c،,؛;]*[A-Za-z0-9])[^\s\u200c،,؛;\u0600-\u06FF]+)",
    re.IGNORECASE,
)
# Keep this detection in lockstep with ``_SECRET_KEYS``. The previous hand-
# copied list omitted ``pass``, so ``نام کاربری Acc4 pass:X`` masked X but did
# not mask Acc4 because ``has_credential`` was false.
_CREDENTIAL_PRESENT_RE = re.compile(rf"\b{_SECRET_KEYS}\b", re.IGNORECASE)

# Unlabelled adjacent credential pair, e.g. ``m.asgari 3edc$RFV``. The shape
# checks below are intentionally much stricter than a generic ``word word``
# regex: false positives here would redact real order/personnel numbers.
# Gap/separator covers ZWNJ and newlines; trailing lookahead covers all
# common punctuation so «m.asgari 3edc$RFV)» still redacts.
_ADJACENT_CREDENTIAL_PAIR_RE = re.compile(
    r"(?<!\S)([A-Za-z0-9.\-]{2,64})([\s\u200c\x0b\x0c\u2028\u2029]{1,2})"
    r"([A-Za-z0-9$@#!%^&._\-]{2,64})(?=$|[^\w\u0600-\u06FF])"
)


def _looks_like_username_token(token: str) -> bool:
    """Strict username shape: Latin/digit, 2-15 chars, plus a discriminator."""
    if not (2 <= len(token) <= 15):
        return False
    if not re.fullmatch(r"[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*", token):
        return False
    # A dot, a digit, or mixed lower/upper case (CamelCase-like) distinguishes
    # an identifier from an ordinary Latin word.
    return "." in token or any(c.isdigit() for c in token) or (
        any(c.islower() for c in token) and any(c.isupper() for c in token)
    )


def _looks_like_strong_password(token: str) -> bool:
    """Strong unlabelled password shape with explicit identifier exclusions."""
    if len(token) < 6 or token.upper().startswith("CAS-"):
        return False
    # Dates/order/personnel identifiers such as 2026, 0001839 and 69111156 are
    # evidence values, not credentials.
    if token.isdigit():
        return False
    has_symbol = any(c in "$@#!%^&" for c in token)
    has_upper_and_digit = any(c.isupper() for c in token) and any(c.isdigit() for c in token)
    return has_symbol or has_upper_and_digit


def _mask_adjacent_credential_pair(match: re.Match) -> str:
    left, gap, right = match.group(1), match.group(2), match.group(3)
    if (
        _looks_like_username_token(left) and _looks_like_strong_password(right)
    ) or (
        _looks_like_strong_password(left) and _looks_like_username_token(right)
    ):
        return f"***{gap}***"
    return match.group(0)


def mask_secrets(value: Any) -> str:
    """Replace password/token/username values with ``***`` (keep the label).

    Applied to every free-text CRM field before it reaches an answer. The label
    is preserved so the reader still knows a credential was requested, but the
    credential itself is never echoed back. Covers value-after-label,
    value-before-label, attached labels, punctuation/newlines/ZWNJ and
    username/password pairs in either order (labelled); unlabelled single
    secrets without any label are not claimed.
    """
    text = "" if value is None else str(value)
    if not text:
        return text
    has_credential = bool(_CREDENTIAL_PRESENT_RE.search(text))
    # Run before labelled substitutions so both raw tokens are still visible.
    text = _ADJACENT_CREDENTIAL_PAIR_RE.sub(_mask_adjacent_credential_pair, text)
    # Value-before-label («Xy123 password») must run before the forward
    # patterns consume the label.
    text = _SECRET_REV_RE.sub(lambda m: f"***{m.group(2)}", text)
    text = _SECRET_KV_RE.sub(lambda m: f"{m.group(1)}***", text)
    text = _SECRET_ATTACHED_RE.sub(lambda m: f"{m.group(1)}***", text)
    text = _SECRET_NEAR_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)
    if has_credential:
        text = _USERNAME_BARE_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)
    return text


def mask_row(row: Any) -> Any:
    """Mask secrets in every string cell of a result row.

    Used for the raw rows/meta returned to the frontend (layer 2) so a
    credential in a Title/Description cell is never serialized back to the UI.
    Nested dicts/lists/tuples/sets are walked via :func:`mask_meta` so a
    credential one level deeper cannot slip through. Non-string scalars
    (numbers, dates, None) pass through untouched.
    """
    if not isinstance(row, dict):
        return row
    return {k: mask_meta(v) for k, v in row.items()}


def mask_rows(rows: list | None) -> list:
    """Mask secrets across a list of result rows (see :func:`mask_row`)."""
    return [mask_row(r) for r in (rows or [])]


def mask_meta(meta: Any) -> Any:
    """Mask secrets inside a meta dict (layer 3).

    ``meta`` can carry the generated SQL and echoed row samples, both of which
    may embed a credential taken from a Description cell. Nested dicts/lists/
    tuples/sets/bytes are walked so nothing slips through by being one level
    deeper. Dict keys are left intact (identity, not content).
    """
    if isinstance(meta, dict):
        return {k: mask_meta(v) for k, v in meta.items()}
    if isinstance(meta, list):
        return [mask_meta(v) for v in meta]
    if isinstance(meta, tuple):
        return tuple(mask_meta(v) for v in meta)
    if isinstance(meta, (set, frozenset)):
        return type(meta)(mask_meta(v) for v in meta)
    if isinstance(meta, (bytes, bytearray)):
        try:
            return mask_secrets(bytes(meta).decode("utf-8", "replace"))
        except Exception:
            return meta
    if isinstance(meta, str):
        return mask_secrets(meta)
    return meta


def _normalize_digits(value: str) -> str:
    return (value or "").translate(_DIGIT_TRANSLATE)


def _escape_like(value: str) -> str:
    """Escape T-SQL LIKE wildcards so a name matches literally.

    Escapes ``\\``, ``%``, ``_`` and ``[``; must always be paired with
    :data:`_LIKE_ESCAPE_CLAUSE` in the SQL text.
    """
    return (
        str(value or "")
        .replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
        .replace("[", "\\[")
    )


def _exact_like_param(normalized: str) -> str:
    """Exact normalized identity as a LIKE parameter (no ``%`` wildcards).

    Scoped predicates match the resolved canonical name exactly instead of
    substring-matching it, so «Alpha» can never pull «Alpha East» rows and a
    ``%``/``_`` inside a name cannot widen the match. Callers must use
    :data:`_LIKE_ESCAPE_CLAUSE`. Production collations fold case;
    leading-alef variants rely on the database collation, as before.
    """
    return _escape_like(normalized or "")


def _filter_scope_rows(rows: list[dict], key: str, name: str) -> list[dict]:
    """Keep rows whose scope field canonically equals the resolved name.

    Belt-and-braces behind the exact SQL predicate: normalization-variant
    rows that slipped through (collation, trailing spaces) are dropped here
    deterministically. Never adds rows.
    """
    want = _normalize_for_match(name)
    if not want:
        return list(rows or [])
    kept = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if _normalize_for_match(row.get(key)) == want:
            kept.append(row)
    return kept


def _parse_count_token(token: str | None) -> int | None:
    """Integer value of a count token, or ``None`` for non-integers.

    Accepts ASCII digits (Persian/Arabic digits are normalized upstream) and
    Persian cardinal words. Decimals/fractions return ``None`` so «۲.۵ تیکت»
    is an invalid count, never a silent limit.
    """
    token = (token or "").strip()
    if not token:
        return None
    if token in _COUNT_WORDS:
        return _COUNT_WORDS[token]
    if re.fullmatch(r"-?\d+", token):
        try:
            return int(token)
        except ValueError:
            return None
    return None

# Dynamics CRM names are first; alternatives make the service work against a
# mapped/read-only Incident projection without inventing a column.
_COLUMN_CANDIDATES = {
    "ticket": ("ticketnumber", "TicketNumber", "casenumber", "CaseNumber"),
    "title": ("title", "Title", "subject", "Subject"),
    "description": ("description", "Description", "details", "Details"),
    "created": ("createdon", "CreatedOn", "created_at", "CreatedAt", "datecreated", "DateCreated"),
    "owner": ("owneridname", "OwnerIdName", "ownername", "OwnerName", "owner", "Owner"),
    # ModifiedBy is not a reply history. It is used only as an explicit proxy
    # when a question says "answered" and the schema exposes no reply column.
    "modified_by": ("modifiedbyname", "ModifiedByName", "modifiedby", "ModifiedBy"),
    "customer": (
        "customeridname", "CustomerIdName", "accountidname", "AccountIdName",
        "accountname", "AccountName", "customername", "CustomerName",
    ),
    "customer_id": ("customerid", "CustomerId", "accountid", "AccountId"),
    "customer_type": ("customeridtype", "CustomerIdType"),
    "incident_id": ("incidentid", "IncidentId"),
    # Lead (LeadBase) roles. A lead's "company" is CompanyName; it has no
    # CustomerIdName, so these separate roles keep the lead tools working
    # without changing the incident/opportunity mappings.
    "company": ("companyname", "CompanyName"),
    "lead_id": ("leadid", "LeadId"),
    "opportunity_id": ("opportunityid", "OpportunityId"),
    "name": ("name", "Name"),
    "estimated_value": ("estimatedvalue", "EstimatedValue"),
    "actual_close_date": ("actualclosedate", "ActualCloseDate"),
    "firstname": ("firstname", "FirstName"),
    "lastname": ("lastname", "LastName"),
    "subject": ("subject", "Subject"),
    "status": ("statuscode", "StatusCode"),
    # Incident state (StateCode) is a catalog-verified raw fact. It is selected
    # alongside statuscode so follow-ups can report it, but it is never
    # interpreted here -- human labels come only from StringMap.
    "state": ("statecode", "StateCode"),
    # LeadBase exposes QualifyingOpportunityId (the live physical column), not
    # QualifiedOpportunityId; accept both spellings for projection safety.
    "qualified_opportunity_id": (
        "qualifyingopportunityid", "QualifyingOpportunityId",
        "qualifiedopportunityid", "QualifiedOpportunityId",
    ),
}

# ---- Table-agnostic domain mapping (dict, not code) -------------------------
# Maps a Persian domain word to a real table name / column role, so future tables
# (contract, account, opportunity, lead, ...) can be added as data without new code, only new entries.
_DOMAIN_TABLES = {
    "تیکت": "incident",
    "اینسیدنت": "incident",
    "incident": "incident",
    "کیس": "incident",
    "case": "incident",
    "فرصت": "opportunity",
    "سرنخ": "lead",
    "لید": "lead",
    "lead": "lead",
}
_DOMAIN_COLUMNS = {
    "مالک": "owner",
    "مسئول": "owner",
    "owner": "owner",
    "مشتری": "customer",
    "شرکت": "customer",
    "customer": "customer",
}


def _preferred_label_sql(sm: str, placeholders: str) -> str:
    """StringMap lookup returning exactly one preferred row per code.

    Partitioned selection over the approved language set (1065, 1033):
    ranking chooses within the set, never outside it. The caller's row
    budget of one-per-requested-code can never truncate a code's preferred
    label, and no language row can overwrite another. Datasource/
    organization separation is enforced by the caller's connection scope
    and cache key, never by user input. Codes without an approved-language
    row are unmapped (no disallowed-language fallback).
    """
    return (
        f"SELECT [code], [label] FROM ("
        f"SELECT AttributeValue AS [code], Value AS [label], "
        f"ROW_NUMBER() OVER (PARTITION BY ObjectTypeCode, AttributeName, AttributeValue "
        f"ORDER BY CASE WHEN LangId = 1065 THEN 0 WHEN LangId = 1033 THEN 1 ELSE 2 END, LangId, Value) AS [rn] "
        f"FROM {sm} "
        f"WHERE ObjectTypeCode = ? AND AttributeName = ? AND AttributeValue IN ({placeholders}) AND LangId IN (1065, 1033)"
        f") t WHERE [rn] = 1"
    )


def _full_map_label_sql(sm: str, language_preference: tuple[int, ...] = (1065, 1033)) -> str:
    """Complete approved StringMap mapping load (no code filter).

    One preferred row per ``(ObjectTypeCode, AttributeName, AttributeValue)``
    under the approved language set (this deployment: 1065, 1033). Selection
    filters to the approved set — ranking alone never admits a disallowed
    language. Only validated integers are interpolated; entity/attribute/
    values stay parameterized. Shared by every registered-domain consumer
    so language/outcome policy cannot drift between transports. Missing
    approved rows yield unmapped (no silent fallback to another language).
    """
    langs = [int(language) for language in language_preference] or [1065, 1033]
    cases = " ".join(f"WHEN LangId = {language} THEN {rank}" for rank, language in enumerate(langs))
    allowed = ", ".join(str(int(language)) for language in langs)
    return (
        f"SELECT [code], [label] FROM ("
        f"SELECT AttributeValue AS [code], Value AS [label], "
        f"ROW_NUMBER() OVER (PARTITION BY ObjectTypeCode, AttributeName, AttributeValue "
        f"ORDER BY CASE {cases} ELSE {len(langs)} END, LangId, Value) AS [rn] "
        f"FROM {sm} "
        f"WHERE ObjectTypeCode = ? AND AttributeName = ? AND LangId IN ({allowed})"
        f") t WHERE [rn] = 1"
    )


def _fold_label_rows(rows: list[dict]) -> dict[str, str]:
    """Deterministic first-row-wins fold of preferred-label rows."""
    mapping: dict[str, str] = {}
    for row in rows or []:
        mapping.setdefault(_code_text((row or {}).get("code")), (row or {}).get("label") or "")
    return mapping


def _code_text(value: Any) -> str:
    """None-aware code rendering: ``0`` is a valid code, only ``None`` is absent."""
    return "" if value is None else str(value)


def canonical_row_id(domain: str, row: dict | None) -> str:
    """Canonical selectable ID of a rendered row for a registered domain.

    Uses the domain's approved output alias (never title, customer name, or
    a stringified missing value). UUID/datetime/Decimal transport values are
    normalized to their canonical string form at this adaptation boundary so
    rendered rows and stored IDs compare equal. Returns ``""`` when the row
    carries no usable identity.

    Opportunity/Lead IDs are source GUIDs: structural validation accepts any
    UUID version (no version-bit rewriting) and UUID objects via ``str()``.
    Incident TicketNumber has its own business-key contract and never uses
    GUID validation. Non-GUID values carry no usable identity for these
    domains and yield ``""`` (callers clarify instead of inventing an ID).
    """
    from app.services import domain_registry

    if not isinstance(row, dict):
        return ""
    spec = domain_registry.get_domain(domain)
    key = (spec.id_output_key if spec is not None else "") or ""
    if not key:
        return ""
    value = row.get(key)
    if value is None:
        return ""
    # UUID objects (DB driver) normalize via str() without version coercion.
    try:
        import uuid as _uuid

        if isinstance(value, _uuid.UUID):
            value = str(value)
    except Exception:
        pass
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    if not text or text.lower() in ("none", "nan", "بدون شماره"):
        return ""
    if domain in ("opportunity", "lead") and not _is_valid_domain_guid(text):
        return ""
    return text


_GUID_RE = re.compile(
    r"^\{?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\}?$"
)


def _is_valid_domain_guid(text: str) -> bool:
    """Structural GUID validation without UUID-version restrictions.

    Accepts any version/variant (never rewrites version bits); brace-wrapped
    forms are accepted. UUID objects are normalized via ``str()`` upstream.
    Anything else — including opaque legacy IDs — is not a usable mapped
    Dynamics primary ID.
    """
    t = (text or "").strip()
    if not t:
        return False
    return bool(_GUID_RE.match(t))


# Grammatical scope wrappers that are never part of a candidate name.
# Stripped only at the very start of a candidate (leading position), so a
# legitimate «برای» inside a company name is never touched. Normalization is
# candidate discovery only: canonical identity and authorization still come
# from the DB-backed resolution path.
_LEADING_WRAPPER_RE = re.compile(
    r"^(?:برای|براي|درباره|درباره‌ی|در\s*مورد|راجع\s*(?:به)?|نسبت\s*به)[\s\u200c]+",
    re.IGNORECASE,
)


def strip_grammatical_wrapper(value: str) -> str:
    """Remove leading grammatical wrappers («برای X» -> «X»)."""
    text = (value or "").strip()
    while True:
        updated = _LEADING_WRAPPER_RE.sub("", text).strip()
        if updated == text:
            return text
        text = updated


def _strip_referential_determiner(name: str) -> str:
    """Remove a leading referential determiner («همین/این/...») from a name.

    «همین بتا» -> «بتا»; a lone determiner -> ``""`` (marker-only
    referential span, resolved against session context).
    """
    return re.sub(
        r"^(?:همین|این|آن|اون|فعلی|قبلی)\b[\s\u200c]*", "",
        (name or "").strip(), flags=re.IGNORECASE,
    ).strip()


def _is_bare_referential(text: str) -> bool:
    """True when a span names no entity beyond markers/determiners.

    «همین», «همین مشتری» -> True (session-context reference);
    «همین مشتری بتا», «بتا» -> False (explicit content routes normally).
    """
    cleaned = re.sub(
        r"\b(?:شرکت|مشتری|customer)\b", " ",
        (text or ""), flags=re.IGNORECASE,
    )
    cleaned = _strip_referential_determiner(cleaned)
    return not " ".join(cleaned.split())


def _resolve_list_entity(rest: str) -> tuple[str | None, str]:
    """Best-effort ``(kind, name)`` for an N-latest entity span (no DB).

    Shared by the valid and invalid-count paths so a count clarification can
    retain the customer the user named. A marker-only referential span
    («همین مشتری») yields ``("referential", "")`` so the caller resolves it
    against session context instead of querying globally. ``(None, "")``
    when no entity span is identifiable.
    """
    rest = (rest or "").strip()
    if not rest:
        return None, ""
    if _CUSTOMER_MARKER_RE.search(rest):
        name = _strip_referential_determiner(
            normalize_customer_name(_CUSTOMER_MARKER_RE.sub(" ", rest)))
        if name:
            return ("customer", name)
        if _REFERRAL_RE.search(rest):
            return ("referential", "")
        return None, ""
    if any(h in rest for h in IncidentSqlService._OWNER_HONORIFICS):
        name = normalize_person_name(rest)
        return ("owner", name) if name else (None, "")
    candidate = _candidate_name(rest)
    return ("candidate", candidate) if candidate else (None, "")


class IncidentSqlService:
    def __init__(self, settings: Settings | None = None, client: SqlClient | None = None) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def _sql(self) -> SqlClient:
        if self._client is None:
            self._client = SqlClient(self._settings)
        return self._client

    def _database(self) -> str | None:
        return (self._settings.sql_default_database or self._settings.sql_database or "").strip() or None

    @staticmethod
    def _norm_domain(value) -> str:
        return str(value or "").strip().lower().replace("ي", "ی").replace("ك", "ک")

    @staticmethod
    def resolve_domain_table(word) -> str:
        """Map a Persian domain word to a real table name (dict lookup)."""
        return _DOMAIN_TABLES.get(IncidentSqlService._norm_domain(word), word)

    @staticmethod
    def resolve_domain_column(word) -> str:
        """Map a Persian domain column word to a column role (dict lookup)."""
        return _DOMAIN_COLUMNS.get(IncidentSqlService._norm_domain(word), word)

    def _mapping(self, table=None) -> tuple[str, str, dict[str, str]]:
        client = self._sql()
        database = self._database()
        spec = table if table is not None else (self._settings.sql_default_table or "incident")
        table = client.resolve_table(IncidentSqlService.resolve_domain_table(spec), database=database)
        info = client.schema(table, database=database)
        if not info or not info.columns:
            raise ValueError("Schema جدول incident قابل خواندن نیست.")
        actual = {str(c["name"]).lower(): str(c["name"]) for c in info.columns if c.get("name")}
        mapping = {}
        for key, candidates in _COLUMN_CANDIDATES.items():
            for candidate in candidates:
                if candidate.lower() in actual:
                    mapping[key] = actual[candidate.lower()]
                    break
        # A table is usable when at least one role is recognized. The old
        # ticket/customer-only guard rejected non-incident tables such as
        # LeadBase (no TicketNumber/CustomerIdName), breaking every lead tool.
        if not mapping:
            raise ValueError("هیچ ستون شناخته‌شده‌ای در schema جدول پیدا نشد.")
        return table, client.qualified_table(table, database=database), mapping

    @staticmethod
    def _qi(value: str) -> str:
        return "[" + value.replace("]", "]]" ) + "]"

    def _date_clause(
        self,
        columns: dict[str, str],
        start_date: date | str | None,
        end_date: date | str | None,
    ) -> tuple[str, list[str]]:
        """Parameterized half-open CreatedOn predicate shared by every tool."""
        if not start_date or not end_date:
            return "", []
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول incident پیدا نشد.")
        start = date.fromisoformat(start_date) if isinstance(start_date, str) else start_date
        end = date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
        if end <= start:
            return " AND 1 = 0", []
        created = self._qi(columns["created"])
        return f" AND {created} >= ? AND {created} < ?", [start.isoformat(), end.isoformat()]

    def _where_range(
        self,
        columns: dict[str, str],
        start_date: date | str | None,
        end_date: date | str | None,
    ) -> tuple[str, list[str]]:
        clause, params = self._date_clause(columns, start_date, end_date)
        return (" WHERE 1 = 1" + clause if clause else ""), params

    @staticmethod
    def extract_ticket(question: str) -> str | None:
        match = _TICKET_RE.search(question or "")
        return match.group(1).upper() if match else None

    @staticmethod
    def extract_limit(question: str, default: int = 5) -> int:
        match = _NUMBER_RE.search(_normalize_digits(question))
        return max(1, min(int(match.group(1)), 50)) if match else default

    @staticmethod
    def extract_latest_limit(question: str) -> int:
        """Rows a "latest" request asks for: explicit N, otherwise exactly 1.

        Bug A: the old shared ``extract_limit(default=5)`` made a singular
        "آخرین تیکت" return five rows. A latest request only gets more than one
        row when the question actually names a number.
        """
        q = _normalize_digits(question)
        match = _LATEST_COUNT_RE.search(q) or _COUNT_SUBJECT_RE.search(q)
        if match:
            return max(1, min(int(match.group(1)), 50))
        return 1

    @staticmethod
    def extract_latest_field(question: str) -> str | None:
        """Single field asked *of* the latest record, e.g. "مالک آخرین تیکت".

        Returns a mapping key (``customer``/``owner``/...) only when the field
        word precedes the latest-term and no explicit row count is present, so
        "آخرین ۳ تیکت را با عنوان و تاریخ بگو" still lists three full rows.
        """
        q = _normalize_digits(question)
        latest = _LATEST_TERMS_RE.search(q)
        if not latest:
            return None
        if _LATEST_COUNT_RE.search(q) or _COUNT_SUBJECT_RE.search(q):
            return None
        prefix = q[: latest.start()]
        for key, terms in _LATEST_FIELD_TERMS:
            if any(term in prefix for term in terms):
                return key
        return None

    @staticmethod
    def extract_comparison_names(question: str) -> tuple[str, str] | None:
        """Two entity names from comparison questions, order-agnostic.

        Handles both:
        - "مقایسه کن نیرو فراب و مدیران صنعت را از نظر تعداد تیکت" (verb at end)
        - "نیرو فراب و مدیران صنعت را از نظر تعداد تیکت مقایسه کن" (verb at end)
        - "بین مائده خراسانی و حسین نظری چه کسی تیکت بیشتری دارد؟" (standard pattern)
        - "مقایسه نیرو فراب و مدیران صنعت" (verb first)

        Excludes verb/question words from names: مقایسه، کن، از، نظر، تعداد، تیکت، را، راجع، بین
        """
        question_clean = _clean_question_value(question)
        
        # Try the standard regex pattern first (for "بین A و B..." patterns)
        match = _COMPARE_RE.search(question_clean)
        if match:
            first = normalize_person_name(match.group(1))
            second = normalize_person_name(match.group(2))
            if not first or not second or first == second:
                return None
            return first, second
        
        # Fallback: order-agnostic extraction for comparison questions
        # Check if this is a comparison question by looking for comparison keywords
        compare_keywords = ("مقایسه", "مقایسه کن", "بین")
        has_compare = any(kw in question_clean for kw in compare_keywords)
        if not has_compare:
            return None
        
        # Remove comparison keywords and question words from the text for name extraction
        # Words that should NEVER be part of entity names
        exclude_words = ("مقایسه", "کن", "از", "نظر", "تعداد", "تیکت", "را", "راجع", "بین", "چه", "کسی", "کی", "کدام", "کدوم", "بیشتر", "کمتر", "اختلاف", "تفاوت", "فرق", "دارد", "داره", "است", "هست", "میباشد")
        
        # Normalize the question for extraction: remove punctuation, extra spaces
        work_text = question_clean
        for w in exclude_words:
            # Replace each exclude word with space to avoid gluing adjacent words
            work_text = re.sub(rf"\b{re.escape(w)}\b", " ", work_text, flags=re.IGNORECASE)
        
        work_text = " ".join(work_text.split())
        
        # Find two names separated by "و" or "با"
        # Pattern: capture everything before "و"/"با" and after, but stop at end
        fallback_match = re.search(
            r"(.+?)\s+(?:و|با)\s+(.+)$",
            work_text, re.IGNORECASE,
        )
        if fallback_match:
            first_raw = fallback_match.group(1).strip()
            second_raw = fallback_match.group(2).strip()
            
            # Normalize each name
            first = normalize_person_name(first_raw)
            second = normalize_person_name(second_raw)
            
            if not first or not second or first == second:
                return None
            return first, second
        
        return None

    def get_incident_by_ticket(self, ticket_number: str) -> tuple[dict[str, Any] | None, dict]:
        table, qualified, columns = self._mapping()
        select = self._select_list(columns)
        sql = f"SELECT TOP 1 {select} FROM {qualified} WHERE {self._qi(columns['ticket'])} = ?"
        return self._execute_one(sql, [ticket_number], table)

    def count_incidents(self, start_date=None, end_date=None) -> tuple[int, dict]:
        table, qualified, columns = self._mapping()
        if "incident_id" not in columns:
            raise ValueError("ستون شناسه (incident_id) در schema جدول incident پیدا نشد.")
        id_col = self._qi(columns["incident_id"])
        where, params = self._where_range(columns, start_date, end_date)
        sql = f"SELECT COUNT_BIG({id_col}) AS [total_count] FROM {qualified}{where}"
        try:
            result, meta = self._execute(sql, params, table, max_rows=1)
        except (AttributeError, TypeError):
            # The shared adapters inspect payload shape before returning.
            # Keep malformed count payloads controlled at this method's boundary.
            raise ValueError("نتیجهٔ شمارش معتبر دریافت نشد.") from None
        if (not isinstance(meta, dict) or meta.get("query_executed") is not True
                or not isinstance(result, list) or len(result) != 1
                or not isinstance(result[0], dict)):
            raise ValueError("نتیجهٔ شمارش معتبر دریافت نشد.")
        count = result[0].get("total_count")
        if type(count) is not int or count < 0:
            raise ValueError("مقدار شمارش معتبر دریافت نشد.")
        return count, meta

    def latest_incidents(self, n: int = 5, start_date=None, end_date=None) -> tuple[list[dict], dict]:
        table, qualified, columns = self._mapping()
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول incident پیدا نشد.")
        limit = max(1, min(int(n), 50))
        where, params = self._where_range(columns, start_date, end_date)
        order = f"ORDER BY {self._qi(columns['created'])} DESC"
        if "ticket" in columns:
            order += f", {self._qi(columns['ticket'])} DESC"
        # A latest-ticket list needs identity, number, title and creation time.
        # Rich detail/owner/customer reads have separate explicit operations.
        projection = {key: column for key, column in columns.items()
                      if key in ('incident_id', 'ticket', 'title', 'created')}
        sql = f"SELECT TOP {limit} {self._select_list(projection)} FROM {qualified}{where} {order}"
        return self._execute(sql, params, table, max_rows=limit)

    def latest_incident_field(self, field_key: str, start_date=None, end_date=None) -> tuple[dict | None, str, dict]:
        """Return the single latest row plus the requested field key.

        Bug A: "شرکتِ آخرین تیکت" / "مالک آخرین تیکت" must be TOP 1 and answer
        with that one field, never a five-row list.
        """
        table, qualified, columns = self._mapping()
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول incident پیدا نشد.")
        resolved = field_key if field_key in columns else "ticket"
        where, params = self._where_range(columns, start_date, end_date)
        order = f"ORDER BY {self._qi(columns['created'])} DESC"
        if "ticket" in columns:
            order += f", {self._qi(columns['ticket'])} DESC"
        sql = (
            f"SELECT TOP 1 {self._select_list(columns)} FROM {qualified}{where} "
            f"{order}"
        )
        row, meta = self._execute_one(sql, params, table)
        return row, resolved, meta

    def latest_incident_by_entity(self, field_key: str, name: str, start_date=None, end_date=None, customer_id: str | None = None, customer_type: int | None = None) -> tuple[dict[str, Any] | None, dict]:
        """Latest incident filtered by an owner/customer name (parameterized equality or LIKE).

        ``field_key`` is ``"owner"`` or ``"customer"``. Returns the single latest
        matching row, or ``None`` when no entity matches. The caller must render
        a clear «پیدا نشد» message and MUST NOT fall back to an unfiltered latest
        (that would silently answer for the whole system instead of the entity).
        """
        _t, _q, columns = self._mapping()
        if field_key not in columns:
            raise ValueError("ستون مالک یا مشتری در schema جدول incident پیدا نشد.")
        return self.latest_by("incident", field_key, name, start_date, end_date, customer_id=customer_id, customer_type=customer_type)

    def distinct_entity_lists(self) -> tuple[list[str], list[str]]:
        """Return ``(distinct_owners, distinct_customers)``, cached with a TTL.

        The lists are the source of truth for disambiguating a bare entity
        candidate («نیرو فراب») against the actual CRM names, so owner/customer
        is decided by data rather than by wording heuristics. Cache identity
        includes the datasource host (no secrets) so same-named databases on
        different sources never collide.
        """
        t = self.resolve_domain_table(self._settings.sql_default_table or "incident")
        try:
            _host = str(getattr(self._settings, "sql_host", "") or "").strip().lower()
        except Exception:
            _host = ""
        if getattr(self._settings, "pilot_mode", False):
            # In pilot mode, data cache for entity lists is disabled to prevent cross-tenant data bleed
            return (self.distinct_values(t, "owner"), self.distinct_values(t, "customer"))

        cache_key = f"{_host}::{self._database() or ''}::{t}"
        now = time.monotonic()
        with _ENTITY_LIST_CACHE_LOCK:
            item = _ENTITY_LIST_CACHE.get(cache_key)
            if item is not None and now < item[0]:
                return item[1]
        owners = self.distinct_values(t, "owner")
        customers = self.distinct_values(t, "customer")
        result = (owners, customers)
        with _ENTITY_LIST_CACHE_LOCK:
            _ENTITY_LIST_CACHE[cache_key] = (now + _ENTITY_LIST_TTL_SECONDS, result)
        return result

    def distinct_values(self, table, field_key: str) -> list[str]:
        """DISTINCT values of a column role in ``table`` (table-agnostic)."""
        field_key = IncidentSqlService.resolve_domain_column(field_key)
        t, qualified, columns = self._mapping(table)
        if field_key not in columns:
            return []
        column = self._qi(columns[field_key])
        # Frequency order is meaningful to fuzzy resolution: when two names
        # have the same score, prefer the one actually used more often, then
        # the shorter spelling. This still returns one row per name.
        sql = (
            f"SELECT {column} AS [v], COUNT(*) AS [n] FROM {qualified} "
            f"WHERE {column} IS NOT NULL AND LTRIM(RTRIM({column})) <> '' "
            f"GROUP BY {column} ORDER BY COUNT(*) DESC, LEN({column}) ASC, {column} ASC"
        )
        rows, _meta = self._execute(sql, [], t, max_rows=2000)
        return [str(r.get("v")) for r in rows if r.get("v")]

    # ---- Table-agnostic primitive tools -----------------------------------
    @staticmethod
    def _normalize_entity_value(field_key: str, value: str) -> str:
        if field_key in ("owner", "modified_by"):
            return normalize_person_name(value)
        return normalize_customer_name(value)

    def count_by(self, table, filter_col, value, start_date=None, end_date=None) -> tuple[int, dict]:
        """Count rows in ``table`` where ``filter_col`` equals the normalized value (parameterized exact match)."""
        t, qualified, columns = self._mapping(table)
        field_key = IncidentSqlService.resolve_domain_column(filter_col)
        if field_key == "customer":
            raise ValueError(f"شمارش مشتری‌محور در جدول {table} مستلزم استفاده از شناسه کانونیکال (count_by_customer) است و جستجوی نامی مجاز نمی‌باشد.")
        if field_key not in columns:
            raise ValueError("ستون فیلتر در schema جدول پیدا نشد.")
        normalized = self._normalize_entity_value(field_key, value)
        if not normalized:
            raise ValueError("نام فیلتر قابل تشخیص نیست.")
        expression = self._normalized_sql_expression(columns[field_key])
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        sql = f"SELECT COUNT(*) AS [total_count] FROM {qualified} WHERE {expression} LIKE ? ESCAPE N'\\'{date_clause}"
        rows, meta = self._execute(sql, [_exact_like_param(normalized), *date_params], t, max_rows=1)
        return int((rows[0] if rows else {}).get("total_count") or 0), meta

    def latest_by(self, table, filter_col, value, start_date=None, end_date=None, customer_id: str | None = None, customer_type: int | None = None) -> tuple[dict[str, Any] | None, dict]:
        """Latest row in ``table`` with exact normalized scope match (parameterized)."""
        t, qualified, columns = self._mapping(table)
        field_key = IncidentSqlService.resolve_domain_column(filter_col)
        if field_key not in columns:
            raise ValueError("ستون فیلتر در schema جدول پیدا نشد.")
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول پیدا نشد.")
        selected = [key for key in ("ticket", "title", "description", "created", "owner", "customer", "customer_id", "status", "state") if key in columns]
        select = ", ".join(f"{self._qi(columns[key])} AS [{key}]" for key in selected)
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        order = f" ORDER BY {self._qi(columns['created'])} DESC"
        if "ticket" in columns:
            order += f", {self._qi(columns['ticket'])} DESC"
        elif "opportunity_id" in columns:
            order += f", {self._qi(columns['opportunity_id'])} DESC"
        elif "incident_id" in columns:
            order += f", {self._qi(columns['incident_id'])} DESC"

        if field_key == "customer":
            if "customer_id" not in columns:
                raise ValueError(f"ستون شناسه مشتری (customer_id) در schema جدول {table} پیدا نشد.")
            norm_cid = normalize_canonical_guid(customer_id)
            if not norm_cid:
                raise ValueError(f"شناسه یکتای معتبر مشتری (customer_id GUID) برای بازیابی آخرین رکورد {table} الزامی است.")
            id_col = self._qi(columns["customer_id"])
            where_parts = [f"{id_col} = ?"]
            params: list[Any] = [norm_cid]
            if customer_type is not None and "customer_type" in columns:
                type_col = self._qi(columns["customer_type"])
                where_parts.append(f"{type_col} = ?")
                params.append(customer_type)
            params.extend(date_params)
            sql = f"SELECT TOP 1 {select} FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause}{order}"
            row, meta = self._execute_one(sql, params, t)
            return row, meta

        normalized = self._normalize_entity_value(field_key, value)
        if not normalized:
            raise ValueError("نام فیلتر قابل تشخیص نیست.")
        expression = self._normalized_sql_expression(columns[field_key])
        sql = (
            f"SELECT TOP 1 {select} FROM {qualified} WHERE {expression} LIKE ? ESCAPE N'\\'{date_clause}{order}"
        )
        row, meta = self._execute_one(sql, [_exact_like_param(normalized), *date_params], t)
        # Exact identity enforcement behind the predicate: a row whose scope
        # field does not canonically equal the resolved name is not this
        # scope's latest (never a neighbor's row).
        row_key = "customer" if field_key == "customer" else "owner" if field_key == "owner" else None
        if row is not None and row_key is not None:
            kept = _filter_scope_rows([row], row_key, normalized)
            row = kept[0] if kept else None
        return row, meta

    def latest_incidents_by_entity(self, field_key: str, name: str, limit: int = 5, start_date=None, end_date=None, customer_id: str | None = None, customer_type: int | None = None) -> tuple[list[dict], dict]:
        """N latest rows for one owner/customer, newest first (bounded).

        Parameterized ``TOP N ... ORDER BY CreatedOn DESC`` with ``1 <= N <= 50``.
        Rows carry the same fields as :meth:`latest_by` (including status/state
        codes when the projection exposes them) so follow-ups and list answers
        never need a second per-row query.
        """
        t, qualified, columns = self._mapping("incident")
        resolved_key = IncidentSqlService.resolve_domain_column(field_key)
        if resolved_key == "customer":
            if "customer_id" not in columns:
                raise ValueError("ستون شناسه مشتری (customer_id) در schema جدول incident پیدا نشد.")
            norm_cid = normalize_canonical_guid(customer_id)
            if not norm_cid:
                raise ValueError("شناسه یکتای معتبر مشتری (customer_id GUID) برای بازیابی تیکت‌ها الزامی است.")
            return self.list_by_customer(name, limit=limit, customer_id=norm_cid, customer_type=customer_type, start_date=start_date, end_date=end_date)
        if resolved_key not in columns:
            raise ValueError("ستون فیلتر در schema جدول پیدا نشد.")
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول پیدا نشد.")
        normalized = self._normalize_entity_value(resolved_key, name)
        if not normalized:
            raise ValueError("نام فیلتر قابل تشخیص نیست.")
        limit = max(1, min(int(limit or 10), 20))
        selected = [key for key in ("ticket", "title", "description", "created", "owner", "customer", "status", "state") if key in columns]
        select = ", ".join(f"{self._qi(columns[key])} AS [{key}]" for key in selected)
        expression = self._normalized_sql_expression(columns[resolved_key])
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        # Deterministic secondary key: equal timestamps keep a stable order so
        # displayed ordinals stay bound to the same tickets across turns.
        order = f" ORDER BY {self._qi(columns['created'])} DESC"
        if "ticket" in columns:
            order += f", {self._qi(columns['ticket'])} DESC"
        sql = (
            f"SELECT TOP {limit} {select} FROM {qualified} WHERE {expression} LIKE ? ESCAPE N'\\'{date_clause}{order}"
        )
        rows, meta = self._execute(sql, [_exact_like_param(normalized), *date_params], t, max_rows=limit)
        row_key = "customer" if resolved_key == "customer" else "owner" if resolved_key == "owner" else None
        if row_key is not None:
            rows = _filter_scope_rows(rows, row_key, normalized)
        return rows, meta

    def incident_status_labels(self, codes) -> dict[str, str]:
        """Decode incident StatusCode values via StringMap (catalog-driven).

        One preferred row per code (Persian LangId 1065 first): the result
        cannot mix languages across codes or lose a code to row-budget
        truncation. Unknown codes map to themselves at call sites; an empty
        input issues no SQL at all.
        """
        return self._optionset_labels(codes, "incident_status", "incident")

    def resolve_object_type_code(self, domain: str) -> int:
        """Approved ObjectTypeCode for a registered deterministic domain.

        Starts from the allowlisted domain registry, takes the domain's
        approved logical entity/object binding, and resolves it through the
        trusted catalog binding. Unknown domains, unregistered entities, or
        catalog mismatches fail closed (``KeyError``/``ValueError``) so a
        lookup can never silently query another entity's StringMap rows.
        User input must never supply an ObjectTypeCode, table, or attribute.
        """
        from app.services import domain_registry

        spec = domain_registry.get_domain(domain)
        if spec is None:
            raise KeyError(f"unregistered domain: {domain!r}")
        logical = (spec.object_type or spec.key or "").strip().lower()
        if not logical:
            raise ValueError(f"domain {spec.key!r} has no approved entity binding")
        return int(catalog.object_type_code(logical))

    def resolve_option_labels(
        self,
        domain: str,
        attribute_name: str,
        codes,
        *,
        language_preference: tuple[int, ...] = (1065, 1033),
    ) -> dict[str, str]:
        """General StringMap resolver for registered deterministic domains.

        Lookup identity: datasource/database + registered domain/logical
        entity + resolved ObjectTypeCode + approved attribute name + code +
        language preference. At most one preferred row per requested code
        (approved language order, then a stable tie-break). ``0`` is a valid
        code; only ``None`` means absent. Empty input issues no SQL. Unknown
        domains, unapproved attributes, or metadata mismatches fail closed
        (never another entity's rows). Metadata/source errors propagate to
        the caller (distinct from "no mapping exists").
        """
        from app.services import domain_registry

        spec = domain_registry.get_domain(domain)
        if spec is None:
            raise KeyError(f"unregistered domain: {domain!r}")
        approved_attr = (spec.status_attribute or "statuscode").strip().lower()
        if not attribute_name or str(attribute_name).strip().lower() != approved_attr:
            raise ValueError(
                f"attribute {attribute_name!r} is not approved for domain {spec.key!r}")
        wanted = {_code_text(c) for c in (codes or []) if c is not None}
        wanted = {c for c in wanted if c != ""}
        if not wanted:
            return {}
        obj_code = self.resolve_object_type_code(spec.key)
        mapping = self._approved_option_mapping(
            spec.key, obj_code, approved_attr,
            language_preference=language_preference)
        return {c: mapping[c] for c in wanted if c in mapping}

    def _approved_option_mapping(
        self, domain: str, obj_code: int, attr_name: str, *,
        language_preference: tuple[int, ...] = (1065, 1033),
    ) -> dict[str, str]:
        """Complete approved mapping for ``(ObjectTypeCode, AttributeName)``.

        The full mapping is loaded once per datasource/database + domain +
        ObjectTypeCode + attribute + language preference (bounded TTL cache,
        clearable/injectable for tests) and filtered in memory, so one code's
        language rows can never consume another code's row budget. Values are
        parameterized; identifiers come only from validated metadata.
        Cache identity includes the datasource host (no secrets) so two
        sources with the same database name never collide.
        """
        database = self._database() or ""
        try:
            _host = str(getattr(self._settings, "sql_host", "") or "").strip().lower()
        except Exception:
            _host = ""
        key = (_host, database, str(domain), int(obj_code), str(attr_name).lower(),
               tuple(int(l) for l in language_preference))
        now = time.monotonic()
        with _OPTIONSET_CACHE_LOCK:
            item = _OPTIONSET_CACHE.get(key)
            if item is not None and now < item[0]:
                return dict(item[1])
        client = self._sql()
        sm_table = client.resolve_table("stringmap", database=database or None)
        sm = client.qualified_table(sm_table, database=database or None)
        # Full-map load: no IN filter, one preferred row per AttributeValue.
        # The language ranking is built from the approved preference (this
        # deployment: 1065 first, 1033 second); only validated integers are
        # interpolated, values stay parameterized.
        langs = tuple(int(language) for language in language_preference) or (1065, 1033)
        sql = _full_map_label_sql(sm, langs)
        rows, _meta = self._execute(sql, [obj_code, attr_name], sm_table, max_rows=5000)
        mapping = _fold_label_rows(rows)
        with _OPTIONSET_CACHE_LOCK:
            _OPTIONSET_CACHE[key] = (now + _OPTIONSET_CACHE_TTL_SECONDS, dict(mapping))
        return mapping

    def _optionset_labels(self, codes, optionset_name: str, object_fallback: str) -> dict[str, str]:
        """Shared preferred-label decode for one domain's status codes.

        Backward-compatible entry point: allowlisted ``incident_status`` /
        ``opportunity_status`` / ``lead_status`` names delegate to the general
        :meth:`resolve_option_labels` contract (exactly one preferred row per
        code, Persian first). Empty input issues no SQL.
        """
        domain = str(optionset_name or "").rsplit("_status", 1)[0] or object_fallback
        try:
            return self.resolve_option_labels(domain, "statuscode", codes)
        except (KeyError, ValueError):
            # Failing closed would break historical callers that pass the
            # raw optionset name; fall back to the catalog-pinned lookup for
            # the three approved optionsets only, anything else re-raises.
            if optionset_name not in ("incident_status", "opportunity_status", "lead_status"):
                raise
            wanted = {_code_text(c) for c in (codes or []) if c is not None}
            wanted = {c for c in wanted if c != ""}
            if not wanted:
                return {}
            cfg = catalog.optionset(optionset_name)
            obj_code = catalog.object_type_code(cfg.get("object_type") or object_fallback)
            attr_name = cfg.get("attribute") or "statuscode"
            client = self._sql()
            database = self._database()
            sm_table = client.resolve_table("stringmap", database=database)
            sm = client.qualified_table(sm_table, database=database)
            placeholders = ", ".join(["?"] * len(wanted))
            sql = _preferred_label_sql(sm, placeholders)
            rows, _meta = self._execute(
                sql,
                [obj_code, attr_name, *[int(c) for c in wanted]],
                sm_table,
                max_rows=len(wanted),
            )
            labels: dict[str, str] = {}
            for r in rows:
                labels.setdefault(_code_text(r.get("code")), r.get("label") or "")
            return labels

    def tickets_by_status_counts(self, customer_name: str, customer_id: str | None = None, customer_type: int | None = None) -> tuple[list[tuple[str, int]], dict]:
        """Per-status ticket counts for one customer (parameterized GROUP BY).

        Returns ``[([fa]label or code, count)]`` ordered by count descending,
        with labels decoded through the same StringMap lookup. A second
        element carries the group-query meta. Raises like the other tools
        when the projection lacks the needed columns.
        """
        t, qualified, columns = self._mapping("incident")
        if "customer_id" not in columns:
            raise ValueError("ستون شناسه مشتری (customer_id) در schema جدول incident پیدا نشد.")
        norm_cid = normalize_canonical_guid(customer_id)
        if not norm_cid:
            raise ValueError("شناسه یکتای معتبر مشتری (customer_id با فرمت معتبر GUID) برای تفکیک وضعیت تیکت‌ها الزامی است.")
        if "status" not in columns:
            raise ValueError("ستون وضعیت در schema جدول incident پیدا نشد.")
        id_col = self._qi(columns["customer_id"])
        where_parts = [f"{id_col} = ?"]
        params: list[Any] = [norm_cid]
        if customer_type is not None and "customer_type" in columns:
            type_col = self._qi(columns["customer_type"])
            where_parts.append(f"{type_col} = ?")
            params.append(customer_type)
        status_col = self._qi(columns["status"])
        sql = (
            f"SELECT {status_col} AS [code], COUNT(*) AS [n] FROM {qualified} "
            f"WHERE {' AND '.join(where_parts)} "
            f"GROUP BY {status_col} ORDER BY COUNT(*) DESC, {status_col} ASC"
        )
        rows, meta = self._execute(sql, params, t, max_rows=50)
        codes = {str(r.get("code")) for r in rows if r.get("code") is not None}
        labels = self.incident_status_labels(codes)
        breakdown = [
            (labels.get(str(r.get("code")), str(r.get("code"))), int(r.get("n") or 0))
            for r in rows
        ]
        return breakdown, meta

    def top_by(self, table, group_col, order: str = "desc", limit: int = 10, start_date=None, end_date=None) -> tuple[list[dict], dict]:
        """Rank ``group_col`` values in ``table`` by count (parameterized)."""
        t, qualified, columns = self._mapping(table)
        field_key = IncidentSqlService.resolve_domain_column(group_col)
        if field_key not in columns:
            raise ValueError("ستون گروه در schema جدول پیدا نشد.")
        limit = max(1, min(int(limit), 50))
        order = "asc" if (order or "").strip().lower() == "asc" else "desc"
        direction = "ASC" if order == "asc" else "DESC"
        col = self._qi(columns[field_key])
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        sql = (
            f"SELECT TOP {limit} {col} AS [{field_key}], COUNT(*) AS [ticket_count] "
            f"FROM {qualified} WHERE {col} IS NOT NULL AND LTRIM(RTRIM({col})) <> ''{date_clause} "
            f"GROUP BY {col} ORDER BY COUNT(*) {direction}, {col} ASC"
        )
        return self._execute(sql, date_params, t, max_rows=limit)

    def date_range_count(self, table, start_date: date | str, end_date: date | str) -> tuple[int, dict]:
        """Count rows in ``table`` inside a half-open CreatedOn range."""
        t, qualified, columns = self._mapping(table)
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول پیدا نشد.")
        start = date.fromisoformat(start_date) if isinstance(start_date, str) else start_date
        end = date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
        if end <= start:
            raise ValueError("انتهای بازه تاریخ باید بعد از ابتدای آن باشد.")
        created = self._qi(columns["created"])
        sql = f"SELECT COUNT(*) AS [total_count] FROM {qualified} WHERE {created} >= ? AND {created} < ?"
        rows, meta = self._execute(sql, [start.isoformat(), end.isoformat()], t, max_rows=1)
        return int((rows[0] if rows else {}).get("total_count") or 0), meta

    def resolve_candidate(self, table, person_col, org_col, candidate) -> tuple[str, str | None, bool]:
        """Resolve a candidate against a table's person/org name lists."""
        person_col = IncidentSqlService.resolve_domain_column(person_col)
        org_col = IncidentSqlService.resolve_domain_column(org_col)
        owners = self.distinct_values(table, person_col)
        customers = self.distinct_values(table, org_col)
        return _resolve_with_lists(None, candidate, owners, customers)

    def list_by_date_range(self, start_date: date | str, end_date: date | str, limit: int = 50) -> tuple[list[dict], dict]:
        """List (not just count) the incidents inside a half-open date range."""
        table, qualified, columns = self._mapping()
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول incident پیدا نشد.")
        start = date.fromisoformat(start_date) if isinstance(start_date, str) else start_date
        end = date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
        if end <= start:
            raise ValueError("انتهای بازه تاریخ باید بعد از ابتدای آن باشد.")
        limit = max(1, min(int(limit), 50))
        selected = [key for key in ("ticket", "title", "created", "owner", "customer") if key in columns]
        select = ", ".join(f"{self._qi(columns[key])} AS [{key}]" for key in selected)
        created = self._qi(columns["created"])
        order = f"ORDER BY {created} DESC"
        if "ticket" in columns:
            order += f", {self._qi(columns['ticket'])} DESC"
        sql = (
            f"SELECT TOP {limit} {select} FROM {qualified} "
            f"WHERE {created} >= ? AND {created} < ? {order}"
        )
        return self._execute(sql, [start.isoformat(), end.isoformat()], table, max_rows=limit)

    def average_incidents_per_customer(self, start_date=None, end_date=None) -> tuple[float, int, int, dict]:
        """Average incidents per customer = total rows / distinct customers."""
        table, qualified, columns = self._mapping()
        if "customer" not in columns:
            raise ValueError("ستون مشتری در schema جدول incident پیدا نشد.")
        customer = self._qi(columns["customer"])
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        sql = (
            f"SELECT COUNT(*) AS [total_count], COUNT(DISTINCT {customer}) AS [customer_count] "
            f"FROM {qualified} WHERE {customer} IS NOT NULL AND LTRIM(RTRIM({customer})) <> ''{date_clause}"
        )
        rows, meta = self._execute(sql, date_params, table, max_rows=1)
        row = rows[0] if rows else {}
        total = int(row.get("total_count") or 0)
        customers = int(row.get("customer_count") or 0)
        average = round(total / customers, 2) if customers else 0.0
        return average, total, customers, meta

    def customer_summary(self, customer_name: str, start_date=None, end_date=None, customer_id: str | None = None, customer_type: int | None = None) -> tuple[int, dict | None, dict]:
        """Ticket count + the single latest ticket for one customer (multi-intent)."""
        table, qualified, columns = self._mapping()
        if "customer_id" not in columns:
            raise ValueError("ستون شناسه مشتری (customer_id) در schema جدول incident پیدا نشد.")
        norm_cid = normalize_canonical_guid(customer_id)
        if not norm_cid:
            raise ValueError("شناسه یکتای معتبر مشتری (customer_id با فرمت معتبر GUID) برای خلاصه وضعیت مشتری الزامی است.")
        id_col = self._qi(columns["customer_id"])
        where_parts = [f"{id_col} = ?"]
        base_params: list[Any] = [norm_cid]
        if customer_type is not None and "customer_type" in columns:
            type_col = self._qi(columns["customer_type"])
            where_parts.append(f"{type_col} = ?")
            base_params.append(customer_type)
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        all_params = [*base_params, *date_params]
        count_id_col = self._qi(columns.get("incident_id", "IncidentId"))
        count_sql = f"SELECT COUNT_BIG({count_id_col}) AS [total_count] FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause}"
        rows, meta = self._execute(count_sql, all_params, table, max_rows=1)
        count = int((rows[0] if rows else {}).get("total_count") or 0)
        latest: dict | None = None
        if count and "created" in columns:
            selected = [key for key in ("ticket", "title", "created", "owner", "customer", "customer_id") if key in columns]
            select = ", ".join(f"{self._qi(columns[key])} AS [{key}]" for key in selected)
            order = f"ORDER BY {self._qi(columns['created'])} DESC"
            if "ticket" in columns:
                order += f", {self._qi(columns['ticket'])} DESC"
            elif "incident_id" in columns:
                order += f", {self._qi(columns['incident_id'])} DESC"
            latest_sql = (
                f"SELECT TOP 1 {select} FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause} {order}"
            )
            latest, _latest_meta = self._execute_one(latest_sql, all_params, table)
        return count, latest, meta

    def top_owners_in_year(self, year: int, limit: int = 10) -> tuple[list[dict], int, dict]:
        """Rank owners by ticket count restricted to one calendar year."""
        table, qualified, columns = self._mapping()
        if "owner" not in columns:
            raise ValueError("ستون مالک در schema جدول incident پیدا نشد.")
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول incident پیدا نشد.")
        year = int(year)
        limit = max(1, min(int(limit), 50))
        owner = self._qi(columns["owner"])
        created = self._qi(columns["created"])
        sql = (
            f"SELECT TOP {limit} {owner} AS [owner], COUNT(*) AS [ticket_count] "
            f"FROM {qualified} WHERE {created} >= ? AND {created} < ? "
            f"AND {owner} IS NOT NULL AND LTRIM(RTRIM({owner})) <> '' "
            f"GROUP BY {owner} ORDER BY COUNT(*) DESC, {owner} ASC"
        )
        rows, meta = self._execute(
            sql, [date(year, 1, 1).isoformat(), date(year + 1, 1, 1).isoformat()], table, max_rows=limit,
        )
        return rows, year, meta

    def get_latest_annotation_for_record(
        self, object_id: str, object_type_code: int
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        """Deterministic, latest text note for an entity record from AnnotationBase.

        ORDER BY CreatedOn DESC, AnnotationId DESC guarantees deterministic ordering
        even when timestamps match down to the second.
        Includes the latest note even with an attachment or an empty body.
        """
        norm_id = normalize_canonical_guid(object_id)
        if not norm_id or type(object_type_code) is not int:
            return None, {"error": "invalid_parameters", "object_id": object_id, "object_type_code": object_type_code}

        sql = """
            SELECT TOP 1 [AnnotationId], [Subject], [NoteText], [CreatedOn], [IsDocument]
            FROM [dbo].[AnnotationBase]
            WHERE [ObjectId] = ? AND [ObjectTypeCode] = ?
            ORDER BY [CreatedOn] DESC, [AnnotationId] DESC
        """
        rows, meta = self._execute(sql, [norm_id, object_type_code], "AnnotationBase", 1)
        if not rows:
            return None, {**meta, "found": False}
        return rows[0], {**meta, "found": True}

    def get_ticket_annotations(self, ticket_no: str) -> tuple[list[str], dict]:
        """Fetches notes/resolutions for a ticket from AnnotationBase with deterministic ordering."""
        if not ticket_no or not isinstance(ticket_no, str):
            return [], {}

        sql = """
            SELECT TOP 1 a.[AnnotationId], a.[Subject], a.[NoteText], a.[CreatedOn], a.[IsDocument]
            FROM [dbo].[AnnotationBase] a
            JOIN [dbo].[Incident] i ON a.[ObjectId] = i.[IncidentId]
            WHERE i.[TicketNumber] = ? AND a.[ObjectTypeCode] = ?
            ORDER BY a.[CreatedOn] DESC, a.[AnnotationId] DESC
        """
        rows, meta = self._execute(sql, [ticket_no.strip(), catalog.object_type_code("incident")], "AnnotationBase", 1)
        if not rows:
            return [], {}

        notes = []
        for r in rows:
            note = str(r.get('NoteText') or '').strip()
            if note:
                notes.append(note)

        return notes, {"annotation_count": len(notes)}

    def search_incidents(self, terms: list[str], limit: int = 8, start_date=None, end_date=None) -> tuple[list[dict], dict]:
        """Keyword search over title/description for semantic-ish questions.

        Used as the deterministic evidence source behind a semantic question so
        the answer is grounded in real rows instead of an unrelated count. Every
        term is a bound ODBC parameter; nothing is interpolated.
        """
        table, qualified, columns = self._mapping()
        searchable = [key for key in ("title", "description") if key in columns]
        if not searchable:
            raise ValueError("ستون عنوان/توضیحات در schema جدول incident پیدا نشد.")
        cleaned = [t.strip() for t in (terms or []) if t and len(t.strip()) >= 2][:5]
        if not cleaned:
            raise ValueError("عبارت جست‌وجو از سؤال قابل تشخیص نیست.")
        limit = max(1, min(int(limit), 50))
        selected = [key for key in ("ticket", "title", "description", "created", "owner", "customer") if key in columns]
        select = ", ".join(f"{self._qi(columns[key])} AS [{key}]" for key in selected)
        clauses: list[str] = []
        params: list[Any] = []
        for term in cleaned:
            for key in searchable:
                clauses.append(f"{self._normalized_sql_expression(columns[key])} LIKE ? ESCAPE N'\'")
                params.append(f"%{_escape_like(term.replace('ي', 'ی').replace('ك', 'ک').lower())}%")
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        params.extend(date_params)
        order = f" ORDER BY {self._qi(columns['created'])} DESC" if "created" in columns else ""
        sql = f"SELECT TOP {limit} {select} FROM {qualified} WHERE ({' OR '.join(clauses)}){date_clause}{order}"
        return self._execute(sql, params, table, max_rows=limit)

    def count_by_owner(self, owner_name: str, answered: bool = False, start_date=None, end_date=None) -> tuple[int, str, bool, dict]:
        """Count by Owner; use ModifiedBy only as a disclosed answer proxy."""
        _t, _q, columns = self._mapping()
        field_key = "modified_by" if answered and "modified_by" in columns else "owner"
        if field_key not in columns:
            raise ValueError("ستون مالک یا تغییر‌دهنده در schema جدول incident پیدا نشد.")
        count, meta = self.count_by("incident", field_key, owner_name, start_date, end_date)
        return count, field_key, field_key == "modified_by", meta

    def count_by_customer(self, customer_name: str, customer_id: str | None = None, customer_type: int | None = None, start_date=None, end_date=None, state_codes=()) -> tuple[int, dict]:
        """Count tickets for one customer by customer_id/type equality or normalized parameterized exact match."""
        table, qualified, columns = self._mapping()
        if "customer_id" not in columns:
            raise ValueError("ستون شناسه مشتری (customer_id) در schema جدول incident پیدا نشد.")
        norm_cid = normalize_canonical_guid(customer_id)
        if not norm_cid:
            raise ValueError("شناسه یکتای معتبر مشتری (customer_id با فرمت معتبر GUID) برای شمارش تیکت‌ها الزامی است.")
        id_col = self._qi(columns["customer_id"])
        where_parts = [f"{id_col} = ?"]
        params: list[Any] = [norm_cid]
        if customer_type is not None and "customer_type" in columns:
            type_col = self._qi(columns["customer_type"])
            where_parts.append(f"{type_col} = ?")
            params.append(customer_type)
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        if state_codes:
            where_parts.append('[StateCode] IN (' + ','.join('?' for _ in state_codes) + ')')
            params.extend(state_codes)
        params.extend(date_params)
        count_id_col = self._qi(columns.get("incident_id", "IncidentId"))
        sql = f"SELECT COUNT_BIG({count_id_col}) AS [total_count] FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause}"
        rows, meta = self._execute(sql, params, table, max_rows=1)
        return int((rows[0] if rows else {}).get("total_count") or 0), meta

    def top_owners(self, limit: int = 10, start_date=None, end_date=None) -> tuple[list[dict], dict]:
        if "owner" not in self._mapping()[2]:
            raise ValueError("ستون مالک در schema جدول incident پیدا نشد.")
        return self.top_by("incident", "owner", "desc", limit, start_date, end_date)

    def list_by_customer(self, customer_name: str, limit: int = 50, customer_id: str | None = None, customer_type: int | None = None, start_date=None, end_date=None, state_codes=()) -> tuple[list[dict], dict]:
        table, qualified, columns = self._mapping()
        if "customer_id" not in columns:
            raise ValueError("ستون شناسه مشتری (customer_id) در schema جدول incident پیدا نشد.")
        norm_cid = normalize_canonical_guid(customer_id)
        if not norm_cid:
            raise ValueError("شناسه یکتای معتبر مشتری (customer_id با فرمت معتبر GUID) برای فهرست تیکت‌ها الزامی است.")
        limit = max(1, min(int(limit), 50))
        # Customer lists are intentionally compact. Do not return the full
        # Description field just to enumerate a customer's tickets.
        selected = [key for key in ("ticket", "title", "created", "owner", "customer_id") if key in columns]
        select = ", ".join(f"{self._qi(columns[key])} AS [{key}]" for key in selected)
        order = f" ORDER BY {self._qi(columns['created'])} DESC" if "created" in columns else ""
        if "ticket" in columns:
            order += f", {self._qi(columns['ticket'])} DESC"
        elif "incident_id" in columns:
            order += f", {self._qi(columns['incident_id'])} DESC"
        date_clause, date_params = self._date_clause(columns, start_date, end_date)

        id_col = self._qi(columns["customer_id"])
        where_parts = [f"{id_col} = ?"]
        params: list[Any] = [norm_cid]
        if customer_type is not None and "customer_type" in columns:
            type_col = self._qi(columns["customer_type"])
            where_parts.append(f"{type_col} = ?")
            params.append(customer_type)
        if state_codes:
            where_parts.append('[StateCode] IN (' + ','.join('?' for _ in state_codes) + ')')
            params.extend(state_codes)
        params.extend(date_params)
        sql = f"SELECT TOP {limit} {select} FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause}{order}"
        return self._execute(sql, params, table, max_rows=limit)

    def count_opportunities_of(self, customer_name: str, statuses: list[int] | None = None, start_date=None, end_date=None, customer_id: str | None = None, customer_type: int | None = None) -> tuple[int, dict]:
        """Count opportunities for one customer by customer_id/type equality or normalized parameterized exact match.

        ``statuses`` filters by StatusCode (e.g., [1, 2] for open, [3] for won).
        """
        t, qualified, columns = self._mapping("opportunity")
        if "customer_id" not in columns:
            raise ValueError("ستون شناسه مشتری (customer_id) در schema جدول opportunity پیدا نشد.")
        norm_cid = normalize_canonical_guid(customer_id)
        if not norm_cid:
            raise ValueError("شناسه یکتای معتبر مشتری (customer_id با فرمت معتبر GUID) برای فرصت‌ها الزامی است.")
        status_col = columns.get("status", "StatusCode")
        where_parts: list[str] = []
        id_col = self._qi(columns["customer_id"])
        where_parts.append(f"{id_col} = ?")
        params: list[Any] = [norm_cid]
        if customer_type is not None and "customer_type" in columns:
            type_col = self._qi(columns["customer_type"])
            where_parts.append(f"{type_col} = ?")
            params.append(customer_type)

        if statuses:
            placeholders = ", ".join(["?"] * len(statuses))
            where_parts.append(f"{self._qi(status_col)} IN ({placeholders})")
            params.extend([int(s) for s in statuses])

        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        params.extend(date_params)

        id_col = self._qi(columns.get("opportunity_id", "OpportunityId"))
        sql = f"SELECT COUNT_BIG({id_col}) AS [total_count] FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause}"
        rows, meta = self._execute(sql, params, t, max_rows=1)
        return int((rows[0] if rows else {}).get("total_count") or 0), meta

    def count_opportunities(self, statuses: list[int] | None = None, start_date=None, end_date=None) -> tuple[int, dict]:
        """Count all opportunities (whole-system) with optional status filter.

        ``statuses`` filters by StatusCode (e.g., [1, 2] for open, [3] for won, [2] for on-hold).
        """
        t, qualified, columns = self._mapping("opportunity")
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        status_clause = ""
        status_params: list[str] = []
        if statuses:
            placeholders = ", ".join(["?"] * len(statuses))
            status_col = self._qi(columns.get("status", "StatusCode"))
            status_clause = f" WHERE {status_col} IN ({placeholders})"
            status_params = [int(s) for s in statuses]
        else:
            status_clause = " WHERE 1 = 1"
        id_col = self._qi(columns.get("opportunity_id", "OpportunityId"))
        sql = f"SELECT COUNT_BIG({id_col}) AS [total_count] FROM {qualified}{status_clause}{date_clause}"
        rows, meta = self._execute(sql, [*status_params, *date_params], t, max_rows=1)
        return int((rows[0] if rows else {}).get("total_count") or 0), meta

    def list_opportunities_of(self, customer_name: str, statuses: list[int] | None = None, limit: int = 10, start_date=None, end_date=None, customer_id: str | None = None, customer_type: int | None = None) -> tuple[list[dict], dict]:
        """List opportunities for one customer with status labels and value handling.

        Returns OpportunityId, Name, CustomerId, StatusCode (with Persian label),
        EstimatedValue (NULL -> «بدون مبلغ»), CreatedOn, CloseBy/ActualCloseDate.
        """
        t, qualified, columns = self._mapping("opportunity")
        if "customer_id" not in columns:
            raise ValueError("ستون شناسه مشتری (customer_id) در schema جدول opportunity پیدا نشد.")
        norm_cid = normalize_canonical_guid(customer_id)
        if not norm_cid:
            raise ValueError("شناسه یکتای معتبر مشتری (customer_id با فرمت معتبر GUID) برای فهرست فرصت‌ها الزامی است.")
        limit = max(1, min(int(limit), 50))
        # Select columns: OpportunityId, Name, CustomerId, StatusCode, EstimatedValue, CreatedOn, CloseBy/ActualCloseDate
        select_parts = []
        select_parts.append(f"{self._qi(columns.get('opportunity_id', 'OpportunityId'))} AS [opportunity_id]")
        select_parts.append(f"{self._qi(columns.get('name', 'Name'))} AS [name]")
        select_parts.append(f"{self._qi(columns.get('customer_id', 'CustomerId'))} AS [customer_id]")
        status_col = columns.get("status", "StatusCode")
        select_parts.append(f"{self._qi(status_col)} AS [status_code]")
        value_col = columns.get("estimated_value", "EstimatedValue")
        select_parts.append(f"{self._qi(value_col)} AS [estimated_value]")
        select_parts.append(f"{self._qi(columns.get('created', 'CreatedOn'))} AS [created_on]")
        # Approved owner label projection (OwnerIdName): present only when the
        # source exposes the verified owner relationship; otherwise the
        # record carries no owner and the caller reports unsupported.
        if "owner" in columns:
            select_parts.append(f"{self._qi(columns['owner'])} AS [owner]")
        close_col = columns.get("close_by") or columns.get("actual_close_date")
        if close_col:
            select_parts.append(f"{self._qi(close_col)} AS [close_date]")
        select = ", ".join(select_parts)

        where_parts: list[str] = []
        id_col = self._qi(columns["customer_id"])
        where_parts.append(f"{id_col} = ?")
        params: list[Any] = [norm_cid]
        if customer_type is not None and "customer_type" in columns:
            type_col = self._qi(columns["customer_type"])
            where_parts.append(f"{type_col} = ?")
            params.append(customer_type)

        if statuses:
            placeholders = ", ".join(["?"] * len(statuses))
            where_parts.append(f"{self._qi(status_col)} IN ({placeholders})")
            params.extend([int(s) for s in statuses])

        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        params.extend(date_params)

        created_col = self._qi(columns.get('created', 'CreatedOn'))
        opp_id_col = self._qi(columns.get('opportunity_id', 'OpportunityId'))
        order = f" ORDER BY {created_col} DESC, {opp_id_col} DESC"
        sql = f"SELECT TOP {limit} {select} FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause}{order}"
        rows, meta = self._execute(sql, params, t, max_rows=limit)
        # Post-process: decode StatusCode via StringMap join, handle NULL EstimatedValue
        if rows:
            status_codes = {str(row.get("status_code")) for row in rows if row.get("status_code") is not None}
            labels = self._optionset_labels(status_codes, "opportunity_status", "opportunity")
            for row in rows:
                code = _code_text(row.get("status_code"))
                row["status_label"] = labels.get(code, code)
                fn = str(row.get("first_name") or "").strip()
                ln = str(row.get("last_name") or "").strip()
                cn = str(row.get("company_name") or "").strip()
                name_part = f"{fn} {ln}".strip() if fn or ln else ""
                if name_part and cn:
                    row["full_name"] = f"{name_part} - {cn}"
                else:
                    row["full_name"] = name_part or cn or "بدون نام"
                val = row.get("estimated_value")
                row["estimated_value_display"] = "بدون مبلغ" if val is None else str(val)
        return rows, meta

    def get_opportunity_by_id(self, opportunity_id: str) -> tuple[dict[str, Any] | None, dict]:
        """Fetch one opportunity by its canonical ID (parameterized, exact).

        Used for ordinal/field follow-ups so «اولی» binds the displayed ID
        instead of re-running a changing list query. Returns ``None`` when
        the ID is unknown; never substitutes another record. A structurally
        invalid GUID is rejected before any SQL (fail-closed, no query).
        """
        t, qualified, columns = self._mapping("opportunity")
        wanted = str(opportunity_id or "").strip()
        if not wanted:
            return None, {"source_type": "opportunity_sql", "query_executed": True}
        if not _is_valid_domain_guid(wanted):
            return None, {"source_type": "opportunity_sql", "query_executed": False,
                           "reason": "invalid_record_id"}
        select_parts = []
        select_parts.append(f"{self._qi(columns.get('opportunity_id', 'OpportunityId'))} AS [opportunity_id]")
        select_parts.append(f"{self._qi(columns.get('name', 'Name'))} AS [name]")
        select_parts.append(f"{self._qi(columns.get('customer_id', 'CustomerId'))} AS [customer_id]")
        status_col = columns.get("status", "StatusCode")
        select_parts.append(f"{self._qi(status_col)} AS [status_code]")
        value_col = columns.get("estimated_value", "EstimatedValue")
        select_parts.append(f"{self._qi(value_col)} AS [estimated_value]")
        select_parts.append(f"{self._qi(columns.get('created', 'CreatedOn'))} AS [created_on]")
        if "owner" in columns:
            select_parts.append(f"{self._qi(columns['owner'])} AS [owner]")
        select = ", ".join(select_parts)
        id_col = self._qi(columns.get("opportunity_id", "OpportunityId"))
        sql = f"SELECT TOP 1 {select} FROM {qualified} WHERE {id_col} = ?"
        rows, meta = self._execute(sql, [wanted], t, max_rows=1)
        row = rows[0] if rows else None
        if row is not None:
            codes = {str(row.get("status_code"))} if row.get("status_code") is not None else set()
            labels = self._optionset_labels(codes, "opportunity_status", "opportunity") if codes else {}
            code = _code_text(row.get("status_code"))
            row["status_label"] = labels.get(code, code) if code else ""
            fn = str(row.get("first_name") or "").strip()
            ln = str(row.get("last_name") or "").strip()
            cn = str(row.get("company_name") or "").strip()
            name_part = f"{fn} {ln}".strip() if fn or ln else ""
            if name_part and cn:
                row["full_name"] = f"{name_part} - {cn}"
            else:
                row["full_name"] = name_part or cn or "بدون نام"
            val = row.get("estimated_value")
            row["estimated_value_display"] = "بدون مبلغ" if val is None else str(val)
        return row, meta

    def list_opportunities(self, statuses: list[int] | None = None, limit: int = 10, start_date=None, end_date=None) -> tuple[list[dict], dict]:
        """List all opportunities (whole-system) with status labels and value handling.

        Returns OpportunityId, Name, CustomerId, StatusCode (with Persian label),
        EstimatedValue (NULL -> «بدون مبلغ»), CreatedOn, CloseBy/ActualCloseDate.
        """
        t, qualified, columns = self._mapping("opportunity")
        limit = max(1, min(int(limit or 10), 20))
        # Select columns: OpportunityId, Name, CustomerId, StatusCode, EstimatedValue, CreatedOn, CloseBy/ActualCloseDate
        select_parts = []
        select_parts.append(f"{self._qi(columns.get('opportunity_id', 'OpportunityId'))} AS [opportunity_id]")
        select_parts.append(f"{self._qi(columns.get('name', 'Name'))} AS [name]")
        select_parts.append(f"{self._qi(columns.get('customer_id', 'CustomerId'))} AS [customer_id]")
        status_col = columns.get("status", "StatusCode")
        select_parts.append(f"{self._qi(status_col)} AS [status_code]")
        value_col = columns.get("estimated_value", "EstimatedValue")
        select_parts.append(f"{self._qi(value_col)} AS [estimated_value]")
        select_parts.append(f"{self._qi(columns.get('created', 'CreatedOn'))} AS [created_on]")
        if "owner" in columns:
            select_parts.append(f"{self._qi(columns['owner'])} AS [owner]")
        close_col = columns.get("close_by") or columns.get("actual_close_date")
        if close_col:
            select_parts.append(f"{self._qi(close_col)} AS [close_date]")
        select = ", ".join(select_parts)
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        status_clause = ""
        status_params: list[str] = []
        if statuses:
            placeholders = ", ".join(["?"] * len(statuses))
            status_clause = f" WHERE {self._qi(status_col)} IN ({placeholders})"
            status_params = [int(s) for s in statuses]
        else:
            status_clause = " WHERE 1 = 1"
        order = f" ORDER BY {self._qi(columns.get('created', 'CreatedOn'))} DESC" if "created" in columns else ""
        if "opportunity_id" in columns:
            order += f", {self._qi(columns['opportunity_id'])} DESC"
        sql = f"SELECT TOP {limit} {select} FROM {qualified}{status_clause}{date_clause}{order}"
        rows, meta = self._execute(sql, [*status_params, *date_params], t, max_rows=limit)
        # Post-process: decode StatusCode via StringMap join, handle NULL EstimatedValue
        if rows:
            status_codes = {str(row.get("status_code")) for row in rows if row.get("status_code") is not None}
            labels = self._optionset_labels(status_codes, "opportunity_status", "opportunity")
            for row in rows:
                code = _code_text(row.get("status_code"))
                row["status_label"] = labels.get(code, code)
                fn = str(row.get("first_name") or "").strip()
                ln = str(row.get("last_name") or "").strip()
                cn = str(row.get("company_name") or "").strip()
                name_part = f"{fn} {ln}".strip() if fn or ln else ""
                if name_part and cn:
                    row["full_name"] = f"{name_part} - {cn}"
                else:
                    row["full_name"] = name_part or cn or "بدون نام"
                val = row.get("estimated_value")
                row["estimated_value_display"] = "بدون مبلغ" if val is None else str(val)
        return rows, meta

    # ---- Lead (سرنخ/لید) tools -----------------------------------------------
    # Copy opportunity pattern exactly, adapted for LeadBase table and columns.
    # Lead columns: LeadId, FirstName, LastName, CompanyName, Subject, StatusCode,
    # StateCode, CreatedOn, QualifiedOpportunityId, CustomerId
    # Status labels from StringMap (object_type=4/lead, attribute=statuscode):
    # 1=جدید, 2=تماس گرفته شد, 3=قابل پذیرش, 4=از دیگری خرید کرد,
    # 5=موفق به تماس نشدم, 6=دیگر علاقمند نیستند, 7=لغو شد
    # CompanyName is the company field (like CustomerIdName for opportunity).

    def count_leads_of(self, company_name: str, statuses: list[int] | None = None, start_date=None, end_date=None) -> tuple[int, dict]:
        """Count leads for one company by normalized parameterized exact match on CompanyName.

        ``statuses`` filters by StatusCode (e.g., [1] for جدید, [7] for لغو شده).
        """
        t, qualified, columns = self._mapping("lead")
        if "company" not in columns:
            raise ValueError("ستون شرکت در schema جدول lead پیدا نشد.")
        normalized = normalize_customer_name(company_name)
        if not normalized:
            raise ValueError("نام شرکت از سؤال قابل تشخیص نیست.")
        expression = self._normalized_sql_expression(columns["company"])
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        status_clause = ""
        status_params: list[str] = []
        if statuses:
            placeholders = ", ".join(["?"] * len(statuses))
            status_col = self._qi(columns.get("status", "StatusCode"))
            status_clause = f" AND {status_col} IN ({placeholders})"
            status_params = [int(s) for s in statuses]
        id_col = self._qi(columns.get("lead_id", "LeadId"))
        sql = f"SELECT COUNT_BIG({id_col}) AS [total_count] FROM {qualified} WHERE {expression} LIKE ? ESCAPE N'\\'{status_clause}{date_clause}"
        rows, meta = self._execute(sql, [_exact_like_param(normalized), *status_params, *date_params], t, max_rows=1)
        return int((rows[0] if rows else {}).get("total_count") or 0), meta

    def count_leads(self, statuses: list[int] | None = None, start_date=None, end_date=None, state_code: int | None = None, has_qualifying_opportunity: bool | None = None) -> tuple[int, dict]:
        """Count all leads (whole-system) with optional status filter, state_code, or qualifying opportunity condition."""
        t, qualified, columns = self._mapping("lead")
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        where_parts: list[str] = []
        where_params: list[Any] = []
        status_col = self._qi(columns.get("status", "StatusCode"))
        if statuses:
            placeholders = ", ".join(["?"] * len(statuses))
            where_parts.append(f"{status_col} IN ({placeholders})")
            where_params.extend([int(s) for s in statuses])
        if state_code is not None and ("state" in columns or "statecode" in columns):
            sc_col = columns.get("state") or columns.get("statecode") or "StateCode"
            where_parts.append(f"{self._qi(sc_col)} = ?")
            where_params.append(int(state_code))
        if has_qualifying_opportunity is True:
            opp_col = columns.get("qualified_opportunity_id") or "QualifyingOpportunityId"
            where_parts.append(f"{self._qi(opp_col)} IS NOT NULL")
        elif has_qualifying_opportunity is False:
            opp_col = columns.get("qualified_opportunity_id") or "QualifyingOpportunityId"
            where_parts.append(f"{self._qi(opp_col)} IS NULL")
        where_str = f" WHERE {' AND '.join(where_parts)}" if where_parts else " WHERE 1 = 1"
        id_col = self._qi(columns.get("lead_id", "LeadId"))
        sql = f"SELECT COUNT_BIG({id_col}) AS [total_count] FROM {qualified}{where_str}{date_clause}"
        rows, meta = self._execute(sql, [*where_params, *date_params], t, max_rows=1)
        return int((rows[0] if rows else {}).get("total_count") or 0), meta

    def list_leads_of(self, company_name: str, statuses: list[int] | None = None, limit: int = 10, start_date=None, end_date=None) -> tuple[list[dict], dict]:
        """List leads for one company with status labels.

        Returns LeadId, FullName (LastName + CompanyName), CompanyName, Subject, StatusCode (with Persian label),
        CreatedOn, QualifiedOpportunityId.
        """
        t, qualified, columns = self._mapping("lead")
        if "company" not in columns:
            raise ValueError("ستون شرکت در schema جدول lead پیدا نشد.")
        normalized = normalize_customer_name(company_name)
        if not normalized:
            raise ValueError("نام شرکت از سؤال قابل تشخیص نیست.")
        limit = max(1, min(int(limit), 50))
        # Select columns: LeadId, FullName (LastName + CompanyName), CompanyName, Subject, StatusCode, CreatedOn, QualifiedOpportunityId
        select_parts = []
        select_parts.append(f"{self._qi(columns.get('lead_id', 'LeadId'))} AS [lead_id]")
        # FirstName is sometimes NULL -> display LastName + CompanyName
        select_parts.append(
            f"COALESCE(NULLIF({self._qi(columns.get('lastname', 'LastName'))}, ''), N'') + "
            f"CASE WHEN {self._qi(columns.get('firstname', 'FirstName'))} IS NOT NULL AND LTRIM(RTRIM({self._qi(columns.get('firstname', 'FirstName'))})) <> N'' "
            f"THEN N' ' + {self._qi(columns.get('firstname', 'FirstName'))} ELSE N'' END + "
            f"CASE WHEN {self._qi(columns.get('companyname', 'CompanyName'))} IS NOT NULL AND LTRIM(RTRIM({self._qi(columns.get('companyname', 'CompanyName'))})) <> N'' "
            f"THEN N' - ' + {self._qi(columns.get('companyname', 'CompanyName'))} ELSE N'' END AS [full_name]"
        )
        select_parts.append(f"{self._qi(columns.get('companyname', 'CompanyName'))} AS [company_name]")
        select_parts.append(f"{self._qi(columns.get('subject', 'Subject'))} AS [subject]")
        status_col = columns.get("status", "StatusCode")
        select_parts.append(f"{self._qi(status_col)} AS [status_code]")
        select_parts.append(f"{self._qi(columns.get('created', 'CreatedOn'))} AS [created_on]")
        # Only select the qualifying-opportunity link when the object really has
        # it: the physical column is QualifyingOpportunityId and a projection
        # without it must not blow up the whole list query.
        if "qualified_opportunity_id" in columns:
            select_parts.append(f"{self._qi(columns['qualified_opportunity_id'])} AS [qualified_opportunity_id]")
        select = ", ".join(select_parts)
        expression = self._normalized_sql_expression(columns["company"])
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        status_clause = ""
        status_params: list[str] = []
        if statuses:
            placeholders = ", ".join(["?"] * len(statuses))
            status_clause = f" AND {self._qi(status_col)} IN ({placeholders})"
            status_params = [int(s) for s in statuses]
        order = f" ORDER BY {self._qi(columns.get('created', 'CreatedOn'))} DESC" if "created" in columns else ""
        if "lead_id" in columns:
            order += f", {self._qi(columns['lead_id'])} DESC"
        sql = f"SELECT TOP {limit} {select} FROM {qualified} WHERE {expression} LIKE ? ESCAPE N'\\'{status_clause}{date_clause}{order}"
        rows, meta = self._execute(sql, [_exact_like_param(normalized), *status_params, *date_params], t, max_rows=limit)
        # Post-process: decode StatusCode via StringMap join (catalog-driven)
        if rows:
            status_codes = {str(row.get("status_code")) for row in rows if row.get("status_code") is not None}
            labels = self._optionset_labels(status_codes, "lead_status", "lead")
            for row in rows:
                code = _code_text(row.get("status_code"))
                row["status_label"] = labels.get(code, code)
                fn = str(row.get("first_name") or "").strip()
                ln = str(row.get("last_name") or "").strip()
                cn = str(row.get("company_name") or "").strip()
                name_part = f"{fn} {ln}".strip() if fn or ln else ""
                if name_part and cn:
                    row["full_name"] = f"{name_part} - {cn}"
                else:
                    row["full_name"] = name_part or cn or "بدون نام"
        rows = _filter_scope_rows(rows, "company_name", company_name)
        return rows, meta

    def get_lead_by_id(self, lead_id: str) -> tuple[dict[str, Any] | None, dict]:
        """Fetch one lead by its canonical ID (parameterized, exact).

        Used for ordinal/field follow-ups so «اولی» binds the displayed ID
        instead of re-running a changing list query. Returns ``None`` when
        the ID is unknown; never substitutes another record. A structurally
        invalid GUID is rejected before any SQL (fail-closed, no query).
        """
        t, qualified, columns = self._mapping("lead")
        wanted = str(lead_id or "").strip()
        if not wanted:
            return None, {"source_type": "lead_sql", "query_executed": True}
        if not _is_valid_domain_guid(wanted):
            return None, {"source_type": "lead_sql", "query_executed": False,
                           "reason": "invalid_record_id"}
        select_parts = []
        select_parts.append(f"{self._qi(columns.get('lead_id', 'LeadId'))} AS [lead_id]")
        select_parts.append(f"{self._qi(columns.get('firstname', 'FirstName'))} AS [first_name]")
        select_parts.append(f"{self._qi(columns.get('lastname', 'LastName'))} AS [last_name]")
        select_parts.append(f"{self._qi(columns.get('companyname', 'CompanyName'))} AS [company_name]")
        select_parts.append(f"{self._qi(columns.get('subject', 'Subject'))} AS [subject]")
        status_col = columns.get("status", "StatusCode")
        select_parts.append(f"{self._qi(status_col)} AS [status_code]")
        select_parts.append(f"{self._qi(columns.get('created', 'CreatedOn'))} AS [created_on]")
        if "qualified_opportunity_id" in columns:
            select_parts.append(f"{self._qi(columns['qualified_opportunity_id'])} AS [qualified_opportunity_id]")
        select = ", ".join(select_parts)
        id_col = self._qi(columns.get("lead_id", "LeadId"))
        sql = f"SELECT TOP 1 {select} FROM {qualified} WHERE {id_col} = ?"
        rows, meta = self._execute(sql, [wanted], t, max_rows=1)
        row = rows[0] if rows else None
        if row is not None:
            codes = {str(row.get("status_code"))} if row.get("status_code") is not None else set()
            labels = self._optionset_labels(codes, "lead_status", "lead") if codes else {}
            code = _code_text(row.get("status_code"))
            row["status_label"] = labels.get(code, code) if code else ""
            fn = str(row.get("first_name") or "").strip()
            ln = str(row.get("last_name") or "").strip()
            cn = str(row.get("company_name") or "").strip()
            name_part = f"{fn} {ln}".strip() if fn or ln else ""
            if name_part and cn:
                row["full_name"] = f"{name_part} - {cn}"
            else:
                row["full_name"] = name_part or cn or "بدون نام"
        return row, meta

    def list_leads(self, statuses: list[int] | None = None, limit: int = 10, start_date=None, end_date=None, state_code: int | None = None, has_qualifying_opportunity: bool | None = None) -> tuple[list[dict], dict]:
        """List all leads (whole-system) with status labels.

        Returns LeadId, FullName, CompanyName, Subject, StatusCode (with Persian label),
        CreatedOn, QualifiedOpportunityId.
        """
        t, qualified, columns = self._mapping("lead")
        limit = max(1, min(int(limit or 10), 20))
        select_parts = []
        select_parts.append(f"{self._qi(columns.get('lead_id', 'LeadId'))} AS [lead_id]")
        select_parts.append(f"{self._qi(columns.get('firstname', 'FirstName'))} AS [first_name]")
        select_parts.append(f"{self._qi(columns.get('lastname', 'LastName'))} AS [last_name]")
        select_parts.append(f"{self._qi(columns.get('companyname', 'CompanyName'))} AS [company_name]")
        select_parts.append(f"{self._qi(columns.get('subject', 'Subject'))} AS [subject]")
        status_col = columns.get("status", "StatusCode")
        select_parts.append(f"{self._qi(status_col)} AS [status_code]")
        select_parts.append(f"{self._qi(columns.get('created', 'CreatedOn'))} AS [created_on]")
        # Only select the qualifying-opportunity link when the object really has
        # it (see list_leads_of): missing on some projections.
        if "qualified_opportunity_id" in columns:
            select_parts.append(f"{self._qi(columns['qualified_opportunity_id'])} AS [qualified_opportunity_id]")
        select = ", ".join(select_parts)
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        where_parts: list[str] = []
        where_params: list[Any] = []
        if statuses:
            placeholders = ", ".join(["?"] * len(statuses))
            where_parts.append(f"{self._qi(status_col)} IN ({placeholders})")
            where_params.extend([int(s) for s in statuses])
        if state_code is not None and ("state" in columns or "statecode" in columns):
            sc_col = columns.get("state") or columns.get("statecode") or "StateCode"
            where_parts.append(f"{self._qi(sc_col)} = ?")
            where_params.append(int(state_code))
        if has_qualifying_opportunity is True:
            opp_col = columns.get("qualified_opportunity_id") or "QualifyingOpportunityId"
            where_parts.append(f"{self._qi(opp_col)} IS NOT NULL")
        elif has_qualifying_opportunity is False:
            opp_col = columns.get("qualified_opportunity_id") or "QualifyingOpportunityId"
            where_parts.append(f"{self._qi(opp_col)} IS NULL")
        status_clause = f" WHERE {' AND '.join(where_parts)}" if where_parts else " WHERE 1 = 1"
        status_params = where_params
        created_col = self._qi(columns.get('created', 'CreatedOn'))
        lead_id_col = self._qi(columns.get('lead_id', 'LeadId'))
        order = f" ORDER BY {created_col} DESC, {lead_id_col} DESC"
        sql = f"SELECT TOP {limit} {select} FROM {qualified}{status_clause}{date_clause}{order}"
        rows, meta = self._execute(sql, [*status_params, *date_params], t, max_rows=limit)
        # Post-process: decode StatusCode via StringMap join (catalog-driven)
        if rows:
            status_codes = {str(row.get("status_code")) for row in rows if row.get("status_code") is not None}
            labels = self._optionset_labels(status_codes, "lead_status", "lead")
            for row in rows:
                code = _code_text(row.get("status_code"))
                row["status_label"] = labels.get(code, code)
                fn = str(row.get("first_name") or "").strip()
                ln = str(row.get("last_name") or "").strip()
                cn = str(row.get("company_name") or "").strip()
                name_part = f"{fn} {ln}".strip() if fn or ln else ""
                if name_part and cn:
                    row["full_name"] = f"{name_part} - {cn}"
                else:
                    row["full_name"] = name_part or cn or "بدون نام"
        return rows, meta

    def top_customers(self, limit: int = 10, order: str = "desc", start_date=None, end_date=None) -> tuple[list[dict], dict]:
        """Rank customers by incident count (deterministic, read-only).

        ``order`` is ``"desc"`` (most tickets) or ``"asc"`` (least tickets).
        Differentiates homonym accounts by CustomerId / CustomerIdType when mapped.
        """
        t, qualified, columns = self._mapping("incident")
        if "customer" not in columns:
            raise ValueError("ستون مشتری در schema جدول incident پیدا نشد.")
        limit = max(1, min(int(limit), 50))
        direction = "ASC" if (order or "").strip().lower() == "asc" else "DESC"
        customer_col = self._qi(columns["customer"])
        date_clause, date_params = self._date_clause(columns, start_date, end_date)

        if "customer_id" in columns:
            id_col = self._qi(columns["customer_id"])
            type_col = self._qi(columns["customer_type"]) if "customer_type" in columns else None
            group_cols = [id_col, customer_col]
            select_cols = [f"{customer_col} AS [customer]", f"{id_col} AS [customer_id]"]
            if type_col:
                group_cols.append(type_col)
                select_cols.append(f"{type_col} AS [customer_type]")
            sql = (
                f"SELECT TOP {limit} {', '.join(select_cols)}, COUNT(*) AS [ticket_count] "
                f"FROM {qualified} WHERE {customer_col} IS NOT NULL AND LTRIM(RTRIM({customer_col})) <> ''{date_clause} "
                f"GROUP BY {', '.join(group_cols)} ORDER BY COUNT(*) {direction}, {customer_col} ASC"
            )
            return self._execute(sql, date_params, t, max_rows=limit)
        return self.top_by("incident", "customer", order, limit, start_date, end_date)

    def count_distinct_customers(self, start_date=None, end_date=None) -> tuple[int, dict]:
        """Count how many distinct customers have at least one incident."""
        table, qualified, columns = self._mapping()
        if "customer" not in columns:
            raise ValueError("ستون مشتری در schema جدول incident پیدا نشد.")
        customer = self._qi(columns["customer"])
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        sql = (
            f"SELECT COUNT(DISTINCT {customer}) AS [customer_count] "
            f"FROM {qualified} WHERE {customer} IS NOT NULL AND LTRIM(RTRIM({customer})) <> ''{date_clause}"
        )
        rows, meta = self._execute(sql, date_params, table, max_rows=1)
        return int((rows[0] if rows else {}).get("customer_count") or 0), meta

    def list_distinct_customers_in_range(self, start_date=None, end_date=None, limit: int = 50) -> tuple[list[dict], dict]:
        """Distinct customers (with ticket counts) inside a half-open range.

        Bug 3 (batch 4.1): «شرکت‌هایی که این ماه تیکت ثبت کرده‌اند» must return
        the DISTINCT company list (GROUP BY customer) in that range, never a bare
        count.
        """
        table, qualified, columns = self._mapping()
        if "customer" not in columns:
            raise ValueError("ستون مشتری در schema جدول incident پیدا نشد.")
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول incident پیدا نشد.")
        customer = self._qi(columns["customer"])
        created = self._qi(columns["created"])
        limit = max(1, min(int(limit), 50))
        date_clause, date_params = self._date_clause(columns, start_date, end_date)
        sql = (
            f"SELECT TOP {limit} {customer} AS [customer], COUNT(*) AS [ticket_count] "
            f"FROM {qualified} WHERE {customer} IS NOT NULL AND LTRIM(RTRIM({customer})) <> ''{date_clause} "
            f"GROUP BY {customer} ORDER BY COUNT(*) DESC, {customer} ASC"
        )
        rows, meta = self._execute(sql, date_params, table, max_rows=limit)
        return rows, meta

    def count_by_year(self, year: int) -> tuple[int, int, dict]:
        """Count incidents whose creation date falls in the given year.

        Uses a half-open date range so any index on the created column can be
        used, exactly like :meth:`count_by_date`.
        """
        table, qualified, columns = self._mapping()
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول incident پیدا نشد.")
        year = int(year)
        start = date(year, 1, 1).isoformat()
        end = date(year + 1, 1, 1).isoformat()
        created = self._qi(columns["created"])
        sql = f"SELECT COUNT(*) AS [total_count] FROM {qualified} WHERE {created} >= ? AND {created} < ?"
        rows, meta = self._execute(sql, [start, end], table, max_rows=1)
        return int((rows[0] if rows else {}).get("total_count") or 0), year, meta

    @staticmethod
    def extract_year(question: str) -> int | None:
        """Extract a 4-digit Gregorian year from a question (handles Persian digits)."""
        q = _clean_question_value(question or "")
        q = q.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        match = re.search(r"\b(20\d{2})\b", q)
        return int(match.group(1)) if match else None

    @staticmethod
    def is_least_customers(question: str) -> bool:
        q = _clean_question_value(question or "")
        return any(term in q for term in ("کمترین", "کم ترین", "کمترین تعداد", "کمترین"))

    def count_by_date(self, day: date | str) -> tuple[int, date, dict]:
        table, qualified, columns = self._mapping()
        if "created" not in columns:
            raise ValueError("ستون تاریخ ثبت در schema جدول incident پیدا نشد.")
        target = date.fromisoformat(day) if isinstance(day, str) else day
        created = self._qi(columns["created"])
        # Half-open range keeps an index on CreatedOn usable, unlike CAST(column).
        sql = f"SELECT COUNT(*) AS [total_count] FROM {qualified} WHERE {created} >= ? AND {created} < ?"
        rows, meta = self._execute(sql, [target.isoformat(), (target + timedelta(days=1)).isoformat()], table, max_rows=1)
        return int((rows[0] if rows else {}).get("total_count") or 0), target, meta

    def get_incident_count_by_date_range(
        self,
        start_date: date | str,
        end_date: date | str,
    ) -> tuple[int, date, date, dict]:
        """Count incidents in a caller-computed half-open date range.

        Both dates are passed to pyodbc as parameters; user text is never
        interpolated into SQL. ``end_date`` is exclusive.
        """
        start = date.fromisoformat(start_date) if isinstance(start_date, str) else start_date
        end = date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
        count, meta = self.date_range_count("incident", start, end)
        return count, start, end, meta

    @staticmethod
    def extract_owner_name(question: str) -> str:
        """Extract an owner name (unified chain delegate; owner hint only)."""
        extracted = IncidentSqlService.extract_entity_candidate(question)
        if extracted is not None and extracted[0] == "owner":
            return extracted[1]
        return ""

    @staticmethod
    def extract_customer_name(question: str) -> str:
        """Extract a customer name (unified chain delegate; customer hint only)."""
        extracted = IncidentSqlService.extract_entity_candidate(question)
        if extracted is not None and extracted[0] == "customer":
            return extracted[1]
        return ""

    # Owner honorifics that mark the word AFTER the latest ticket subject as a
    # person (owner), not a company (customer).
    _OWNER_HONORIFICS = (
        "اقای", "اقا", "خانم", "خانوم", "سرکار", "مهندس", "دکتر", "استاد",
        "جناب", "mr", "mrs", "ms",
    )

    @staticmethod
    def extract_latest_list(question: str) -> tuple[str, str, int, int | None, str] | None:
        """Return ``(kind, name, limit, requested, reason)`` for N-latest asks.

        Covered shapes (``N`` = digits or Persian cardinal words)::

            N تیکت آخر <entity>            سه تیکت آخر ساتین
            N تا تیکت آخر <entity>          ۳ تا تیکت آخر ساتین
            N [تا] [مورد] [از] آخرین تیکت‌ها <entity>
                                            ۳ تا از آخرین تیکت‌های ساتین
            آخرین N [تا] تیکت <entity>      آخرین ۳ تیکت ساتین

        ``reason`` is ``"ok"`` for a valid request; otherwise ``kind`` is
        ``"count_invalid"`` and ``reason`` is one of ``invalid_count``
        (zero/negative/non-integer), ``excessive_count`` (above
        :data:`N_LATEST_MAX`), ``conflicting_count`` (two counts) or
        ``unsupported_qualifier`` (a status-like filter the deterministic
        list cannot apply). ``requested`` is the raw requested number (or
        ``None`` when non-numeric); ``limit`` is the clamped executable
        bound. ``None`` (no shape at all) preserves every existing fallback.
        """
        q0 = _normalize_digits(question or "")
        # A decimal in the count slot («۲.۵ تیکت آخر») is a non-integer
        # count: fold it to an invalid marker BEFORE punctuation cleaning
        # turns it into two stray integers. The marker flows through the
        # normal shape match and surfaces as invalid_count (never a limit).
        q0 = re.sub(r"-?\d+[./]\d+", "0", q0)
        q = _clean_question_value(q0).lower()
        q = _normalize_alef(q)
        count_alt = (
            r"(یک|دو|سه|سه|چهار|پنج|شش|هفت|هشت|نه|ده|-?\d+(?:[./]\d+)?)"
        )
        rest: str | None = None
        requested: int | None = None
        reason = "ok"

        def _qualifier_in(text: str) -> str | None:
            for token in re.split(r"[\s\u200c]+", text or ""):
                if token in _N_LATEST_QUALIFIER_WORDS:
                    return token
            lowered = f" {text or ''} "
            for phrase in _N_LATEST_MULTIWORD_QUALIFIERS:
                if phrase in lowered:
                    return phrase
            return None

        def _invalid(kind_rest: str | None, raw: int | None, why: str):
            kind, name = _resolve_list_entity(kind_rest or "")
            return (kind if kind else "count_invalid", name, 1, raw, why)

        # P0: «N [تا] [مورد] [از] آخرین تیکت‌ها <entity>».
        m0 = re.search(
            r"^" + count_alt + r"\s+"
            r"(?P<pre>(?:تا|تای|از|مورد|رکورد)?(?:[\s\u200c]+(?:تا|تای|از|مورد|رکورد))*[\s\u200c]*)"
            r"(?:آخرین|اخرین|جدیدترین|جدید ترین)\s+"
            r"(?:تیکت|کیس|case)"
            r"(?:[\s\u200c]*(?:های|هاي|ها))?(?:[\s\u200c]+(?P<rest>.*))?$",
            q,
            re.IGNORECASE,
        )
        if m0 and not re.search(
            r"^(?:(?:تا|تای|از|مورد|رکورد)(?:[\s\u200c]+(?:تا|تای|از|مورد|رکورد))*)?[\s\u200c]*$",
            (m0.group("pre") or ""),
            re.IGNORECASE,
        ):
            # Tokens between the count and the latest-term that are not
            # filing words («۳ مهم از آخرین ...») mark a filtered shape the
            # deterministic list cannot apply.
            return _invalid(m0.group("rest"), _parse_count_token(m0.group(1)),
                            "unsupported_qualifier")
        if m0:
            requested = _parse_count_token(m0.group(1))
            rest = (m0.group("rest") or "").strip()
        else:
            # P1: «[N [تا]] تیکت آخر <entity>» with an optional qualifier
            # screen between the subject and «آخر».
            m1 = re.search(
                r"^(?:" + count_alt + r"\s+(?:تا\s+)?)?"
                r"(?:تیکت|کیس|case)"
                r"(?:[\s\u200c]*(?:های|هاي|ها))?"
                r"(?P<mid>.*?)"
                r"\s*(?:آخر|اخر|اخرین)(?:\s+(?P<rest>.*))?$",
                q,
                re.IGNORECASE,
            )
            if m1:
                mid = re.sub(r"[\s\u200c]*(?:های|هاي|ها)[\s\u200c]*", " ", m1.group("mid") or "")
                mid = " ".join(mid.split()).strip("ـِ")
                if mid:
                    return _invalid(m1.group("rest"), _parse_count_token(m1.group(1)),
                                    "unsupported_qualifier")
                # No count token at all («تیکت آخر X») keeps the existing
                # single-record list behavior: requested == limit == 1.
                requested = _parse_count_token(m1.group(1)) if m1.group(1) else 1
                rest = (m1.group("rest") or "").strip()
            else:
                # P2: «آخرین N [تا] تیکت <entity>».
                m2 = re.search(
                    r"(?:آخرین|اخرین|جدیدترین|جدید ترین)\s+"
                    + count_alt + r"\s*"
                    r"(?:تا\s*)?(?:تیکت|کیس|case)"
                    r"(?:[\s\u200c]*(?:های|هاي|ها))?(?:[\s\u200c]+(?P<rest>.*))?$",
                    q,
                    re.IGNORECASE,
                )
                if not m2:
                    return None
                requested = _parse_count_token(m2.group(1))
                rest = (m2.group("rest") or "").strip()
        # An explicit N-latest request may have no customer/owner span.
        # Only a wholly empty/action-only remainder is global; filters and
        # names continue through the existing entity/qualifier checks below.
        if not rest or re.fullmatch(
                r"(?:(?:را|رو)\s+)?(?:نشان بده|نمایش بده|بگو|بده|نمایش دهید|نشان دهید)", rest):
            if requested is None or requested < 1:
                return _invalid('', requested, 'invalid_count')
            if requested > N_LATEST_MAX:
                return _invalid('', requested, 'excessive_count')
            return ('global', '', requested, requested, 'ok')
        # A field word BEFORE the subject («مالک سه تیکت آخر X») marks a
        # field-of-latest question, never an N-latest list.
        if _LATEST_FIELD_PREFIX_RE.search(q[: max(0, q.find(rest))]):
            return None
        # A second count inside the entity span («۳ تیکت آخر ۵ تیکت»)
        # is conflicting: clarify, never guess.
        if re.search(r"(?:^|[\s\u200c])(?:-?\d+|یک|دو|سه|سه|چهار|پنج|شش|هفت|هشت|نه|ده)(?:[\s\u200c]|$)", rest):
            return _invalid(rest, requested, "conflicting_count")
        # A status-like qualifier leading the entity span («۳ تیکت باز آخر»
        # residue or «آخرین ۳ تیکت باز X») cannot be applied by the
        # deterministic list: clarify instead of silently dropping it.
        if _qualifier_in(rest.split()[0] if rest.split() else "") or (
            len(rest.split()) == 1 and _qualifier_in(rest)
        ):
            return _invalid(rest, requested, "unsupported_qualifier")
        if requested is None:
            return _invalid(rest, None, "invalid_count")
        if requested < 1:
            return _invalid(rest, requested, "invalid_count")
        if requested > N_LATEST_MAX:
            return _invalid(rest, requested, "excessive_count")
        limit = max(1, min(requested, N_LATEST_MAX))
        kind, name = _resolve_list_entity(rest)
        if kind == "referential":
            return (kind, name, limit, requested, "ok")
        if kind and name:
            return (kind, name, limit, requested, "ok")
        return None

    @staticmethod
    def extract_domain_latest(question: str, domain: str) -> tuple | None:
        """Return ``(kind, name, limit, requested, reason, operation)`` for a
        domain latest shape (Opportunity/Lead).

        Same shape grammar as tickets, parameterized by subject nouns::

            N فرصت آخر <entity>              ۳ فرصت آخر بتا
            N تا از آخرین فرصت‌ها <entity>    ۳ تا از آخرین فرصت‌های بتا
            آخرین N فرصت <entity>             آخرین ۳ فرصت بتا
            فرصت آخر <entity>                 (singular latest_one)
            فرصت‌های آخر <entity>             (plural latest_list, default limit)

        ``operation`` is ``"latest_list"`` or ``"latest_one"``; ``requested``
        is ``None`` only for the plural-implicit form (no explicit count).
        ``reason`` follows the ticket contract (``ok`` / ``invalid_count`` /
        ``excessive_count`` / ``conflicting_count`` / ``unsupported_qualifier``).
        Status words come from the domain's own namespace (never borrowed
        across domains): a status qualifier inside a latest shape cannot be
        applied by the deterministic list, so it clarifies. A shape with no
        entity span («3 فرصت آخر») resolves globally. ``None`` preserves
        every existing count/list fallback.

        A leading field intent («مالک/وضعیت/تاریخ … فرصت آخر B») is stripped
        for shape matching so the entity is preserved; the caller reads the
        field separately via :func:`extract_domain_field`. This keeps the
        6-tuple contract unchanged while allowing latest_one + field
        projection downstream.
        """
        from app.services import domain_registry

        # Strip a leading field intent for shape matching only (entity
        # preservation). The field itself is returned separately via
        # extract_domain_field by the router/handler.
        try:
            _fld, _stripped = _strip_leading_domain_field(question or "")
            if _fld is not None and _stripped and _stripped != (question or ""):
                question = _stripped
        except Exception:
            pass
        spec = domain_registry.get_domain(domain)
        subjects = tuple(spec.subjects) if spec is not None else ()
        if not subjects:
            from app.services import domain_registry

        spec = domain_registry.get_domain(domain)
        subjects = tuple(spec.subjects) if spec is not None and spec.subjects else ()
        if not subjects:
            subjects = {"opportunity": ("فرصت",), "lead": ("سرنخ", "لید")}.get(domain or "")
        if not subjects:
            return None
        qualifiers = _DOMAIN_QUALIFIER_WORDS.get(domain or "", frozenset())
        subj_alt = "(?:" + "|".join(subjects) + ")"
        plural_alt = r"(?:[\s\u200c]*(?:های|هاي|ها|هایی))?"
        count_alt = (
            r"(یک|دو|سه|سه|چهار|پنج|شش|هفت|هشت|نه|ده|-?\d+(?:[./]\d+)?)"
        )
        q0 = _normalize_digits(question or "")
        q0 = re.sub(r"-?\d+[./]\d+", "0", q0)
        q = _clean_question_value(q0).lower()
        q = _normalize_alef(q)
        rest: str | None = None
        requested: int | None = None
        plural = False

        def _rest_qualifier(text: str) -> str | None:
            lowered = f" {text or ''} "
            for phrase, _canon in _DOMAIN_QUALIFIER_PHRASES.get(domain or "", ()):
                if len(phrase.split()) > 1 and phrase in lowered:
                    return phrase
            first = (text or "").split()[0] if (text or "").split() else ""
            if len(first) > 2 and first in qualifiers:
                return first
            return None

        def _invalid(kind_rest: str | None, raw: int | None, why: str):
            kind, name = _resolve_list_entity(kind_rest or "")
            return (kind if kind else "count_invalid", name, 1, raw, why, "latest_list")

        # P0: «N [تا] [مورد] [از] آخرین فرصت‌ها <entity>».
        m0 = re.search(
            r"^" + count_alt + r"\s+"
            r"(?P<pre>(?:تا|تای|از|مورد|رکورد)?(?:[\s\u200c]+(?:تا|تای|از|مورد|رکورد))*[\s\u200c]*)"
            r"(?:آخرین|اخرین|جدیدترین|جدید ترین)\s+"
            + subj_alt + plural_alt + r"[\s\u200c]*(?P<rest>.*)$",
            q,
            re.IGNORECASE,
        )
        if m0 and not re.search(
            r"^(?:(?:تا|تای|از|مورد|رکورد)(?:[\s\u200c]+(?:تا|تای|از|مورد|رکورد))*)?[\s\u200c]*$",
            (m0.group("pre") or ""),
            re.IGNORECASE,
        ):
            return _invalid(m0.group("rest"), _parse_count_token(m0.group(1)),
                            "unsupported_qualifier")
        if m0:
            requested = _parse_count_token(m0.group(1))
            rest = (m0.group("rest") or "").strip()
        else:
            # P1: «[N [تا]] فرصت آخر <entity>».
            m1 = re.search(
                r"^(?:" + count_alt + r"\s+(?:تا\s+)?)?"
                + subj_alt
                + r"(?P<pl>[\s\u200c]*(?:های|هاي|ها|هایی))?"
                r"(?P<mid>.*?)"
                r"\s*(?:آخر|اخر|اخرین)\s*(?P<rest>.*)$",
                q,
                re.IGNORECASE,
            )
            if m1:
                mid = re.sub(r"[\s\u200c]*(?:های|هاي|ها|هایی)[\s\u200c]*", " ", m1.group("mid") or "")
                mid = " ".join(mid.split()).strip("ـِ")
                if mid:
                    return _invalid(m1.group("rest"), _parse_count_token(m1.group(1)),
                                    "unsupported_qualifier")
                plural = bool((m1.group("pl") or "").strip())
                requested = _parse_count_token(m1.group(1)) if m1.group(1) else None
                rest = (m1.group("rest") or "").strip()
            else:
                # P2: «آخرین N [تا] فرصت <entity>».
                m2 = re.search(
                    r"(?:آخرین|اخرین|جدیدترین|جدید ترین)\s+"
                    + count_alt + r"\s*"
                    r"(?:تا\s*)?" + subj_alt + plural_alt + r"[\s\u200c]*(?P<rest>.*)$",
                    q,
                    re.IGNORECASE,
                )
                if m2:
                    requested = _parse_count_token(m2.group(1))
                    rest = (m2.group("rest") or "").strip()
                else:
                    # P2b: «آخرین فرصت <entity>» singular latest-first
                    # («آخرین فرصت بتا», «وضعیت آخرین فرصت بتا» after field
                    # strip). Missing previously, so it fell to a global
                    # bare-latest and lost the entity. Plural form maps to
                    # latest_list with the domain default limit.
                    m2b = re.search(
                        r"(?:آخرین|اخرین|جدیدترین|جدید ترین)\s*"
                        + subj_alt
                        + r"(?P<pl>[\s\u200c]*(?:های|هاي|ها|هایی))?[\s\u200c]*(?P<rest>.*)$",
                        q,
                        re.IGNORECASE,
                    )
                    if not m2b:
                        return None
                    plural = bool((m2b.group("pl") or "").strip())
                    requested = None
                    rest = (m2b.group("rest") or "").strip()
        if not rest:
            # Count/latest shape with no entity span («3 فرصت آخر»): global
            # retrieval under the domain's whole-system policy. Invalid
            # counts clarify exactly like the scoped forms.
            if requested is None:
                if plural:
                    return ("global", "", DOMAIN_LATEST_DEFAULT_LIMIT, None, "ok", "latest_list")
                return ("global", "", 1, 1, "ok", "latest_one")
            if requested < 1:
                return _invalid("", requested, "invalid_count")
            if requested > N_LATEST_MAX:
                return _invalid("", requested, "excessive_count")
            return ("global", "", max(1, min(requested, N_LATEST_MAX)),
                    requested, "ok", "latest_list")
        if _LATEST_FIELD_PREFIX_RE.search(q[: max(0, q.find(rest))]):
            return None
        if re.search(r"(?:^|[\s\u200c])(?:-?\d+|یک|دو|سه|سه|چهار|پنج|شش|هفت|هشت|نه|ده)(?:[\s\u200c]|$)", rest):
            return _invalid(rest, requested, "conflicting_count")
        if _rest_qualifier(rest):
            return _invalid(rest, requested, "unsupported_qualifier")
        if requested is None:
            if plural:
                kind, name = _resolve_list_entity(rest)
                if kind == "referential":
                    return (kind, name, DOMAIN_LATEST_DEFAULT_LIMIT, None, "ok", "latest_list")
                if kind and name:
                    return (kind, name, DOMAIN_LATEST_DEFAULT_LIMIT, None, "ok", "latest_list")
                return None
            requested = 1
            operation = "latest_one"
        else:
            operation = "latest_list"
        if requested < 1:
            return _invalid(rest, requested, "invalid_count")
        if requested > N_LATEST_MAX:
            return _invalid(rest, requested, "excessive_count")
        limit = max(1, min(requested, N_LATEST_MAX))
        kind, name = _resolve_list_entity(rest)
        if kind == "referential":
            return (kind, name, limit, requested, "ok", operation)
        if kind and name:
            return (kind, name, limit, requested, "ok", operation)
        return None

    @staticmethod
    def extract_latest_entity(question: str) -> tuple[str, str] | None:
        """Return ``(kind, name)`` for «آخرین تیکتِ <owner/customer entity>».

        ``kind`` is ``"owner"`` (a person, e.g. «آخرین تیکت آقای سراج») or
        ``"customer"`` (a company, e.g. «آخرین تیکت شرکت پارس فریم مال کیه»).
        The entity must appear AFTER the latest subject: «مالکِ آخرین تیکت»
        (field BEFORE the subject) and «آخرین تیکت» (no name) return ``None`` so
        their existing routes are never hijacked.
        """
        q = _clean_question_value(_normalize_digits(question or "")).lower()
        q = _normalize_alef(q)
        # The glued Persian plural («تیکتهای X» / «تیکت‌های X» / «تیکتها») must be
        # absorbed by the subject, otherwise the leftover «های» becomes part of
        # the entity («اخرین تیکتهای بهینه چوب» -> «های بهینه چوب»).
        match = re.search(
            r"(?:آخرین|اخرین|جدیدترین|جدید ترین)\s+(?:تیکت|کیس|case)"
            r"(?:[\s\u200c]*(?:های|هاي|ها))?\s*(.+)$",
            q,
            re.IGNORECASE,
        )
        if not match:
            return None
        rest = match.group(1).strip()
        if not rest:
            return None
        # A field word BEFORE the latest subject ("مالکِ آخرین تیکت") is a
        # field-of-latest question, never a named entity.
        if _LATEST_FIELD_PREFIX_RE.search(q[: match.start()]):
            return None
        # A company marker (شرکت / مشتری) means a customer; the marker word
        # itself is not part of the stored name (names may or may not include
        # «شرکت», so a LIKE without it is safer). A marker-only referential
        # span («همین مشتری») resolves against session context instead.
        if _CUSTOMER_MARKER_RE.search(rest):
            name = _strip_referential_determiner(
                normalize_customer_name(_CUSTOMER_MARKER_RE.sub(" ", rest)))
            if name:
                return ("customer", name)
            if _REFERRAL_RE.search(rest):
                return ("referential", "")
            return None
        # An owner honorific means a person; strip it and keep the surname only.
        if any(h in rest for h in IncidentSqlService._OWNER_HONORIFICS):
            name = normalize_person_name(rest)
            return ("owner", name) if name else None
        # Bare name (no marker): up to 3 consecutive name-like tokens become an
        # entity *candidate*; owner/customer is resolved later against the DB,
        # never guessed from the wording («اخرین تیکت نیرو فراب» -> Customer
        # «نیرو فراب پاسارگاد»).
        candidate = _candidate_name(rest)
        if candidate:
            return ("candidate", candidate)
        return None

    @staticmethod
    def extract_entity_candidate(question: str) -> tuple[str | None, str | None] | None:
        """Unified entity candidate extraction, shared by every entity tool.

        Returns ``(kind_hint, candidate)`` where ``kind_hint`` is ``"customer"``,
        ``"owner"``, or ``None`` (disambiguate against the DB). Returns ``None``
        when no entity is present. Handles: the latest-ticket phrase (delegates to
        :meth:`extract_latest_entity`), «مشتری/شرکت X», «X مالک …», an honorific
        («آقای X»), and the count genitive «تعداد تیکت های X».
        """
        # The phase-1 latest-phrase extractor already handles honorific/customer/
        # bare forms after the latest subject; reuse it unchanged.
        latest = IncidentSqlService.extract_latest_entity(question)
        if latest is not None:
            kind, name = latest
            hint = None if kind == "candidate" else kind
            return (hint, name)

        q = _clean_question_value(_normalize_digits(question or "")).lower()
        q = _normalize_alef(q)
        # P1.1: collapse «subject + plural suffix» to the bare subject first,
        # so the suffix can never survive as an entity-candidate residue.
        q = _collapse_plural_subject(q)

        # Customer marker: name after «مشتری/شرکت».
        m = re.search(r"(?:مشتری|شرکت)\s+(.+)$", q, re.IGNORECASE)
        if m:
            candidate = _validate_candidate(normalize_customer_name(m.group(1)))
            return ("customer", candidate) if candidate else None

        # Owner: name BEFORE «مالک/مسئول/…» (the common «X مالک …» form).
        m = re.search(r"(.+?)\s+(?:" + _OWNER_WORD_ALT_RE + r"|پاسخ\s*داده|جواب\s*داده)\b", q, re.IGNORECASE)
        if m:
            candidate = _validate_candidate(normalize_person_name(m.group(1)))
            return ("owner", candidate) if candidate else None

        # Honorific (no «مالک»): name after «آقای/خانم/…».
        m = re.search(
            r"(?:اقای|اقا|خانم|خانوم|سرکار|مهندس|دکتر|استاد|جناب)\s+(.+)$",
            q, re.IGNORECASE,
        )
        if m:
            candidate = _validate_candidate(normalize_person_name(m.group(1)))
            return ("owner", candidate) if candidate else None

        # NEW: Name BEFORE «چند/چه تعداد + تیکت/کیس + دارد/داره» — e.g. "مدیران صنعت چند تیکت دارد؟"
        # This captures the "X چند تیکت دارد" format where entity is at the start of the sentence.
        # Returns (None, candidate) so disambiguate_entity searches BOTH owners and customers.
        m = re.search(
            r"^(.+?)\s+(?:چند|چه\s*تعداد|چندتا)\s+(?:تیکت|کیس|case)\s+(?:دارد|داره|است|هست|میباشد)\s*[؟?]?$",
            q, re.IGNORECASE,
        )
        if m:
            raw = m.group(1).strip()
            candidate = _validate_candidate(raw)
            return (None, candidate) if candidate else None

        # Owner shorthand: «X چندتاست/چنده» (name BEFORE the count phrase; glued copula).
        # Returns (None, candidate) so disambiguate_entity searches BOTH owners and customers.
        m = re.search(
            r"^(.+?)\s+(?:چندتاست|چندتاس|چنداست|چنده|چند|چه\s*تعداد|چهقدر)(?:\s+(?:تیکت|کیس|case))?\b",
            q, re.IGNORECASE,
        )
        if m:
            raw = m.group(1).strip()
            candidate = _validate_candidate(raw)
            return (None, candidate) if candidate else None

        # Count genitive: «تعداد/چند تیکت های/ها X» — the genitive marker («های»/
        # «ها») is REQUIRED, so a plain total («چند تیکت داریم؟») is never hijacked.
        # The plural marker may be glued to the subject («تیکتهای شیخی») or stand
        # alone («تیکت های شیخی»); both must leave only the entity behind.
        m = re.search(
            r"\b(?:تعداد|چند|چندتا)\s+(?:تیکت|کیس|case)(?:[\s\u200c]*(?:های|هاي|ها))[\s\u200c]+(.+)$",
            q, re.IGNORECASE,
        )
        if m:
            candidate = _validate_candidate(_candidate_name(m.group(1)))
            return (None, candidate) if candidate else None

        # Bare entity AFTER the subject (count form, no genitive marker):
        # «چند/تعداد تیکت X (دارد)؟» — total-count phrasings («چند تیکت ثبت شده»،
        # «چند تیکت داریم») yield None because their tail is functional/scope
        # noise, so those still reach the plain total-count tool.
        # Allow hyphen/ZWNJ between subject and plural marker (تیکت‌های، تیکت‌ها).
        m = re.search(
            r"\b(?:چند|تعداد|چندتا|چه\s*تعداد)\s+(?:تیکت|کیس|case)(?:[\s\u200c]*(?:های|هاي|ها))?[\s\u200c]+(.+)$",
            q, re.IGNORECASE,
        )
        if m:
            rest = re.sub(
                r"\b(?:دارد|داره|است|هست|میباشد|داریم)\s*[؟?]?$",
                "", m.group(1), flags=re.IGNORECASE,
            ).strip()
            candidate = _validate_candidate(_candidate_name(rest))
            if candidate:
                return (None, candidate)

        # Bare entity AFTER the subject (list form): «تیکت X را لیست کن».
        # Honorifics (آقای/خانم) and customer markers (شرکت/مشتری) must be respected
        # just like in the count/latest forms, so "تیکت‌های خانم رضایی" resolves
        # to owner "رضایی" instead of customer.
        # Allow hyphen/ZWNJ between subject and plural marker (تیکت‌های، تیکت‌ها).
        m = re.search(
            r"\b(?:تیکت|کیس|case)(?:[\s\u200c]*(?:ها|های|هاي))?[\s\u200c]+(.+?)\s+(?:را|رو)\s+(?:لیست|نمایش|نشان|بگو|بده)\b",
            q, re.IGNORECASE,
        )
        if m:
            rest = m.group(1).strip()
            # Customer marker: name after «شرکت/مشتری».
            if _CUSTOMER_MARKER_RE.search(rest):
                name = normalize_customer_name(_CUSTOMER_MARKER_RE.sub(" ", rest))
                if name:
                    return ("customer", name)
            # Owner honorific: name after «آقای/خانم/...».
            if any(h in rest for h in IncidentSqlService._OWNER_HONORIFICS):
                name = normalize_person_name(rest)
                if name:
                    return ("owner", name)
            # Bare name: up to 3 name-like tokens, resolved later against DB.
            candidate = _validate_candidate(_candidate_name(rest))
            if candidate:
                return (None, candidate)

        # Opportunity (فرصت) forms — entity BEFORE opportunity term:
        # «X چند فرصت دارد/داره؟» / «X چند فرصت است؟» — mirror of the ticket
        # shorthand patterns. Must come BEFORE the "فرصت‌های X" pattern so
        # "نیرو فراب چند فرصت دارد" is not hijacked by ticket logic.
        m = re.search(
            r"^(.+?)\s+(?:چند|چه\s*تعداد|چندتا)\s+فرصت\s+(?:دارد|داره|است|هست|میباشد)\s*[؟?]?$",
            q, re.IGNORECASE,
        )
        if m:
            raw = m.group(1).strip()
            candidate = _validate_candidate(raw)
            return (None, candidate) if candidate else None

        # Opportunity (فرصت) forms: «فرصت‌های X» / «فرصت‌های باز X» /
        # «لیست فرصت‌های X» / «تعداد فرصت‌های X». The فرصت word and any
        # status adjective (باز/برنده/لغو/…) are question vocabulary, never
        # part of the name. Placed after the ticket branches so a ticket
        # question can never be hijacked by this branch.
        m = re.search(
            r"\b(?:لیست|نمایش|نشان)?[\s\u200c]*(?:تعداد|چند|چندتا)?[\s\u200c]*"
            r"فرصت(?:[\s\u200c]*(?:های|هاي|ها|هایی|هايي))?[\s\u200c]+(.+)$",
            q, re.IGNORECASE,
        )
        if m:
            rest = m.group(1).strip()
            if rest:
                if _CUSTOMER_MARKER_RE.search(rest):
                    name = normalize_customer_name(_CUSTOMER_MARKER_RE.sub(" ", rest))
                    if name:
                        return ("customer", name)
                if any(h in rest for h in IncidentSqlService._OWNER_HONORIFICS):
                    name = normalize_person_name(rest)
                    if name:
                        return ("owner", name)
                # Strip leading status qualifiers («باز/برنده/معلق/متوقف/لغو …»),
                # including the compound «لغو شده» / «برنده شده». Matches at
                # END-OF-STRING too, so the verb-less «فرصت‌های باز» form never
                # leaves a status word as a company candidate.
                # P2.1: strip set comes from the shared vocabulary.
                # Phase 3: repeat so multi-status qualifiers («باز و برنده»,
                # «باز و برنده و معلق») are ALL removed, with the «و» joining
                # them. A single-strip left «و برنده …» behind and the company
                # was lost (or misread as «و»).
                # Strip leading status qualifier prefix like «با وضعیت» or «وضعیت»
                rest = re.sub(r"^(?:با[\s\u200c]+)?وضعیت[\s\u200c]+", "", rest, flags=re.IGNORECASE).strip()
                rest = _strip_leading_statuses(rest, _OPP_STRIP_RE)
                rest = re.sub(r"^(?:برای|براي)[\s\u200c]+", "", rest, flags=re.IGNORECASE).strip()
                cand = _candidate_name(rest)
                candidate = _validate_candidate(cand) if cand else None
                if candidate and is_plausible_entity_name(candidate):
                    return (None, candidate)

        # Lead (سرنخ/لید) forms — entity BEFORE lead term:
        # «X چند سرنخ دارد/داره؟» / «X چند لید دارد؟» — mirror of the ticket/opportunity
        # shorthand patterns. Must come BEFORE the "سرنخ‌های X" pattern so
        # "نیرو فراب چند سرنخ دارد" is not hijacked by ticket logic.
        m = re.search(
            r"^(.+?)\s+(?:چند|چه\s*تعداد|چندتا)\s+(?:سرنخ|لید)\s+(?:دارد|داره|است|هست|میباشد)\s*[؟?]?$",
            q, re.IGNORECASE,
        )
        if m:
            raw = m.group(1).strip()
            candidate = _validate_candidate(raw)
            return (None, candidate) if candidate else None

        # Lead (سرنخ/لید) forms: «سرنخ‌های X» / «سرنخ‌های جدید X» /
        # «لیست سرنخ‌های X» / «تعداد سرنخ‌های X». The سرنخ/لید word and any
        # status adjective (جدید/تماس/قابل/لغو/…) are question vocabulary, never
        # part of the name. Placed after the ticket/opportunity branches so a
        # ticket/opportunity question can never be hijacked by this branch.
        m = re.search(
            r"\b(?:لیست|نمایش|نشان)?[\s\u200c]*(?:تعداد|چند|چندتا)?[\s\u200c]*"
            r"(?:سرنخ|لید)(?:[\s\u200c]*(?:های|هاي|ها|هایی|هايي))?[\s\u200c]+(.+)$",
            q, re.IGNORECASE,
        )
        if m:
            rest = m.group(1).strip()
            if rest:
                if _CUSTOMER_MARKER_RE.search(rest):
                    name = normalize_customer_name(_CUSTOMER_MARKER_RE.sub(" ", rest))
                    if name:
                        return ("customer", name)
                if any(h in rest for h in IncidentSqlService._OWNER_HONORIFICS):
                    name = normalize_person_name(rest)
                    if name:
                        return ("owner", name)
                # Strip a leading status qualifier (جدید/تماس گرفته شده/قابل پذیرش/
                # از دیگری خرید کرد/موفق به تماس نکردیم/دیگر علاقمند نیستند/لغو شده).
                # It must also match at END-OF-STRING (verb-less «سرنخ تماس گرفته شده»),
                # not only when followed by a space, so a multi-word status never
                # leaks into the company candidate.
                # P2.1: strip set comes from the shared vocabulary.
                # Phase 3: repeat (see opportunity branch) for multi-status.
                rest = _strip_leading_statuses(rest, _LEAD_STRIP_RE)
                candidate = _validate_candidate(_candidate_name(rest))
                if candidate:
                    return (None, candidate)

        return None

    def resolve_entity(self, question: str) -> tuple[str, str | None, bool | str]:
        """Resolve a question's entity to a concrete DB name (unified chain).

        Returns ``(kind, matched_name, resolution_note)`` with ``kind`` in
        ``"customer"`` / ``"owner"`` / ``"none"``. ``"none"`` means the candidate
        matched nothing, so the caller must answer «پیدا نشد» and never fall back
        to an unfiltered query.
        """
        extracted = IncidentSqlService.extract_entity_candidate(question)
        if extracted is None:
            return "none", None, False
        hint, candidate = extracted
        if not candidate:
            return "none", None, False
        owners, customers = self.distinct_entity_lists()
        return _resolve_with_lists(hint, candidate, owners, customers)

    @staticmethod
    def extract_topic(question: str) -> str:
        """Human-readable topic phrase of a semantic question (for the answer)."""
        q = _clean_question_value(_normalize_digits(question))
        for pattern in (
            r"مشکلات?\s+(?:مربوط\s+به|درباره[\u200c ]?ی?|در\s*مورد|راجع\s*به)\s+(.+?)\s*$",
            r"(?:درباره[\u200c ]?ی?|در\s*مورد|راجع\s*به)\s+(?:مشکل\s+)?(.+?)\s+(?:چه|چی|چند|کدام)",
            r"مشکلات?\s+(.+?)\s+(?:چه|چی|چگونه)",
        ):
            match = re.search(pattern, q, re.IGNORECASE)
            if match and match.group(1).strip():
                topic = match.group(1).strip()
                topic = re.sub(
                    r"\s*(?:چه\s+بوده\s+است|چه\s+بوده|چه\s+درخواست\s*هایی|ثبت\s+شده|"
                    r"چه\s+هستند|چیست|چیه|بگو|است|هست)\s*$",
                    "", topic, flags=re.IGNORECASE,
                ).strip()
                if topic:
                    return " ".join(topic.split())
        return ""

    @staticmethod
    def extract_search_terms(question: str) -> list[str]:
        """Content words of a semantic question, used as SQL LIKE terms.

        Persian stop-words / interrogatives are dropped so the LIKE terms stay
        on the actual topic ("دسترسی", "کاربران") instead of matching everything.
        """
        topic = IncidentSqlService.extract_topic(question) or _clean_question_value(question)
        topic = _normalize_digits(topic).replace("ي", "ی").replace("ك", "ک")
        stop = {
            "مشکل", "مشکلات", "درباره", "دربارهٔ", "مربوط", "به", "چه", "چی", "بوده",
            "است", "هست", "شده", "ثبت", "درخواست", "درخواستهایی", "درخواست‌هایی",
            "های", "ها", "را", "از", "در", "با", "برای", "یک", "و", "یا", "که",
            "این", "آن", "کدام", "چند", "چقدر", "بگو", "کن", "لیست", "تیکت",
            "تیکتها", "تیکت‌ها", "چیست", "شود", "می", "نشان", "بده", "لطفا",
        }
        words = [w for w in re.split(r"[\s\u200c]+", topic) if w]
        terms: list[str] = []
        for word in words:
            cleaned = word.strip("«»\"'()[]{}.,;:!؟?-–—")
            if len(cleaned) < 3 or cleaned in stop:
                continue
            # Strip a common Persian plural suffix so "کاربران" also hits "کاربر".
            base = re.sub(r"(?:ان|ها|های)$", "", cleaned) if len(cleaned) > 5 else cleaned
            candidate = base if len(base) >= 3 else cleaned
            if candidate not in terms:
                terms.append(candidate)
        return terms[:5]

    @staticmethod
    def extract_day(question: str) -> date | None:
        q = _clean_question_value(question)
        if "امروز" in q or "today" in q.lower():
            return date.today()
        if "دیروز" in q or "yesterday" in q.lower():
            return date.today() - timedelta(days=1)
        match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", q)
        return date.fromisoformat(match.group(1)) if match else None

    def _select_list(self, columns: dict[str, str]) -> str:
        return ", ".join(f"{self._qi(column)} AS [{key}]" for key, column in columns.items())

    def _normalized_sql_expression(self, column: str) -> str:
        quoted = self._qi(column)
        return f"LOWER(REPLACE(REPLACE({quoted}, N'ي', N'ی'), N'ك', N'ک'))"

    def _execute_one(self, sql: str, params: list[Any], table: str) -> tuple[dict[str, Any] | None, dict]:
        rows, meta = self._execute(sql, params, table, max_rows=1)
        return (rows[0] if rows else None), meta

    def _execute(self, sql: str, params: list[Any], table: str, max_rows: int) -> tuple[list[dict], dict]:
        started = time.perf_counter()
        result = self._sql().exec_readonly(sql, params=params, max_rows=max_rows, timeout=self._settings.sql_query_timeout)
        elapsed = int((time.perf_counter() - started) * 1000)
        rows = result.get("rows", [])
        return rows, {
            "source_type": "incident_sql",
            "table": table,
            "query_executed": True,
            "generated_sql": sql,
            "sql_execution_time_ms": elapsed,
            "row_count": len(rows),
        }


def format_ticket_answer(ticket: str, row: dict[str, Any] | None) -> str:
    if not row:
        return (
            f"تیکت «{ticket}» در جدول incident دیتابیس پیدا نشد؛ چنین شماره‌تیکتی وجود ندارد.\n"
            "منبع: SQL Server / incident (جست‌وجوی دقیق بر اساس شماره تیکت)"
        )
    lines = [f"تیکت {row.get('ticket') or ticket} پیدا شد."]
    if row.get("title"):
        lines.append(f"عنوان: {mask_secrets(row['title'])}")
    if row.get("description"):
        # Credentials pasted into Description are masked, never echoed back.
        lines.append(f"شرح (گزیده): {_safe_excerpt(mask_secrets(str(row['description']).strip()), 800)}")
    if row.get("created"):
        lines.append(f"تاریخ ثبت: {row['created']}")
    if row.get("owner"):
        lines.append(f"مالک: {row['owner']}")
    if row.get("customer"):
        lines.append(f"مشتری: {row['customer']}")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_latest_field_answer(field_key: str, row: dict[str, Any] | None) -> str:
    """One field of the single latest ticket (Bug A: exactly one row)."""
    if not row:
        return "هیچ رکوردی در جدول incident پیدا نشد.\nمنبع: SQL Server / incident"
    labels = {
        "customer": "شرکت/مشتری", "owner": "مالک", "title": "عنوان",
        "created": "تاریخ ثبت", "ticket": "شماره تیکت",
    }
    label = labels.get(field_key, field_key)
    value = mask_secrets(row.get(field_key)) or "نامشخص"
    ticket = row.get("ticket") or "بدون شماره"
    created = row.get("created") or "تاریخ نامشخص"
    return (
        f"{label} آخرین تیکت ثبت‌شده: {value}\n"
        f"(آخرین تیکت: {ticket} — تاریخ ثبت: {created})\n"
        "منبع: SQL Server / incident"
    )


def format_latest_entity_answer(kind: str, name: str, row: dict[str, Any] | None,
                                status_label: str | None = None) -> str:
    """Latest ticket of a named owner/customer, with an explicit no-match guard.

    ``kind`` is ``"owner"`` / ``"customer"`` / ``"none"``. If no row matches the
    entity the answer says so plainly («پیدا نشد») instead of falling back to a
    whole-system latest ticket. ``"none"`` means the candidate matched neither a
    customer nor an owner. The status line uses the same shared StringMap
    resolver contract as lists and follow-ups (parity): an approved label is
    shown, otherwise the retrieved code is reported without inventing a label.
    """
    if kind == "none":
        return f"مشتری یا مالکی با نام «{name}» پیدا نشد.\nمنبع: SQL Server / incident"
    entity_label = "مالک" if kind == "owner" else "مشتری"
    if not row:
        return f"{entity_label}ی با نام «{name}» پیدا نشد.\nمنبع: SQL Server / incident"
    lines = [f"آخرین تیکتِ {entity_label} «{name}»:"]
    if row.get("ticket"):
        lines.append(f"شماره تیکت: {row['ticket']}")
    if row.get("title"):
        lines.append(f"عنوان: {mask_secrets(row['title'])}")
    if row.get("owner"):
        lines.append(f"مالک: {row['owner']}")
    if row.get("customer"):
        lines.append(f"مشتری: {row['customer']}")
    if row.get("created"):
        lines.append(f"تاریخ ثبت: {str(row['created'])[:10]}")
    label = (status_label or "").strip()
    if label:
        lines.append(f"وضعیت: {label}")
    else:
        code = row.get("status_code")
        if code is None:
            code = row.get("status")
        if code is not None and _code_text(code) != "":
            lines.append(f"وضعیت: کد «{code}» بازیابی شد اما برچسب فارسی آن در این منبع یافت نشد.")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_single_latest_answer(row: dict[str, Any] | None) -> str:
    """The single latest ticket rendered as one record, not a list."""
    if not row:
        return "هیچ رکوردی در جدول incident پیدا نشد.\nمنبع: SQL Server / incident"
    lines = ["آخرین تیکت ثبت‌شده:"]
    if row.get("ticket"):
        lines.append(f"شماره تیکت: {row['ticket']}")
    if row.get("title"):
        lines.append(f"عنوان: {mask_secrets(row['title'])}")
    if row.get("created"):
        lines.append(f"تاریخ ثبت: {row['created']}")
    if row.get("owner"):
        lines.append(f"مالک: {row['owner']}")
    if row.get("customer"):
        lines.append(f"مشتری: {row['customer']}")
    if row.get("description"):
        lines.append(f"شرح (گزیده): {_safe_excerpt(mask_secrets(str(row['description']).strip()), 400)}")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_average_per_customer_answer(average: float, total: int, customers: int) -> str:
    return (
        f"میانگین تعداد تیکت هر مشتری {average} است "
        f"({total} تیکت تقسیم بر {customers} مشتری).\n"
        "منبع: SQL Server / incident"
    )


def _ticket_ref_line(row: dict[str, Any]) -> str:
    """Short ticket identifier used by follow-up answers («T-001 …»)."""
    ticket = row.get("ticket") or "بدون شماره"
    title = mask_secrets(row.get("title")) or "بدون عنوان"
    return f"{ticket} — {title}"


def format_ticket_datetime_answer(row: dict[str, Any]) -> str:
    """Creation date AND source time of one cached ticket (zero extra SQL).

    Time follow-ups («چه ساعتی؟») need the time component of the approved
    timestamp, not just the calendar day. Source timezone semantics are not
    verified, so the source time is displayed as-is with that limitation
    stated instead of guessing a conversion.
    """
    raw = str(row.get("created") or "")
    day = raw[:10] or "تاریخ نامشخص"
    clock = ""
    match = re.search(r"[T\s](\d{2}:\d{2}(?::\d{2})?)", raw)
    if match:
        clock = match.group(1)
    lines = [
        f"تیکت {_ticket_ref_line(row)} در تاریخ {day} ثبت شده است.",
    ]
    if clock:
        lines.append(
            f"ساعت ثبت (زمان منبع، بدون تبدیل منطقه زمانی): {clock}.")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def _safe_excerpt(text: str | None, limit: int) -> str:
    """Truncate to ``limit`` chars at a word boundary with an ellipsis.

    A raw mid-word slice must never be presented as a summary: truncation
    stops at the last whitespace inside the budget (falling back to a hard
    cut only for a single over-long token) and appends «…» whenever content
    was removed.
    """
    collapsed = " ".join(str(text or "").split())
    if len(collapsed) <= limit:
        return collapsed
    cut = collapsed[:limit].rsplit(" ", 1)[0] or collapsed[:limit]
    return cut.rstrip() + "…"


def format_ticket_status_answer(row: dict[str, Any], status_label: str | None) -> str:
    """Current status from the verified status field -- never inferred.

    Distinguishes three cases: an approved label is available; the status
    code was retrieved but has no approved Persian label in this source; or
    no status was retrieved at all. The second case no longer claims the
    field was never retrieved.
    """
    label = (status_label or "").strip()
    if label:
        return (
            f"وضعیت فعلی تیکت {_ticket_ref_line(row)}: {label}.\n"
            "منبع: SQL Server / incident"
        )
    code = row.get("status_code")
    if code is None:
        code = row.get("status")
    if code is not None and str(code).strip() != "":
        return (
            f"وضعیت فعلی تیکت {_ticket_ref_line(row)}: کد «{code}» بازیابی شد "
            "اما برچسب فارسی آن در این منبع یافت نشد.\n"
            "منبع: SQL Server / incident"
        )
    return (
        f"وضعیت فعلی تیکت {_ticket_ref_line(row)} در دسترس نیست؛ "
        "فیلد وضعیت از این منبع بازیابی نشد.\n"
        "منبع: SQL Server / incident"
    )


def format_ticket_title_answer(row: dict[str, Any]) -> str:
    """Approved title/subject field of one cached ticket (zero extra SQL).

    Answers «موضوعش چیه»/«عنوانش چیه»: the Title field only, never a
    description summary or a content search.
    """
    title = mask_secrets(str(row.get("title") or "").strip()) or "بدون عنوان"
    return (
        f"موضوع/عنوان تیکت {_ticket_ref_line(row)}: {title}.\n"
        "منبع: SQL Server / incident"
    )


def format_ticket_weekday_answer(row: dict[str, Any]) -> str:
    """Persian weekday of the approved creation date, derived deterministically.

    «چه روز هفته‌ای» is answered from the record's CreatedOn date only;
    no timezone or calendar conversion is invented. An unparsable date
    falls back to the plain creation-date answer.
    """
    raw = str(row.get("created") or "")[:10]
    try:
        from datetime import date as _date

        names = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه",
                 "شنبه", "یکشنبه")
        day = _date.fromisoformat(raw).weekday()
        return (
            f"تیکت {_ticket_ref_line(row)} در روز {names[day]} "
            f"({raw}) ثبت شده است.\n"
            "منبع: SQL Server / incident"
        )
    except (ValueError, IndexError):
        return format_ticket_datetime_answer(row)


def format_ticket_owner_answer(row: dict[str, Any]) -> str:
    """Owner of one cached ticket (zero extra SQL).

    The CRM record exposes a single Owner field, so the answer names the
    registered owner explicitly instead of implying a separate assignee.
    """
    owner = row.get("owner") or ""
    if owner:
        return (
            f"مالک/مسئول ثبت‌شده تیکت {_ticket_ref_line(row)}: {owner}.\n"
            "منبع: SQL Server / incident"
        )
    return (
        f"برای تیکت {_ticket_ref_line(row)} مالکی ثبت نشده است.\n"
        "منبع: SQL Server / incident"
    )


def format_ticket_summary_answer(row: dict[str, Any], status_label: str | None = None) -> str:
    """Concise factual summary of exactly one verified ticket."""
    lines = [f"خلاصه تیکت {_ticket_ref_line(row)}:"]
    if row.get("created"):
        lines.append(f"تاریخ ثبت: {str(row['created'])[:10]}")
    if row.get("owner"):
        lines.append(f"مالک: {row['owner']}")
    if row.get("customer"):
        lines.append(f"مشتری: {row['customer']}")
    if (status_label or "").strip():
        lines.append(f"وضعیت: {status_label.strip()}")
    description = mask_secrets(str(row.get("description") or "").strip())
    if description:
        lines.append(f"شرح (گزیده): {_safe_excerpt(description, 300)}")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_ticket_set_summary_answer(rows: list[dict]) -> str:
    """Aggregate summary of one cached multi-ticket result set."""
    if not rows:
        return "تیکتی برای خلاصه‌سازی وجود ندارد.\nمنبع: SQL Server / incident"
    lines = [f"خلاصه {len(rows)} تیکت اخیر:"]
    for index, row in enumerate(rows, start=1):
        created = str(row.get("created") or "")[:10] or "تاریخ نامشخص"
        owner = row.get("owner") or "نامشخص"
        status = row.get("status_label") or ""
        suffix = f" — وضعیت: {status}" if status else ""
        lines.append(
            f"{index}) {_ticket_ref_line(row)} — تاریخ: {created} — مالک: {owner}{suffix}"
        )
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_ticket_list_answer(rows: list[dict], customer: str, limit: int) -> str:
    """N latest tickets of one customer, newest first (bounded query)."""
    if not rows:
        return f"برای مشتری «{customer}» تیکتی پیدا نشد.\nمنبع: SQL Server / incident"
    lines = [f"{len(rows)} تیکت آخر مشتری «{customer}» به ترتیب تاریخ:"]
    for index, row in enumerate(rows, start=1):
        created = str(row.get("created") or "")[:10] or "تاریخ نامشخص"
        owner = f" — مالک: {row['owner']}" if row.get("owner") else ""
        status = row.get("status_label") or ""
        suffix = f" — وضعیت: {status}" if status else ""
        lines.append(f"{index}) {_ticket_ref_line(row)} — تاریخ: {created}{owner}{suffix}")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_ambiguous_ticket_clarification(ticket_numbers: list[str]) -> str:
    """Targeted clarification: which ticket of the cached set is meant."""
    choices = "، ".join(f"«{t}»" for t in ticket_numbers[:10] if t)
    return (
        "منظورتان کدام تیکت است؟ "
        + (f"تیکت‌های اخیر: {choices}. " if choices else "")
        + "لطفاً شماره تیکت یا ترتیب آن (اول/دوم/...) را مشخص کنید."
    )


def format_customer_summary_answer(customer: str, count: int, latest: dict | None) -> str:
    if not count:
        return f"برای مشتری «{customer}» تیکتی پیدا نشد.\nمنبع: SQL Server / incident"
    lines = [f"مشتری «{customer}» در مجموع {count} تیکت دارد."]
    if latest:
        lines.append("آخرین تیکت این مشتری:")
        if latest.get("ticket"):
            lines.append(f"  شماره تیکت: {latest['ticket']}")
        if latest.get("title"):
            lines.append(f"  عنوان: {mask_secrets(latest['title'])}")
        if latest.get("created"):
            lines.append(f"  تاریخ ثبت: {latest['created']}")
        if latest.get("owner"):
            lines.append(f"  مالک: {latest['owner']}")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_top_owners_year_answer(year: int, rows: list[dict]) -> str:
    if not rows:
        return f"در سال {year} برای فیلد مالک هیچ تیکتی پیدا نشد.\nمنبع: SQL Server / incident"
    lead = rows[0]
    lines = [
        f"در سال {year} بیشترین تعداد تیکت متعلق به {lead.get('owner') or 'نامشخص'} "
        f"با {lead.get('ticket_count') or 0} تیکت است."
    ]
    if len(rows) > 1:
        lines.append(f"رتبه‌بندی مالک‌ها در سال {year}:")
        for index, row in enumerate(rows, start=1):
            lines.append(f"{index}) {row.get('owner') or 'نامشخص'} - {row.get('ticket_count') or 0} تیکت")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_owner_comparison_answer(first: str, first_count: int, second: str, second_count: int) -> str:
    """R9-style comparison with the difference computed in code, not by an LLM."""
    difference = abs(first_count - second_count)
    lines = [f"{first}: {first_count} تیکت", f"{second}: {second_count} تیکت"]
    if first_count == second_count:
        lines.append(f"هر دو تعداد تیکت برابری دارند (اختلاف {difference} است).")
    else:
        winner, loser = (first, second) if first_count > second_count else (second, first)
        lines.append(f"{winner} تیکت بیشتری از {loser} دارد و اختلاف {difference} تیکت است.")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def _compare_side_lines(facts: dict[str, Any]) -> list[str]:
    """Render one customer's verified facts (unavailable marked as such)."""
    name = facts.get("name") or "نامشخص"
    lines = [f"• مشتری «{name}»:"]
    total = facts.get("ticket_count")
    lines.append(f"  - تعداد تیکت: {total if total is not None else 'نامشخص'}")
    by_status = facts.get("tickets_by_status") or []
    if by_status:
        breakdown = "، ".join(f"{label}: {count}" for label, count in by_status)
        lines.append(f"  - تفکیک وضعیت: {breakdown}")
    elif facts.get("status_breakdown_available") is False:
        lines.append("  - تفکیک وضعیت: نامشخص")
    latest = facts.get("latest_ticket") or {}
    if latest.get("ticket"):
        status = f" — وضعیت: {latest['status']}" if latest.get("status") else ""
        days = latest.get("days_ago")
        age = f" ({days} روز پیش)" if isinstance(days, int) and days >= 0 else ""
        lines.append(
            f"  - آخرین تیکت: {latest['ticket']} — تاریخ: {latest.get('created') or 'نامشخص'}{age}{status}"
        )
    else:
        lines.append("  - آخرین تیکت: یافت نشد")
    opp_count = facts.get("opportunity_count")
    lines.append(f"  - تعداد فرصت: {opp_count if opp_count is not None else 'نامشخص'}")
    latest_opp = facts.get("latest_opportunity") or {}
    if latest_opp.get("name"):
        lines.append(
            f"  - آخرین فرصت: {latest_opp['name']} — تاریخ: {latest_opp.get('created') or 'نامشخص'}"
        )
    latest_activity = facts.get("latest_activity") or ""
    activity_days = facts.get("activity_days_ago")
    activity_age = f" ({activity_days} روز پیش)" if isinstance(activity_days, int) and activity_days >= 0 else ""
    lines.append(f"  - آخرین فعالیت: {latest_activity or 'ثبت نشده'}{activity_age if latest_activity else ''}")
    return lines


def format_customer_compare_answer(
    first: dict[str, Any], second: dict[str, Any], aspect: str = "all",
) -> str:
    """Deterministic two-customer comparison over equivalent metrics.

    Facts only; no winner/loser judgement beyond the code-computed ticket
    difference. Unavailable dimensions are marked, never invented.
    """
    name_a = (first.get("name") or "").strip() or "نامشخص"
    name_b = (second.get("name") or "").strip() or "نامشخص"
    lines = [f"مقایسه «{name_a}» با «{name_b}»:"]
    if aspect in ("all", "tickets"):
        lines.append("حقایق تیکت:")
        lines.extend(_compare_side_lines({**first, "name": name_a})[1:])
        lines.extend(_compare_side_lines({**second, "name": name_b})[1:])
        ta = first.get("ticket_count") or 0
        tb = second.get("ticket_count") or 0
        if ta != tb:
            more, less = (name_a, name_b) if ta > tb else (name_b, name_a)
            lines.append(
                f"تحلیل: {more} {abs(ta - tb)} تیکت بیشتر از {less} دارد "
                f"({ta} در برابر {tb})."
            )
        else:
            lines.append(f"تحلیل: هر دو {ta} تیکت دارند.")
    if aspect in ("all", "opportunities"):
        lines.append("حقایق فرصت:")
        for facts, name in ((first, name_a), (second, name_b)):
            opp = facts.get("opportunity_count")
            lines.append(f"  - «{name}»: {opp if opp is not None else 'نامشخص'} فرصت")
            latest_opp = facts.get("latest_opportunity") or {}
            if latest_opp.get("name"):
                lines.append(
                    f"    آخرین فرصت: {latest_opp['name']} — "
                    f"{latest_opp.get('created') or 'نامشخص'}"
                )
    if aspect in ("all", "activities"):
        lines.append("حقایق فعالیت:")
        for facts, name in ((first, name_a), (second, name_b)):
            lines.append(f"  - «{name}»: آخرین فعالیت {facts.get('latest_activity') or 'ثبت نشده'}")
    lines.append("پیشنهاد اقدام: تیکت‌های اخیر هر دو مشتری را مرور و موارد باز را پیگیری کنید.")
    lines.append("منبع: SQL Server / incident, opportunity, activitypointer")
    return "\n".join(lines)


def format_top_customers_sum_answer(rows: list[dict], order: str = "desc") -> str:
    """Ranked customers + the code-computed sum for the multi-intent question."""
    if not rows:
        return "برای فیلد مشتری هیچ تیکتی پیدا نشد.\nمنبع: SQL Server / incident"
    adjective = "کمترین" if (order or "").strip().lower() == "asc" else "بیشترین"
    lines = [f"{len(rows)} مشتری با {adjective} تعداد تیکت:"]
    total = 0
    for index, row in enumerate(rows, start=1):
        count = int(row.get("ticket_count") or 0)
        total += count
        lines.append(f"{index}) {row.get('customer') or 'نامشخص'} — {count}")
    lines.append(f"مجموع تیکت‌های همین {len(rows)} مشتری: {total}")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_date_list_answer(start: date, end: date, rows: list[dict]) -> str:
    """List of tickets inside a date range (not just the count)."""
    single_day = (end - start).days == 1
    scope = f"تاریخ {start.isoformat()}" if single_day else f"بازه {start.isoformat()} تا قبل از {end.isoformat()}"
    if not rows:
        return f"در {scope} هیچ تیکتی ثبت نشده است.\nمنبع: SQL Server / incident"
    lines = [f"در {scope} تعداد {len(rows)} تیکت ثبت شده است:"]
    for index, row in enumerate(rows, start=1):
        ticket = row.get("ticket") or "بدون شماره"
        title = mask_secrets(row.get("title")) or "بدون عنوان"
        created = row.get("created") or "تاریخ نامشخص"
        customer = row.get("customer") or "نامشخص"
        lines.append(f"{index}) {ticket} - {title} - {customer} - {created}")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_semantic_search_answer(topic: str, rows: list[dict]) -> str:
    """Natural Persian summary of the tickets matching a semantic topic."""
    if not rows:
        return (
            f"دربارهٔ «{topic}» تیکتی در جدول incident پیدا نشد.\n"
            "منبع: SQL Server / incident"
        )
    lines = [
        f"دربارهٔ «{topic}» در مجموع {len(rows)} تیکت مرتبط پیدا شد. "
        "خلاصهٔ موارد ثبت‌شده:"
    ]
    for index, row in enumerate(rows, start=1):
        ticket = row.get("ticket") or "بدون شماره"
        title = mask_secrets(row.get("title")) or "بدون عنوان"
        created = str(row.get("created") or "")[:10] or "تاریخ نامشخص"
        customer = row.get("customer") or "نامشخص"
        lines.append(f"{index}) {ticket} — {title} (مشتری: {customer}، تاریخ: {created})")
        description = mask_secrets(str(row.get("description") or "").strip())
        if description:
            lines.append(f"   شرح (گزیده): {_safe_excerpt(description, 200)}")
    lines.append("منبع: SQL Server / incident (جست‌وجوی متنی در عنوان و شرح تیکت‌ها)")
    return "\n".join(lines)


def format_count_answer(count: int) -> str:
    return f"در حال حاضر تعداد رکوردهای incident برابر {count} است.\nمنبع: SQL Server / incident"


def format_latest_answer(rows: list[dict]) -> str:
    if not rows:
        return "هیچ رکوردی در جدول incident پیدا نشد.\nمنبع: SQL Server / incident"
    # A single latest row is rendered as one record, never as a "list of 1".
    if len(rows) == 1:
        return format_single_latest_answer(rows[0])
    lines = [f"{len(rows)} تیکت آخر بر اساس تاریخ ثبت:"]
    for index, row in enumerate(rows, start=1):
        ticket = row.get("ticket") or "بدون شماره"
        title = mask_secrets(row.get("title")) or "بدون عنوان"
        created = row.get("created") or "تاریخ نامشخص"
        lines.append(f"{index}) {ticket} - {title} - {created}")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_owner_count_answer(owner: str, count: int, used_modified_by: bool) -> str:
    if not count:
        field = "تغییر‌دهنده" if used_modified_by else "مالک"
        return f"با این نام در فیلد {field} رکوردی پیدا نشد.\nمنبع: SQL Server / incident"
    if used_modified_by:
        return f"{owner} در {count} تیکت به‌عنوان آخرین تغییر‌دهنده ثبت شده است. این مقدار معادل تعداد پاسخ‌ها نیست.\nمنبع: SQL Server / incident"
    return f"{owner} مالک {count} تیکت است.\nمنبع: SQL Server / incident"


def format_customer_count_answer(customer: str, count: int) -> str:
    if not count:
        return f"مشتری‌ای با نام «{customer}» پیدا نشد.\nمنبع: SQL Server / incident"
    return f"مشتری «{customer}» در مجموع {count} تیکت دارد.\nمنبع: SQL Server / incident"


def format_top_owners_answer(rows: list[dict]) -> str:
    if not rows:
        return "برای فیلد مالک هیچ تیکتی پیدا نشد.\nمنبع: SQL Server / incident"
    lines = ["مالک‌های دارای بیشترین تعداد تیکت:"]
    for index, row in enumerate(rows, start=1):
        lines.append(f"{index}) {row.get('owner') or 'نامشخص'} - {row.get('ticket_count') or 0} تیکت")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_customer_answer(customer: str, rows: list[dict]) -> str:
    if not rows:
        return f"برای مشتری «{customer}» تیکتی پیدا نشد.\nمنبع: SQL Server / incident"
    lines = [f"برای مشتری «{customer}» {len(rows)} تیکت پیدا شد:"]
    for index, row in enumerate(rows, start=1):
        title = mask_secrets(row.get("title")) or "بدون عنوان"
        lines.append(f"{index}) {row.get('ticket') or 'بدون شماره'} - {title} - {row.get('created') or 'تاریخ نامشخص'}")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_opportunity_count_answer(customer: str, count: int, statuses: list[int] | None, canonicals: list[str] | None = None) -> str:
    if not count:
        return f"مشتری‌ای با نام «{customer}» فرصت یافت نشد.\nمنبع: SQL Server / opportunity"
    multi = opportunity_status_display(canonicals, statuses)
    if multi and len(canonicals or []) > 1:
        return f"مشتری «{customer}» در مجموع {count} فرصت با وضعیت‌های «{multi}» دارد.\nمنبع: SQL Server / opportunity"
    status_label = ""
    if statuses:
        if set(statuses) == {1, 2, 5}:
            status_label = " (باز)"
        elif set(statuses) == {3}:
            status_label = " (برنده)"
    return f"مشتری «{customer}» در مجموع {count} فرصت{status_label} دارد.\nمنبع: SQL Server / opportunity"


def opportunity_status_label(statuses: list[int] | None) -> str:
    """Parenthesized Persian status label for opportunity answers (H2.5/6+22).

    Mirrors the whole-system branch labels exactly, so entity-scoped answers
    show the applied filter too (``فرصت (باز)`` instead of a bare form that
    hides it). Unknown combinations yield "" (no label, never a guess).
    """
    if not statuses:
        return ""
    if set(statuses) == {1}:
        return " (در جریان)"
    if set(statuses) in ({1, 2}, {1, 2, 5}):
        return " (باز)"
    if set(statuses) == {3}:
        return " (برنده)"
    if set(statuses) == {2}:
        return " (معلق)"
    return ""


def opportunity_status_display(
    canonicals: list[str] | None, statuses: list[int] | None = None
) -> str:
    """Persian «باز و برنده» label derived from REQUESTED canonicals.

    The label must follow the request, not the codes: open+onhold unions to
    the same [1,2,5] codes as open alone, so code-based labels cannot tell
    them apart. Falls back to the legacy single-code label when no
    canonicals are available (e.g. a numeric «وضعیت N» filter).
    """
    if canonicals:
        labels = [
            crm_vocabulary.OPPORTUNITY_CANONICAL_LABELS[c]
            for c in crm_vocabulary.OPPORTUNITY_PRECEDENCE
            if c in canonicals and c in crm_vocabulary.OPPORTUNITY_CANONICAL_LABELS
        ]
        if labels:
            return " و ".join(labels)
    legacy = opportunity_status_label(statuses).strip(" ()")
    return legacy or ""


def lead_status_label(statuses: list[int] | None) -> str:
    """Parenthesized Persian status label for lead answers (H2.5/6+22)."""
    if not statuses:
        return ""
    if set(statuses) == {1}:
        return " (جدید)"
    if set(statuses) == {2}:
        return " (تماس گرفته شده)"
    if set(statuses) == {3}:
        return " (قابل پذیرش)"
    if set(statuses) == {4}:
        return " (از دیگری خرید کرده)"
    if set(statuses) == {5}:
        return " (موفق به تماس نشدیم)"
    if set(statuses) == {6}:
        return " (دیگر علاقمند نیستند)"
    if set(statuses) == {7}:
        return " (لغو شده)"
    return ""


def lead_status_display(
    canonicals: list[str] | None, statuses: list[int] | None = None
) -> str:
    """Persian multi-status label for lead answers (same contract as opportunity)."""
    if canonicals:
        labels = [
            crm_vocabulary.LEAD_CANONICAL_LABELS[c]
            for c in crm_vocabulary.LEAD_PRECEDENCE
            if c in canonicals and c in crm_vocabulary.LEAD_CANONICAL_LABELS
        ]
        if labels:
            return " و ".join(labels)
    legacy = lead_status_label(statuses).strip(" ()")
    return legacy or ""


def format_opportunity_answer(customer: str, rows: list[dict], statuses: list[int] | None = None, canonicals: list[str] | None = None) -> str:
    multi = opportunity_status_display(canonicals, statuses)
    if multi and len(canonicals or []) > 1:
        if not rows:
            return f"برای مشتری «{customer}» فرصت با وضعیت‌های «{multi}» پیدا نشد.\nمنبع: SQL Server / opportunity"
        lines = [f"فرصت‌های مشتری «{customer}» با وضعیت‌های «{multi}» ({len(rows)} مورد):"]
        for index, row in enumerate(rows, start=1):
            name = row.get("name") or "بدون نام"
            status = row.get("status_label") or (_code_text(row.get("status_code")) or "نامشخص")
            value = row.get("estimated_value_display") or "بدون مبلغ"
            created = str(row.get("created_on") or "")[:10] if row.get("created_on") else "تاریخ نامشخص"
            lines.append(f"{index}) {name} — {status} — {value} — {created}")
        lines.append("منبع: SQL Server / opportunity")
        return "\n".join(lines)
    if not rows:
        return f"برای مشتری «{customer}» فرصت{opportunity_status_label(statuses)} پیدا نشد.\nمنبع: SQL Server / opportunity"
    lines = [f"فرصت‌های{opportunity_status_label(statuses)} مشتری «{customer}» ({len(rows)} مورد):"]
    for index, row in enumerate(rows, start=1):
        name = row.get("name") or "بدون نام"
        status = row.get("status_label") or (_code_text(row.get("status_code")) or "نامشخص")
        value = row.get("estimated_value_display") or "بدون مبلغ"
        created = str(row.get("created_on") or "")[:10] if row.get("created_on") else "تاریخ نامشخص"
        lines.append(f"{index}) {name} — {status} — {value} — {created}")
    lines.append("منبع: SQL Server / opportunity")
    return "\n".join(lines)


def format_opportunity_set_owner_answer(items: list[tuple[str, str | None]]) -> str:
    """Owners of every displayed opportunity, from selected-record evidence.

    ``items`` is ``[(display_name, owner_or_None)]`` in displayed order.
    Unavailable items are marked, never substituted.
    """
    if not items:
        return "موردی برای دریافت مالک وجود ندارد.\nمنبع: SQL Server / opportunity"
    lines = [f"مالک فرصت‌های نمایش‌داده‌شده ({len(items)} مورد):"]
    for index, (display, owner) in enumerate(items, start=1):
        shown = (owner or "").strip() or "در دسترس نیست"
        lines.append(f"{index}) {display} — {shown}")
    lines.append("منبع: SQL Server / opportunity")
    return "\n".join(lines)


def format_opportunity_detail_answer(row: dict[str, Any], intent: str) -> str:
    """One opportunity record for ordinal/field follow-ups (no re-query).

    ``intent`` is ``status`` / ``date`` / ``owner`` / ``summary``
    (``date_status`` renders both, mirroring the incident contract). The
    owner comes only from the selected record's approved owner projection;
    when the source exposes no verified owner the caller reports explicit
    unsupported instead of substituting another domain's owner.
    """
    ref = str(row.get("opportunity_id") or row.get("name") or "؟")
    status = row.get("status_label") or (_code_text(row.get("status_code")) or "نامشخص")
    raw_created = row.get("created_on") or row.get("created")
    created = str(raw_created).replace("T", " ساعت ") if raw_created else "تاریخ نامشخص"
    if intent == "status":
        return f"وضعیت فرصت «{ref}»: {status}.\nمنبع: SQL Server / opportunity"
    if intent == "date":
        ans = f"تاریخ ثبت فرصت «{ref}»: {created}."
        close_by = row.get("close_by") or row.get("estimated_closedate")
        if close_by:
            ans += f"\nتاریخ پیش‌بینی سررسید: {str(close_by)[:10]}."
        ans += "\nمنبع: SQL Server / opportunity"
        return ans
    if intent == "owner":
        owner = str(row.get("owner") or "").strip()
        if not owner:
            return (
                "دریافت مالک فرصت در حال حاضر از منبع تأییدشده پشتیبانی نمی‌شود.\n"
                "منبع: SQL Server / opportunity"
            )
        return f"مالک/مسئول ثبت‌شده فرصت «{ref}»: {owner}.\nمنبع: SQL Server / opportunity"
    if intent == "date_status":
        ans = (
            f"تاریخ ثبت فرصت «{ref}»: {created}.\n"
            f"وضعیت فرصت «{ref}»: {status}."
        )
        if close_by:
            ans += f"\nتاریخ پیش‌بینی سررسید: {str(close_by)[:10]}."
        ans += "\nمنبع: SQL Server / opportunity"
        return ans
    name = row.get("name") or "بدون نام"
    customer = row.get("customer_id") or "نامشخص"
    value = row.get("estimated_value_display") or "بدون مبلغ"
    lines = [
        f"خلاصه فرصت «{ref}»:",
        f"نام: {name}",
        f"مشتری: {customer}",
        f"وضعیت: {status}",
        f"مبلغ: {value}",
        f"تاریخ ثبت: {created}",
    ]
    if str(row.get("owner") or "").strip():
        lines.append(f"مالک: {str(row['owner']).strip()}")
    desc = str(row.get("description") or "").strip()
    if desc:
        lines.append(f"شرح: {desc}")
    lines.append("منبع: SQL Server / opportunity")
    return "\n".join(lines)


def format_lead_detail_answer(row: dict[str, Any], intent: str) -> str:
    """One lead record for ordinal/field follow-ups (no re-query)."""
    ref = str(row.get("lead_id") or row.get("full_name") or "؟")
    status = row.get("status_label") or (_code_text(row.get("status_code")) or "نامشخص")
    created = str(row.get("created_on") or "")[:10] if row.get("created_on") else "تاریخ نامشخص"
    if intent == "status":
        return f"وضعیت سرنخ «{ref}»: {status}.\nمنبع: SQL Server / lead"
    if intent == "date":
        return f"تاریخ ثبت سرنخ «{ref}»: {created}.\nمنبع: SQL Server / lead"
    if intent == "date_status":
        return (
            f"تاریخ ثبت سرنخ «{ref}»: {created}.\n"
            f"وضعیت سرنخ «{ref}»: {status}.\n"
            "منبع: SQL Server / lead"
        )
    full_name = row.get("full_name") or "بدون نام"
    company = row.get("company_name") or "نامشخص"
    subject = row.get("subject") or "بدون موضوع"
    lines = [
        f"خلاصه سرنخ «{ref}»:",
        f"نام: {full_name}",
        f"شرکت: {company}",
        f"موضوع: {subject}",
        f"وضعیت: {status}",
        f"تاریخ ثبت: {created}",
        "منبع: SQL Server / lead",
    ]
    return "\n".join(lines)


def format_lead_count_answer(company: str, count: int, statuses: list[int] | None, canonicals: list[str] | None = None) -> str:
    if not count:
        return f"شرکتی با نام «{company}» سرنخ یافت نشد.\nمنبع: SQL Server / lead"
    multi = lead_status_display(canonicals, statuses)
    if multi and len(canonicals or []) > 1:
        return f"شرکت «{company}» در مجموع {count} سرنخ با وضعیت‌های «{multi}» دارد.\nمنبع: SQL Server / lead"
    status_label = ""
    if statuses:
        if set(statuses) == {1}:
            status_label = " (جدید)"
        elif set(statuses) == {2}:
            status_label = " (تماس گرفته شده)"
        elif set(statuses) == {3}:
            status_label = " (قابل پذیرش)"
        elif set(statuses) == {4}:
            status_label = " (از دیگری خرید کرده)"
        elif set(statuses) == {5}:
            status_label = " (موفق به تماس نشدیم)"
        elif set(statuses) == {6}:
            status_label = " (دیگر علاقمند نیستند)"
        elif set(statuses) == {7}:
            status_label = " (لغو شده)"
    return f"شرکت «{company}» در مجموع {count} سرنخ{status_label} دارد.\nمنبع: SQL Server / lead"


def format_lead_answer(company: str, rows: list[dict], statuses: list[int] | None = None, canonicals: list[str] | None = None) -> str:
    multi = lead_status_display(canonicals, statuses)
    if multi and len(canonicals or []) > 1:
        if not rows:
            return f"برای شرکت «{company}» سرنخ با وضعیت‌های «{multi}» پیدا نشد.\nمنبع: SQL Server / lead"
        lines = [f"سرنخ‌های شرکت «{company}» با وضعیت‌های «{multi}» ({len(rows)} مورد):"]
        for index, row in enumerate(rows, start=1):
            full_name = row.get("full_name") or "بدون نام"
            company_name = row.get("company_name") or "نامشخص"
            subject = row.get("subject") or "بدون موضوع"
            status = row.get("status_label") or (_code_text(row.get("status_code")) or "نامشخص")
            created = str(row.get("created_on") or "")[:10] if row.get("created_on") else "تاریخ نامشخص"
            qualified = row.get("qualified_opportunity_id")
            qualified_str = f" → فرصت: {qualified}" if qualified else ""
            lines.append(f"{index}) {full_name} ({company_name}) — {subject} — {status} — {created}{qualified_str}")
        lines.append("منبع: SQL Server / lead")
        return "\n".join(lines)
    if not rows:
        return f"برای شرکت «{company}» سرنخ{lead_status_label(statuses)} پیدا نشد.\nمنبع: SQL Server / lead"
    lines = [f"سرنخ‌های{lead_status_label(statuses)} شرکت «{company}» ({len(rows)} مورد):"]
    for index, row in enumerate(rows, start=1):
        full_name = row.get("full_name") or "بدون نام"
        company_name = row.get("company_name") or "نامشخص"
        subject = row.get("subject") or "بدون موضوع"
        status = row.get("status_label") or (_code_text(row.get("status_code")) or "نامشخص")
        created = str(row.get("created_on") or "")[:10] if row.get("created_on") else "تاریخ نامشخص"
        qualified = row.get("qualified_opportunity_id")
        qualified_str = f" → فرصت: {qualified}" if qualified else ""
        lines.append(f"{index}) {full_name} ({company_name}) — {subject} — {status} — {created}{qualified_str}")
    lines.append("منبع: SQL Server / lead")
    return "\n".join(lines)


def format_date_count_answer(day: date, count: int) -> str:
    return f"تعداد تیکت‌های ثبت‌شده در تاریخ {day.isoformat()} برابر {count} است.\nمنبع: SQL Server / incident"


def format_date_range_count_answer(start: date, end: date, count: int) -> str:
    return (
        f"تعداد تیکت‌های ثبت‌شده از {start.isoformat()} تا قبل از "
        f"{end.isoformat()} برابر {count} است.\nمنبع: SQL Server / incident"
    )


def format_top_customers_answer(rows: list[dict], order: str = "desc") -> str:
    if not rows:
        return "برای فیلد مشتری هیچ تیکتی پیدا نشد.\nمنبع: SQL Server / incident"
    adjective = "کمترین" if (order or "").strip().lower() == "asc" else "بیشترین"
    lines = [f"مشتریان با {adjective} تعداد تیکت:"]
    for index, row in enumerate(rows, start=1):
        lines.append(f"{index}) {row.get('customer') or 'نامشخص'} — {row.get('ticket_count') or 0}")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_distinct_customers_answer(count: int) -> str:
    return f"تعداد مشتریانی که حداقل یک تیکت دارند: {count}\nمنبع: SQL Server / incident"


def format_company_list_answer(rows: list[dict], start: str = "", end: str = "") -> str:
    """List of distinct companies (Bug 3)."""
    scope = f"از {start} تا {end}" if start and end else ""
    if not rows:
        return f"در بازهٔ انتخابی تیکتی ثبت نشده است{(' (' + scope + ')') if scope else ''}.\nمنبع: SQL Server / incident"
    lines = [f"شرکت‌هایی که در بازهٔ انتخابی تیکت ثبت کرده‌اند{(' (' + scope + ')') if scope else ''}:"]
    for index, row in enumerate(rows, start=1):
        lines.append(f"{index}) {row.get('customer') or 'نامشخص'} — {row.get('ticket_count') or 0} تیکت")
    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)


def format_year_count_answer(year: int, count: int) -> str:
    return f"در سال {year} تعداد تیکت‌های ثبت‌شده برابر {count} است.\nمنبع: SQL Server / incident"


def normalize_person_name(value: str) -> str:
    value = _clean_question_value(value)
    value = strip_grammatical_wrapper(value)
    value = _strip_command_suffix(value)
    value = re.sub(r"\b(چند|چه تعداد|چقدر|تیکت|کیس|case|است|هست|دارد|را|رو)\b.*$", "", value, flags=re.IGNORECASE)
    value = _strip_entity_noise(value)
    value = _strip_trailing_question_words(value)
    return " ".join(value.replace("ي", "ی").replace("ك", "ک").split()).lower()


def normalize_customer_name(value: str) -> str:
    value = _clean_question_value(value)
    value = strip_grammatical_wrapper(value)
    value = _strip_command_suffix(value)
    value = re.sub(r"\s+(?:را|رو)\s+(?:لیست|نمایش|نشان|بگو|بده).*$", "", value, flags=re.IGNORECASE)
    # Leading opportunity vocabulary («فرصت‌های باز/برنده/لغو X») is never
    # part of the name. P2.1: the qualifier alternation lives in the shared
    # vocabulary.
    value = re.sub(
        r"^(?:فرصت(?:های|هاي|ها|هایی|هايي)?|لیست|نمایش|نشان)[\s‌]+"
        r"(?:(?:" + crm_vocabulary.OPPORTUNITY_NAME_PREFIX_ALT + r")[\s‌]+)?",
        "", value, flags=re.IGNORECASE,
    )
    # Trailing question verbs / second-intent words ("... تعداد تیکت و آخرین
    # تیکت را بگو") must not become part of the customer name.
    # Also strip company 360 command verbs: توضیح بده، توضیح، بنویس، نشان بده،
    # تعریف کن، درباره
    value = re.sub(
        r"\s+(?:لیست|نمایش|نشان|کن|بده|بگو|توضیح\s*بده|توضیح|بنویس|نشان\s*بده|تعریف\s*کن|درباره|تیکت|کیس|case|فرصت|فرصتها|فرصت‌ها|"
        r"فرصتهای|فرصت‌های|تعداد|چند|چقدر|آخرین|اخرین|"
        r"جدیدترین|مجموع|میانگین|اطلاعات|وضعیت|خلاصه|گزارش)\b.*$",
        "", value, flags=re.IGNORECASE,
    )
    # Strip trailing date/month/time phrases so temporal modifiers like
    # «... در فروردین چندتاست؟» leave only the pure company name behind,
    # without destroying legitimate names like «گروه بهمن»، «مهر»، or «آذر».
    _months_alt = "|".join(re.escape(m.replace("آ", "ا")) for m in JALALI_MONTHS) + "|فروردین|اردیبهشت|خرداد|تیر|مرداد|شهریور|مهر|آبان|ابان|آذر|اذر|دی|بهمن|اسفند"
    value = re.sub(
        r"\s+(?:(?:(?:در|طی|طول|از)\s+)(?:ماه\s+)?(?:" + _months_alt + r")|امروز|دیروز|امسال|پارسال|\d{4})\b.*$",
        "", value, flags=re.IGNORECASE,
    )
    value = _strip_entity_noise(value)
    value = _strip_trailing_question_words(value)
    return " ".join(value.replace("ي", "ی").replace("ك", "ک").split()).lower()


# ---- Entity noise stripping (Bug 2) --------------------------------------
# Honorifics and ranking/functional words must NEVER become part of an extracted
# owner/customer name. «آقای سراج» -> «سراج», «۲ مشتری اول از نظر ...» -> "".
# The leading alef (آ/ا) is normalized so «اقای»/«آقای» and «اخرین»/«آخرین»
# compare equal before matching.
_HONORIFIC_RE = re.compile(
    r"\b(?:آقای|اقای|آقا|اقا|خانم|خانوم|سرکار|مهندس|دکتر|استاد|جناب|mr|mrs|ms)\b",
    re.IGNORECASE,
)
# P2.1: the status-word slots below come from the shared vocabulary
# (OPPORTUNITY_NOISE_ALT / LEAD_NOISE_ALT); the remaining functional words
# stay here. Behavior is unchanged (verified by router + golden suites).
_FUNCTIONAL_ENTITY_RE = re.compile(
    r"\b(?:اول|دوم|سوم|برتر|اخرین|آخرین|اولش|اولینش|دومیش|سومیش|چهارمش|پنجمش|آخریش|آخرینش|از|نظر|رتبه|تعداد|مال|کیه|چی|چیست|"
    r"شده|شد|شدند|ثبت|است|هست|بود|دارد|داره|دارم|داریم|دارن|دارید|دارند|"
    r"هستم|هستیم|هستید|هستند|کنم|کنیم|کنند|کیست|چیه|"
    r"چند|چندتا|چندتاست|چندتاس|چنداست|چنده|چقدر|چقدره|کدومه|کدوم|کدامه|"
    r"میباشد|میباشه|را"
    r"|" + crm_vocabulary.OPPORTUNITY_NOISE_ALT +
    r"|" + crm_vocabulary.LEAD_NOISE_ALT +
    # P1.1: a plural suffix is never part of a name («ها» residue must break
    # the candidate instead of becoming it).
    r"|ها|های|هاي|هایی|هايي)\b",
    re.IGNORECASE,
)
# Company/customer marker words that are part of the *question*, not the name.
_CUSTOMER_MARKER_RE = re.compile(r"\b(?:شرکت|مشتری|customer)\b", re.IGNORECASE)
# Marker-only referential scope («همین مشتری», «این شرکت»): resolved against
# session context, never executed globally and never inherited silently.
_REFERRAL_RE = re.compile(
    r"(?:همین|این|آن|اون|فعلی|قبلی)[\s\u200c]*(?:مشتری|شرکت)", re.IGNORECASE)
# Owner-word spellings, including common typos. Used for owner detection in
# extraction and latest-field regexes. Narrow: these exact tokens only, never
# fuzzy-matched, so entity names cannot be corrupted by over-normalization.
OWNER_WORD_ALTS: tuple[str, ...] = ("مالک", "مسئول", "مسعول", "مسئوول", "اونر")
_OWNER_WORD_ALT_RE = r"مالک|مسئول|مسعول|مسئوول"
# Trailing command suffixes glued to a customer name («نیرو فراب رابگو»).
# Suffix-aware: stripped only at the very end of the candidate, and only when
# a non-empty remainder survives, so a real name is never eaten.
_COMMAND_SUFFIX_RE = re.compile(
    r"(?:\s*(?:را|رو))?\s*(?:بگو|بگین|بگید|نشان\s*بده|نشون\s*بده|نمایش\s*بده|"
    r"نمایش\s*بدین|بده|بدین|بنویس|بنویسید|توضیح\s*بده|توضیح\s*بدین|"
    r"تعریف\s*کن|تعریف\s*کنید|لیست\s*کن|درباره)\s*$",
    re.IGNORECASE,
)
_LEADING_PLEASE_RE = re.compile(
    r"^(?:لطفا|لطفاً|خواهشا|خواهشاً)\s+(?:بگو|بگین|بگید)?\s*",
    re.IGNORECASE,
)


def _strip_command_suffix(value: str) -> str:
    """Remove a trailing command tail from an entity candidate (narrow)."""
    text = (value or "").strip()
    if not text:
        return text
    stripped = _COMMAND_SUFFIX_RE.sub("", text).strip()
    stripped = _LEADING_PLEASE_RE.sub("", stripped).strip()
    # Never return an empty remainder: the whole value may itself be a name.
    return stripped if stripped else text
# Time / month words must NEVER become an entity candidate: «تعداد تیکت های
# امروز» / «... شهریور» is a date question, not an entity named «امروز».
_DATE_WORDS = ("امروز", "دیروز", "هفته", "ماه", "سال", "اخیر", "گذشته", "قبل", "پیش", "تاریخ")
_DATE_MONTH_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(w) for w in (*_DATE_WORDS, *(m.replace("آ", "ا") for m in JALALI_MONTHS))) + r")\b",
    re.IGNORECASE,
)
# Whole-scope words reinforce the count-all route and must never be an entity.
_SCOPE_RE = re.compile(
    r"\b(?:کل|کلا|مجموعا|موجود|سیستم|دیتابیس|database|crm|همه|تمام|روی|در)\b",
    re.IGNORECASE,
)


def _canon_token(value: str) -> str:
    """Canonicalize a token for noise checks (آ→ا, ي→ی, ك→ک, lower)."""
    return (value or "").replace("آ", "ا").replace("ي", "ی").replace("ك", "ک").lower()
# A field word BEFORE the latest subject ("مالکِ آخرین تیکت") marks a
# field-of-latest question, never a named entity.
_LATEST_FIELD_PREFIX_RE = re.compile(
    r"\b(?:مالک|مسئول|مسعول|مسئوول|کارشناس|مشتری|شرکت|عنوان|موضوع|شماره|تاریخ)\b",
    re.IGNORECASE,
)


def _normalize_alef(value: str) -> str:
    """Normalize the leading alef (آ -> ا) so «اقای»/«آقای» are equivalent."""
    return re.sub(r"\bآ", "ا", value or "")


def _strip_entity_noise(value: str) -> str:
    value = _normalize_alef(value or "")
    value = _HONORIFIC_RE.sub(" ", value)
    value = _FUNCTIONAL_ENTITY_RE.sub(" ", value)
    return " ".join(value.split())


# ---- Bug (batch 4.1): trailing interrogative/connective words ----------------
# «وضعیت مشتری مدیران صنعت چطور؟» -> «مدیران صنعت چطور» and «آخرین تیکت خانه
# سرمایه و جوابش چی بود؟» -> «خانه سرمایه و» must STOP their candidate at the
# first trailing question word / connective (چطور، چی بود، چی، و، را، از، ...),
# leaving only the real entity name. The candidate has already lost its leading
# markers; this strips what got glued to its *tail*.
_TRAILING_QUESTION_STOP = re.compile(
    r"(?:^|\s)(?:چطور|چطوره|چگونه|چی|چیه|چیست|کی|کیه|کدوم|کدام|چه|جوابش?\s*(?:چی|چطور|چه)\s*(?:بود|هست)?|"
    r"و\s*جواب|چی\s*بود|چطور\s*بود|چند|چقدر|کجاست|کجاست|است|هست|بود|دارد|داره)\b.*$",
    re.IGNORECASE,
)
# A bare conjunction that glued a second clause («... سرمایه و جوابش»). The «و»
# is only stripped when a question verb follows; a legitimate «و» inside a name
# («نیرو و فراب») is preserved by requiring the tail to look like a question.
_TRAILING_CONJ_RE = re.compile(
    r"\s+(?:و|را|از)\s+(?:جواب|پاسخ|چی|چطور|چند|چطور|آخرین|تعداد|لیست)\b.*$",
    re.IGNORECASE,
)


def _strip_trailing_question_words(value: str) -> str:
    text = value or ""
    text = _TRAILING_QUESTION_STOP.sub(" ", text)
    text = _TRAILING_CONJ_RE.sub(" ", text)
    return " ".join(text.split())


# ---- P1.1: a plural suffix / quantifier word is never an entity -------------
# «تعداد سرنخ ها» used to extract the company «ها» (LIKE %ها% -> a wrong
# partial count). Any candidate that normalizes to one of these is rejected
# in _validate_candidate / is_plausible_entity_name / _candidate_name, so the
# fix is general (فرصت ها / تیکت ها / قرارداد ها recur the same way).
_ENTITY_STOP_WORDS = frozenset({
    "ها", "های", "هاي", "هایی", "هايي", "هایش", "هاش",
    "تا", "عدد", "تعداد", "مورد",
})

# Subject words whose plural suffix must collapse to the bare subject BEFORE
# extraction, so «سرنخ‌ها/سرنخ ها/سرنخهای/سرنخ های/سرنخ‌هایش» all behave identically.
_PLURAL_SUBJECT_RE = re.compile(
    r"(سرنخ|لید|فرصت|تیکت|کیس|قرارداد)"
    r"(?:[\s\u200c\-]*)(?:هایش|هاش|هایی|هايي|های|هاي|ها)(?![\u0600-\u06FF])",
    re.IGNORECASE,
)


def _is_entity_stop_word(value: str | None) -> bool:
    """True when a token/candidate is a bare plural suffix or quantifier."""
    norm = _canon_token(value).replace("\u200c", " ").strip()
    norm = " ".join(norm.split())
    return norm in _ENTITY_STOP_WORDS


def _collapse_plural_subject(question: str) -> str:
    """Collapse «<subject> <plural-suffix>» to the bare subject.

    Prevents the plural marker from surviving as an entity-candidate residue
    when a branch regex backtracks (e.g. «تعداد سرنخ ها» -> «تعداد سرنخ»,
    which then correctly yields no entity instead of the company «ها»).
    """
    return _PLURAL_SUBJECT_RE.sub(r"\1", question or "")


# ---- Item 3 (repair batch): reject verb-phrase "entities" --------------------
# «کدام مشتری قرارداد فسخ کرده» produced the customer «قرارداد فسخ کرده», which
# then drove a confident but completely unrelated answer. A candidate made only
# of domain/verb words is NOT a name: the caller must surrender instead.
_NON_NAME_TOKENS = frozenset({
    "قرارداد", "قراردادها", "فسخ", "کرده", "کردند", "کرد", "شده", "شد", "شدند",
    "دارد", "دارند", "داشته", "نداشته", "لغو", "کنسل", "باطل", "تمدید",
    "پرداخت", "پرداخته", "بدهی", "طلب", "تسویه", "مرجوع", "بسته", "باز",
    "تیکت", "تیکتها", "کیس", "مشکل", "مشکلات", "خطا", "درخواست", "سفارش",
    "وضعیت", "اطلاعات", "گزارش", "موضوع", "عنوان", "توضیح",
    "داریم", "دارن", "هستیم", "هست", "شد", "شدند", "کنیم",
    "فرصت", "فرصتها", "فرصتهای", "ها", "های", "هاي", "هایی", "هایش", "هاش",
    "فروش", "فروشها", "فروشهای", "فروش‌ها", "با", "به", "از", "در", "برای", "براي",
    "برنده", "برده", "موفق", "فقط", "بازها", "بسته‌ها", "بستهها",
    "اولش", "اولینش", "دومیش", "سومیش", "چهارمش", "پنجمش", "آخریش", "آخرینش",
})


def is_plausible_entity_name(candidate: str | None) -> bool:
    """True when a candidate can plausibly be a real owner/company name.

    Fail-closed on verb phrases and pure domain vocabulary so the router can
    surrender to sql_agent / «متوجه نشدم» instead of answering a *different*
    question with high confidence.
    """
    name = " ".join((candidate or "").split())
    if not name or len(name) <= 1:
        return False
    # P1.1: a bare plural suffix / quantifier word is never an entity
    # («تعداد سرنخ ها» must not become the company «ها»).
    if _is_entity_stop_word(name):
        return False
    tokens = [_canon_token(t) for t in re.split(r"[\s\u200c]+", name) if t]
    if not tokens:
        return False
    # Every token being domain/verb vocabulary means this is a phrase, not a name.
    return not all(t in _NON_NAME_TOKENS for t in tokens)


def _candidate_name(rest: str) -> str | None:
    """Capture up to 3 consecutive name-like tokens as an entity candidate.

    A numeric token anywhere means the phrase is a count/limit question
    («۵ تا اخیر»), not a name. Functional/honorific tokens end the candidate.
    «نیرو فراب» -> «نیرو فراب», «نیرو فراب پاسارگاد» -> full name.
    """
    tokens = [w for w in re.split(r"[\s\u200c]+", rest) if w]
    tokens = [t.strip("«»\"'()[]{}.,;:!؟?،؛–—-") for t in tokens]
    tokens = [t for t in tokens if t]
    if not tokens:
        return None
    if any(re.fullmatch(r"\d+", t) for t in tokens):
        return None
    name_tokens: list[str] = []
    for t in tokens:
        tn = _canon_token(t)
        # P1.1: a plural-suffix / quantifier token is never part of a name;
        # skip it instead of letting «ها» become the whole candidate.
        if _is_entity_stop_word(t):
            continue
        if (
            _FUNCTIONAL_ENTITY_RE.search(tn)
            or _HONORIFIC_RE.search(tn)
            or _DATE_MONTH_RE.search(tn)
            or _SCOPE_RE.search(tn)
        ):
            break
        name_tokens.append(t)
        if len(name_tokens) >= 3:
            break
    if not name_tokens:
        return None
    # Strip a trailing bare conjunction/preposition («... سرمایه و», «... صنعت را»)
    # so a second intent clause never becomes part of the name.
    while name_tokens and _canon_token(name_tokens[-1]) in ("و", "را", "از", "با", "به"):
        name_tokens.pop()
    if not name_tokens:
        return None
    name = normalize_person_name(" ".join(name_tokens)).strip("؟?،؛,.!؛")
    # A single-character or punctuation-only token is not a name.
    if not name or len(name) <= 1:
        return None
    # P1.1: the assembled candidate must not be a bare plural/quantifier word.
    if _is_entity_stop_word(name):
        return None
    return name


def _normalize_for_match(value: Any) -> str:
    """Canonical form for exact/substring/fuzzy name comparison."""
    s = str(value or "").lower().strip()
    s = s.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    s = re.sub(r"(?:(?<=^)|(?<=\s))آ", "ا", s)
    s = re.sub(r"[-‐‑‒–—_]+", " ", s)
    s = re.sub(r"\b(?:شرکت|مشتری|customer)\b", " ", s, flags=re.IGNORECASE)
    return " ".join(s.split())


def _edit_distance_limited(a: str, b: str, limit: int = 2) -> int | None:
    """Levenshtein distance with a small early-exit limit (no dependency)."""
    if abs(len(a) - len(b)) > limit:
        return None
    if a == b:
        return 0
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i]
        row_min = i
        for j, cb in enumerate(b, start=1):
            value = min(
                current[j - 1] + 1,
                previous[j] + 1,
                previous[j - 1] + (ca != cb),
            )
            current.append(value)
            row_min = min(row_min, value)
        if row_min > limit:
            return None
        previous = current
    distance = previous[-1]
    return distance if distance <= limit else None


def _fuzzy_distance(candidate: str, value: str) -> int | None:
    """Whole-name and token fuzzy distance with the 0.7-1.4 length guard."""
    if not candidate or not value:
        return None
    ratio = len(candidate) / max(1, len(value))
    if 0.7 <= ratio <= 1.4 and candidate[0] == value[0]:
        distance = _edit_distance_limited(candidate, value, 2)
        if distance is not None:
            return distance
    # Single-token typo inside a multi-token name: «پسارگاد» -> «پاسارگاد».
    if " " not in candidate:
        token_distances = []
        for token in value.split():
            token_ratio = len(candidate) / max(1, len(token))
            if 0.7 <= token_ratio <= 1.4 and candidate[0] == token[0]:
                distance = _edit_distance_limited(candidate, token, 2)
                if distance is not None:
                    token_distances.append(distance)
        return min(token_distances) if token_distances else None
    return None


def _find_entity_matches(candidate: str, values: list | None) -> tuple[str | None, str | None]:
    """Best name + optional nearest alternative, preserving frequency order."""
    c = _normalize_for_match(candidate)
    if not c:
        return None, None
    # Spaceless form for approved spacing/ZWNJ aliases («نیروفراب»,
    # «نیرو فراب», «نیرو‌فراب»): discovery only, the returned canonical
    # value is still the DB-backed name.
    c_compact = c.replace(" ", "")
    ranked: list[tuple[int, int, int, int, str]] = []
    for index, v in enumerate(values or []):
        nv = _normalize_for_match(v)
        if not nv:
            continue
        if c == nv or (c_compact and c_compact == nv.replace(" ", "")):
            tier, distance = 0, 0
        elif c in nv or nv in c:
            tier, distance = 1, abs(len(c) - len(nv))
        else:
            distance = _fuzzy_distance(c, nv)
            if distance is None:
                continue
            tier = 2
        # Shorter first, then frequency order from distinct_values.
        ranked.append((tier, distance, len(nv), index, str(v)))
    if not ranked:
        return None, None
    ranked.sort()
    best = ranked[0]
    # The next plausible candidate is disclosed (not blocking). This covers a
    # shared-prefix pair such as «ملک مقوا» / «کارخانه ملک مقوا»: shorter / more
    # frequent wins, but the user is told about the alternative.
    alternative = ranked[1][4] if len(ranked) > 1 else None
    return best[4], alternative


def _find_entity_match(candidate: str, values: list | None) -> str | None:
    """Backward-compatible best match helper."""
    return _find_entity_matches(candidate, values)[0]


def resolve_person_matches(candidate: str, distinct_owners: list | None) -> tuple[str, str | None, list[str]]:
    """Resolve a person/owner candidate against distinct owners with 0/1/multiple distinction.

    Returns (status, canonical_name, matches):
      - status == "unique": exactly one canonical match; canonical_name is that DB name.
      - status == "ambiguous": multiple valid matches; clarification required (no auto-pick!).
      - status == "none": zero matches found.
    """
    clean_candidate = normalize_person_name(candidate)
    c = _normalize_for_match(clean_candidate)
    if not c:
        return "none", None, []

    c_compact = c.replace(" ", "")
    exact_matches: list[str] = []
    token_matches: list[str] = []

    c_tokens = [t for t in c.split() if t]

    for v in (distinct_owners or []):
        nv = _normalize_for_match(str(v))
        if not nv:
            continue
        nv_compact = nv.replace(" ", "")
        if c == nv or (c_compact and c_compact == nv_compact):
            exact_matches.append(str(v))
            continue
        nv_tokens = [t for t in nv.split() if t]
        if len(c_tokens) == 1:
            if c_tokens[0] in nv_tokens:
                token_matches.append(str(v))
        else:
            if all(t in nv_tokens for t in c_tokens):
                token_matches.append(str(v))

    if exact_matches:
        if len(exact_matches) == 1:
            return "unique", exact_matches[0], exact_matches
        return "ambiguous", None, exact_matches

    if token_matches:
        if len(token_matches) == 1:
            return "unique", token_matches[0], token_matches
        return "ambiguous", None, token_matches

    return "none", None, []


def disambiguate_entity(candidate: str, distinct_owners: list, distinct_customers: list) -> tuple[str, str | None, bool | str | list[str]]:
    """Resolve a bare candidate against the DB DISTINCT name lists.

    Returns ``(kind, matched_name, resolution_note)`` where ``kind`` is one of
    ``"customer"`` / ``"owner"`` / ``"owner_ambiguous"`` / ``"none"``.
    Distinguishes 0, 1, and multiple valid person matches without auto-picking.
    """
    owner_st, matched_owner, owner_cands = resolve_person_matches(candidate, distinct_owners)
    if owner_st == "ambiguous":
        return "owner_ambiguous", candidate, owner_cands

    customer_match, customer_alt = _find_entity_matches(candidate, distinct_customers)
    owner_match = matched_owner if owner_st == "unique" else None

    if customer_match and owner_match:
        return "customer", customer_match, (
            f"نزدیک‌ترین: {customer_match} — اگر منظور {owner_match} بود بگویید"
        )
    if customer_match:
        note = f"نزدیک‌ترین: {customer_match} — اگر منظور {customer_alt} بود بگویید" if customer_alt else False
        return "customer", customer_match, note
    if owner_match:
        return "owner", owner_match, False
    return "none", None, False


def _resolve_with_lists(hint: str | None, candidate: str, distinct_owners: list, distinct_customers: list) -> tuple[str, str | None, bool | str | list[str]]:
    """Resolve an extracted (hint, candidate) pair against the DB name lists."""
    if hint == "customer":
        matched, alternative = _find_entity_matches(candidate, distinct_customers)
        note = f"نزدیک‌ترین: {matched} — اگر منظور {alternative} بود بگویید" if matched and alternative else False
        return ("customer", matched or candidate, note) if matched else ("none", None, False)
    if hint == "owner":
        st, matched, matches = resolve_person_matches(candidate, distinct_owners)
        if st == "unique":
            return ("owner", matched, False)
        if st == "ambiguous":
            return ("owner_ambiguous", candidate, matches)
        return ("none", None, False)
    return disambiguate_entity(candidate, distinct_owners, distinct_customers)


def _validate_candidate(candidate: str) -> str | None:
    """Validate and clean an entity candidate.

    Returns None if the candidate is invalid (empty, too short, only punctuation/numbers).
    Strips trailing question marks, exclamation points, and question words
    that may have been glued to the end of the candidate.
    """
    if not candidate:
        return None
    # Leading grammatical wrappers («برای نیرو فراب» -> «نیرو فراب») are
    # never part of the name. Stripping is candidate discovery only:
    # canonical identity still comes from DB-backed resolution.
    candidate = strip_grammatical_wrapper(candidate)
    if not candidate:
        return None
    # Suffix-aware command-tail strip («نیرو فراب رابگو» -> «نیرو فراب»).
    # Runs before every other check so the tail can never survive as a name.
    candidate = _strip_command_suffix(candidate)
    # P1.1: a bare plural suffix / quantifier word is never an entity.
    if _is_entity_stop_word(candidate):
        return None
    # Strip trailing question marks, exclamation, and question punctuation
    candidate = re.sub(r"[?!،.]\s*$", "", candidate, flags=re.IGNORECASE)
    # Strip common question words that may be attached to the end
    # Note: removed 'ی' from the list to avoid stripping it from Persian names like رضایی، نظری
    candidate = re.sub(r"\s*(?:چندتاش|چندتاست|چنداست|چنده|چه تعداد|چقدر|کی|کند|را|از|تو|تونی|چطوره|چطور|چی|چیه|کیه|کدوم|کدام|چه)\s*$", "", candidate, flags=re.IGNORECASE)
    # Strip remaining question marks and punctuation
    candidate = candidate.strip("?!،. ")
    # P1.1: re-check after stripping (e.g. «ها چطور» -> «ها»).
    if not candidate or _is_entity_stop_word(candidate):
        return None
    # Check minimum length (at least 2 chars)
    if not candidate or len(candidate) <= 1:
        return None
    # Check that candidate contains at least one Latin or Persian character (not just symbols/numbers)
    has_persian = bool(re.search(r"[\u0600-\u06FF]", candidate))
    has_latin = bool(re.search(r"[A-Za-z]", candidate))
    if not (has_persian or has_latin):
        return None
    # Check it's not just a number (already handled by _candidate_name, but double-check)
    if re.fullmatch(r"\d+[\s\u200c]*\d*", candidate):
        return None
    # Reject candidates that are clearly not entity names (too long, contain functional words)
    words = candidate.split()
    if len(words) > 4:
        return None
    # Reject if contains functional/count words that indicate it's not a name
    functional_words = {"تعداد", "چند", "چندتا", "رکورد", "رکوردها", "جدول", "incident", "سیستم", "در", "کل", "مجموعا", "ان", "اون", "این", "انها"}
    if any(w in functional_words for w in words):
        return None
    return candidate


def _clean_question_value(value: str) -> str:
    return re.sub(r"[؟?،,!.]", " ", value or "").strip()


