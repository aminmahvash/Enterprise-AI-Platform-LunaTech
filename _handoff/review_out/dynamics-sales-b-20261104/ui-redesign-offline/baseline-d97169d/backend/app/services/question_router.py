"""Conservative question routing.

Classifies a user question into one of the supported engines *without* an
extra LLM call on the hot path. The classifier is deliberately conservative:
it only asserts ``GLOBAL_SQL_ANALYTICS`` when the question is clearly about
counting / ranking / aggregation / trends / statistics across the whole
database. Everything less certain falls through to the existing SQL/RAG hybrid
or general chat, so a low-confidence question can never trigger a wrong,
dangerous SQL query.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum

from app.services import crm_vocabulary
from app.services.incident_sql import IncidentSqlService, is_plausible_entity_name, OWNER_WORD_ALTS, _REFERRAL_RE, strip_grammatical_wrapper
from app.services import timefilter
from app.core.text_normalization import original_span, original_fragment

# Control words that must never become customer names («نه»/«بله» route
# through dialogue control, never entity resolution).
_CONTROL_WORDS = frozenset({
    "نه", "نخیر", "خیر", "بله", "باشه", "آره", "اره", "اوکی",
})

_STOPWORDS = {"؟", "؟؟", "؟؟؟", "؟؟؟؟", "؟؟؟؟؟", "؟؟؟؟؟؟",
              "؟ ؟", "؟؟؟ ؟؟؟", "؟؟؟؟ ؟؟؟؟"}

def _extract_safe_entity(question: str) -> tuple[str | None, str | None] | None:
    candidate = IncidentSqlService.extract_entity_candidate(question)
    if candidate is not None and candidate[1]:
        if candidate[1].strip() in _STOPWORDS:
            return None
    return candidate



def _resolve_account_canonical(name: str) -> tuple[str, str | None]:
    """Canonical Account resolution for 360 routing gates.

    Returns ``("unique", canonical_name)`` (exact normalized or
    spaceless-alias match wins, else a single substring candidate),
    ``("ambiguous", raw_name)`` (handler disambiguates with alternatives)
    or ``("none", None)`` (DB unreachable or no candidate: existing
    CLARIFY behaviour preserved).
    """
    from app.services.company_360 import Company360Service

    if not (name or "").strip():
        return ("none", None)
    try:
        outcome = Company360Service().resolve_account_canonical(name.strip())
    except Exception:  # noqa: BLE001 - fail-open to existing CLARIFY paths
        return ("none", None)
    status = str(outcome.get("status") or "none")
    if status == "unique" and (outcome.get("account") or {}).get("name"):
        return ("unique", str(outcome["account"]["name"]))
    if status == "ambiguous":
        return ("ambiguous", name.strip())
    return ("none", None)


logger = logging.getLogger(__name__)


def _entity_params(question: str) -> dict | None:
    """Route params carrying the extracted entity name (P2.2).

    The filter-coverage guard builds its plan conditions ONLY from these
    values (never re-derived from the question text), so an entity-count
    decision must carry the name it was routed on. Returns ``None`` when no
    high-confidence name is present (whole-system intent, unchanged).
    """
    candidate = _extract_safe_entity(question)
    if candidate is not None and candidate[1] and is_plausible_entity_name(candidate[1]):
        return {"name": candidate[1]}
    return None


class QuestionRoute(str, Enum):
    CLARIFY = "CLARIFY"
    SQL_AGENT = "SQL_AGENT"
    INCIDENT_TICKET_SQL = "INCIDENT_TICKET_SQL"
    INCIDENT_COUNT_SQL = "INCIDENT_COUNT_SQL"
    INCIDENT_LATEST_SQL = "INCIDENT_LATEST_SQL"
    INCIDENT_OWNER_SQL = "INCIDENT_OWNER_SQL"
    INCIDENT_TOP_OWNERS_SQL = "INCIDENT_TOP_OWNERS_SQL"
    INCIDENT_CUSTOMER_SQL = "INCIDENT_CUSTOMER_SQL"
    INCIDENT_DATE_COUNT_SQL = "INCIDENT_DATE_COUNT_SQL"
    INCIDENT_TOP_CUSTOMERS_SQL = "INCIDENT_TOP_CUSTOMERS_SQL"
    INCIDENT_DISTINCT_CUSTOMER_SQL = "INCIDENT_DISTINCT_CUSTOMER_SQL"
    INCIDENT_YEAR_COUNT_SQL = "INCIDENT_YEAR_COUNT_SQL"
    # Deterministic routes added while fixing bugs A/C/E/G.
    INCIDENT_LATEST_FIELD_SQL = "INCIDENT_LATEST_FIELD_SQL"
    INCIDENT_LATEST_ENTITY_SQL = "INCIDENT_LATEST_ENTITY_SQL"
    INCIDENT_DATE_LIST_SQL = "INCIDENT_DATE_LIST_SQL"
    INCIDENT_AVG_CUSTOMER_SQL = "INCIDENT_AVG_CUSTOMER_SQL"
    INCIDENT_CUSTOMER_SUMMARY_SQL = "INCIDENT_CUSTOMER_SUMMARY_SQL"
    INCIDENT_TOP_OWNERS_YEAR_SQL = "INCIDENT_TOP_OWNERS_YEAR_SQL"
    INCIDENT_OWNER_COMPARE_SQL = "INCIDENT_OWNER_COMPARE_SQL"
    INCIDENT_SEMANTIC_SQL = "INCIDENT_SEMANTIC_SQL"
    INCIDENT_TEXT_SQL = "INCIDENT_TEXT_SQL"
    INCIDENT_TOPIC_SEARCH_SQL = "INCIDENT_TOPIC_SEARCH_SQL"
    COMPANY_360 = "COMPANY_360"
    TICKET_THREAD = "TICKET_THREAD"
    LATEST_THREAD = "LATEST_THREAD"
    COMPANY_LIST_SQL = "COMPANY_LIST_SQL"
    COMPANY_COMPARE_SQL = "COMPANY_COMPARE_SQL"
    # Deterministic incident follow-ups against structured session context.
    INCIDENT_FOLLOWUP_SQL = "INCIDENT_FOLLOWUP_SQL"
    # Bounded N-latest-tickets list for one resolved customer/owner.
    INCIDENT_N_LATEST_SQL = "INCIDENT_N_LATEST_SQL"
    # Deterministic two-customer comparison over equivalent metrics.
    CUSTOMER_COMPARE_SQL = "CUSTOMER_COMPARE_SQL"
    SCHEMA_OVERVIEW = "SCHEMA_OVERVIEW"
    DOCUMENT_RAG = "DOCUMENT_RAG"
    ENTITY_SQL_RAG = "ENTITY_SQL_RAG"
    GLOBAL_SQL_ANALYTICS = "GLOBAL_SQL_ANALYTICS"
    HYBRID = "HYBRID"
    GENERAL = "GENERAL"
    DEFINITION = "DEFINITION"
    # Opportunity routes
    OPPORTUNITY_COUNT_SQL = "OPPORTUNITY_COUNT_SQL"
    OPPORTUNITY_LIST_SQL = "OPPORTUNITY_LIST_SQL"
    # Lead routes
    LEAD_COUNT_SQL = "LEAD_COUNT_SQL"
    LEAD_LIST_SQL = "LEAD_LIST_SQL"
    # Write-intent refusal (read-only system)
    WRITE_REFUSAL = "WRITE_REFUSAL"
    # Task / Activity route
    TASK_SQL = "TASK_SQL"


# Normalize Arabic/Persian numerals + ZWNJ so keyword matching is stable.
_TRANSLATE = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# These are the ONLY pre-model routes for the SQL-Agent policy. Every other
# question, including terse/multi-condition data questions, reaches the model
# so it can apply the complete R1-R15 prompt contract rather than losing
# meaning to a regex interpretation layer.
#
# Bug B: the old pattern was an exact ``fullmatch`` allow-list, so natural
# phrasings ("چه کارهایی می‌توانی انجام بدهی؟", "یک شوخی کوتاه بگو") fell through
# to the SQL-RAG path and answered small talk with incident chunks. Greetings,
# capability questions and joke requests are now recognised as whole-sentence
# patterns and can never retrieve CRM data.
_GREETING_RE = re.compile(
    r"^(?:سلام|درود|هی|های|hello|hi|خداحافظ|بدرود|ممنون|مرسی|متشکرم|تشکر|سپاس|"
    r"صبح\s*بخیر|عصر\s*بخیر|شب\s*بخیر|روز\s*بخیر|وقت\s*بخیر|چطوری|چطوری\?|خوبی|(?:حالت|حال\s*شما)\s*(?:چطوره|چطور\s*است))"
    r"[\s،,]*(?:خوبی|چطوری|عزیز|دوست\s*من|جان)?\s*[!؟?.،]*$",
    re.IGNORECASE,
)
# "چه کارهایی می‌توانی انجام بدهی؟" / "چه کمکی می‌تونی بکنی؟" / "قابلیت‌هایت چیست؟"
_CAPABILITY_RE = re.compile(
    r"(?:چه\s+(?:کار|کارها|کارهایی|کمکی|کاری)\s+.{0,25}(?:می|توان|تون|بلد)"
    r"|چی\s+کار\s+.{0,15}(?:می|بلد)"
    # "قابلیت‌هایت چیست؟" / "توانایی هایت را بگو" — the ZWNJ is normalised to a
    # space upstream, so allow an optional space before the possessive suffix.
    r"|(?:قابلیت|توانایی|امکانات|کارایی|کارکرد)(?:\s*ها)?(?:\s*(?:یت|ات|ت|ی))?\s*"
    r"(?:چیست|چیه|چی\s*هست|را\s*بگو|رو\s*بگو|بگو|کدام(?:ند)?)"
    r"|(?:در\s*چه\s*(?:زمینه|موردی?)\s*.{0,20}(?:کمک|می))"
    r"|(?:خودت?\s*را?\s*معرفی\s*کن)|(?:تو\s*کی\s*هستی)|(?:شما\s*کی\s*هستید)"
    r"|(?:what\s+can\s+you\s+do))",
    re.IGNORECASE,
)
# "یک شوخی بگو" / "یه جوک تعریف کن" / "یک شوخی کوتاه بگو"
_JOKE_RE = re.compile(
    r"(?:(?:یک|یه|چند)?\s*(?:شوخی|جوک|جک|لطیفه)\s*(?:کوتاه|باحال|خنده\s*دار|جالب)?\s*"
    r"(?:بگو|تعریف\s*کن|بلدی|بنویس|بساز)"
    r"|(?:بگو|تعریف\s*کن)\s*(?:یک|یه)?\s*(?:شوخی|جوک|جک|لطیفه)"
    r"|tell\s+me\s+a\s+joke)",
    re.IGNORECASE,
)
# Chit-chat / opinion / creative asks that carry no CRM data intent at all.
_SMALLTALK_RE = re.compile(
    r"(?:حالت\s*چطوره|حال\s*شما|اسمت\s*چیه|نامت\s*چیست|چند\s*سالته"
    r"|یک\s*شعر\s*بگو|یک\s*داستان\s*بگو|هوش\s*مصنوعی\s*هستی"
    r"|هوا\s*(?:چطور|چطوره|چجوریه|چجوره|امروز)|آب\s*و?\s*هوا"
    r"|یک?\s*(?:دستور\s*غذا|فیلم|آهنگ|بازی|ترانه)\s*(?:بگو|پیشنهاد)"
    r"|فوتبال|ورزش\s*(?:چی|چطور)|نتیجه\s*بازی)",
    re.IGNORECASE,
)
_DIRECT_DOCS_RE = re.compile(r"(?:راهنما|آموزش|ifd|تنظیمات)", re.IGNORECASE)

# Write-intent verbs that must be refused immediately (read-only system).
# Matches: ببندش، ببند، بسته کن، حذف کن، آپدیت کن، تغییر بده، ویرایش کن
# anywhere in a ticket/company question → immediate fixed refusal.
_WRITE_INTENT_RE = re.compile(
    r"(?:ببندش|ببند|بسته\s*کن|حذف\s*کن|آپدیت\s*کن|تغییر\s*بده|ویرایش\s*کن|ایجاد\s*کن|بساز|ثبت\s*کن|اضافه\s*کن|درج\s*کن)",
    re.IGNORECASE,
)
# CRM entity markers that indicate a ticket/company context for write-intent.
_WRITE_CONTEXT_TERMS = ("تیکت", "کیس", "case", "incident", "شرکت", "مشتری", "فرصت", "رکورد", "مورد", "فاکتور", "سفارش", "سرنخ", "پیش‌فاکتور", "پیش فاکتور", "یادداشت")

# "اینسیدنت چیه" / "اسم این جدول چیه" / "تیکت یعنی چه" — a question about the
# entity/table itself, never a data query. Only allowlisted table words, and must
# not carry a competing intent (latest/count/list/entity…).
_DEFINITION_TABLE_WORDS = ("تیکت", "اینسیدنت", "incident", "کیس", "case", "جدول", "فرصت", "سرنخ")
_DEFINITION_WHAT_TERMS = ("چیه", "چیست", "چی هست", "یعنی چه", "یعنی چیه", "چه معنی", "معنیش", "چه چیزیه")
_DEFINITION_BLOCKERS = (
    "آخرین", "اخرین", "جدیدترین", "تعداد", "چند", "چقدر", "لیست", "نمایش",
    "نشان", "کدام", "کدوم", "بیشترین", "کمترین", "مالک", "مشتری", "شرکت",
    # Ticket-field words: a question about a ticket's ثبت/وضعیت is a data
    # question, never a schema description («این تیکت چه زمانی ثبت شده؟»).
    "وضعیت", "ثبت", "ایجاد", "خلاصه",
)


def explicit_ticket_field_request(question):
    """Closed grammar for existing ticket-field reads; retain the original key.

    A recognized prefix with extra constraints is deliberately incomplete,
    never permission to drop those constraints and read the current record.
    """
    from app.core.text_normalization import original_span
    q = _norm(question)
    match = re.match(r'(وضعیت|مالک|مسئول)\s+(?:تیکت|کیس|incident)\s+'
        r'(?P<ticket>(?:cas|tkt)-[a-z0-9]+(?:-[a-z0-9]+)*)(?P<tail>.*)$',q)
    if not match:return None
    complete = re.fullmatch(r'\s*(?:(?:را|رو)\s+)?(?:چیست|چیه|کیست|کیه|بگو|نشان بده|نمایش بده)?[؟?!.،, ]*',match['tail']) is not None
    return {'kind':'status' if match[1]=='وضعیت' else 'owner',
        'ticket':original_span(question,*match.span('ticket')),'complete':complete}


def reference_question_kind(question: str) -> str | None:
    """Recognize record anaphora; identity must come from server context."""
    q = _norm(question)
    if re.fullmatch(r'(?:(?:این|همین|آن|اون)\s+تیکت\s+)?(?:از|برای|مربوط به)\s+(?:کدام|چه)\s+(?:شرکت|مشتری)\s*(?:است|هست)?[؟?!.،, ]*',q):
        return 'customer'
    bare_field = re.fullmatch(
        r'(وضعیت|مالک|مسئول)\s+(?:تیکت|کیس|اینسیدنت|incident)'
        r'(?:\s+(?:(?:را|رو)\s+)?(?:بگو|نشان بده|نمایش بده|چیست|چیه))?[؟?!.،, ]*', q)
    if bare_field:
        # A singular field without an identifier is a context reference,
        # never permission to select an arbitrary record from the source.
        return 'status' if bare_field[1]=='وضعیت' else 'owner'
    possessive_reply = any(_contains_word(q, word) for word in ('جوابش','پاسخش','جوابشون','پاسخشون','جوابشو','پاسخشو'))
    if possessive_reply and any(_contains_word(q, word) for word in ('بدم','بدهم','بنویسم')):
        return 'reply_guidance'
    pointed_record = any(_contains_word(q, prefix+' '+subject)
        for prefix in ('این','همین','آن','اون')
        for subject in ('تیکت','کیس','اینسیدنت','incident','رکورد','مورد')) or any(
            _contains_word(q, subject+' قبلی') for subject in ('تیکت','کیس','اینسیدنت','incident','رکورد','مورد'))
    if possessive_reply or (pointed_record and any(_contains_word(q,w) for w in ('جواب','پاسخ'))):
        return 'reply'
    # Closed existing follow-up vocabulary: a new entity/filter must never be
    # swallowed as an explanation of the previous record.
    record_words = frozenset(('تیکت کیس اینسیدنت incident رکورد مورد').split())
    if _is_bare_summary_ask(q) or (pointed_record and _tokens_in_allowlist(q, _BARE_SUMMARY_ALLOW | record_words)
            and any(_contains_word(q,w) for w in ('توضیح','شرح','خلاصه'))):
        return 'explain'
    followup_words = frozenset(('چه کسی کی بوده بود هست است چیست چیه چی چطوره الان اکنون فعلی بگو بده را رو لطفا لطفاً '
        'مدیر مدیرش مسئول مسئولش مالک مالکش وضعیت وضعیتش اش این همین آن اون تیکت کیس رکورد قبلی').split())
    if _tokens_in_allowlist(q, followup_words):
        if _contains_word(q,'مدیرش') or (pointed_record and _contains_word(q,'مدیر')):
            return 'manager'
        if _contains_word(q,'وضعیتش') or (pointed_record and _contains_word(q,'وضعیت')):
            return 'status'
        if any(_contains_word(q,w) for w in ('مسئولش','مالکش')) or (pointed_record and any(_contains_word(q,w) for w in ('مسئول','مالک'))):
            return 'historical_owner' if any(_contains_word(q,w) for w in ('بود','بوده')) else 'owner'
    if pointed_record or any(_contains_word(q,w) for w in ('مدیرش','وضعیتش','مسئولش','مالکش')):
        return 'unresolved'
    return None

# A free-form question may reach the SQL-Agent only when it contains at least
# one meaningful question/action/domain signal. This prevents one-letter and
# gibberish inputs from being hallucinated as DATA/count by the model.
_MEANINGFUL_FALLBACK_TERMS = (
    "اشخاص", "شخص", "مخاطب", "حساب", "فهرست", "فرصت", "سرنخ",
    "چی", "چیست", "چیه", "کدام", "کدوم", "چطور", "چگونه", "چرا", "کی", "کجا",
    "بگو", "بده", "نشان", "پیدا", "جستجو", "توضیح", "وضعیت", "پروژه", "سیستم",
    "تیکت", "کیس", "incident", "case", "crm", "رکورد", "مشتری", "مالک", "شرکت",
    "تعداد", "چند", "آمار", "میانگین", "مجموع", "لیست", "آخرین", "جدیدترین",
    "امروز", "دیروز", "هفته", "ماه", "سال", "قرارداد", "فایل", "سند",
)

# ---- Semantic / narrative CRM questions (Bug C) -----------------------------
# "مشکلات مربوط به دسترسی کاربران چه بوده است؟" and
# "درباره مشکل نمایش تیکت‌ها چه درخواست‌هایی ثبت شده؟" ask about the *content*
# of tickets. They must reach a semantic path (keyword SQL search + RAG), never
# a bare aggregate count and never an unrelated "latest tickets" list.
_SEMANTIC_TOPIC_RE = re.compile(
    r"(?:"
    r"مشکلات?\s+(?:مربوط\s+به|درباره[\u200c ]?ی?|در\s*مورد|راجع\s*به|در\s*زمینه)\s*\S+"
    r"|(?:درباره[\u200c ]?ی?|در\s*مورد|راجع\s*به)\s+(?:مشکل|خطا|ارور|مسئله|موضوع|بحث|درخواست)"
    r"|چه\s+(?:درخواست|مشکل|خطا|ارور|موارد|مواردی)(?:\s*ها|\u200cهایی|\s*هایی)?\s+"
    r"(?:ثبت\s+شده|مطرح\s+شده|داشتیم|بوده|گزارش\s+شده)"
    r"|(?:مشکلات|خطاها|ارورها)\s+\S+\s+(?:چه\s+بوده|چه\s+هستند|چیست)"
    r")",
    re.IGNORECASE,
)
# Words proving the question is about ticket *content*, not a metric.
_SEMANTIC_SUBJECT_TERMS = (
    "مشکل", "مشکلات", "خطا", "خطاها", "ارور", "ارورها", "درخواست", "درخواست ها",
    "درخواست‌ها", "موضوع", "مسئله", "گزارش", "شرح", "توضیح",
)
# A metric word means the user wants a number, so the semantic path must yield.
_SEMANTIC_METRIC_BLOCKERS = (
    "چند تا", "چندتا", "تعداد", "میانگین", "مجموع", "جمع کل", "درصد",
    "بیشترین تعداد", "کمترین تعداد", "رتبه", "top",
)
# A catalog-table subject (فرصت / قرارداد / future table names) makes the
# question a structured-data ask, so the ticket-content semantic path must never
# swallow it. Kept separate from _SEMANTIC_SUBJECT_TERMS so ticket-content
# questions are unaffected; extend this list when a new table gets a route.
_SEMANTIC_CATALOG_SUBJECT_BLOCKERS = ("فرصت", "قرارداد")


def _norm(text: str) -> str:
    """Normalise a question for keyword matching.

    Bug 2 (repair batch): ZWNJ was already folded to a space, so «بی‌جواب»
    matched, but a plain ASCII/Unicode hyphen was left intact — so the user's
    «بی-جواب» matched no term at all and fell through to the deterministic
    top-customers route, answering a *simplified* question (raw 506). Hyphens
    and underscores between letters are now folded to a space too, so every
    spelling of a compound term normalises to the same token.
    """
    from app.core.text_normalization import normalize_text
    return normalize_text(text)


def _contains_word(text: str, word: str) -> bool:
    """True when ``word`` appears as a whole token, not inside a larger word.

    H3: delegates to the single behavioral implementation in
    :mod:`crm_vocabulary` (Unicode-letter boundaries). Kept under this name
    so existing call sites keep working.

    Plain substring matching made «باز» match inside «بازنده», so an unknown
    status was silently read as the OPEN filter.
    """
    return crm_vocabulary.contains_word(text, word)


def _gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Convert Gregorian to Jalali (jdf algorithm, no external dependency)."""
    g_days = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy, gy = 979, gy - 1600
    else:
        jy, gy = 0, gy - 621
    gy2 = gy + 1 if gm > 2 else gy
    days = 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 - 80 + gd + g_days[gm - 1]
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        return jy, 1 + days // 31, 1 + days % 31
    return jy, 7 + (days - 186) // 30, 1 + (days - 186) % 30


def _jalali_to_gregorian(jy: int, jm: int, jd: int) -> date:
    """Convert Jalali to Gregorian (inverse jdf algorithm)."""
    jy += 1595
    days = -355668 + 365 * jy + (jy // 33) * 8 + ((jy % 33 + 3) // 4) + jd
    days += (jm - 1) * 31 if jm < 7 else (jm - 7) * 30 + 186
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = gy % 4 == 0 and (gy % 100 != 0 or gy % 400 == 0)
    month_days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 1
    for length in month_days:
        if gd <= length:
            break
        gd -= length
        gm += 1
    return date(gy, gm, gd)


# ---- Document questions (contracts / files / clauses) -----------------------
_DOCUMENT_TERMS = (
    "قرارداد",
    "سند",
    "مدارک",
    "فایل",
    "شرایط",
    "بند",
    "ماده ",
    "نوشته شده",
    "قید شده",
    "ذکر شده",
    "متن",
    "سندی که",
)

# ---- Entity / record lookups (a specific record, not a whole-dataset stat) --
# If any of these appear, the question is about *one* record/entity and must
# NOT be treated as a global aggregation question.
_ENTITY_TERMS = (
    "آخرین",
    "اخرین",
    "مشکل",
    "پیدا کن",
    "جستجو کن",
    "مربوط به",
    "تیکتی که",
    "کیسی که",
    "برام پیدا",
)

# ---- Global aggregation / counting / ranking / trend signals ----------------
_AGGREGATION_TERMS = (
    "چند",
    "چه تعداد",
    "تعداد",
    "میانگین",
    "مجموع",
    "جمع",
    "آمار",
    "بیشترین",
    "بیش‌ترین",
    "کمترین",
    "کم‌ترین",
    "بیشتر از",
    "کمتر از",
    "برترین",
    "اولین",
    "تاپ",
    "رتبه",
    "صدر",
    "روند",
    "به تفکیک",
    "تفکیک",
    "در هر ماه",
    "ماهانه",
    "سالانه",
    "توزیع",
    "در کل",
    "کل دیتابیس",
    "کل دیتا",
    "کل سیستم",
)

_COUNTABLE_SUBJECTS = (
    "تیکت",
    "کیس",
    "case",
    "caseها",
    "درخواست",
    "مشتری",
    "سفارش",
    "قرارداد",
    "پرونده",
    "رکورد",
    "مورد",
    "فروش",
    "تماس",
    "مکالمه",
)

# A hybrid question needs a database-wide fact and narrative evidence.  Keep
# this narrow: an ordinary issue lookup must remain on the existing SQL RAG path.
_HYBRID_EVIDENCE_TERMS = (
    "مهم ترین مشکل",
    "مهمترین مشکل",
    "مهم ترین مشکلات",
    "مهمترین مشکلات",
    "چه مشکلاتی",
    "مشکلات مطرح",
    "محتوای مشکلات",
    "دلایل",
)

_RAG_EVIDENCE_TERMS = (
    "چه اطلاعاتی در سیستم وجود دارد",
    "طراحی بخش",
    "درخواست مشتری درباره",
    "درخواست مربوط به",
)

_TICKET_RE = re.compile(r"\bcas-\d{5}(?:-[a-z0-9]{6})?\b", re.IGNORECASE)

# ---- Follow-up / anaphoric questions (chat-history bug) ---------------------
# Pure continuation asks like «به صورت کامل توضیح بده» / «بیشتر توضیح بده» /
# «همون رو بگو» refer to the PREVIOUS answer, never to a fresh database
# request. Whole-word trigger matching (the lookahead prevents «بیشترین» from
# matching «بیشتر») keeps data questions untouched; any data signal below
# vetoes the follow-up interpretation entirely.
_FOLLOWUP_TRIGGER_RE = re.compile(
    r"(?:^|\s)(?:توضیح|شرح|تفسیر|بیشتر|همون|همین|ادامه|خلاصه|دوباره|مجدد|کاملتر|کامل\s+تر)(?=\s|$)"
)
# A verbose marker («کامل توضیح بده») is a re-render request (slot-fill template),
# not a plain anaphoric follow-up.
_VERBOSE_MARKER_RE = re.compile(r"\b(?:کامل|جامع|جزئیات|مفصل|مفصّل|تشریح|تفصیل)\b", re.IGNORECASE)
_FOLLOWUP_DATA_BLOCKERS = (
    "تیکت", "کیس", "case", "incident", "رکورد", "مشتری", "مالک", "درخواست",
    "جدول", "دیتابیس", "دیتا", "فایل", "قرارداد", "سند", "چند", "تعداد",
    "لیست", "نشان", "کدام", "کدوم", "سال", "ماه", "هفته", "امروز", "دیروز",
    "شماره", "بیشترین", "کمترین", "میانگین", "مجموع",
    # Broken/glued plurals of «جدول»: «جداول را توضیح بده» is a schema
    # question, not an anaphoric follow-up, so it must not be swallowed here.
    "جداول", "جدولها", "تیبل",
    # Company/owner markers must block follow-up so «شرکت X را توضیح بده»
    # is not mistaken for a short follow-up phrase.
    "شرکت", "مشتری",
)
_FOLLOWUP_MAX_WORDS = 6
_LATEST_TERMS = ("آخرین", "اخرین", "جدیدترین", "latest", "newest")
_COUNT_TERMS = ("تعداد", "چند رکورد", "count")
_OWNER_TERMS = ("مالک", "مسئول", "مسعول", "مسئوول", "اونر", "جواب داده", "پاسخ داده", "owner")
_CUSTOMER_TERMS = ("مشتری", "customer", "شرکت")
# Whole-scope tokens: a count phrase prefixed only by these («در کل چند تیکت
# دارد؟») is a TOTAL count, not a named-entity count with an invalid name.
_SCOPE_PREFIX_TOKENS = frozenset({
    "کل", "کلا", "مجموعا", "موجود", "سیستم", "دیتابیس", "database", "crm",
    "همه", "تمام", "روی", "در",
})
_DATE_TERMS = ("امروز", "دیروز", "today", "yesterday")
_RELATIVE_DATE_RE = re.compile(
    r"(?P<today>امروز)|(?P<yesterday>دیروز)|"
    r"(?P<this_week>این[\s‌]*(?:هفته|هقته)|هفته[\s‌]*(?:جاری|کنونی))|"
    r"(?P<last_week>هفته[\s‌]*(?:گذشته|قبل|پیش))|"
    r"(?P<rolling_week>(?:یک|1|یه)[\s‌]*هفته[\s‌]*(?:اخیر|گذشته|پیش)?|هفته[\s‌]*اخیر)|"
    r"(?P<this_month>این[\s‌]*ماه|ماه[\s‌]*(?:جاری|کنونی))|"
    r"(?P<last_month>ماه[\s‌]*(?:گذشته|قبل|پیش))|"
    r"(?P<rolling_month>(?:یک|1|یه)[\s‌]*ماه[\s‌]*(?:اخیر|گذشته|پیش)?|ماه[\s‌]*اخیر)|"
    r"(?P<recent_days>\d+\s*روز[\s‌]*(?:اخیر|گذشته|پیش))"
)
_RECENT_DAYS_RE = re.compile(r"(?P<days>\d+)\s*روز[\s‌]*(?:اخیر|گذشته|پیش)")

# Analysis / ranking phrasing that must NEVER be mistaken for a concrete
# customer/owner name or for a plain "total count" request. These lead to the
# safe Text-to-SQL fallback (analytical incident question), never the
# deterministic list/count tools.
_RANKING_TERMS = (
    "بیشترین", "بیش ترین", "کمترین", "کم ترین", "میانگین", "تعداد",
    "چه تعداد", "تفکیک", "به تفکیک", "top", "رتبه", "برترین", "صدر",
    "مقدار", "حداکثر", "حداقل", "مجموع", "جمع", "آمار",
)
# Ranking *modifiers* that specifically mark an analytical request rather than
# a plain "total count". The bare word "تعداد" alone (e.g. "تعداد رکوردهای
# incident") is a plain total count and must keep hitting the deterministic
# count tool.
_RANK_MODIFIERS = (
    "بیشترین", "بیش ترین", "کمترین", "کم ترین", "میانگین", "تفکیک",
    "به تفکیک", "top", "رتبه", "برترین", "صدر", "مقدار", "حداکثر", "حداقل",
    "مجموع", "جمع",
)
_PERIOD_TERMS = ("سال", "ماه", "سالانه", "ماهانه", "سالیانه", "فصلی", "در سال")
_PERIOD_RE = re.compile(r"\b(20\d{2}|14\d{2})\b")

# Grouping / breakdown / ordering signals: "هر مشتری", "به تفکیک", "گروه",
# "نزولی", "مرتب", "بر اساس". These mean a per-bucket analytical breakdown,
# not a plain total count, so they must NOT hit the deterministic count tool.
_BREAKDOWN_TERMS = (
    "هر مشتری", "هر مالک", "هر سال", "هر ماه", "به تفکیک", "تفکیک", "گروه",
    "گروه‌بندی", "گروه بندی", "مرتب", "مرتب‌سازی", "نزولی", "صعودی", "بر اساس",
    "برحسب", "به ازای", "دسته‌بندی", "تقسیم", "انواع", "محاسبه کن",
)

# Incident-subject tokens that mark something as "analytical about incident
# data" rather than a single-record lookup. This is what the safe fallback
# answers. Excluded when the question is explicitly about many/multi tables.
_INCIDENT_ANALYTIC_SUBJECTS = ("تیکت", "کیس", "case", "incident", "رکورد", "مشتری")
_MULTI_TABLE_TERMS = ("جدول", "هر جدول", "هر تیبل", "columns", "ستون")

# ---- Bug 1 (batch 4.1): semantic-filter conditions the deterministic tools
# CANNOT execute. A question carrying one of these must never lose the filter
# (which would answer a *simplified* question, e.g. «بیشترین تیکت بی-جواب»
# -> raw top-customers «۵۰۶»). It must go to the multi-table sql_agent, which
# can emit the real JOIN / NOT EXISTS / GROUP BY, or return an explicit
# «این تحلیل پشتیبانی نمیشود» instead of a wrong number.
_SEMANTIC_FILTER_TERMS = (
    "بی جواب", "بی‌جواب", "بی‌ پاس", "بی پاسخ", "بی‌پاسخ", "پاسخ نداده",
    "یادداشت", "یادداشت‌ها", "یادداشت ها", "نوشته", "نوشته روی",
    "فسخ", "در حال بررسی", "موضوع مشترک", "موضوع رایج",
    # P1.7/seed-24: «فوری» (urgency) is not executable by any deterministic
    # single-table tool; it must count as a condition so the coverage guard
    # clarifies instead of silently dropping it (e.g. «فرصت‌های فوری ساتین»
    # must never list ساتین as if «فوری» applied).
    "فوری",
)
# Author/annotation-focused questions that need GROUP BY on AnnotationBase.
_ANNOTATION_AUTHOR_TERMS = (
    "یادداشت گذاشته", "یادداشت گذاشتن", "یادداشت ثبت کرده", "نوشته گذاشته",
    "یادداشت روی", "یادداشت زده",
)

# Shared by the semantic-filter gate AND the slot-fill gate. Any one of these
# words makes even a short question a complete intent, never an ellipsis that
# may inherit the previous entity.
_COMPLETE_INTENT_BLOCKERS = (
    "کدام", "کدوم", "بیشترین", "کمترین", "مقایسه", "فسخ", "بی جواب",
    "بی پاسخ", "مشترک", "برتر", "چند تا", "چندتا", "یادداشت",
    "وضعیت", "اطلاعات",
)
_DATE_FRAGMENT_TERMS_FOR_SLOT = (
    "امروز", "دیروز", "هفته", "ماه", "سال", "اخیر", "گذشته", "قبل", "پیش",
)

# ---- Deterministic incident follow-ups (Route A) ---------------------------
# A follow-up refers to the previously returned ticket(s) through a pronoun
# or possessive, carries a field intent, and names NO explicit entity. The
# router only detects the *shape*; the handler binds it against structured
# session context (no context -> targeted clarification, never SQL).
_FOLLOWUP_TICKET_REFS = (
    "این تیکت", "آن تیکت", "اون تیکت", "تیکت قبلی", "تیکتش",
    "همین تیکت", "همون تیکت",
)
_FOLLOWUP_DATE_WORDS = (
    "ثبت شده", "ثبتش", "ثبت شده است", "ایجاد شده", "ایجادش", "تاریخ ثبت",
    "تاریخ", "تاریخش", "چه زمانی", "چه روزی", "چه روز", "روزش",
    "چه تاریخی", "کی ثبت",
    # Time-of-day asks («چه ساعتی؟», «ساعتش چنده؟») request the time
    # component of the current record's approved timestamp. Substring match
    # covers ساعتی/ساعتش/ساعات; whole-question guards at the call site keep
    # unrelated sentences out.
    "ساعت",
)
_FOLLOWUP_STATUS_WORDS = (
    "وضعیت", "وضعیتش", "باز است", "بازاست", "بازه", "بسته شده", "بسته است",
    "هنوز باز", "هنوز بازه", "باز هست", "هنوز هست",
)
_FOLLOWUP_OWNER_WORDS = (
    "مسئول", "مسعول", "مسئوول", "مسئولش", "مسعولش", "مسئوولش",
    "مالک", "مالکش", "اونر", "اونرش", "پیگیری", "چه کسی", "کیست", "کیه",
)
_FOLLOWUP_TITLE_WORDS = (
    "موضوع", "موضوعش", "عنوان", "عنوانش",
)
_FOLLOWUP_SUMMARY_WORDS = ("خلاصه", "توضیح", "توضیحات", "توضیحش", "شرح", "شرحش", "بیشتر", "مشکل", "مشکلش", "علت", "علتش", "خطا", "خطاش")
_FOLLOWUP_SET_MARKERS = ("شان", "شان")
_CUSTOMER_REF_WORDS = ("این مشتری", "مشتری فعلی", "مشتری قبلی", "آن مشتری", "اون مشتری")
# Bare-fragment referent markers (whole tokens only): «خلاصه اش کن» is a
# follow-up, «خلاصه گزارش ماه» is not. Substring matching would misfire on
# words like «باشگاه», so these are whole-token checks at the call site.
_BARE_REF_TOKENS = ("اش", "شان", "این", "آن", "همین", "همون", "قبلی")
_ORDINAL_CUSTOMER_RE = re.compile(
    r"(?<![^\W\d_])(?:مشتری\s+)?(?:اول|دوم|سوم|اولی|دومی|سومی)(?![^\W\d_])",
    re.IGNORECASE,
)
_COMPARISON_WORDS = ("تفاوت", "مقایسه", "فرق", "اختلاف")


def _has_ticket_ref(q: str) -> bool:
    """Pronoun/possessive ticket reference with no explicit entity."""
    if any(t in q for t in _FOLLOWUP_TICKET_REFS):
        return True
    # Bare «آن» with a field intent («مسئول پیگیری آن چه کسی است؟») refers
    # to the last ticket. Whole-token so «آنان/آنها» never trigger.
    if _contains_word(q, "آن") and any(
        t in q for t in _FOLLOWUP_DATE_WORDS + _FOLLOWUP_STATUS_WORDS
        + _FOLLOWUP_OWNER_WORDS + _FOLLOWUP_SUMMARY_WORDS + _FOLLOWUP_TITLE_WORDS
    ) and len(q.split()) <= 7:
        return True
    # Possessive field forms («وضعیتش», «مسئولش», «خلاصه‌اش», «ثبتش»,
    # «اونرش», «موضوعش») refer to the last ticket without naming it.
    # Matched as whole tokens so ordinary words can never trigger them.
    for word in (
        "وضعیتش", "مسئولش", "مسعولش", "مسئوولش", "مالکش", "اونرش", "تاریخش",
        "ثبتش", "ایجادش", "عنوانش", "موضوعش", "شرحش",
    ):
        if _contains_word(q, word):
            return True
    # «خلاصه اش/شان» after norm splits into whole tokens.
    if _contains_word(q, "خلاصه") and any(
        _contains_word(q, t) for t in ("اش", "شان")
    ):
        return True
    return False


def _has_bare_ref(q: str) -> bool:
    """A bare fragment carrying a pronominal referent («خلاصه اش کن»)."""
    return any(_contains_word(q, t) for t in _BARE_REF_TOKENS)


# Equivalent deterministic summary forms («خلاصه کن», «خلاصه‌اش کن»,
# «یه خلاصه بگو») must converge on one operation. A short message whose
# tokens are all summary verbs/determiners/referents (and which names no
# ticket/customer/owner/company noun) is that operation; anything richer
# («خلاصه گزارش ماه») keeps its existing route.
_BARE_SUMMARY_ALLOW = frozenset({
    "خلاصه", "خلاصش", "اش", "شان", "کن", "کنید", "بکن", "بکنید",
    "بگو", "بگید", "بده", "بدید", "ببین", "بنویس", "بفرست",
    "یه", "یک", "لطفا", "لطفاً", "تو", "را", "رو", "و", "هم",
    "کمی", "برام", "برایم", "من", "ما", "از", "در", "به", "که",
    "این", "آن", "همین", "همون", "قبلی", "یعنی", "چه", "چی",
    "چیه", "چیست", "میشه", "میشود",
    "توضیح", "توضیحات", "توضیحش", "شرح", "شرحش", "بیشتر", "بیشتری",
})
# Equivalent time-of-day forms («چه ساعتی؟», «ساعت ثبتش؟»,
# «چه ساعتی ثبت شده؟», «ساعتش چنده؟») request the time component of the
# current record's approved timestamp. Same closed-vocabulary rule.
# Bounded equivalents also cover «چه ساعتیه/چه تاریخی/تاریخشه» and
# «چه ساعتی زده؟» (extra verb «زده/کرده» with a time stem). «کی زده؟»
# alone stays ambiguous (person vs time) and must clarify elsewhere.
_BARE_TIME_ALLOW = frozenset({
    "چه", "چی", "چیه", "چیست", "ساعت", "ساعتی", "ساعتیه", "ساعتش", "ساعته", "ساعات",
    "روز", "روزی", "روزش", "روزهفته‌ای", "هفته", "هفته‌ای", "ای",
    "تاریخ", "تاریخی", "تاریخیه", "تاریخش", "تاریخشه", "تاریخه",
    "ثبت", "ثبتش", "ثبتشده", "شده", "است", "هست", "بود", "بوده", "بودند",
    "کی", "چنده", "چند", "دقیق", "دقیقا", "دقیقاً", "بگو", "بده",
    "یعنی", "میشه", "میشود", "می", "شود", "لطفا", "لطفاً", "یه", "یک",
    "و", "را", "رو", "از", "در", "به", "که", "آن", "این",
    "همین", "همون", "قبلی", "اش", "شان", "ایجاد", "ایجادش",
    "کدوم", "کدام",
    "زمان", "زمانی", "زمانش",
    "هفته", "هفته‌ای",
    "زده", "کرده", "کرد",
})


# Bare explain forms the chat layer answers through its own explain
# fast-path. Kept in sync with ChatService.ask()'s ``_is_explain`` list: the
# router sends them to GENERAL and the handler re-binds them to the active
# record, so route and answer always agree.
_BARE_EXPLAIN_FORMS = ("توضیح بده", "توضیحش بده", "شرح بده", "بیشتر بگو")


def _tokens_in_allowlist(q: str, allow: frozenset) -> bool:
    """True when every token of ``q`` belongs to a closed follow-up vocabulary."""
    tokens = [
        t.strip("«»\"'()[]{}.,;:!؟?،؛–—-").lower()
        .replace("ي", "ی").replace("ك", "ک")
        for t in re.split(r"[\s\u200c]+", q or "")
    ]
    tokens = [t for t in tokens if t]
    return bool(tokens) and all(t in allow for t in tokens)


def _is_bare_summary_ask(q: str) -> bool:
    """A short, noun-free summary ask equivalent to «خلاصه‌اش کن» / «توضیح بده» / «بیشتر بگو»."""
    if not any(w in q for w in ("خلاصه", "خلاصش", "توضیح", "توضیحات", "توضیحش", "شرح", "بیشتر")):
        return False
    if len(q.split()) > 5:
        return False
    if any(_contains_word(q, w) for w in (
        "تیکت", "کیس", "case", "incident", "رکورد", "مورد",
        "مشتری", "شرکت", "customer", "مالک", "مسئول", "مسعول",
        "فرصت", "سرنخ", "لید",
    )):
        return False
    return _tokens_in_allowlist(q, _BARE_SUMMARY_ALLOW)


def _is_bare_explain_ask(q: str) -> bool:
    """A bare EXPLAIN ask («توضیح بده» / «توضیحش بده» / «شرح بده» / «بیشتر بگو»).

    Unlike «خلاصه کن» it names no record, so the chat layer's explain
    fast-path (the GENERAL route) owns it and answers from the active record.
    """
    return any(w in q for w in _BARE_EXPLAIN_FORMS)


def _is_bare_time_ask(q: str) -> bool:
    """A short, noun-free time ask equivalent to «ساعت ثبتش؟» / «چه زمانی بوده» / «کی ثبت شده»."""
    if not any(w in q for w in ("ساعت", "روز", "تاریخ", "زمان", "کی")):
        return False
    if "کی" in q and not any(w in q for w in ("ثبت", "ایجاد", "شده", "بود", "بوده", "تاریخ", "ساعت", "زمان")):
        # «کی زده؟» alone stays ambiguous (creator vs time) and must clarify;
        # the acting verb alone is never a time stem («چه ساعتی زده؟» is).
        return False
    if len(q.split()) > 5:
        return False
    if any(_contains_word(q, w) for w in (
        "تیکت", "کیس", "case", "incident", "رکورد", "مورد",
        "مشتری", "شرکت", "customer", "مالک", "مسئول", "مسعول",
        "فرصت", "سرنخ", "لید",
    )):
        return False
    return _tokens_in_allowlist(q, _BARE_TIME_ALLOW)


def _date_intent(q: str) -> str:
    """``weekday`` for an explicit day-of-week ask, else ``date``.

    «چه روز هفته‌ای» is answered from the approved creation date
    deterministically; every other temporal form keeps the date operation.
    """
    if any(_contains_word(q, w) for w in ("هفته", "هفته‌ای")):
        return "weekday"
    return "date"


_TICKET_ORDINAL_MAP = (
    ("اول", 1), ("دوم", 2), ("سوم", 3), ("چهارم", 4), ("پنجم", 5),
    ("اولی", 1), ("دومی", 2), ("سومی", 3), ("چهارمی", 4), ("پنجمی", 5),
    ("اولین", 1), ("دومین", 2), ("سومین", 3), ("چهارمین", 4), ("پنجمین", 5),
    ("اولش", 1), ("اولینش", 1), ("اولیش", 1),
    ("دومش", 2), ("دومیش", 2), ("دومینش", 2),
    ("سومش", 3), ("سومیش", 3), ("سومینش", 3),
    ("چهارمش", 4), ("چهارمیش", 4), ("چهارمینش", 4),
    ("پنجمش", 5), ("پنجمیش", 5), ("پنجمینش", 5),
    ("آخری", -1), ("آخرین", -1), ("اخری", -1), ("اخرین", -1),
    ("آخریش", -1), ("آخرینش", -1), ("اخریش", -1), ("اخرینش", -1),
)
_TICKET_NOUNS = ("تیکت", "کیس", "case", "مورد", "رکورد")

_BARE_ORDINAL_MAP = (
    ("اولیش", 1), ("اولینش", 1), ("اولش", 1), ("اولین", 1), ("اولی", 1),
    ("دومیش", 2), ("دومینش", 2), ("دومش", 2), ("دومین", 2), ("دومی", 2),
    ("سومیش", 3), ("سومینش", 3), ("سومش", 3), ("سومین", 3), ("سومی", 3),
    ("چهارمیش", 4), ("چهارمینش", 4), ("چهارمش", 4), ("چهارمین", 4), ("چهارمی", 4),
    ("پنجمیش", 5), ("پنجمینش", 5), ("پنجمش", 5), ("پنجمین", 5), ("پنجمی", 5),
    ("آخریش", -1), ("آخرینش", -1), ("آخری", -1), ("آخرین", -1),
    ("اخریش", -1), ("اخرینش", -1), ("اخری", -1), ("اخرین", -1),
    ("همین را", 1), ("همین رو", 1), ("همین یکی", 1), ("این یکی", 1), ("همین", 1),
)


def _ticket_ordinal_index(q: str) -> int | None:
    """Ordinal bound to an explicit ticket noun («تیکت دوم», «اولین تیکت»).

    Whole-token matching only, so «جداول»-style collisions are impossible.
    Returns None when no ticket-noun ordinal is present.
    """
    has_noun = any(_contains_word(q, w) for w in _TICKET_NOUNS)
    if not has_noun:
        return None
    for word, index in _TICKET_ORDINAL_MAP:
        if _contains_word(q, word):
            return index
    return None


def _bare_ordinal_index(q: str) -> int | None:
    """Bare pronominal ordinal («اولی», «همان اولی», «اولش», «دومیش», «اولی را») with no noun attached."""
    if any(_contains_word(q, w) for w in _TICKET_NOUNS):
        return None
    if _contains_word(q, "مشتری") or _contains_word(q, "شرکت"):
        return None
    q_clean = re.sub(r"\s+(?:را|رو)$", "", q.strip())
    q_clean = re.sub(r"\s*(?:را|رو)?\s*(?:خلاصه\s*کن|خلاصه|توضیح\s*بده|توضیح|شرح\s*بده|شرح|بگو|بده|نمایش|نشان)\s*$", "", q_clean).strip()
    for word, index in _BARE_ORDINAL_MAP:
        if _contains_word(q, word) or _contains_word(q_clean, word):
            return index
    return None


def _extract_compound_domain_ordinal(question: str, q: str) -> dict | None:
    """Extract compound pattern [domain] + [ordinal] + [entity] + [operation].

    e.g. «فرصت اول نیرو فراب را خلاصه کن» -> {domain: 'opportunity', ordinal: 1, entity: 'نیرو فراب', operation: 'summary'}
    «فرصت اول شرکت الف را خلاصه کن» -> {domain: 'opportunity', ordinal: 1, entity: 'شرکت الف', operation: 'summary'}
    """
    domain = None
    if re.search(r"\b(?:فرصت|فرصتهای|فرصت‌های)\b", q):
        domain = "opportunity"
    elif re.search(r"\b(?:سرنخ|سرنخهای|سرنخ‌های|لید|لیدهای)\b", q):
        domain = "lead"
    if not domain:
        return None

    ord_map = {
        "اول": 1, "اولی": 1, "اولین": 1, "اولش": 1, "اولینش": 1, "اولیش": 1,
        "دوم": 2, "دومی": 2, "دومین": 2, "دومش": 2, "دومینش": 2, "دومیش": 2,
        "سوم": 3, "سومی": 3, "سومین": 3, "سومش": 3, "سومینش": 3, "سومیش": 3,
        "چهارم": 4, "چهارمی": 4, "چهارمین": 4, "چهارمش": 4, "چهارمیش": 4,
        "پنجم": 5, "پنجمی": 5, "پنجمین": 5, "پنجمش": 5, "پنجمیش": 5,
        "آخر": -1, "اخری": -1, "آخرین": -1, "اخر": -1, "آخری": -1, "اخرین": -1,
        "آخریش": -1, "اخریش": -1, "آخرینش": -1, "اخرینش": -1,
    }
    ord_pattern = r"\b(" + "|".join(ord_map.keys()) + r")\b"
    m_ord = re.search(ord_pattern, q)
    if not m_ord:
        return None
    ordinal = ord_map[m_ord.group(1)]

    has_op = any(w in q for w in (
        "خلاصه", "توضیح", "شرح", "بگو", "بگید", "بده", "بدید",
        "نمایش", "نشان", "ببینم", "میخوام", "می‌خوام",
        "وضعیت", "استاتوس", "تاریخ", "زمان", "ساعت", "کی",
        "مالک", "مسئول", "را", "رو",
    ))
    if not has_op:
        return None

    op = "summary"
    if any(w in q for w in ("وضعیت", "استاتوس")):
        op = "status"
    elif any(w in q for w in ("تاریخ", "زمان", "ساعت", "کی")):
        op = "date"
    elif any(w in q for w in ("مالک", "مسئول")):
        op = "owner"

    cleaned = re.sub(r"\b(?:فرصت|فرصتهای|فرصت‌های|سرنخ|سرنخهای|سرنخ‌های|لید|لیدهای)\b", " ", q)
    cleaned = re.sub(ord_pattern, " ", cleaned)
    cleaned = re.sub(r"\b(?:را|رو)?\s*(?:خلاصه\s*کن|خلاصه\s*کنید|خلاصه|توضیح\s*بده|توضیح|شرح\s*بده|شرح|بگو|بگید|بده|بدید|نمایش\s*بده|نشان\s*بده|ببینم|میخوام|می‌خوام)\b", " ", cleaned)
    cleaned = re.sub(r"\b(?:وضعیت(?:ش)?|چیه|چیست|است|هست|تاریخ(?:ش)?|زمان(?:ش)?|ساعت(?:ش)?|مالک|مسئول)\b", " ", cleaned)
    cleaned = " ".join(cleaned.split()).strip("؟!،. ")
    from app.services.incident_sql import _validate_candidate
    cand = _validate_candidate(cleaned)
    if not cand or cand in _STOPWORDS:
        return None
    return {"domain": domain, "ordinal": ordinal, "entity": cand, "operation": op}


def _detect_domain_ordinal(question: str, q: str) -> dict | None:
    """Domain ordinal follow-ups («فرصت دوم», «وضعیت سرنخ اول»).

    Returns ``{intent, scope: "domain_ordinal", ordinal, domain}`` or None.
    Never fires with ticket nouns (incident owns those), with an explicitly
    named entity (normal routes own it), or inside date frames. The handler
    binds the ordinal against the domain's displayed set.
    """
    if any(_contains_word(q, t) for t in ("تیکت", "کیس", "case", "incident", "رکورد")):
        return None
    if _TICKET_RE.search(q):
        return None
    if any(t in q for t in _SEMANTIC_FILTER_TERMS) and not any(_contains_word(q, t) for t in ("یادداشت", "یادداشتش", "یادداشتها", "یادداشت‌ها", "نوت", "نوتش", "note")):
        return None
    if bool(_RELATIVE_DATE_RE.search(q)):
        return None
    # Owner field words («مالک فرصت دوم») are field intents, never entity
    # names: blank them before the entity guard so the ordinal still binds.
    # Ordinal words («پنجم») are likewise never names on their own.
    _entity_probe = re.sub(
        r"(?:مالک|مسئول|مسعول|مسئوول|اونر|owner|اول|دوم|سوم|چهارم|پنجم|اولی|دومی|سومی|اولین|دومین|سومین|اولش|اولینش|اولیش|دومیش|سومیش|چهارمش|چهارمیش|پنجمش|پنجمیش|آخریش|آخرینش|اخریش|اخرینش|آخری|اخری)",
        " ",
        question or "", flags=re.IGNORECASE,
    )
    _entity = _extract_safe_entity(_entity_probe)
    _reference_text = ""
    if _entity is not None and _entity[1]:
        _residue = re.sub(
            r"(?:هایشان|هاشان|شان|شان|های|ها|هاي|هایی)\b", " ",
            str(_entity[1]), flags=re.IGNORECASE,
        )
        if " ".join(_residue.split()):
            # A copied displayed row («2) نام — برنده — 700 — 2026-08-20»)
            # is a reference to existing evidence, not a new entity and not
            # a new filter: carry it for handler-side validation against the
            # eligible displayed set. Anything else keeps its normal route.
            if _looks_like_copied_row(_residue):
                _reference_text = " ".join(_residue.split())
            else:
                return None
    for domain, nouns in (("opportunity", ("فرصت",)), ("lead", ("سرنخ", "لید"))):
        if not any(_contains_word(q, w) for w in nouns):
            continue
        for word, index in (
            ("اول", 1), ("دوم", 2), ("سوم", 3), ("چهارم", 4), ("پنجم", 5),
            ("اولی", 1), ("دومی", 2), ("سومی", 3),
            ("اولین", 1), ("دومین", 2), ("سومین", 3),
            ("اولش", 1), ("اولینش", 1), ("اولیش", 1),
            ("دومش", 2), ("دومیش", 2), ("دومینش", 2),
            ("سومش", 3), ("سومیش", 3), ("سومینش", 3),
            ("چهارمش", 4), ("چهارمیش", 4), ("چهارمینش", 4),
            ("پنجمش", 5), ("پنجمیش", 5), ("پنجمینش", 5),
            ("آخریش", -1), ("آخرینش", -1),
        ):
            if not _contains_word(q, word):
                continue
            if any(t in q for t in _FOLLOWUP_OWNER_WORDS):
                op = "owner"
            elif any(t in q for t in _FOLLOWUP_STATUS_WORDS):
                op = "status"
            elif any(t in q for t in _FOLLOWUP_DATE_WORDS):
                op = _date_intent(q)
            elif any(t in q for t in _FOLLOWUP_SUMMARY_WORDS):
                op = "summary"
            else:
                op = "summary"
            if op == "status" and any(t in q for t in _FOLLOWUP_DATE_WORDS):
                op = "date_status"
            _out = {"intent": op, "scope": "domain_ordinal",
                    "ordinal": index, "domain": domain}
            # Copied-row evidence rides along for handler-side validation
            # against the eligible displayed set (never as a new filter),
            # even when extraction produced no residue to carry it.
            _ref = _reference_text
            if not _ref and _looks_like_copied_row(question):
                _ref = " ".join(str(question or "").split())
            if _ref:
                _out["reference_text"] = _ref
            return _out
    return None


def _looks_like_copied_row(text: str) -> bool:
    """True when a span carries copied-row evidence markers.

    Full dates, years, enumeration glue («1)», «2-»), row separators
    («—», «|», «•») or a number next to a status word indicate the user
    pasted a displayed row. Such spans are validated against the eligible
    displayed set downstream — never turned into new query filters and
    never treated as a newly named entity.
    """
    t = str(text or "")
    if re.search(r"\d{4}[-/\.]\d{1,2}[-/\.]\d{1,2}", t):
        return True
    if re.search(r"\b(?:19|20)\d{2}\b", t):
        return True
    if re.search(r"\b1[34]\d{2}\b", t):
        return True
    if re.search(r"(?:^|[\s\u200c])\d+\s*[).\-–—|]", t):
        return True
    if re.search(r"[—–|•]", t):
        return True
    if re.search(r"\d[\d.,/]*", t):
        return True
    return False


# Customer-focus referents for possessive latest asks («تیکتش», «این
# مشتری»). Whole-word matching only.
_FOCUS_POSSESSIVE_TICKETS = ("تیکتش", "تیکتشان")
_FOCUS_CUSTOMER_WORDS = ("مشتری", "شرکت")
_FOCUS_DETERMINERS = ("این", "آن", "همین", "همون", "اون", "فعلی", "قبلی")


def _detect_account_focus_latest(question: str, q: str) -> dict | None:
    """Possessive/customer-referent latest-ticket shape («آخرین تیکتش»).

    Unlike the independent «آخرین تیکت» (which keeps the documented
    global-scope policy), a possessive or customer-referent form binds the
    canonical customer focus established by a 360 profile. The handler
    resolves the focus; without a live focus it clarifies and never runs
    an unscoped replacement query. Returns ``None`` for anything else.
    """
    if not any(_contains_word(q, w) for w in _LATEST_TERMS):
        return None
    # Possessive clitics glue to the noun («تیکتش» is one token), so the
    # noun check covers bare and possessive forms alike.
    if not any(_contains_word(q, w) for w in (
            "تیکت", "کیس", "case", "incident",
            "تیکتش", "تیکتشان")):
        return None
    referent = (
        any(_contains_word(q, w) for w in _FOCUS_POSSESSIVE_TICKETS)
        or any(_contains_word(q, w) for w in _CUSTOMER_REF_WORDS)
        or (
            any(_contains_word(q, w) for w in _FOCUS_DETERMINERS)
            and any(_contains_word(q, w) for w in _FOCUS_CUSTOMER_WORDS)
        )
    )
    if not referent:
        return None
    return {"intent": "latest_scoped", "scope": "account_focus", "ordinal": None}


def _detect_incident_followup(question: str, q: str) -> dict | None:
    """Detect a deterministic incident follow-up shape (Route A).

    Returns handler params ``{intent, scope, ordinal}`` or ``None``. Never
    fires when the turn names an explicit entity/ticket, carries a
    latest-term (complete latest question), or is a write/semantic request --
    those keep their existing routes.
    """
    _domain_ord = _detect_domain_ordinal(question, q)
    if _domain_ord is not None:
        return _domain_ord
    # Possessive/customer-referent latest («آخرین تیکتش», «آخرین تیکت این
    # مشتری») binds the 360 customer focus; the bare «آخرین تیکت» keeps
    # the independent global-scope policy below.
    _focus_latest = _detect_account_focus_latest(question, q)
    if _focus_latest is not None:
        return _focus_latest
    if _TICKET_RE.search(q):
        return None
    # A latest-term with a ticket subject («آخرین تیکت») is a complete
    # latest question, never an ellipsis. Other latest uses («آخرین فعالیت
    # مشتری دوم») may still resolve against session context.
    if any(t in q for t in _LATEST_TERMS) and (
        any(t in q for t in ("تیکت", "کیس", "case", "incident", "رکورد"))
        or crm_vocabulary.is_table_subject(q, crm_vocabulary.OPPORTUNITY_SUBJECTS)
        or crm_vocabulary.is_table_subject(q, crm_vocabulary.LEAD_SUBJECTS)
    ):
        return None
    # An explicitly named entity keeps its normal route. Pure plural or
    # possessive residue («هایشان», «شان») is not a name, so a question like
    # «فرصت‌هایشان را مقایسه کن» is still treated as entity-free.
    # Closed-vocabulary record asks («خلاصه کن», «ساعتش چنده؟») are exempt:
    # their tokens are all verbs/determiners/referents naming no
    # ticket/customer/owner noun, so possessive forms («ساعتش») can never be
    # misread as an entity name here.
    _entity = _extract_safe_entity(question)
    if _entity is not None and _entity[1]:
        _residue = re.sub(
            r"(?:هایشان|هاشان|شان|شان|های|ها|هاي|هایی)\b", " ",
            str(_entity[1]), flags=re.IGNORECASE,
        )
        if " ".join(_residue.split()) and not (
            _is_bare_summary_ask(q) or _is_bare_time_ask(q)
        ):
            return None
    if any(t in q for t in _SEMANTIC_FILTER_TERMS) and not any(_contains_word(q, t) for t in ("یادداشت", "یادداشتش", "یادداشتها", "یادداشت‌ها", "نوت", "نوتش", "note")):
        return None

    ordinal_match = _ORDINAL_CUSTOMER_RE.search(q)
    # A date frame («از اول شهریور ...») is never an ordinal reference, even
    # though it contains «اول». Date questions keep their legacy routes.
    has_date_frame = bool(_RELATIVE_DATE_RE.search(q)) or any(
        m.replace("آ", "ا") in q for m in timefilter.JALALI_MONTHS
    )
    # Customer ordinals need a customer/company noun («مشتری دوم»); bare
    # pronouns («اولی») are resolved by the handler against whatever single
    # referent is unambiguous. Ticket ordinals («تیکت دوم») are handled
    # separately below -- they must never become customer ordinals.
    has_customer_noun = _contains_word(q, "مشتری") or _contains_word(q, "شرکت")
    has_customer_ref = (
        any(t in q for t in _CUSTOMER_REF_WORDS)
        or (ordinal_match is not None and has_customer_noun)
    )

    is_summary = any(t in q for t in _FOLLOWUP_SUMMARY_WORDS)
    is_owner = any(t in q for t in _FOLLOWUP_OWNER_WORDS)
    is_status = any(t in q for t in _FOLLOWUP_STATUS_WORDS)
    is_date = any(t in q for t in _FOLLOWUP_DATE_WORDS)
    is_title = any(_contains_word(q, t) for t in _FOLLOWUP_TITLE_WORDS)
    is_note = any(_contains_word(q, t) for t in ("یادداشت", "یادداشتش", "یادداشتها", "یادداشت‌ها", "یادداشت‌هایش", "نوت", "نوتش", "note", "notes"))
    ticket_ref = _has_ticket_ref(q)

    # Ordinal / current-customer references («مشتری دوم», «این مشتری»).
    # A ranking/count/breakdown frame («۲ مشتری اول از نظر تعداد تیکت») or a
    # date frame («از اول شهریور ...») is a complete request, never an
    # ordinal follow-up.
    if has_customer_ref and not ticket_ref:
        if any(t in q for t in _RANKING_TERMS) or any(t in q for t in _BREAKDOWN_TERMS):
            return None
        if has_date_frame:
            return None
        ordinal = None
        if ordinal_match:
            word = ordinal_match.group(0)
            ordinal = 1 if ("اول" in word) else 2 if ("دوم" in word) else 3
        return {"intent": "customer", "scope": "ordinal" if ordinal else "current",
                "ordinal": ordinal}
    if not ticket_ref:
        # Temporal record references («تیکت اخیر», «آخرین مورد») bind inside
        # the active scope: the newest in-scope ticket, or the last displayed
        # item. They are positional references, never an ordinal into the
        # displayed set («آخرین مورد» must reach the LAST item, never the
        # newest one, and «آخرین تیکت» keeps its whole-system latest route).
        if _contains_word(q, "تیکت اخیر"):
            return {"intent": "temporal", "scope": "recent", "ordinal": None}
        if _contains_word(q, "آخرین مورد") or _contains_word(q, "اخرین مورد"):
            return {"intent": "temporal", "scope": "last_item", "ordinal": None}
        # Explicit ticket ordinals («تیکت اول», «مورد دوم», «اولین تیکت»)
        # bind the displayed ticket set in the handler. Never a customer.
        # Skipped inside date frames («از اول شهریور») to protect date routes.
        _explicit_ticket_ord = None if has_date_frame else _ticket_ordinal_index(q)
        if _explicit_ticket_ord is not None:
            if is_owner:
                op = "owner"
            elif is_note:
                op = "notes"
            elif is_status and is_date:
                op = "date_status"
            else:
                op = ("status" if is_status else _date_intent(q)
                      if is_date else "title" if is_title
                      else "summary" if is_summary else None)
            return {"intent": op or "summary", "scope": "ticket_ordinal",
                    "ordinal": _explicit_ticket_ord}
        # Bare ordinals («اولی») resolve only with one unambiguous referent;
        # the handler clarifies when both a set and a comparison apply.
        # Skipped inside date frames for the same reason as above.
        _bare_ord = None if has_date_frame else _bare_ordinal_index(q)
        if _bare_ord is not None:
            if is_owner:
                op = "owner"
            elif is_note:
                op = "notes"
            elif is_status and is_date:
                op = "date_status"
            else:
                op = ("status" if is_status else _date_intent(q)
                      if is_date else "title" if is_title
                      else "summary" if is_summary else "unknown")
            return {"intent": op, "scope": "bare_ordinal", "ordinal": _bare_ord}
        # Comparison-context follow-ups: answerable only from an ACTIVE
        # two-customer comparison (the handler clarifies without one).
        # Explicit entities are already excluded above, so these shapes
        # cannot hijack fresh owner/customer/ranking questions. The
        # owner-comparison shape («بین A و B چه کسی ...») keeps its
        # dedicated route and never reaches here.
        if re.search(r"\bبین\b.*\b(?:چه\s*کسی|کدام|کدوم|کی)\b", q):
            return None
        aspect = (
            "tickets" if any(t in q for t in ("تیکت", "کیس", "case", "incident"))
            else "opportunities" if "فرصت" in q
            else "activities" if "فعالیت" in q
            else "all"
        )
        if re.search(r"(?:کدام|کدوم)[\s\u200c]*یک\b", q) and re.search(
            r"(?:بیشتر|کمتر)(?:ی\b)?(?!ین)", q
        ) and not any(t in q for t in _OWNER_TERMS):
            return {"intent": "compare_more", "scope": "comparison", "ordinal": None,
                    "aspect": aspect}
        # NOTE: «آخرین فعالیت مشتری دوم» resolves the customer via the
        # ordinal branch above; the handler answers the activity aspect
        # from the question text.
        if any(t in q for t in ("تفاوت", "فرق", "اختلاف", "مقایسه")) and (
            "فقط" in q or _contains_word(q, "شان") or aspect != "all"
        ):
            return {"intent": "compare_repeat", "scope": "comparison", "ordinal": None,
                    "aspect": aspect}
        # Bare fragments with a pronominal referent («خلاصه اش کن») are
        # follow-ups; bare field nouns without one («خلاصه گزارش ماه»,
        # «بازه زمانی») keep their existing routes. A bare status question
        # needs «هنوز» («آیا هنوز بازه») so time-range nouns never qualify.
        if is_summary and _has_bare_ref(q) and len(q.split()) <= 4 and not any(
            t in q for t in ("تیکت", "کیس", "case", "incident", "مشتری", "شرکت", "مالک")
        ):
            return {"intent": "summary", "scope": "bare", "ordinal": None}
        # Equivalent closed-vocabulary forms converge on the same operation:
        # «خلاصه کن» / «یه خلاصه بگو» behave like «خلاصه‌اش کن», and
        # «چه ساعتی؟» / «ساعتش چنده؟» behave like «ساعت ثبتش؟».
        # A bare EXPLAIN ask («توضیح بده», «شرح بده», «بیشتر بگو») with no
        # record referent belongs to the general explain fast-path, never the
        # deterministic record follow-up: the chat layer owns it and answers
        # from the active record.
        if is_summary and _is_bare_summary_ask(q) and not _is_bare_explain_ask(q):
            return {"intent": "summary", "scope": "bare", "ordinal": None}
        if _is_bare_time_ask(q):
            return {"intent": _date_intent(q), "scope": "bare", "ordinal": None}
        if is_status and ("هنوز" in q or (
            "وضعیت" in q and any(_contains_word(q, t) for t in ("این", "آن", "همین", "همون"))
        )) and not any(
            t in q for t in ("تیکت", "کیس", "case", "incident", "مشتری", "شرکت", "مالک")
        ):
            return {"intent": "status", "scope": "unknown", "ordinal": None}
        if is_note:
            return {"intent": "notes", "scope": "single", "ordinal": None}
        return None

    # Set scope: plural possessives («خلاصه‌شان کن» -> «خلاصه شان» whole
    # tokens) or explicit multi markers. Whole-token matching keeps «نشان»
    # (which merely contains «شان») from ever counting as plural.
    scope = "single"
    if (
        any(_contains_word(q, t) for t in ("شان", "شان", "هایشان", "هاشان"))
        or re.search(r"(?:این|آن|همین|همون)\s+(?:\S+\s+)?تیکت ها\b", q)
        or "سه تیکت" in q or "چند تیکت" in q or "تعداد" in q
    ):
        scope = "set"
    if is_note:
        return {"intent": "notes", "scope": scope, "ordinal": None}
    if is_summary:
        return {"intent": "summary", "scope": scope, "ordinal": None}
    if is_owner:
        return {"intent": "owner", "scope": scope, "ordinal": None}
    if is_title:
        return {"intent": "title", "scope": scope, "ordinal": None}
    if is_status and is_date:
        # Both asked («چه زمانی ثبت شده و وضعیت فعلی آن چیست»): answer both,
        # never a supported subset.
        return {"intent": "date_status", "scope": scope, "ordinal": None}
    if is_status:
        return {"intent": "status", "scope": scope, "ordinal": None}
    if is_date:
        return {"intent": _date_intent(q), "scope": scope, "ordinal": None}
    return None


def _extract_customer_comparison(question: str, q: str) -> dict | None:
    """Two customer sides for «تفاوت/فرق/اختلاف X با Y» (pronoun-aware).

    Returns ``{first, second}`` where a side is either a literal name or the
    marker ``@current`` (resolve «این مشتری» from session context in the
    handler). ``None`` when fewer than two sides are identifiable.

    The owner-comparison shape («بین A و B چه کسی ...») keeps its existing
    INCIDENT_OWNER_COMPARE_SQL route and never reaches here.
    """
    if not any(t in q for t in ("تفاوت", "فرق", "اختلاف")):
        return None
    if _TICKET_RE.search(q):
        return None
    if re.search(r"\bبین\b.*\b(?:چه\s*کسی|کدام|کدوم|کی)\b", q):
        return None
    work = _clean_for_comparison(question)
    if work is None:
        return None
    first_raw, second_raw = work
    first = _comparison_side(first_raw)
    second = _comparison_side(second_raw)
    if first is None or second is None or first == second:
        return None
    return {"first": first, "second": second}


def _clean_for_comparison(question: str) -> tuple[str, str] | None:
    """Split a تفاوت/فرق/اختلاف question into its two raw sides."""
    from app.services.incident_sql import _clean_question_value

    text = _clean_question_value(question or "")
    for word in ("تفاوت", "فرق", "اختلاف", "وضعیت", "چیست", "چیه", "است", "؟", "?", "را", "رو"):
        text = re.sub(rf"\b{re.escape(word)}\b", " ", text, flags=re.IGNORECASE)
    text = " ".join(text.split())
    match = re.search(r"(.+?)\s+(?:و|با|از)\s+(.+)$", text, re.IGNORECASE)
    if not match:
        return None
    return match.group(1).strip(), match.group(2).strip()


def _comparison_side(raw: str) -> str | None:
    """One comparison side: pronoun marker or a validated literal name."""
    from app.services.incident_sql import (
        _validate_candidate, is_plausible_entity_name, normalize_customer_name,
    )

    lowered = (raw or "").lower()
    if any(t in lowered for t in ("این مشتری", "مشتری فعلی", "آن مشتری", "اون مشتری")):
        return "@current"
    name = _validate_candidate(normalize_customer_name(raw))
    if name and is_plausible_entity_name(name):
        return name
    return None


# Bare latest terms (including the ticket-style bare «آخر») for the
# domain-global latest detector below.
_BARE_LATEST_WORDS = (
    "آخر", "اخر", "آخرین", "اخرین", "جدیدترین", "جدید ترین",
    "latest", "newest",
)
# Persian cardinal words that mark an explicit count (shared with the
# incident count contract; ordinals never count).
_BARE_COUNT_WORDS = (
    "یک", "دو", "سه", "سه", "چهار", "پنج", "شش", "هفت", "هشت",
    "نه", "ده", "تا", "تای",
)


def _bare_latest_operation(q: str, subjects, plurals, known_words) -> str | None:
    """``latest_one``/``latest_list`` for a global latest shape, else None.

    Fires only for a bare domain+latest combination with no entity, no
    count, no status and no list/count verbs (e.g. «فرصت آخر», «آخرین
    فرصت»). Anything richer keeps its existing route; this never steals a
    named, counted, filtered or verb-led request.
    """
    if not crm_vocabulary.is_table_subject(q, subjects):
        return None
    if not any(crm_vocabulary.contains_word(q, w) for w in _BARE_LATEST_WORDS):
        return None
    if re.search(r"\d", q):
        return None
    if any(crm_vocabulary.contains_word(q, w) for w in _BARE_COUNT_WORDS):
        return None
    if any(t in q for t in ("لیست", "نمایش", "نشان", "تعداد", "چند", "چندتا", "چه تعداد", "چقدر")):
        return None
    if crm_vocabulary.any_status_present(q, known_words):
        return None
    plural = crm_vocabulary.is_table_subject(q, plurals)
    return "latest_list" if plural else "latest_one"


@dataclass
class RouteDecision:
    route: QuestionRoute
    confidence: float
    reason: str = ""
    params: dict | None = None

    @property
    def is_global(self) -> bool:
        return self.route is QuestionRoute.GLOBAL_SQL_ANALYTICS


class QuestionRouter:
    def __init__(self) -> None:
        self._agg = tuple(_AGGREGATION_TERMS)
        self._entity = tuple(_ENTITY_TERMS)
        self._doc = tuple(_DOCUMENT_TERMS)
        self._subjects = tuple(_COUNTABLE_SUBJECTS)

    @staticmethod
    def _date_range(q: str, today: date) -> dict | None:
        """Resolve relative Persian dates to a half-open UTC date range.

        Iranian weeks start on Saturday. Month phrases use Gregorian calendar
        boundaries here because the deterministic SQL layer receives ISO
        Gregorian dates; explicit Jalali month conversion remains SQL-Agent's
        responsibility where TODAY_JALALI context is available.
        """
        # Named Persian months («از اول شهریور تا امروز») take precedence over
        # the bare «امروز»/«دیروز» tokens they embed.
        named = timefilter.jalali_month_range(q, today)
        if named and named.start:
            return {
                "start_date": named.start_iso,
                "end_date": named.end_iso,
                "date_kind": "jalali_month",
            }

        match = _RELATIVE_DATE_RE.search(q)
        if not match:
            return None

        kind = match.lastgroup or ""
        if kind == "today":
            start, end = today, today + timedelta(days=1)
        elif kind == "yesterday":
            start, end = today - timedelta(days=1), today
        elif kind in {"this_week", "last_week"}:
            # Python weekday: Mon=0 ... Sat=5; subtract days since Saturday.
            start = today - timedelta(days=(today.weekday() - 5) % 7)
            if kind == "last_week":
                end = start
                start -= timedelta(days=7)
            else:
                end = today + timedelta(days=1)
        elif kind in {"this_month", "last_month"}:
            jy, jm, _jd = _gregorian_to_jalali(today.year, today.month, today.day)
            current_start = _jalali_to_gregorian(jy, jm, 1)
            if kind == "last_month":
                end = current_start
                previous_jy, previous_jm = (jy - 1, 12) if jm == 1 else (jy, jm - 1)
                start = _jalali_to_gregorian(previous_jy, previous_jm, 1)
            else:
                start, end = current_start, today + timedelta(days=1)
        elif kind == "rolling_week":
            start, end = today - timedelta(days=7), today + timedelta(days=1)
        elif kind == "rolling_month":
            start, end = today - timedelta(days=30), today + timedelta(days=1)
        else:
            days_match = _RECENT_DAYS_RE.search(q)
            days = max(1, min(int(days_match.group("days")), 366)) if days_match else 1
            # Inclusive of today: N calendar days ending tomorrow 00:00.
            end = today + timedelta(days=1)
            start = end - timedelta(days=days)

        return {"start_date": start.isoformat(), "end_date": end.isoformat(), "date_kind": kind}

    @staticmethod
    def _is_analytical(q: str) -> bool:
        """True when the question mixes a ranking/analysis/period signal with an
        incident subject -- the kind of analytical question the safe Text-to-SQL
        fallback exists to answer."""
        has_ranking = any(t in q for t in _RANKING_TERMS) or any(
            t in q for t in _PERIOD_TERMS) or bool(_PERIOD_RE.search(q))
        has_shorthand = any(t in q for t in ("چند", "چقدر", "چه تعداد", "چه تعدادی"))
        # "چند" is also used by single-record owner-count questions, but those
        # are already captured above by the deterministic INCIDENT_OWNER_SQL
        # branch; reaching here means no deterministic tool matched.
        has_agg_signal = has_ranking or has_shorthand
        has_subject = any(t in q for t in _INCIDENT_ANALYTIC_SUBJECTS)

        # Genuinely multi-table / schema questions are global, not incident.
        if any(t in q for t in _MULTI_TABLE_TERMS):
            return False
        # Questions asking for narrative evidence (top problems, reasons) blend
        # SQL + RAG and belong to the existing HYBRID path, not the fallback.
        if any(t in q for t in _HYBRID_EVIDENCE_TERMS):
            return False
        # Ranking shorthand "کدام مالک بیشترین" is deterministic top owners and
        # was captured earlier; only owner-quality ranking should reach here.
        return has_agg_signal and has_subject

    def classify(self, question: str, today: date | None = None, history: list | None = None,
                 *, allow_data_lookup: bool = True) -> RouteDecision:
        """Classify and log the selected route for production diagnostics.

        ``history`` is the recent conversation (oldest first, user/assistant
        dicts). It is used only to recognise follow-up questions; without it a
        pure anaphoric phrase is still kept away from SQL routes (it can never
        drive a fresh SQL query).
        """
        # A closed whole-source count form; any extra scope/filter stays on
        # the existing classifier path rather than losing its condition.
        if re.fullmatch(r'شمارش\s+(?:کل|همه|تمام)\s+(?:تیکت|کیس|incident|اینسیدنت)(?:\s*(?:ها|های))?[؟?!.،, ]*', _norm(question)):
            decision = RouteDecision(QuestionRoute.INCIDENT_COUNT_SQL, 0.95, 'explicit incident total count')
        else:
            decision = self._classify(question, today=today, history=history, allow_data_lookup=allow_data_lookup)
        # Legacy extractors classify on folded spelling. Restore literal
        # values at the public boundary before a handler can bind them.
        if decision.params and not decision.params.get('is_inherited_context'):
            params=dict(decision.params)
            for key in ('name','first','second'):
                if not isinstance(params.get(key),str) or not params[key]:continue
                raw=original_fragment(question,params[key],alef_equivalent=True)
                if raw:
                    params[key]=raw
                elif not allow_data_lookup:
                    decision=RouteDecision(QuestionRoute.CLARIFY,1.0,'original name literal is ambiguous')
                    break
            else:
                decision=RouteDecision(decision.route,decision.confidence,decision.reason,params)
        # A bare singular domain plus an unexplained token does not express a
        # count or prove a customer identity. Never silently turn a typo into
        # a customer-scoped aggregate (applies to all such domain phrases).
        q = _norm(question)
        if (decision.route in (QuestionRoute.OPPORTUNITY_COUNT_SQL, QuestionRoute.LEAD_COUNT_SQL)
                and (decision.params or {}).get('name')
                and not any(crm_vocabulary.contains_word(q, w) for w in ('چند', 'تعداد', 'چندتا', 'چقدر'))):
            decision = RouteDecision(QuestionRoute.CLARIFY, 1.0, 'ambiguous domain phrase')
        logger.info(
            "[ROUTER] classified qlen=%d route=%s matched=%s",
            len(question or ""),
            decision.route.value,
            decision.reason or None,
        )
        return decision

    @staticmethod
    def incident_count_scope(question: str, decision: RouteDecision) -> dict | None:
        """Recognize a named count's role without resolving identity or guessing.

        Honorifics are not customer/owner roles. Unknown conditions never get
        stripped from a name to fit the deliberately small customer template.
        """
        detected = _norm(question)
        q = detected.strip('؟?!.،, ')
        base = len(detected)-len(detected.lstrip('؟?!.،, '))
        company_first = re.fullmatch(
            r'(?:شرکت|مشتری)\s+(.+?)\s+(?:چندتا|چند تا|چنتا|چند)\s+'
            r'(?:تیکت|کیس|incident)(?:\s*(?:های|ها))?(?:\s+(?:دارد|داره|دارند|دارن|داریم|است|هست|بگو|بشمار))?', q)
        if company_first:
            value=company_first[1]
            blocked=set('که با بدون برای در تا دارای وضعیت اولویت باز بسته هفته ماه سال پاسخ جواب اخیر تفکیک'.split())
            eligible=(0<len(value)<=200 and len(value.split())<=4 and not set(value.split()) & blocked
                      and all(c.isalnum() or c.isspace() or c in "-_'%[]." for c in value))
            return {'role':'customer','name':original_span(question,base+company_first.start(1),base+company_first.end(1)),
                    'eligible':eligible,'company_first':True}
        match = re.fullmatch(
            r'(?:تعداد|شمارش|چند|چندتا|چه\s+تعداد)\s+(?:کل\s+)?'
            r'(?:تیکت|کیس|case|incident|اینسیدنت)(?:\s*(?:های|ها))?\s+(.+)', q)
        if not match:
            return None
        tail = match[1]
        explicit = re.match(r'^(مشتری|شرکت|مالک|مسئول)\s+(.+)$', tail)
        if not explicit and decision.route in (QuestionRoute.INCIDENT_DATE_COUNT_SQL,
                                               QuestionRoute.INCIDENT_YEAR_COUNT_SQL):
            return None
        if tail in ('مشتری','شرکت'):
            return {'role':'customer', 'name':'', 'eligible':False}
        if tail in ('مالک','مسئول'):
            return {'role':'owner', 'name':'', 'eligible':False}
        if not explicit and tail.split()[0] in ('به','با','بدون','در','از','برای','که'):
            return None
        if not explicit and _tokens_in_allowlist(tail, frozenset(
                'ها های تعداد چند چندتا چندتاست تاست چقدر کل همه تمام را رو داریم دارد هست هستند است وجود ثبت شده چیست چیه لطفا لطفاً بگو بده نمایش نشان کن کنید باز بسته حل لغو'.split())):
            return None
        if tail == 'من':
            return {'role':'owner', 'name':'', 'eligible':False}
        if explicit:
            role = 'customer' if explicit[1] in ('مشتری','شرکت') else 'owner'
            detected_name = explicit[2].strip()
            name = original_span(question,base+match.start(1)+explicit.start(2),
                                 base+match.start(1)+explicit.end(2))
        else:
            return {'role':'ambiguous', 'name':'', 'eligible':False}
        blocked = frozenset(('که با بدون برای در تا دارای وضعیت اولویت باز بسته امروز دیروز هفته ماه سال '
                             'پاسخ جواب اخیر این همین قبلی تفکیک من').split())
        eligible = (bool(name) and len(detected_name.split()) <= 4
                    and not set(detected_name.split()) & blocked
                    and all(c.isalnum() or c.isspace() or c in "-_'%[]." for c in detected_name))
        if any((decision.params or {}).get(k) for k in
               ('statuses','field','is_inherited_context','required_customer_scope')):
            eligible = False
        return {'role':role, 'name':name, 'eligible':eligible}

    @staticmethod
    def _match_incident_status(question: str, *, owner_open: bool = False) -> dict | None:
        """Whole-request coverage for the local pilot's approved status reads.

        A bound/list size, named scope, calendar or extra condition is not
        silently discarded. Singular record follow-ups keep their own path.
        """
        q = _norm(question).strip('؟?!.،, ')
        words = re.findall(r'\w+', q)
        subjects = {'تیکت', 'تیکتها', 'تیکتهای', 'کیس', 'اینسیدنت', 'incident'}
        if not set(words) & subjects:
            return None
        common = set(('تیکت تیکتها تیکتهای کیس اینسیدنت incident ها های تعداد شمارش چند چندتا '
                      'چقدر چنتا چندتاست بشمار چه تا کل همه تمام را رو لطفا لطفاً داریم دارد هست هستند است '
                      'چیه چیست چطوره چطور چگونه چندتاست تاست وضعیت وضع وضعیتها وضعیتهای '
                      'کلی دلیل دلایل جزئیات به تفکیک بر اساس حسب جداگانه برای هر '
                      'نمایش نشان بده بدهید دهید بگو کن کنید فهرست لیست است؟ statecode statuscode').split())
        active = 'فعال' in words
        unverified_open = 'باز' in words
        from app.sql_agent.semantic_request import is_count_request
        requested_count=is_count_request(q)
        if active or unverified_open:
            if active and unverified_open:
                return None
            if active and not requested_count and not owner_open:
                return None
            if set(words) & {'تفکیک', 'هر', 'جداگانه'}:
                return None
            common.add('فعال' if active else 'باز')
        elif not set(words) & {'وضعیت', 'وضع', 'وضعیتها', 'وضعیتهای', 'statecode', 'statuscode'}:
            return None
        if not set(words) <= common:
            return None
        reason = bool(set(words) & {'دلیل', 'دلایل', 'جزئیات', 'statuscode'})
        state = bool(set(words) & {'کلی', 'statecode'})
        if (reason and state) or ((active or unverified_open) and reason):
            return None
        if unverified_open or (owner_open and active):
            # D1 explicitly defines open=StateCode0. The executor checks the
            # current snapshot before using that owner-approved contract.
            count = requested_count
            return {'template_id': 'INCIDENT_OPEN_COUNT_SQL' if count else 'INCIDENT_OPEN_LIST_SQL',
                    'domain':'incident','method':'count_open_incidents' if count else 'list_open_incidents',
                    'status_dimension':'state','statuses':(),'limit':1 if count else 10,
                    'state_label':'فعال' if active else 'باز'}
        return {'template_id': 'INCIDENT_ACTIVE_COUNT_SQL' if active else 'INCIDENT_STATUS_SUMMARY_SQL',
                'domain': 'incident', 'method': 'count_active_incidents' if active else 'incident_status_summary',
                'status_dimension': 'reason' if reason else 'state' if state or active else 'default',
                'statuses': (), 'limit': 1 if active else 100}

    @staticmethod
    def _match_incident_company(question):
        """Closed D4 company forms; extract the bound literal from original text."""
        detected = _norm(question)
        q = detected.strip('؟?!.،, ')
        base = len(detected) - len(detected.lstrip('؟?!.،, '))
        from app.core.text_normalization import strip_terminal_request_operator
        q = strip_terminal_request_operator(q)
        entity = r'(?:تیکت|کیس|incident)(?:\s*(?:های|ها))?'
        name = r'(?P<name>«[^»]+»|"[^"]+"|‹[^›]+›|“[^”]+”|.+?)'
        count = r'(?:چندتا|چند تا|چنتا|چند)'
        patterns = (
            r'شرکت\s+'+name+r'\s+'+count+r'\s+'+entity+
            r'(?:\s+(?P<state>باز|فعال|بسته|لغو|لغوشده))?(?:\s+(?:دارد|داره|دارند|دارن|داریم|است|هست))?',
            r'(?:(?P<count>تعداد|شمارش|چندتا|چند تا|چنتا|چند)\s+)?(?:فهرست\s+)?'+entity+
            r'(?:\s+(?P<state>باز|فعال|بسته|لغو|لغوشده))?\s+(?:برای\s+)?شرکت\s+'+name+
            r'(?:\s+(?:(?:را|رو)\s+)?(?:نشان بده|نمایش بده|بگو|بشمار|داریم|دارد|داره))?')
        for index, pattern in enumerate(patterns):
            match = re.fullmatch(pattern, q)
            if match is None: continue
            start,end = match.span('name')
            quoted = q[start] in '«"‹“' and q[end-1] in '»"›”'
            if quoted: start,end = start+1,end-1
            else:
                blocked = set('با بدون که در از برای دارای وضعیت اولویت امروز دیروز هفته ماه سال باز فعال بسته'.split())
                if set(q[start:end].split()) & blocked: return None
            literal = original_span(question,base+start,base+end)
            if not literal or len(literal)>200 or any(ord(c)<32 for c in literal): return None
            is_count = index == 0 or bool(match.groupdict().get('count'))
            return dict(template_id='INCIDENT_CUSTOMER_COUNT_SQL' if is_count else 'INCIDENT_COMPANY_LIST_SQL',
                        domain='incident',method='count_customer_incidents' if is_count else 'list_customer_incidents',
                        name=literal,statuses=(),limit=1 if is_count else 10,
                        account_only=True,open_only=match.groupdict().get('state') in ('باز','فعال'),
                        **({'state_intent':'closed' if match.group('state')=='بسته' else 'cancelled'} if match.groupdict().get('state') in ('بسته','لغو','لغوشده') else {}))
        return None

    def match_prepared(self, question: str, decision: RouteDecision, *, status_templates: bool = False,
                       account_customer: bool = False, owner_open: bool = False) -> dict | None:
        """Admit existing whole-source tools only when every word is covered.

        Unknown conditions/order/aggregation stay intact on the SQL-agent path;
        a broad classifier verdict alone never authorizes a simpler template.
        This does not authorize the legacy customer-discovery/admin client.
        """
        company = self._match_incident_company(question) if account_customer else None
        if company is not None:
            return company
        if status_templates or owner_open:
            status = self._match_incident_status(question,owner_open=owner_open)
            if status is not None and (status_templates or status['method'] in ('count_open_incidents','list_open_incidents')):
                return status
        scope = self.incident_count_scope(question, decision)
        if scope and scope['role']=='customer' and scope['eligible']:
            if scope.get('company_first') and not account_customer:return None
            return {'template_id':'INCIDENT_CUSTOMER_COUNT_SQL', 'domain':'incident',
                    'method':'count_customer_incidents', 'name':scope['name'], 'statuses':(), 'limit':1}
        # Reuse the latest-entity family, but an honorific does not decide
        # Account/Contact/owner. Execution must resolve both approved edges.
        detected = _norm(question)
        q = detected.strip('؟?!.،, ')
        base = len(detected)-len(detected.lstrip('؟?!.،, '))
        if re.fullmatch(r'(?:آخرین|اخرین|جدیدترین)\s+(?:تیکت|کیس|incident)\s+ثبت\s+شده\s+(?:کدام است|کدام|چیست|چیه|کدامه)',q):
            return {'template_id':'INCIDENT_LATEST_SQL','domain':'incident',
                    'method':'latest_incidents','statuses':(),'limit':1}
        latest = re.fullmatch(r'(.*?)(?:آخرین|اخرین|جدیدترین|جدید ترین)\s+(?:تیکت|کیس|case)\s+(.+)', q)
        if latest and (not latest[1].strip('،, ') or _GREETING_RE.fullmatch(latest[1].strip('،, '))):
            # Remove only a terminal request action, including an action-only
            # remainder. "را نشان بده" is never a customer identity.
            action = r'(?:(?:را|رو)\s+)?(?:بگو|بده|نمایش بده|نشان بده|نمایش دهید|نشان دهید)'
            start,end=latest.span(2)
            terminal=re.search(r'(?:^|\s+)'+action+r'$',q[start:end])
            if terminal:end=start+terminal.start()
            while end>start and q[end-1].isspace():end-=1
            name=q[start:end]
            if not name and re.fullmatch(action, latest[2]):
                return {'template_id':'INCIDENT_LATEST_SQL','domain':'incident',
                        'method':'latest_incidents','statuses':(),'limit':1}
            terminal=re.search(r'\s+(?:چی|چه)\s+(?:بوده|بود|هست|است)$',name)
            if terminal:end=start+terminal.start()
            prefix=re.match(r'^(?:مشتری|شرکت|آقای|اقای|خانم)\s+',q[start:end])
            if prefix:start+=prefix.end()
            name=q[start:end]
            # Unknown qualifiers stay in the complete question for SQL_AGENT.
            blocked = set(('که با از برای در تا دارای وضعیت اولویت باز بسته امروز دیروز هفته ماه سال '
                           'مسئول مالک مدیر پاسخ جواب عنوان نام شرح تعداد چند اخیر این همین قبلی').split())
            if (name and len(name.split()) <= 4 and not set(name.split()) & blocked
                    and all(c.isalpha() or c.isspace() for c in name)):
                return {'template_id':'INCIDENT_LATEST_ENTITY_SQL','domain':'incident',
                        'method':'latest_customer_incident','name':original_span(question,base+start,base+end),'statuses':(),'limit':1}
        routes = {
            QuestionRoute.INCIDENT_LATEST_SQL: ('incident', 'latest_incidents'),
            QuestionRoute.INCIDENT_N_LATEST_SQL: ('incident', 'latest_incidents'),
            QuestionRoute.INCIDENT_COUNT_SQL: ('incident', 'count_incidents'),
            QuestionRoute.INCIDENT_DATE_COUNT_SQL: ('incident', 'count_incidents'),
            QuestionRoute.INCIDENT_DATE_LIST_SQL: ('incident', 'latest_incidents'),
            QuestionRoute.OPPORTUNITY_LIST_SQL: ('opportunity', 'list_opportunities'),
            QuestionRoute.OPPORTUNITY_COUNT_SQL: ('opportunity', 'count_opportunities'),
            QuestionRoute.LEAD_LIST_SQL: ('lead', 'list_leads'),
            QuestionRoute.LEAD_COUNT_SQL: ('lead', 'count_leads'),
        }
        if decision.route not in routes:
            return None
        p = decision.params or {}
        if any(p.get(k) for k in ('name','unknown_status','field','is_inherited_context','required_customer_scope')):
            return None
        if p.get('operation') in ('unspecified','invalid') or p.get('count_reason', 'ok') != 'ok':
            return None
        domain, method = routes[decision.route]
        from app.services.domain_registry import REGISTRY
        subjects = REGISTRY[domain].subjects
        allow = set('ها های هایی را رو لطفا لطفاً لیست فهرست نمایش نشان بده بگو کن کنید بدهید داریم دارد هست هستند است وجود ثبت شده چیست چیه تعداد چند چندتا چقدر کل همه در'.split())
        allow.update(w for phrase in subjects for w in _norm(phrase).split())
        if decision.route is QuestionRoute.INCIDENT_COUNT_SQL:
            # Admit spelling/ending variants only here, never extra filters.
            if not re.search(r'\b(?:تعداد|شمارش|چند|چندتا|چقدر)\b', _norm(question)):
                return None
            allow.update(('incident', 'اینسیدنت', 'شمارش', 'تمام', 'تاست', 'چندتاست'))
            allow.update(noun + suffix for noun in ('تیکت', 'کیس', 'اینسیدنت')
                         for suffix in ('ها', 'های'))
        else:
            allow.update(w for phrase in _BARE_LATEST_WORDS for w in phrase.split())
        statuses = p.get('statuses') or []
        if domain in ('opportunity', 'lead') and statuses:
            aliases = getattr(crm_vocabulary, domain.upper()+'_STATUS_ALIASES')
            for phrase, canonical in crm_vocabulary.resolve_statuses(
                    _norm(question), aliases.items(), getattr(crm_vocabulary, domain.upper()+'_PRECEDENCE')):
                if canonical not in p.get('status_canonicals', []): return None
                allow.update(_norm(phrase).split())
            allow.add('و')
        q = _norm(question)
        if decision.route in (QuestionRoute.INCIDENT_DATE_COUNT_SQL, QuestionRoute.INCIDENT_DATE_LIST_SQL):
            # Only the already-defined textual calendar forms below are covered.
            # Richer dates remain intact for SQL_AGENT (and its date gate).
            for phrase in ('این هفته','این ماه','امروز','دیروز'):
                if phrase in q:
                    q = q.replace(phrase, ' ')
                    break
            else: return None
        if method == 'latest_incidents':
            # Numeric bounds are consumed only by the existing latest parser.
            q = re.sub(r'(?<!\w)\d{1,2}(?!\w)', ' ', q)
            if p.get('requested_count') is not None:
                from app.services.incident_sql import _COUNT_WORDS
                allow.update(word for word, value in _COUNT_WORDS.items()
                             if value == p['requested_count'])
            allow.update(('تا','تای','آخر','اخر'))
        if not _tokens_in_allowlist(q, frozenset(allow)):
            return None
        return {'template_id': decision.route.value, 'domain': domain, 'method': method,
                'statuses': tuple(statuses), 'limit': p.get('limit') or (IncidentSqlService.extract_limit(question,default=10)
                    if decision.route is QuestionRoute.INCIDENT_DATE_LIST_SQL else IncidentSqlService.extract_latest_limit(question)
                    if method == 'latest_incidents' else 10)}

    @staticmethod
    def _is_pure_followup(q: str) -> bool:
        """True only for short, pronoun-like continuation asks.

        «به صورت کامل توضیح بده» -> True; «بیشترین تیکت کدام مشتری است» and
        «توضیح بده تیکت CAS-12345-ABCDEF» -> False (data signals present).
        """
        words = q.split()
        if not words or len(words) > _FOLLOWUP_MAX_WORDS:
            return False
        if not _FOLLOWUP_TRIGGER_RE.search(q):
            return False
        # A summary of a referenced ticket («خلاصه اش کن») is a deterministic
        # record follow-up, not general chat; let the follow-up branch own it.
        if "خلاصه" in q and _has_ticket_ref(q):
            return False
        # Equivalent bare summary/time/ordinal forms («خلاصه کن», «چه ساعتی؟», «همین را») are
        # deterministic record follow-ups too, never general chat.
        if _is_bare_summary_ask(q) or _is_bare_time_ask(q) or _bare_ordinal_index(q) is not None:
            return False
        if _VERBOSE_MARKER_RE.search(q):
            return False
        if _TICKET_RE.search(q):
            return False
        return not any(t in q for t in _FOLLOWUP_DATA_BLOCKERS)

    @staticmethod
    def is_slot_fragment(question: str) -> bool:
        """Necessary AND sufficient gate for ellipsis slot-filling.

        A fragment is short (<5 tokens), contains no complete intent/semantic
        condition, and has no full subject+verb pair. The initial route must
        still be SQL_AGENT/CLARIFY at the caller; this function deliberately
        checks only the linguistic fragment shape.
        """
        q = _norm(question)
        words = q.split()
        if not words or len(words) >= 5:
            return False
        if any(t in q for t in _COMPLETE_INTENT_BLOCKERS):
            return False
        # Keep semantic filters and their normalised variants in one source.
        if any(t in q for t in _SEMANTIC_FILTER_TERMS):
            return False
        has_subject = any(t in q for t in (
            "تیکت", "تیکتای", "تیکتاش", "کیس", "case", "مشتری", "مالک",
            "شرکت", "قرارداد", "موضوع", "جدول", "جداول",
        ))
        has_verb = any(t in q for t in (
            "دارد", "دارند", "ثبت", "کرده", "کردند", "بگو", "بده", "نشان",
            "لیست", "مقایسه", "فسخ", "بیشترین", "کمترین",
        ))
        if has_subject and has_verb:
            return False
        # Explicitly allowed fragment families: relative date, pronoun+intent,
        # verbose flag, or one short entity followed by a tail question.
        if any(t in q for t in ("کامل", "جامع", "مفصل", "جزئیات", "تشریح")):
            return True
        if any(t in q for t in _DATE_FRAGMENT_TERMS_FOR_SLOT):
            return True
        if re.search(r"(?:جوابش|پاسخش|چرا|کنسل|لغو|تماس(?:\s*هاش)?|تیکتاش)", q):
            return True
        q_stripped = q.strip("؟?،,!.").strip()
        return bool(re.search(r"(?:چی|چطور|چطوره|چنده|چندتا)$", q_stripped))

    def _classify(self, question: str, today: date | None = None, history: list | None = None,
                  *, allow_data_lookup: bool = True) -> RouteDecision:
        resolve_account = _resolve_account_canonical if allow_data_lookup else lambda name: ('none', None)
        q = _norm(question)
        if not q:
            return RouteDecision(QuestionRoute.GENERAL, 0.0, "empty")

        # ---- Dialogue control precedes number/entity parsing -----------------
        # A bare rejection («نه», «نخیر», «خیر») is never a count of nine and
        # never an entity name: it must not resolve a customer, bind an
        # ordinal, or drive any retrieval. The session layer turns it into an
        # explicit rejection; here it is simply kept away from data routes.
        if q.strip("؟?!.،,").strip() in ("نه", "نخیر", "خیر"):
            return RouteDecision(QuestionRoute.CLARIFY, 1.0, "bare rejection (never a count or entity)")

        # Bare list command without context («لیست کن») must clarify immediately
        if q.strip("؟?!.،,").strip() in ("لیست کن", "لیستشون کن", "لیستشان کن", "لیست بده", "نمایش بده", "لیست را بگو", "لیست"):
            return RouteDecision(QuestionRoute.CLARIFY, 0.95, "bare list command without context")

        # ---- Bug B: general chat / small talk never touches SQL or RAG -------
        # These must be decided BEFORE any CRM branch, and they must not require
        # an exact full-sentence match.
        if _GREETING_RE.match(q):
            wellbeing = any(_contains_word(q,w) for w in ('خوبی','چطوری','حالت','حال شما'))
            return RouteDecision(QuestionRoute.GENERAL, 1.0, "wellbeing" if wellbeing else "greeting")
        if _JOKE_RE.search(q):
            return RouteDecision(QuestionRoute.GENERAL, 1.0, "joke request")
        if _CAPABILITY_RE.search(q):
            return RouteDecision(QuestionRoute.GENERAL, 1.0, "capability question")
        if _SMALLTALK_RE.search(q):
            return RouteDecision(QuestionRoute.GENERAL, 1.0, "small talk")
        if _DIRECT_DOCS_RE.search(q):
            return RouteDecision(QuestionRoute.DOCUMENT_RAG, 1.0, "direct documentation")

        # ---- Write-intent refusal (read-only system) ---------------------------
        # Detect write-intent verbs (ببندش، ببند، بسته کن، حذف کن، آپدیت کن،
        # تغییر بده، ویرایش کن) in a ticket/company/opportunity context.
        # Immediate fixed answer, never routed to any LLM.
        if _WRITE_INTENT_RE.search(q) and any(t in q for t in _WRITE_CONTEXT_TERMS):
            return RouteDecision(
                QuestionRoute.WRITE_REFUSAL,
                1.0,
                "write intent refused (read-only system)",
            )

        # ---- Task / Activity domain routing --------------------------------
        if any(w in q for w in ("تسک", "تسک‌ها", "تسکها", "وظیفه", "وظایف", "فعالیت", "فعالیت‌ها", "task", "tasks")):
            return RouteDecision(QuestionRoute.TASK_SQL, 0.95, "crm task / activity question")

        # ---- Follow-up / anaphoric questions (chat-history bug) -------------
        # With history the general-chat path answers from the previous turn
        # (no new SQL); without history the question is still kept away from
        # the SQL-Agent fallback, which would otherwise invent an unrelated
        # query for «توضیح بده».
        if self._is_pure_followup(q):
            return RouteDecision(
                QuestionRoute.GENERAL,
                0.9,
                f"follow-up phrase (history={'yes' if history else 'no'})",
            )

        # Route-aware slot pronouns are intentionally NOT interpreted here.
        # The chat layer can only bind them when a previous template exists;
        # without one they become an explicit clarification, never a fresh
        # owner/count query (e.g. «تیکتاش چنده؟» used to invent owner تیکتاش).
        if re.fullmatch(
            r"(?:جوابش\s*(?:چی\s*بود|چیه)?\s*[؟?]?|پاسخش\s*(?:چی\s*بود|چیه)?\s*[؟?]?|"
            r"چرا\s+(?:کنسل|لغو|بسته)\s*شد\s*[؟?]?|تماس\s*هاش\s*(?:چیا\s*بود|چیه)?\s*[؟?]?|"
            r"تیکتاش\s*(?:چنده|چندتاست)?\s*[؟?]?)",
            q,
        ):
            return RouteDecision(QuestionRoute.SQL_AGENT, 0.85, "route-aware slot fragment")

        # Exact CRM ticket identifiers must be looked up by SQL equality, never
        # semantic retrieval. A vector miss cannot prove that a ticket is absent.
        if _TICKET_RE.search(q):
            # Thread ask: «تیکت CAS-… چه شد؟» / «جواب‌های تیکت CAS-…» / «پیگیری ...»
            # / «فعالیت‌های تیکت X» / «کل گفتگو/گفتگوی تیکت X» / «تاریخچه تیکت X»
            # wants the reply thread, not the bare ticket record. Must be decided
            # BEFORE the plain ticket lookup (a bare «CAS-… چیست» stays lookup).
            # Use lookahead for word boundary since \b doesn't work reliably with Persian.
            if re.search(
                r"(?:چه\s*شد|چه\s*شدند|جواب|جواب‌ها|پاسخ|پاسخ‌ها|پیگیری|چه\s*خبر"
                r"|فعالیت\s*ها|فعالیت\s*های|فعالیت[-ـ]?ها|فعالیت[-ـ]?های|کل\s+گفتگو|گفتگوی\s+تیکت|تاریخچه\s+تیکت)(?=\s|$|[،؛؟!])",
                q,
            ):
                ticket = _TICKET_RE.search(q).group(0).upper()
                return RouteDecision(
                    QuestionRoute.TICKET_THREAD, 0.97, "ticket reply thread",
                    {"ticket": ticket},
                )
            return RouteDecision(QuestionRoute.INCIDENT_TICKET_SQL, 1.0, "exact CAS ticket identifier")

        # ---- Customer comparison with pronoun side («تفاوت ... این مشتری با X»)
        # Must precede the company-360 branch: «تفاوت وضعیت این مشتری با
        # ساتین» carries «وضعیت» and would otherwise become a one-customer
        # 360 card for a misread name («با ساتین»).
        _comparison = _extract_customer_comparison(question, q)
        if _comparison is not None:
            return RouteDecision(
                QuestionRoute.CUSTOMER_COMPARE_SQL, 0.93,
                "two-customer comparison",
                {"first": _comparison["first"], "second": _comparison["second"]},
            )

        # ---- Deterministic incident follow-ups (Route A) --------------------
        # A pronoun/possessive reference to the previously returned ticket(s)
        # with a field intent and NO explicit entity. The router detects only
        # the shape; the handler binds it against structured session context
        # (absent context -> targeted clarification, never SQL). Placed before
        # company-360/DEFINITION so «این تیکت چه زمانی ثبت شده...» can never
        # become a schema description.
        _followup = _detect_incident_followup(question, q)
        if _followup is not None:
            return RouteDecision(
                QuestionRoute.INCIDENT_FOLLOWUP_SQL, 0.93,
                f"incident follow-up ({_followup['intent']}/{_followup['scope']})",
                _followup,
            )

        # ---- Ambiguous creator/time («کی زده؟») must clarify ---------------
        # «کی زده/کی ایجاد کرده/کی باز کرده» without a time stem (ساعت/
        # تاریخ/روز) is ambiguous between person (creator vs owner vs
        # modifier) and time. Never silently equate creator with owner and
        # never route to SQL_AGENT as if it were a content question.
        if re.search(r"کی\s*(?:زده|ایجاد\s*کرده|باز\s*کرده)", q) and not any(
            t in q for t in ("ساعت", "تاریخ", "روز", "ثبت", "زمان")
        ):
            return RouteDecision(
                QuestionRoute.CLARIFY, 0.9,
                "ambiguous creator/time (کی زده)",
            )

        # ---- Company 360: «توضیح بده/تعریف کن/بگو/درباره» + company name --------
        # "شرکت نیرو فراب را توضیح بده" -> COMPANY_360 (not general chat).
        # Anti-collision: «اینسیدنت چیه» -> DEFINITION (handled later);
        # «تیکت CAS-... را توضیح بده» -> INCIDENT_TICKET_SQL (handled above).
        # "برای مشتری X تعداد تیکت را بگو" -> INCIDENT_CUSTOMER_SQL (not 360).
        # Match when explain/define verb is the MAIN intent with company as object.
        # Pattern: (شرکت|مشتری) <name> را (توضیح بده|تعریف کن|درباره)
        # Or: درباره (شرکت|مشتری) <name> (بگو|توضیح بده)
        if re.search(
            r"(?:"
            r"(?:شرکت|مشتری)\s+.+?\s+(?:را|رو)\s+(?:توضیح\s*بده|تعریف\s*کن|درباره)\b"
            r"|درباره\s+(?:شرکت|مشتری)\s+.+?\s+(?:بگو|توضیح\s*بده)\b"
            r")",
            q,
        ):
            candidate = _extract_safe_entity(question)
            if (
                candidate is not None
                and candidate[1]
                and not _TICKET_RE.search(q)
            ):
                cand_name = candidate[1]
                if not is_plausible_entity_name(cand_name):
                    return RouteDecision(QuestionRoute.CLARIFY, 0.95, "implausible company candidate")
                _cstatus, _cname = resolve_account(cand_name)
                if _cstatus in ("unique", "ambiguous"):
                    return RouteDecision(
                        QuestionRoute.COMPANY_360, 0.9, "company 360 via explain/define",
                        {"name": _cname or cand_name},
                    )
                return RouteDecision(QuestionRoute.CLARIFY, 0.95, "unresolved company candidate")

        # ---- Company 360: «نمای 360/۳۶۰ X» / «مشخصات مشتری/شرکت X» -------
        # Profile-intent forms. "360/۳۶۰" is part of the intent, never a
        # count/date filter; «مشخصات» mirrors the explain/define branch.
        # Placed before the generic 360 block so the digits cannot leak
        # into count extraction. Canonical resolution decides.
        _profile = re.match(
            r"^(?:نمای?\s*(?:360|۳۶۰)|مشخصات)\s+(.+)$", q)
        if _profile is not None:
            _profile_name = re.sub(
                r"\s+(?:را\s+)?(?:بده|بگو|بنویس|نشان\s*بده|نمایش\s*بده|"
                r"توضیح\s*بده|توضیح|تعریف\s*کن|کامل)\s*$",
                "", _profile.group(1),
            ).strip()
            # A customer marker («مشخصات مشتری X») is question grammar, not
            # part of the candidate name.
            _profile_name = re.sub(
                r"\b(?:شرکت|مشتری|customer)\b", " ",
                _profile_name, flags=re.IGNORECASE)
            _profile_name = strip_grammatical_wrapper(
                IncidentSqlService._norm_domain(_profile_name))
            if _profile_name and is_plausible_entity_name(_profile_name):
                _pstatus, _pname = resolve_account(_profile_name)
                if _pstatus in ("unique", "ambiguous"):
                    return RouteDecision(
                        QuestionRoute.COMPANY_360, 0.9, "company 360 profile form",
                        {"name": _pname},
                    )

        # ---- Company 360: «اطلاعات/وضعیت/چطور/۳۶۰» + a company name ----------
        # Decided BEFORE the entity-count/list branches so a 360 ask never gets a
        # bare count. A bare «چند تیکت X دارد» and «تیکت X را لیست کن» keep their
        # existing count/list routes (anti-collision).
        # Explicit domain + operation + field («مالک/وضعیت/تاریخ آخرین فرصت B»)
        # takes precedence over bare customer/profile recognition: when an
        # Opportunity/Lead subject with a latest term or domain field is
        # present, this card must not intercept (it would become Company 360
        # or clarification instead of latest_one + field projection).
        _has_explicit_domain_request = (
            crm_vocabulary.is_table_subject(q, crm_vocabulary.OPPORTUNITY_SUBJECTS)
            or crm_vocabulary.is_table_subject(q, crm_vocabulary.LEAD_SUBJECTS)
        )
        _has_domain_operation = any(
            crm_vocabulary.contains_word(q, w) for w in _BARE_LATEST_WORDS
        ) or any(t in q for t in ("چند", "تعداد", "لیست", "نمایش", "نشان"))
        try:
            from app.services.incident_sql import extract_domain_field as _ef
            _has_domain_field = _ef(question) is not None
        except Exception:
            _has_domain_field = False
        if any(t in q for t in ("اطلاعات", "وضعیت", "۳۶۰", "360", "چطوره", "چطور", "در مورد")) and not (
            _has_explicit_domain_request and (_has_domain_operation or _has_domain_field)
        ):
            candidate = _extract_safe_entity(question)
            # Complete standalone 360 form without an explicit «شرکت» marker:
            # «نیرو فراب پاسرگاد چطوره».
            if candidate is None:
                bare = re.search(r"^(.+?)\s+(?:چطور|چطوره)\s*[؟?]?$", q)
                if bare:
                    # Grammatical wrappers («برای X چطور؟») are not part of
                    # the candidate name; stripping is discovery only and the
                    # name still resolves canonically downstream.
                    bare_name = strip_grammatical_wrapper(
                        IncidentSqlService._norm_domain(bare.group(1)))
                    if is_plausible_entity_name(bare_name):
                        _bstatus, _bname = resolve_account(bare_name)
                        if _bstatus in ("unique", "ambiguous"):
                            candidate = (None, _bname or bare_name)

            # C1: «اطلاعات/کامل/جزییات NAME» with NO other subject keyword. The
            # patterns above need a literal «شرکت/مشتری»; the bare NAME is
            # resolved against the canonical Account table so «اطلاعات
            # ساتین را بده» reaches 360. Unique matches route with the
            # canonical name; ambiguous ones route raw for handler-side
            # disambiguation; unknown names fall through as before.
            # Any ticket/opportunity/lead subject word wins (anti-collision).
            if candidate is None and not any(
                t in q for t in (
                    "تیکت", "کیس", "case", "incident", "فرصت", "سرنخ", "لید",
                    "جدول", "جداول", "رکورد", "قرارداد", "سند",
                )
            ):
                info = re.match(r"^(?:اطلاعات|کامل|جزییات|جزئیات|شرکت)\s+(.+)$", q)
                if info:
                    info_name = re.sub(
                        r"\s+(?:را\s+)?(?:بده|بگو|بنویس|نشان\s*بده|نمایش\s*بده|"
                        r"توضیح\s*بده|توضیح|تعریف\s*کن|کامل)\s*$",
                        "", info.group(1),
                    ).strip()
                    # A leading completeness marker («اطلاعات کامل X») is
                    # question grammar, not part of the candidate name.
                    info_name = re.sub(
                        r"^(?:کامل|جزییات|جزئیات)[\s\u200c]+", "",
                        info_name).strip()
                    info_name = IncidentSqlService._norm_domain(info_name)
                    if info_name and is_plausible_entity_name(info_name):
                        _istatus, _iname = resolve_account(info_name)
                        if _istatus in ("unique", "ambiguous"):
                            candidate = (None, _iname or info_name)

            if (
                candidate is not None
                and candidate[1]
                and not any(t in q for t in ("چند", "تعداد", "لیست", "نمایش", "نشان"))
            ):
                cand_name = candidate[1]
                if not is_plausible_entity_name(cand_name):
                    return RouteDecision(QuestionRoute.CLARIFY, 0.95, "implausible company candidate")
                _cstatus, _cname = resolve_account(cand_name)
                if _cstatus in ("unique", "ambiguous"):
                    return RouteDecision(
                        QuestionRoute.COMPANY_360, 0.9, "company 360 card",
                        {"name": _cname or cand_name},
                    )
                return RouteDecision(QuestionRoute.CLARIFY, 0.95, "unresolved company candidate")

            # A 360-looking phrase with an explicit customer marker but no
            # candidate name returns CLARIFY.
            if any(t in q for t in _CUSTOMER_TERMS):
                return RouteDecision(QuestionRoute.CLARIFY, 0.95, "invalid/unknown company fragment")

        # ---- Bug 1 (batch 4.1): semantic-filter questions -> sql_agent ---------
        # Conditions like «بی-جواب» (needs JOIN + NOT EXISTS on
        # annotation/activity) or «یادداشت گذاشته» (needs GROUP BY on
        # AnnotationBase author) cannot be executed by the single-table
        # deterministic tools. Routing them there would silently drop the filter
        # and answer a simpler question. Send them to the multi-table sql_agent.
        if any(t in q for t in _ANNOTATION_AUTHOR_TERMS):
            return RouteDecision(QuestionRoute.SQL_AGENT, 0.9, "annotation-author analysis (multi-table)")
        if any(t in q for t in _SEMANTIC_FILTER_TERMS) and any(
            t in q for t in (
                "کدام", "کدوم", "چه کسی", "بیشترین", "کمترین", "مشتری", "شرکت",
                "مالک", "تیکت", "کیس", "incident", "موضوع", "قرارداد",
            )
        ):
            return RouteDecision(QuestionRoute.SQL_AGENT, 0.9, "semantic-filter analysis (multi-table)")


        # ---- Item 6 (repair): «جدول‌ها را توضیح بده» -> ALL catalog tables ------
        # A plural «جدول‌ها/جداول» ask must describe the whole catalog surface,
        # not silently narrow to incident (which answered only one table).
        if re.search(r"(?:جدول ها|جدولها|جداول|تیبل ها|tables)", q) and any(
            t in q for t in ("توضیح", "توضیح بده", "چیست", "چیه", "معرفی", "لیست", "کدام", "بگو")
        ):
            return RouteDecision(QuestionRoute.SCHEMA_OVERVIEW, 0.95, "schema overview (all catalog tables)")

        # ---- DEFINITION: «اینسیدنت چیه» / «اسم این جدول چیه» — a what-is-the-table
        # ask, answered without LLM. Blocked by any other intent or entity term.
        # A pronominal ticket reference («این/آن تیکت») also blocks: even with a
        # «چیست», the question is about a record, never the schema («این جدول
        # چیست» stays schema). Whole-token matching keeps «اینسیدنت» itself
        # from triggering on «این».
        _ticket_pronoun = any(t in q for t in ("تیکت", "کیس", "case", "incident")) and (
            _contains_word(q, "این") or _contains_word(q, "آن")
        )
        if (
            (any(t in q for t in _DEFINITION_TABLE_WORDS) or _contains_word(q, "لید"))
            and any(t in q for t in _DEFINITION_WHAT_TERMS)
            and not any(t in q for t in _DEFINITION_BLOCKERS)
            and not _ticket_pronoun
        ):
            return RouteDecision(QuestionRoute.DEFINITION, 0.95, "table definition")

        has_subject = any(t in q for t in ("تیکت", "کیس", "case", "incident", "رکورد"))

        # ---- Opportunity (فرصت) count / list ------------------------------------
        # Patterns: «فرصت‌های X» / «X چند فرصت دارد؟» / «فرصت‌های باز/برنده X»
        # Decided BEFORE the INCIDENT_SEMANTIC_SQL branch so a standalone
        # فرصت/قرارداد question can never be swallowed by the ticket-content
        # semantic fallback. The ticket / 360 / definition guards above already
        # ran, so «نیرو فراب چند تیکت دارد» stays a ticket question.
        # OPEN statuses = {1, 2, 5}; WON = {3}; ON_HOLD = {2}
        # Note: ZWNJ is normalised to a space by _norm(), so «فرصت‌ها» -> «فرصت ها».
        # Verb/pronoun tokens that must never be read as a status or a name.
        # P2.1: status words come from crm_vocabulary (the one shared module);
        # precedence mirrors the historical elif chain (onhold > open > won),
        # "lost" overrides everything (unknown-status message, P1.2), and
        # "cancelled" words apply no filter (historical behavior).
        _COUNT_VERBS = frozenset({
            "دارم", "داریم", "دارن", "دارید", "داره", "دارد",
            "هستم", "هستیم", "هستید", "هستند", "هست", "است",
            "شد", "شدند", "کنم", "کنیم", "کنند",
        })
        _is_lead_with_opp = crm_vocabulary.is_table_subject(q, crm_vocabulary.LEAD_SUBJECTS) and any(
            t in q for t in ("دارای فرصت", "با فرصت", "فرصت دار", "تبدیل شده", "تبدیل‌شده", "متصل به فرصت")
        )
        # Whole-token subject gate (shared vocabulary): glued spellings such as
        # «فرصتهای» route here, while unrelated larger words can never match.
        if crm_vocabulary.is_table_subject(q, crm_vocabulary.OPPORTUNITY_SUBJECTS) and not _is_lead_with_opp:
            # Compound pattern [domain] + [ordinal] + [entity] + [operation]
            _compound = _extract_compound_domain_ordinal(question, q)
            if _compound is not None and _compound["domain"] == "opportunity":
                # «مالک/وضعیت/تاریخ آخرین فرصت B» is a latest-one projection:
                # the projected field lives in ``field`` and the retrieval
                # operation is always ``latest_one`` (never a field-named list
                # scan), matching the ``extract_domain_latest`` contract.
                _c_field = _compound["operation"]
                _is_field_op = _c_field in ("owner", "status", "date")
                _c_params = {
                    "kind": "domain_compound_ordinal",
                    "domain": "opportunity",
                    "name": _compound["entity"],
                    "ordinal": _compound["ordinal"],
                    "operation": "latest_one" if _is_field_op else _c_field,
                }
                if _is_field_op:
                    _c_params["field"] = _c_field
                    _c_params["op"] = "latest_one"
                return RouteDecision(
                    QuestionRoute.OPPORTUNITY_LIST_SQL, 0.96,
                    "opportunity compound ordinal",
                    _c_params,
                )
            # Latest shapes first: an explicit count/latest term binds the
            # retrieval instead of becoming an entity name («اخر») or a
            # plain count («3 فرصت آخر» must list three, not count all).
            # Explicit domain+operation+field («مالک/وضعیت/تاریخ آخرین فرصت B»)
            # takes precedence over bare customer/profile recognition: the
            # field is preserved separately and executed as latest_one +
            # approved field projection, never Company 360 or aggregation.
            _opp_latest = IncidentSqlService.extract_domain_latest(question, "opportunity")
            if _opp_latest is not None:
                _k, _n, _lim, _req, _reason, _op = _opp_latest
                _opp_statuses = None
                _opp_canonicals = []
                if crm_vocabulary.any_status_present(q, crm_vocabulary.OPPORTUNITY_KNOWN_WORDS):
                    _resolved = crm_vocabulary.resolve_statuses(
                        q,
                        crm_vocabulary.OPPORTUNITY_STATUS_ALIASES.items(),
                        crm_vocabulary.OPPORTUNITY_PRECEDENCE,
                    )
                    _opp_plan = crm_vocabulary.build_opportunity_status_plan(_resolved)
                    if _opp_plan.status_codes:
                        _opp_statuses = list(_opp_plan.status_codes)
                        _opp_canonicals = list(_opp_plan.canonical_statuses)
                        _reason = "ok"
                        if _k == "count_invalid":
                            _k = "global"
                        from app.services.incident_sql import DOMAIN_LATEST_DEFAULT_LIMIT
                        _lim = _lim if _req else DOMAIN_LATEST_DEFAULT_LIMIT
                    elif _reason == "ok":
                        _reason = "unsupported_qualifier"
                try:
                    from app.services.incident_sql import extract_domain_field as _dom_field
                    _opp_field = _dom_field(question)
                except Exception:
                    _opp_field = None
                return RouteDecision(
                    QuestionRoute.OPPORTUNITY_LIST_SQL, 0.95,
                    f"opportunity {_op}",
                    {"kind": "opportunity_list", "name": _n, "name_kind": _k, "operation": _op,
                     "limit": _lim, "requested_count": _req, "count_reason": _reason,
                     "statuses": _opp_statuses, "status_canonicals": _opp_canonicals, "field": _opp_field},
                )
            _opp_bare = _bare_latest_operation(
                q, crm_vocabulary.OPPORTUNITY_SUBJECTS,
                crm_vocabulary.OPPORTUNITY_PLURALS, crm_vocabulary.OPPORTUNITY_KNOWN_WORDS)
            if _opp_bare is not None:
                from app.services.incident_sql import DOMAIN_LATEST_DEFAULT_LIMIT

                _lim = DOMAIN_LATEST_DEFAULT_LIMIT if _opp_bare == "latest_list" else 1
                return RouteDecision(
                    QuestionRoute.OPPORTUNITY_LIST_SQL, 0.93,
                    f"whole-system opportunity {_opp_bare}",
                    {"kind": "opportunity_list", "name": None, "operation": _opp_bare,
                     "limit": _lim, "requested_count": None if _opp_bare == "latest_list" else 1,
                     "count_reason": "ok", "statuses": None, "status_canonicals": []},
                )
            candidate = _extract_safe_entity(question)
            statuses: list[int] | None = None
            status_canonicals: list[str] = []
            # H6: the shared greedy-overlap resolver -- the same resolution
            # the coverage guard uses. Element [0] is the precedence winner
            # (identical to the historical elif chain).
            _resolved = crm_vocabulary.resolve_statuses(
                q,
                crm_vocabulary.OPPORTUNITY_STATUS_ALIASES.items(),
                crm_vocabulary.OPPORTUNITY_PRECEDENCE,
            )
            _num = re.search(r"وضعیت\s*(\d{1,2})", q)
            if _num:
                statuses = [int(_num.group(1))]
            elif _resolved:
                # Phase 3: every disjoint requested status is kept (OR/union),
                # never collapsed to resolved[0]. Unsupported canonicals
                # (lost/cancelled) contribute no codes, so coverage clarifies.
                _opp_plan = crm_vocabulary.build_opportunity_status_plan(_resolved)
                if _opp_plan.status_codes:
                    statuses = list(_opp_plan.status_codes)
                    status_canonicals = list(_opp_plan.canonical_statuses)
            # Unknown status is honest for BOTH the count form
            # «چند فرصت <X> داریم/دارد» AND the list form «فرصت‌های <X> ...»:
            # a lost-status word («بازنده/باخته/از دست رفته») has no StatusCode
            # in this tenant, so it maps to the unknown-status message on
            # either route. In the list form X would otherwise be read as a
            # company name and substring-resolve (e.g. «بازنده ساتین» -> ساتین)
            _cand_text = candidate[1].strip() if (candidate is not None and candidate[1]) else ""
            _bare_candidate = candidate if (
                candidate is not None and candidate[1]
                and is_plausible_entity_name(candidate[1])
                and _cand_text not in ("با وضعیت", "وضعیت", "فروش", "فرصت فروش")
                and not _cand_text.startswith("با وضعیت ")
            ) else None
            # Unknown status is honest for BOTH the count form
            # «چند فرصت <X> داریم/دارد» AND the list form «فرصت‌های <X> ...»:
            # a lost-status word («بازنده/باخته/از دست رفته») has no StatusCode
            # in this tenant, so it maps to the unknown-status message on
            # either route. In the list form X would otherwise be read as a
            # company name and substring-resolve (e.g. «بازنده ساتین» -> ساتین)
            # while silently dropping the status (that asymmetry was the bug).
            unknown_status = None
            _lost_phrases = [phrase for phrase, canon in _resolved if canon == "lost"]
            lost_word = max(_lost_phrases, key=len) if _lost_phrases else None
            _known_present = crm_vocabulary.any_status_present(q, crm_vocabulary.OPPORTUNITY_KNOWN_WORDS)
            if lost_word:
                unknown_status = lost_word
            elif _bare_candidate is None and statuses is None and not _known_present:
                m = re.search(
                    r"(?:چند\s+فرصت|فرصت[-\s]?های?)\s+(\S+)\s+"
                    r"(?:داریم|داره|دارد|دارم|دارن|دارید|وجود\s+دارد|هست|هستیم)\b", q)
                if m and m.group(1) not in _COUNT_VERBS and m.group(1) not in ("فروش", "فروشها", "فروشهای"):
                    unknown_status = m.group(1)
            has_explicit_list = any(t in q for t in ("لیست", "نمایش", "نشان", "کدام", "چه", "بگو"))
            has_plural = crm_vocabulary.is_table_subject(q, crm_vocabulary.OPPORTUNITY_PLURALS)
            has_count_words = any(t in q for t in ("چند", "تعداد", "چندتا", "چه تعداد", "چقدر"))
            wants_list = has_explicit_list or (has_plural and not has_count_words)
            if unknown_status:
                return RouteDecision(
                    QuestionRoute.OPPORTUNITY_LIST_SQL if wants_list else QuestionRoute.OPPORTUNITY_COUNT_SQL,
                    0.92,
                    "opportunity request (unknown status)",
                    {"kind": "opportunity_list" if wants_list else "opportunity_count",
                     "name": None, "statuses": None, "unknown_status": unknown_status},
                )
            # Bare domain selection («فرصت ها»): the operation is unspecified.
            # It must clarify with zero business queries, never inherit an old
            # customer/operation and never run a whole-system list silently.
            if (
                wants_list and not has_explicit_list and not has_count_words
                and not any(crm_vocabulary.contains_word(q, w) for w in _BARE_LATEST_WORDS)
                and statuses is None and _bare_candidate is None
            ):
                return RouteDecision(
                    QuestionRoute.OPPORTUNITY_LIST_SQL, 0.9,
                    "opportunity operation clarification",
                    {"kind": "opportunity_list", "name": None, "operation": "unspecified",
                     "statuses": None, "status_canonicals": []},
                )
            if _bare_candidate is not None:
                return RouteDecision(
                    QuestionRoute.OPPORTUNITY_LIST_SQL if wants_list else QuestionRoute.OPPORTUNITY_COUNT_SQL,
                    0.92,
                    "opportunity list request" if wants_list else "opportunity count request",
                    {"kind": "opportunity_list" if wants_list else "opportunity_count",
                     "name": _bare_candidate[1], "statuses": statuses, "status_canonicals": status_canonicals},
                )
            # Whole-system (no entity): status filter only, else total.
            return RouteDecision(
                QuestionRoute.OPPORTUNITY_LIST_SQL if wants_list else QuestionRoute.OPPORTUNITY_COUNT_SQL,
                0.9,
                "whole-system opportunity list request" if wants_list else "whole-system opportunity count request",
                {"kind": "opportunity_list" if wants_list else "opportunity_count",
                 "name": None, "statuses": statuses, "status_canonicals": status_canonicals},
            )

        # ---- Lead (سرنخ/لید) count / list --------------------------------------
        # Patterns: «سرنخ‌های X» / «X چند سرنخ دارد؟» / «سرنخ‌های جدید/لغو شده»
        # Decided AFTER opportunity, BEFORE semantic so a standalone
        # سرنخ/لید question can never be swallowed by the ticket-content
        # semantic fallback. The ticket / 360 / definition guards above already
        # ran, so «نیرو فراب چند تیکت دارد» stays a ticket question.
        # Lead statuses (from StringMap object_type=4):
        # 1=جدید, 2=تماس گرفته شد, 3=قابل پذیرش, 4=از دیگری خرید کرد,
        # 5=موفق به تماس نشدم, 6=دیگر علاقمند نیستند, 7=لغو شد
        # Note: ZWNJ is normalised to a space by _norm().
        # P2.1: status words come from crm_vocabulary (the one shared module);
        # router precedence mirrors the historical elif chain exactly.
        # Whole-token subject gate (shared vocabulary): glued spellings such as
        # «سرنخهای» route here without namespace collisions.
        if crm_vocabulary.is_table_subject(q, crm_vocabulary.LEAD_SUBJECTS):
            # Compound pattern [domain] + [ordinal] + [entity] + [operation]
            _compound_lead = _extract_compound_domain_ordinal(question, q)
            if _compound_lead is not None and _compound_lead["domain"] == "lead":
                return RouteDecision(
                    QuestionRoute.LEAD_LIST_SQL, 0.96,
                    "lead compound ordinal",
                    {
                        "kind": "domain_compound_ordinal",
                        "domain": "lead",
                        "name": _compound_lead["entity"],
                        "ordinal": _compound_lead["ordinal"],
                        "operation": _compound_lead["operation"],
                    },
                )
            _lead_latest = IncidentSqlService.extract_domain_latest(question, "lead")
            if _lead_latest is not None:
                _k, _n, _lim, _req, _reason, _op = _lead_latest
                _lead_statuses = None
                _lead_canonicals = []
                if crm_vocabulary.any_status_present(q, crm_vocabulary.LEAD_KNOWN_WORDS):
                    _resolved = crm_vocabulary.resolve_statuses(
                        q,
                        crm_vocabulary.LEAD_ROUTER_PHRASES,
                        crm_vocabulary.LEAD_PRECEDENCE,
                    )
                    _lead_plan = crm_vocabulary.build_lead_status_plan(_resolved)
                    if _lead_plan.status_codes:
                        _lead_statuses = list(_lead_plan.status_codes)
                        _lead_canonicals = list(_lead_plan.canonical_statuses)
                        _reason = "ok"
                        if _k == "count_invalid":
                            _k = "global"
                        from app.services.incident_sql import DOMAIN_LATEST_DEFAULT_LIMIT
                        _lim = _lim if _req else DOMAIN_LATEST_DEFAULT_LIMIT
                    elif _reason == "ok":
                        _reason = "unsupported_qualifier"
                try:
                    from app.services.incident_sql import extract_domain_field as _dom_field2
                    _lead_field = _dom_field2(question)
                except Exception:
                    _lead_field = None
                return RouteDecision(
                    QuestionRoute.LEAD_LIST_SQL, 0.95,
                    f"lead {_op}",
                    {"kind": "lead_list", "name": _n, "name_kind": _k, "operation": _op,
                     "limit": _lim, "requested_count": _req, "count_reason": _reason,
                     "statuses": _lead_statuses, "status_canonicals": _lead_canonicals, "field": _lead_field},
                )
            _lead_bare = _bare_latest_operation(
                q, crm_vocabulary.LEAD_SUBJECTS,
                crm_vocabulary.LEAD_PLURALS, crm_vocabulary.LEAD_KNOWN_WORDS)
            if _lead_bare is not None:
                from app.services.incident_sql import DOMAIN_LATEST_DEFAULT_LIMIT

                _lim = DOMAIN_LATEST_DEFAULT_LIMIT if _lead_bare == "latest_list" else 1
                return RouteDecision(
                    QuestionRoute.LEAD_LIST_SQL, 0.93,
                    f"whole-system lead {_lead_bare}",
                    {"kind": "lead_list", "name": None, "operation": _lead_bare,
                     "limit": _lim, "requested_count": None if _lead_bare == "latest_list" else 1,
                     "count_reason": "ok", "statuses": None, "status_canonicals": []},
                )
            candidate = _extract_safe_entity(question)
            statuses: list[int] | None = None
            status_canonicals: list[str] = []
            # H6: shared resolver over the exact historical router variants.
            _lead_resolved = crm_vocabulary.resolve_statuses(
                q,
                crm_vocabulary.LEAD_ROUTER_PHRASES,
                crm_vocabulary.LEAD_PRECEDENCE,
            )
            _num = re.search(r"وضعیت\s*(\d{1,2})", q)
            if _num:
                statuses = [int(_num.group(1))]
            elif _lead_resolved:
                # Phase 3: disjoint lead statuses union like opportunity.
                _lead_plan = crm_vocabulary.build_lead_status_plan(_lead_resolved)
                if _lead_plan.status_codes:
                    statuses = list(_lead_plan.status_codes)
                    status_canonicals = list(_lead_plan.canonical_statuses)
            # Detect Lead StateCode: "باز" -> StateCode=0
            lead_state_code: int | None = None
            if crm_vocabulary.contains_word(q, "باز") or crm_vocabulary.contains_word(q, "بازها") or crm_vocabulary.contains_word(q, "باز ها"):
                lead_state_code = 0

            # Detect Lead with QualifyingOpportunity: "دارای فرصت", "تبدیل شده"
            lead_has_opp: bool | None = None
            if any(t in q for t in ("دارای فرصت", "با فرصت", "فرصت دار", "تبدیل شده", "تبدیل‌شده", "متصل به فرصت")):
                lead_has_opp = True

            _bare_candidate = candidate if (
                candidate is not None and candidate[1]
                and is_plausible_entity_name(candidate[1])
                and lead_state_code is None
                and not lead_has_opp
                and candidate[1] not in ("فرصت", "دارای فرصت", "باز", "فروش")
            ) else None

            # Unknown status is honest ONLY for the count form
            # «چند سرنخ <X> داریم/دارد»; the list form «سرنخ‌های X» treats X as a
            # company (status interpretation only for a KNOWN status word).
            unknown_status = None
            if _bare_candidate is None and statuses is None and lead_state_code is None and lead_has_opp is None and not crm_vocabulary.any_status_present(q, crm_vocabulary.LEAD_KNOWN_WORDS):
                m = re.search(
                    r"(?:چند\s+سرنخ|چند\s+لید|سرنخ[-\s]?های?|لید[-\s]?های?)\s+(\S+)\s+"
                    r"(?:داریم|داره|دارد|دارم|دارن|دارید|وجود\s+دارد|هست|هستیم)\b", q)
                if m and m.group(1) not in _COUNT_VERBS and m.group(1) not in ("باز", "دارای", "تبدیل"):
                    unknown_status = m.group(1)
            has_explicit_list = any(t in q for t in ("لیست", "نمایش", "نشان", "کدام", "چه", "بگو"))
            has_plural = crm_vocabulary.is_table_subject(q, crm_vocabulary.LEAD_PLURALS)
            has_count_words = any(t in q for t in ("چند", "تعداد", "چندتا", "چه تعداد", "چقدر"))
            wants_list = has_explicit_list or (has_plural and not has_count_words)
            if unknown_status:
                valid_statuses_str = "جدید/تماس گرفته شده/قابل پذیرش/از دیگری خرید کرده/موفق به تماس نکردیم/دیگر علاقمند نیستند/لغو شده"
                return RouteDecision(
                    QuestionRoute.LEAD_LIST_SQL if wants_list else QuestionRoute.LEAD_COUNT_SQL,
                    0.92,
                    "lead request (unknown status)",
                    {"kind": "lead_list" if wants_list else "lead_count",
                     "name": None, "statuses": None, "unknown_status": unknown_status,
                     "valid_statuses": valid_statuses_str},
                )
            if (
                wants_list and not has_explicit_list and not has_count_words
                and not any(crm_vocabulary.contains_word(q, w) for w in _BARE_LATEST_WORDS)
                and statuses is None and lead_state_code is None and lead_has_opp is None and _bare_candidate is None
            ):
                return RouteDecision(
                    QuestionRoute.LEAD_LIST_SQL, 0.9,
                    "lead operation clarification",
                    {"kind": "lead_list", "name": None, "operation": "unspecified",
                     "statuses": None, "status_canonicals": []},
                )
            if _bare_candidate is not None:
                return RouteDecision(
                    QuestionRoute.LEAD_LIST_SQL if wants_list else QuestionRoute.LEAD_COUNT_SQL,
                    0.92,
                    "lead list request" if wants_list else "lead count request",
                    {"kind": "lead_list" if wants_list else "lead_count",
                     "name": _bare_candidate[1], "statuses": statuses, "status_canonicals": status_canonicals,
                     "state_code": lead_state_code, "has_qualifying_opportunity": lead_has_opp},
                )
            return RouteDecision(
                QuestionRoute.LEAD_LIST_SQL if wants_list else QuestionRoute.LEAD_COUNT_SQL,
                0.9,
                "whole-system lead list request" if wants_list else "whole-system lead count request",
                {"kind": "lead_list" if wants_list else "lead_count",
                 "name": None, "statuses": statuses, "status_canonicals": status_canonicals,
                 "state_code": lead_state_code, "has_qualifying_opportunity": lead_has_opp},
            )

        
        # ---- Topic Search (Phase 3: Package 4) -----------------------------
        topic_match = re.search(
            r"(?:مربوط\s+به|با\s+موضوع|درباره[\u200c ]?ی?|حاوی|با\s+عنوان)\s+([\u0600-\u06FF\u200c\w]+(?:\s+[\u0600-\u06FF\u200c\w]+){0,3})",
            q,
        )
        if topic_match:
            topic_keyword = topic_match.group(1).strip()
            # Stop words that usually mean the end of the keyword phrase
            stop_words = ["را", "رو", "لیست", "نمایش", "پیدا", "بده", "بگو", "نشان", "چند", "تعداد", "است", "هست", "دارد", "داره", "کن"]
            tokens = topic_keyword.split()
            clean_tokens = []
            for t in tokens:
                if t in stop_words: break
                clean_tokens.append(t)
            topic_keyword = " ".join(clean_tokens).strip()
            
            # A ticket-CONTENT question («مشکلات مربوط به ... چه بوده؟») is a
            # semantic ask, never a keyword table scan: the shared semantic
            # signals below are evaluated here too so the topic branch can
            # never shadow the Bug-C semantic route.
            _topic_is_semantic = (
                _SEMANTIC_TOPIC_RE.search(q)
                and any(t in q for t in _SEMANTIC_SUBJECT_TERMS)
                and not any(t in q for t in _SEMANTIC_METRIC_BLOCKERS)
                and not any(t in q for t in _SEMANTIC_CATALOG_SUBJECT_BLOCKERS)
            )
            if topic_keyword and not any(t in q for t in _CUSTOMER_TERMS) and not _topic_is_semantic:
                return RouteDecision(
                    QuestionRoute.INCIDENT_TOPIC_SEARCH_SQL,
                    0.95,
                    "incident topic search",
                    {"keyword": topic_keyword},
                )

        # ---- Bug C: content/narrative questions take the semantic path ------
        # Checked before the aggregate branches so "مشکلات مربوط به دسترسی
        # کاربران" can never be answered with a bare count or a latest list.
        if (
            _SEMANTIC_TOPIC_RE.search(q)
            and any(t in q for t in _SEMANTIC_SUBJECT_TERMS)
            and not any(t in q for t in _SEMANTIC_METRIC_BLOCKERS)
            and not any(t in q for t in _SEMANTIC_CATALOG_SUBJECT_BLOCKERS)
        ):
            return RouteDecision(QuestionRoute.INCIDENT_SEMANTIC_SQL, 0.9, "semantic ticket-content question")

        # ---- Bug G: two-owner comparison stays deterministic ----------------
        if (
            re.search(r"\b(?:بین|مقایسه)\b", q)
            and re.search(r"\b(?:کدام|کدوم|چه\s*کسی|کی)\b", q)
            and has_subject
            and re.search(r"\b(?:بیشتر|کمتر|بیشتری|کمتری|اختلاف|تفاوت|فرق)\b", q)
        ):
            return RouteDecision(QuestionRoute.INCIDENT_OWNER_COMPARE_SQL, 0.93, "two-owner comparison")

        # ---- Item 3b (repair): «مقایسه X و Y» for two COMPANIES ---------------
        # Previously this fell to CLARIFY / a bare range count. Two names joined
        # by «و» after a compare verb are compared by ticket count, mirroring the
        # existing two-owner tool.
        if re.search(r"\b(?:مقایسه|مقایسه کن|بین)\b", q):
            pair = IncidentSqlService.extract_comparison_names(question)
            if pair:
                return RouteDecision(
                    QuestionRoute.COMPANY_COMPARE_SQL, 0.92, "two-entity comparison",
                    {"first": pair[0], "second": pair[1]},
                )

        # ---- Item 3c (repair): «مشترک‌ترین/رایج‌ترین موضوع» -> sql_agent --------
        # Needs GROUP BY Subject, which no deterministic single-purpose tool has;
        # answering it from DEFINITION or a count was a confident wrong answer.
        if re.search(r"\b(?:مشترک ترین|مشترکترین|رایج ترین|رایجترین|پرتکرارترین|پر تکرارترین|شایع ترین)\b", q) and any(
            t in q for t in ("موضوع", "عنوان", "مشکل", "دسته", "subject")
        ):
            return RouteDecision(QuestionRoute.SQL_AGENT, 0.9, "most-common subject (GROUP BY Subject)")

        # ---- Bug A: a field OF the latest ticket -> TOP 1 + that field -------
        # "شرکتِ آخرین تیکت" / "مالک آخرین تیکت" must not become a 5-row list.
        if any(t in q for t in _LATEST_TERMS) and has_subject:
            latest_no_count = not re.search(
                r"(?:آخرین|اخرین|جدیدترین)\s*\d{1,2}\b|\b\d{1,2}\s*(?:تا\s*)?(?:تیکت|کیس|case|مورد|رکورد)", q
            )
            # A count word means a second intent ("تعداد تیکت و آخرین تیکت"),
            # which belongs to the customer-summary tool, not to field-of-latest.
            if latest_no_count and not any(t in q for t in _COUNT_TERMS):
                prefix = q.split("آخرین")[0] if "آخرین" in q else q.split("اخرین")[0] if "اخرین" in q else ""
                if any(t in prefix for t in ("شرکت", "مشتری", "مالک", "مسئول", "کارشناس", "عنوان", "موضوع", "شماره")):
                    return RouteDecision(QuestionRoute.INCIDENT_LATEST_FIELD_SQL, 0.95, "field of latest incident")

        relative_range = self._date_range(q, today or date.today())

        # ---- Bug 3 (batch 4.1): «شرکت‌هایی که/کسانی که ... ثبت کرده‌اند» --------
        # A plural subject + a time/period signal asks for the DISTINCT list of
        # companies in that range, never a bare count. GROUP BY customer.
        # Must be checked BEFORE the relative_range count branch below.
        if (
            re.search(r"\b(?:شرکت‌هایی|شرکت هایی|مشتری‌هایی|مشتری هایی|کسانی که|شرکت‌ها)\b", q)
            and any(t in q for t in ("تیکت", "کیس", "case"))
            and any(t in q for t in ("ثبت کرده", "ثبت شدن", "تیکت زده", "آورده"))
        ):
            return RouteDecision(
                QuestionRoute.COMPANY_LIST_SQL, 0.92,
                "distinct companies in a period",
                {"range": relative_range},
            )

        if relative_range and has_subject:
            # Customer or owner ranking with date range
            if any(t in q for t in _CUSTOMER_TERMS) and any(t in q for t in ("بیشترین", "بیش ترین", "کمترین", "کم ترین", "برتر", "برترین", "پرتیکت")):
                return RouteDecision(
                    QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL,
                    0.95,
                    f"customer ranking with date range: {relative_range['date_kind']}",
                    relative_range,
                )
            if any(t in q for t in _OWNER_TERMS) and any(t in q for t in ("بیشترین", "بیش ترین", "کمترین", "کم ترین", "برتر", "برترین")):
                return RouteDecision(
                    QuestionRoute.INCIDENT_TOP_OWNERS_SQL,
                    0.95,
                    f"owner ranking with date range: {relative_range['date_kind']}",
                    relative_range,
                )
            # Customer-specific count or list with date range (e.g. «تعداد تیکت‌های شرکت ساتین در فروردین چندتاست؟»)
            # Must preserve BOTH customer and date range instead of collapsing to whole-organization date count.
            cand = _extract_safe_entity(question)
            has_cust_signal = any(t in q for t in _CUSTOMER_TERMS) or (cand and cand[0] == "customer")
            if cand and cand[1] and is_plausible_entity_name(cand[1]) and has_cust_signal:
                wants_list = any(t in q for t in ("لیست", "نمایش", "نشان", "کدام‌ها", "کدامها", "چه تیکت", "بگو", "آخر", "اخر", "آخرین", "اخرین", "جدیدترین")) and not any(
                    t in q for t in _COUNT_TERMS
                )
                if wants_list:
                    return RouteDecision(
                        QuestionRoute.INCIDENT_CUSTOMER_SQL,
                        0.95,
                        f"customer incident list with date range: {relative_range['date_kind']}",
                        {"name": cand[1], "kind": "customer", "range": relative_range},
                    )
                return RouteDecision(
                    QuestionRoute.INCIDENT_CUSTOMER_SQL,
                    0.95,
                    f"customer incident count with date range: {relative_range['date_kind']}",
                    {"name": cand[1], "kind": "customer", "inherited_count_intent": True, "range": relative_range},
                )

            # "تیکت‌های امروز را لیست کن" or "۵ تیکت آخرش در فروردین" wants the rows, not only a count.
            wants_list = (any(t in q for t in ("لیست", "نمایش", "نشان", "کدام‌ها", "کدامها", "چه تیکت", "بگو", "آخر", "اخر", "آخرین", "اخرین", "جدیدترین"))
                or bool(re.search(r'تیکت\s*(?:های|ها)(?!\w)',q))) and not any(
                t in q for t in _COUNT_TERMS
            )
            if wants_list:
                return RouteDecision(
                    QuestionRoute.INCIDENT_DATE_LIST_SQL,
                    0.95,
                    f"date range list: {relative_range['date_kind']}",
                    relative_range,
                )
            return RouteDecision(
                QuestionRoute.INCIDENT_DATE_COUNT_SQL,
                0.98,
                f"relative date range: {relative_range['date_kind']}",
                relative_range,
            )

        if (any(t in q for t in _DATE_TERMS) or re.search(r"\b20\d{2}-\d{2}-\d{2}\b", q)) and any(t in q for t in ("تیکت", "کیس", "case", "incident", "رکورد")):
            return RouteDecision(QuestionRoute.INCIDENT_DATE_COUNT_SQL, 0.95, "incident date count request")

        # ---- N latest tickets OF a named owner/customer («سه تیکت آخر X») --
        # Bounded TOP-N list, newest first. Placed before the generic
        # customer-list branches so an explicit count+latest shape («۳ تیکت
        # آخر X را نمایش بده») never collapses into an unbounded list or a
        # TOP-1 single. Shapes without a count/latest term cannot match here
        # (the extractor requires them), so plain list/date/ranking branches
        # below are unaffected.
        latest_list = IncidentSqlService.extract_latest_list(question)
        if latest_list is not None:
            kind, name, limit, requested, reason = latest_list
            return RouteDecision(
                QuestionRoute.INCIDENT_N_LATEST_SQL,
                0.95,
                f"{limit} latest tickets of a {kind} entity",
                {"kind": kind, "name": name, "limit": limit,
                 "requested_count": requested, "count_reason": reason},
            )
        # A ranking/analytical phrase (بیشترین/میانگین/تعداد/... ) must never be
        # treated as the name of one customer to list. Only a *plain* "list this
        # customer's tickets" request may use the deterministic customer tool.
        if (
            any(t in q for t in _CUSTOMER_TERMS)
            and any(t in q for t in ("تیکت", "کیس", "case", "incident"))
            and any(t in q for t in ("لیست", "نمایش", "نشان"))
            and not any(t in q for t in _RANKING_TERMS)
        ):
            return RouteDecision(
                QuestionRoute.INCIDENT_CUSTOMER_SQL, 0.92, "customer incident list request",
                _entity_params(question),
            )
        # Bare-entity list: «تیکت X را لیست کن» (no شرکت/مشتری marker). Route to
        # the customer-list tool, which resolves the bare name against the DB
        # (owner/customer) exactly like the count tool.
        if (
            has_subject
            and any(t in q for t in ("لیست", "نمایش", "نشان"))
            and not any(t in q for t in _RANKING_TERMS)
            and not any(t in q for t in _CUSTOMER_TERMS)
            and not any(t in q for t in _OWNER_TERMS)
        ):
            entity = _extract_safe_entity(question)
            if entity is not None and entity[1] and is_plausible_entity_name(entity[1]):
                return RouteDecision(
                    QuestionRoute.INCIDENT_CUSTOMER_SQL, 0.9, "bare entity list request",
                    {"kind": entity[0] or "candidate", "name": entity[1]},
                )
        # ---- Owner rankings -------------------------------------------------
        # A ranking phrasing OR an explicit "N برتر/برترین" must be a ranking,
        # never a single-owner count. Test 20 ("۱۰ مالک برتر ...") previously
        # fell into the owner-count branch and searched for an owner literally
        # named "۱۰ مالک برتر".
        owner_ranking = any(t in q for t in _OWNER_TERMS) and any(
            t in q for t in ("بیشترین", "بیش ترین", "کمترین", "کم ترین", "تاپ", "رتبه", "برتر", "برترین", "top", "صدر")
        )
        if owner_ranking:
            year = _PERIOD_RE.search(q)
            if year:
                return RouteDecision(
                    QuestionRoute.INCIDENT_TOP_OWNERS_YEAR_SQL,
                    0.95,
                    "top incident owners in a specific year",
                    {"year": int(year.group(1))},
                )
            return RouteDecision(QuestionRoute.INCIDENT_TOP_OWNERS_SQL, 0.95, "top incident owners request")
        owner_count_intent = (
            any(t in q for t in _OWNER_TERMS)
            and any(t in q for t in ("چند", "تعداد", "count"))
            and not any(t in q for t in _BREAKDOWN_TERMS)
        )
        if not owner_count_intent:
            # «(NAME) چند تیکت دارد/داره/است/هست؟» — the name is BEFORE the
            # quantifier. This form is a named-entity count only when it really
            # carries a valid name. A punctuation-only / digit / single-char
            # prefix («؟ چند تیکت دارد؟») must surrender to the SQL-Agent, never
            # render the literal «نامِ «؟» پیدا نشد». A whole-scope prefix
            # («در کل/مجموعا ...») is a total count, handled further below.
            named_count = re.search(
                r"^(.+?)\s+(?:چند|چه\s*تعداد|چقدر)\s+(?:تیکت|کیس|case)\s+(?:دارد|داره|است|هست)\b",
                q,
            )
            if named_count:
                probe = _extract_safe_entity(question)
                if probe is not None and probe[1] and is_plausible_entity_name(probe[1]):
                    owner_count_intent = True
                elif set(named_count.group(1).split()) - _SCOPE_PREFIX_TOKENS:
                    return RouteDecision(
                        QuestionRoute.SQL_AGENT, 0.8, "count with no valid entity name"
                    )
        if owner_count_intent:
            return RouteDecision(
                QuestionRoute.INCIDENT_OWNER_SQL, 0.92, "incident owner count request",
                _entity_params(question),
            )

        # ---- Bug (batch 2): «برای شرکت/مشتری X چند تیکت ثبت شده؟» -------------
        # A customer/company count MUST reach the deterministic entity-count tool
        # (which resolves Account via LIKE %name% and counts via the dual
        # Account|Contact join), never the LLM Text-to-SQL fallback which returns
        # an empty table for a fully-spelled company name.
        if (
            any(t in q for t in _CUSTOMER_TERMS)
            and has_subject
            and re.search(r"\b(?:چند|چه\s*تعداد|چقدر|تعداد)\b", q)
            and not any(t in q for t in _RANKING_TERMS)
            and not any(t in q for t in _LATEST_TERMS)
            and not any(t in q for t in _BREAKDOWN_TERMS)
        ):
            params = _entity_params(question) or {}
            params["inherited_count_intent"] = True
            params["kind"] = "customer"
            return RouteDecision(
                QuestionRoute.INCIDENT_CUSTOMER_SQL, 0.92, "incident customer count request",
                params,
            )

        # Colloquial count «X چندتاست/چنده» (glued copula) -> customer count if customer terms or customer candidate, else owner count
        if re.search(r"\b(?:چندتاست|چندتاس|چنداست|چنده)\b", q):
            colloquial_entity = _extract_safe_entity(question)
            if (
                colloquial_entity is not None
                and colloquial_entity[1]
                and is_plausible_entity_name(colloquial_entity[1])
            ):
                is_cust = any(t in q for t in _CUSTOMER_TERMS) or (colloquial_entity[0] == "customer")
                if is_cust:
                    return RouteDecision(
                        QuestionRoute.INCIDENT_CUSTOMER_SQL, 0.9, "colloquial customer count",
                        {"name": colloquial_entity[1], "kind": "customer", "inherited_count_intent": True},
                    )
                return RouteDecision(
                    QuestionRoute.INCIDENT_OWNER_SQL, 0.9, "colloquial owner count",
                    {"name": colloquial_entity[1]},
                )

        # ---- Average per customer -> deterministic tool (was Text-to-SQL) ----
        if "میانگین" in q and any(t in q for t in _CUSTOMER_TERMS) and has_subject:
            return RouteDecision(QuestionRoute.INCIDENT_AVG_CUSTOMER_SQL, 0.93, "average incidents per customer")

        # ---- One customer: count + latest ticket (multi-intent) --------------
        if (
            any(t in q for t in _CUSTOMER_TERMS)
            and has_subject
            and any(t in q for t in _COUNT_TERMS)
            and any(t in q for t in _LATEST_TERMS)
            and not any(t in q for t in ("بیشترین", "کمترین", "برتر", "هر مشتری", "تفکیک"))
        ):
            return RouteDecision(QuestionRoute.INCIDENT_CUSTOMER_SUMMARY_SQL, 0.93, "customer count + latest ticket")

        # These deterministic incident tools avoid an unnecessary LLM SQL
        # generation step and guarantee actual ORDER BY / COUNT behavior.
        # (The N-latest branch lives above, before the generic list branches.)
        # ---- latest ticket OF a named owner/customer (entity AFTER subject) ---
        # Placed AFTER the field-of-latest branch above (which needs the field
        # word BEFORE «آخرین») and BEFORE the generic INCIDENT_LATEST_SQL
        # fallback, so «آخرین تیکت آقای سراج» resolves to an entity filter
        # instead of a whole-system latest, while «مالکِ آخرین تیکت» (no name,
        # field before) and «آخرین تیکت» (no name) keep their existing routes.
        # extract_latest_entity only fires when an owner+honorific or a company
        # marker follows the subject, so a bare latest ask is never hijacked.
        latest_entity = IncidentSqlService.extract_latest_entity(question)
        if latest_entity is not None:
            kind, name = latest_entity
            # Bug 4 (batch 4.1): «آخرین تیکت X و جوابش چی بود؟» asks for the
            # latest ticket AND its reply thread in one answer, not just the
            # latest ticket record.
            if re.search(r"\b(?:و\s*)?(?:جوابش?|پاسخش?|جوابش|پاسخش)\b", q):
                return RouteDecision(
                    QuestionRoute.LATEST_THREAD, 0.95,
                    "latest ticket + reply thread of entity",
                    {"kind": kind, "name": name},
                )
            return RouteDecision(
                QuestionRoute.INCIDENT_LATEST_ENTITY_SQL,
                0.95,
                f"latest ticket of a {kind} entity",
                {"kind": kind, "name": name},
            )
        if any(t in q for t in _LATEST_TERMS) and any(t in q for t in ("تیکت", "کیس", "case", "incident")):
            return RouteDecision(QuestionRoute.INCIDENT_LATEST_SQL, 0.95, "latest incident request")
        # ---- Bug E: total-count synonyms all reach count_all ------------------
        # "تعداد کل تیکت‌های موجود در CRM چقدر است؟" and "تعداد کل تیکت ها چندتا
        # هست؟" are plain totals. The old rule treated the words "کل"/"crm" as
        # evidence of an *analytical* question and pushed them to Text-to-SQL,
        # which then failed. Whole-scope words now REINFORCE count_all, and only
        # a real qualifier (time window, ranking, breakdown) can veto it.
        whole_scope = any(
            t in q for t in ("کل", "کلا", "مجموعا", "در مجموع", "crm", "دیتابیس", "database", "سیستم", "موجود")
        )
        # "مجموعا/در مجموع چند تیکت" is a *total*, not a SUM aggregation, so the
        # adverbial forms must not count as ranking modifiers below.
        total_adverb = bool(re.search(r"\b(?:مجموعا|مجموعاً|در\s+مجموع|روی\s+هم|کلا)\b", q))
        # A time window makes it a period count, not a total.
        has_time_window = (
            bool(_PERIOD_RE.search(q))
            or bool(relative_range)
            or any(t in q for t in _DATE_TERMS)
            or any(t in q for t in ("سال", "ماه", "هفته", "فصل", "روز"))
        )
        # A grouping/ranking qualifier makes it analytical, not a total.
        has_analytic_qualifier = (
            (any(t in q for t in _RANK_MODIFIERS) and not total_adverb)
            or any(t in q for t in _BREAKDOWN_TERMS)
            or any(t in q for t in _OWNER_TERMS)
            or any(t in q for t in _CUSTOMER_TERMS)
        )
        # "چند تیکت ثبت شده؟" with no time window is also a plain total.
        count_phrasing = any(t in q for t in _COUNT_TERMS) or bool(
            re.search(r"\b(?:چند|چندتا|چه\s*تعداد|چقدر)\b", q)
        )
        # A per-table / schema-wide breakdown ("تعداد رکوردهای هر جدول اصلی CRM")
        # is a multi-table global question, never the single-table count tool.
        multi_table = any(t in q for t in _MULTI_TABLE_TERMS) and any(
            t in q for t in ("هر ", "همه", "تمام", "اصلی", "به تفکیک")
        )
        # A marker-only referential scope («تعداد تیکت‌های همین مشتری»)
        # resolves against session context in the handler; it must never
        # fall through to the analytical fallback (which would drop scope).
        if (
            count_phrasing
            and has_subject
            and _REFERRAL_RE.search(question or "")
        ):
            return RouteDecision(
                QuestionRoute.INCIDENT_OWNER_SQL,
                0.9,
                "count by referential scope",
                {"kind": "candidate", "name": ""},
            )
        # A bare entity in a count sentence («تعداد تیکت های شیخی») must never
        # silently drop the name and report the whole-system total. Route it to
        # the entity-count tool (which disambiguates owner/customer via the DB).
        count_entity = _extract_safe_entity(question)
        if (
            count_phrasing
            and has_subject
            and count_entity is not None
            and count_entity[1]
            and is_plausible_entity_name(count_entity[1])
            and not any(t in q for t in _OWNER_TERMS)
            and not any(t in q for t in _CUSTOMER_TERMS)
        ):
            return RouteDecision(
                QuestionRoute.INCIDENT_OWNER_SQL,
                0.9,
                "count by bare entity name",
                {"kind": count_entity[0] or "candidate", "name": count_entity[1]},
            )
        if (
            count_phrasing
            and has_subject
            and not has_time_window
            and not has_analytic_qualifier
            and not multi_table
        ):
            reason = "incident total count (whole scope)" if whole_scope else "incident count request"
            return RouteDecision(QuestionRoute.INCIDENT_COUNT_SQL, 0.95, reason)

        # ---- Analytical customer / year breakdowns -> deterministic tools ----
        # A count over a specific year (Persian or ASCII digits) is answered by
        # the year-count tool, not the generic aggregate fallback.
        if (
            _PERIOD_RE.search(q)
            and any(t in q for t in ("چند", "تعداد", "چقدر", "چه تعداد"))
            and any(t in q for t in ("تیکت", "کیس", "case", "incident", "رکورد"))
        ):
            return RouteDecision(QuestionRoute.INCIDENT_YEAR_COUNT_SQL, 0.93, "incident year count request")
        # "چند مشتری حداقل یک تیکت" -> distinct customer count.
        if (
            any(t in q for t in _CUSTOMER_TERMS)
            and any(t in q for t in ("تیکت", "کیس", "case", "incident"))
            and any(t in q for t in ("حداقل", "یک تیکت", "حداقل یک تیکت", "با یک تیکت"))
        ):
            return RouteDecision(QuestionRoute.INCIDENT_DISTINCT_CUSTOMER_SQL, 0.93, "distinct customer count")
        # Customer ranking by ticket count: "بیشترین" -> desc, "کمترین" -> asc.
        # Plain desc/asc breakdowns (e.g. "تعداد هر مشتری ... نزولی") are also
        # deterministic customer rankings, not generic aggregate questions.
        # Narrative-evidence questions (top problems / reasons) must NOT be
        # routed here -- they stay on the HYBRID SQL+RAG path.
        has_customer = (
            any(t in q for t in _CUSTOMER_TERMS)
            and any(t in q for t in ("تیکت", "کیس", "case", "incident"))
            and not any(t in q for t in _HYBRID_EVIDENCE_TERMS)
            and not any(t in q for t in _RAG_EVIDENCE_TERMS)
        )
        order = None
        if has_customer and any(t in q for t in ("بیشترین", "بیش ترین")):
            order = "desc"
        elif has_customer and any(t in q for t in ("کمترین", "کم ترین")):
            order = "asc"
        # "۱۰ مشتری برتر" / "top 10 customers" is a descending ranking too; it
        # previously fell through to Text-to-SQL and failed (bug G).
        elif has_customer and any(t in q for t in ("برتر", "برترین", "top", "صدر", "پرتیکت")):
            order = "desc"
        elif has_customer and any(t in q for t in ("نزولی", "به ترتیب نزولی", "بر اساس تعداد", "مرتب کن")):
            order = "desc"
        elif has_customer and any(t in q for t in ("صعودی", "به ترتیب صعودی")):
            order = "asc"
        if order is not None:
            return RouteDecision(
                QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL,
                0.93,
                "customer ranking (top/least)",
            )

        
        # ---- General Knowledge Fallback -------------------------------------
        # Only a genuine definition/what-is ask reaches general chat. A CRM
        # domain subject («وضعیت پروژه چیست؟», «گزارش جامع سیستم چیست؟») is a
        # data ask owned by the SQL routes, and a short verbose fragment
        # («به صورت کامل توضیح بده») is a re-render/slot-fill request -- never
        # a fresh general-knowledge answer.
        crm_words = ["تیکت", "فرصت", "سرنخ", "مشتری", "شرکت", "فاکتور", "تماس", "لید", "اینسیدنت", "رکورد", "جدول", "case", "اشخاص", "شخص", "مخاطب", "حساب"]
        domain_words = ("پروژه", "سیستم", "گزارش", "اپلیکیشن", "نرم افزار", "پایگاه داده", "داشبورد")
        _short_verbose = bool(_VERBOSE_MARKER_RE.search(q)) and len(q.split()) <= _FOLLOWUP_MAX_WORDS
        if (
            not any(w in q for w in crm_words)
            and not any(w in q for w in domain_words)
            and not self.is_slot_fragment(question)
            and not _short_verbose
            and any(w in q for w in ("چیست", "تعریف کن", "چیه", *_BARE_EXPLAIN_FORMS))
        ):
            return RouteDecision(QuestionRoute.GENERAL, 0.95, "general knowledge")

        # 0) Analytical incident questions (no deterministic tool matched) go
        #    through the safe Text-to-SQL fallback, never a ranking phrase
        #    misread as a single customer/owner name.
        if self._is_analytical(q):
            return RouteDecision(QuestionRoute.INCIDENT_TEXT_SQL, 0.85, "incident analytical")

        # 1) Documents win first: an explicit clause/contract/file question is
        #    answered from indexed documents, never guessed from SQL.
        if any(t in q for t in self._doc):
            return RouteDecision(QuestionRoute.DOCUMENT_RAG, 0.95, "document term")

        # 2) These phrased questions explicitly request narrative evidence, not
        # a database aggregate. They remain in the established RAG flow.
        if any(t in q for t in _RAG_EVIDENCE_TERMS):
            return RouteDecision(QuestionRoute.DOCUMENT_RAG, 0.85, "narrative evidence")

        # 3) Global requires BOTH an aggregation signal AND a countable
        #    domain subject (or an explicit whole-database phrasing).
        has_agg = any(t in q for t in self._agg)
        has_subject = any(t in q for t in self._subjects)
        whole_db = any(t in q for t in ("کل دیتابیس", "کل دیتا", "کل سیستم", "در کل"))

        if has_agg and (has_subject or whole_db) and any(t in q for t in _HYBRID_EVIDENCE_TERMS):
            return RouteDecision(QuestionRoute.HYBRID, 0.85, "aggregation+narrative evidence")

        if has_agg and (has_subject or whole_db):
            return RouteDecision(QuestionRoute.GLOBAL_SQL_ANALYTICS, 0.8, "aggregation")

        # 4) A year/month/period + count phrasing without a specific entity is
        #    also treated as global (e.g. "در سال 2025 چند ثبت داشتیم").
        if has_agg and re.search(r"\b(سال|ماه|سالانه|ماهانه|20\d{2}|14\d{2})\b", q):
            return RouteDecision(QuestionRoute.GLOBAL_SQL_ANALYTICS, 0.7, "aggregation+period")

        # 4) A specific single-record lookup is never a global statistic.
        if any(t in q for t in self._entity) and not ("مشکلات مربوط به" in q or "مشکلات درباره" in q):
            return RouteDecision(QuestionRoute.ENTITY_SQL_RAG, 0.85, "entity term")

        # C2: a bare name-like phrase (one to three tokens) that resolves
        # to a unique canonical Account is a 360 card («ساتین», «نیرو
        # فراب»); ambiguous names route raw for handler-side disambiguation
        # and unknown names stay a clarification. Subject/route words are
        # already handled by earlier branches, control words («نه»/«بله»)
        # never become names, and words in _MEANINGFUL_FALLBACK_TERMS keep
        # their SQL-Agent path.
        if (
            re.fullmatch(r"[\u0600-\u06FF\u200c]+(?: [\u0600-\u06FF\u200c]+){0,2}", q)
            and q.strip() not in _CONTROL_WORDS
            and not any(term in q for term in _MEANINGFUL_FALLBACK_TERMS)
            and is_plausible_entity_name(q)
        ):
            _cstatus, _cname = resolve_account(q.strip())
            if _cstatus in ("unique", "ambiguous"):
                return RouteDecision(
                    QuestionRoute.COMPANY_360, 0.9, "bare company name", {"name": _cname},
                )
            return RouteDecision(QuestionRoute.CLARIFY, 0.9, "unknown single name")

        # Unknown/noise must never reach the model-driven SQL fallback: a local
        # model can hallucinate DATA/count for a one-letter input and execute a
        # total COUNT, which then appears as a zero-token rule-based response.
        # Meaningful but unsupported natural questions retain the SQL-Agent.
        if not any(term in q for term in _MEANINGFUL_FALLBACK_TERMS):
            return RouteDecision(QuestionRoute.CLARIFY, 1.0, "unrecognized input")
        return RouteDecision(QuestionRoute.SQL_AGENT, 0.8, "sql-agent fallback")


_router: QuestionRouter | None = None


def get_question_router() -> QuestionRouter:
    global _router
    if _router is None:
        _router = QuestionRouter()
    return _router
