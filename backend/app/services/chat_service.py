"""Chat service.

Routes a user question to the correct engine based on the selected file:
  - text files  -> RAG pipeline
  - tabular     -> analytics engine (pandas-based exact computation)

Providers are selected through the hybrid router, so this layer never
touches a concrete provider directly.
"""

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterator

import httpx

from app.analytics.base import AnalyticsResult

from app.rag.pipeline import RagContext
from app.services.answer_style import style_for, system_prompt
from app.services import timefilter
from app.services import crm_vocabulary
from app.services.file_repository import FileRepository
from app.services.file_service import FileService, is_ready
from app.services.gates import ProviderBusy, ProviderWaitTimeout, acquire_provider, provider_call
from app.services.hybrid_router import HybridRouter, TaskCategory

# Test-only seam (default None; production never sets it). When set by a
# test to a callable, the provider-collect pump invokes it as its very first
# step, BEFORE announcing `started` and BEFORE claiming the lease or
# starting provider work. Runs in the pump thread with no lock held, so a
# test can pause a successfully-started-but-not-yet-running worker with
# witnesses (delayed startup). Must be bounded and must not raise.
_test_pump_hook = None
from app.core.config import get_settings
from app.providers.base import ModelProvider, ModelServiceError
from app.services.incident_sql import disambiguate_entity, mask_meta, mask_rows, mask_secrets, _code_text, _normalize_for_match

logger = logging.getLogger(__name__)

_SIMPLE_CHAT_RE = re.compile(
    r"^(?:سلام(?:\s+خوبی)?|خوبی|ممنون|مرسی|خداحافظ|صبح\s+بخیر|عصر\s+بخیر|"
    r"چه\s+کمکی\s+می[‌ ]?تونی\s+بکنی)\s*[!؟?\.]*$",
    re.IGNORECASE,
)


def _is_simple_chat(question: str) -> bool:
    """Conservatively identify only fixed social/chat messages.

    Anything not matching this small allow-list stays on the existing RAG/SQL
    path, so business/data questions cannot silently lose retrieval context.
    """
    normalized = " ".join((question or "").strip().split())
    return bool(_SIMPLE_CHAT_RE.fullmatch(normalized))


# ---- Slot-filling (ellipsis) ------------------------------------------------
# A short fragment after a data answer («دیروز چی», «نیرو فراب چطور؟») reuses
# the previous query template. Date / entity / verbose slots are filled here.
_QUESTION_TAIL_RE = re.compile(
    r"(?:چطوره|چطور|چی|کیه|چه)[\s؟?،,!.]*$", re.IGNORECASE
)
# A "what is X?" phrasing («داینامیکس چیه») is a definition/identity ask, never an
# entity slot — it must not be turned into «X چند تیکت دارد؟».
_WHAT_IS_RE = re.compile(
    r"(?:چیه|چیست|چی[\s\u200c]*هست|یعنی[\s\u200c]*چه|یعنی[\s\u200c]*چیه|چه[\s\u200c]*معنی)[\s؟?،,!.]*$",
    re.IGNORECASE,
)
_VERBOSE_FRAGMENT_RE = re.compile(
    r"کامل|جامع|جزئیات|مفصل|تشریح|بیشتر\s+توضیح|توضیح\s+کامل|به\s+تفصیل", re.IGNORECASE
)
_SUBJECT_RE = re.compile(r"(?:تیکت|کیس|case|رکورد)", re.IGNORECASE)
_VERB_RE = re.compile(r"(?:چند|تعداد|کدام|لیست|نشان|بده|بگو|چقدر)", re.IGNORECASE)
_DATE_FRAGMENT_TOKENS = ("امروز", "دیروز", "هفته", "ماه", "سال", "اخیر", "گذشته", "قبل", "پیش")
# A range-recall fragment refers to the previous turn's date range («این بازه چی؟»).
_RANGE_RECALL_RE = re.compile(r"(?:این|همین|همون)[\s\u200c]*(?:بازه|مدت|محدوده)", re.IGNORECASE)


def _canon_month_name(name: str) -> str:
    return name.replace("آ", "ا").replace("ي", "ی").replace("ك", "ک")


# Defined before :func:`fill_slots` because the route-aware follow-up logic
# needs it to recover the previous turn's ticket / company.
_CAS_TOKEN_RE = re.compile(r"CAS-[A-Za-z0-9\-]+", re.IGNORECASE)


def _previous_entity_name(raw_question: str) -> str:
    """Recover the company/owner name from the previous turn's question."""
    from app.services.incident_sql import IncidentSqlService

    extracted = IncidentSqlService.extract_entity_candidate(raw_question or "")
    if extracted and extracted[1]:
        return extracted[1]
    return ""


def _slot_status_phrase(fragment: str, subject: str) -> str:
    """The known status qualifier present in a short follow-up fragment, or "".

    Whole-token matching (not substring) so «باز» never matches inside
    «بازنده». Used only by the table-aware slot-fill path.
    P2.1: phrases come straight from the shared vocabulary module.
    """
    from app.services.question_router import _contains_word

    ql = fragment.replace("‌", " ").replace("ي", "ی").replace("ك", "ک")
    phrases = (
        crm_vocabulary.LEAD_SLOT_PHRASES
        if subject == "سرنخ"
        else crm_vocabulary.OPPORTUNITY_SLOT_PHRASES
    )
    for phrase in phrases:
        if _contains_word(ql, phrase):
            return phrase
    return ""


def _vocab_status_phrase(fragment: str, subject: str) -> str:
    """Status phrase from the SHARED vocabulary (H4 follow-up fix).

    ``_slot_status_phrase`` only knows the historical slot subset, so a
    follow-up carrying another router-recognized variant (e.g. «نشدیم» next
    to «نشدم») lost its table route and degraded to an unrelated ticket
    entity search. This matches the full subject namespace with the same
    whole-token rule and returns the longest matched phrase ("" when none),
    so the rebuilt question keeps the previous company AND the status.
    """
    from app.services.question_router import _norm as _router_norm

    qn = _router_norm(fragment or "")
    if subject == "سرنخ":
        resolved = crm_vocabulary.resolve_statuses(
            qn,
            crm_vocabulary.LEAD_STATUS_ALIASES.items(),
            crm_vocabulary.LEAD_PRECEDENCE,
        )
    else:
        resolved = crm_vocabulary.resolve_statuses(
            qn,
            crm_vocabulary.OPPORTUNITY_STATUS_ALIASES.items(),
            crm_vocabulary.OPPORTUNITY_PRECEDENCE,
        )
    return resolved[0][0] if resolved else ""


# Explicit global scope: the current turn asks about the whole system and must
# never inherit a previous turn's customer. Matched on normalized text with
# whole-token boundaries (never raw substring), so an entity name containing
# these letters as part of a larger word is never corrupted. «کل» alone is a
# scope token too (the extractor already rejects it as an entity name).
_GLOBAL_SCOPE_PHRASES = (
    "در کل",
    "درکل",
    "در مجموع",
    "درمجموع",
    "مجموعا",
    "مجموعاً",
    "به طور کلی",
    "کل",
)


def _has_global_scope(text: str) -> bool:
    """True when the current turn explicitly asks whole-system scope."""
    from app.services.question_router import _norm as _router_norm

    qn = _router_norm(text or "")
    return any(crm_vocabulary.contains_word(qn, phrase) for phrase in _GLOBAL_SCOPE_PHRASES)


def _explicit_table_statuses(fragment: str, subject: str) -> list[tuple[str, str]]:
    """All disjoint explicit statuses in the CURRENT turn (never collapsed).

    Uses the shared greedy-overlap resolver so overlapping spellings of one
    intent (e.g. «موقتا متوقف» + «متوقف») count as ONE, while disjoint
    intents (e.g. «باز» + «برنده») count as TWO. The caller must not select
    only one of them.
    """
    from app.services.question_router import _norm as _router_norm

    qn = _router_norm(fragment or "")
    if subject == "سرنخ":
        return crm_vocabulary.resolve_statuses(
            qn,
            crm_vocabulary.LEAD_STATUS_ALIASES.items(),
            crm_vocabulary.LEAD_PRECEDENCE,
        )
    return crm_vocabulary.resolve_statuses(
        qn,
        crm_vocabulary.OPPORTUNITY_STATUS_ALIASES.items(),
        crm_vocabulary.OPPORTUNITY_PRECEDENCE,
    )


def _table_operation_words(q: str) -> bool:
    """True when a table-route fragment carries its own operation/count.

    Latest/list/count/definition terms and bare plural domain selections
    (e.g. «3 فرصت آخر», «فرصت آخر», «تعداد فرصت‌ها», «فرصت چیست؟»,
    «فرصت‌ها») mark an independent request that must route alone instead of
    inheriting the previous customer. Whole-token matching (plus a plural
    morphology pattern) keeps ordinary words from triggering.
    """
    from app.services import crm_vocabulary

    text = q or ""
    if re.search(r"(فرصت|سرنخ|لید)[\s\u200c]*(?:های|هاي|ها|هایی)\b", text):
        return True
    return any(
        crm_vocabulary.contains_word(text, w)
        for w in (
            "آخر", "اخر", "آخرین", "اخرین", "جدیدترین",
            "تعداد", "چند", "چندتا", "چه تعداد", "چقدر",
            "لیست", "نمایش", "نشان", "کدام", "کدوم",
            "چیه", "چیست",
        )
    )


# Template routes eligible for a compatible customer-scope change
# («برای X چطور؟» reuses the previous operation, count, filters and
# ordering and replaces only the scope). Follow-ups, comparisons and
# free-form routes never qualify: a fragment after those routes on its own
# terms instead of inheriting their context.
_COMPATIBLE_TEMPLATE_ROUTES = frozenset({
    "OPPORTUNITY_COUNT_SQL", "OPPORTUNITY_LIST_SQL",
    "LEAD_COUNT_SQL", "LEAD_LIST_SQL",
    "INCIDENT_N_LATEST_SQL", "INCIDENT_LATEST_ENTITY_SQL",
    "INCIDENT_CUSTOMER_SQL", "COMPANY_360",
})
# Compatible scope-change tail («برای نیرو فراب چطور؟», «درباره بتا چطور؟»).
_COMPAT_TAIL_RE = re.compile(r"(?:چطوره|چطور)\s*[؟?،,!.]*$", re.IGNORECASE)
# Table-domain nouns: a fragment naming another table's domain is an
# independent request, never a scope change of this template.
_COMPAT_FOREIGN_NOUNS = ("تیکت", "کیس", "case", "incident", "رکورد", "مورد")


def _light_norm(text: str) -> str:
    """Boundary-preserving normalization for scope-span alignment."""
    from app.services.incident_sql import _normalize_alef

    out = re.sub(r"[؟?،,!.]", " ", text or "")
    out = out.replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک")
    out = _normalize_alef(out)
    return " ".join(out.lower().split())


def _template_scope_name(tpl_route: str, raw: str) -> str:
    """Previously resolved scope of a template's raw question (normalized).

    Uses the same family parser that routed the template, so the old scope
    is found even when generic candidate extraction does not cover the
    shape (e.g. «N تیکت آخر X»). Empty when the template is global.
    """
    from app.services.incident_sql import IncidentSqlService

    try:
        if tpl_route in ("OPPORTUNITY_COUNT_SQL", "OPPORTUNITY_LIST_SQL"):
            parsed = IncidentSqlService.extract_domain_latest(raw, "opportunity")
            return str((parsed or (None, ""))[1] or "")
        if tpl_route in ("LEAD_COUNT_SQL", "LEAD_LIST_SQL"):
            parsed = IncidentSqlService.extract_domain_latest(raw, "lead")
            return str((parsed or (None, ""))[1] or "")
        if tpl_route == "INCIDENT_N_LATEST_SQL":
            parsed = IncidentSqlService.extract_latest_list(raw)
            return str((parsed or (None, ""))[1] or "")
    except Exception:  # noqa: BLE001 - fail closed below
        return ""
    return _previous_entity_name(raw) or ""


def _validate_copied_reference(reference: str, row: dict, domain: str) -> tuple[bool, str]:
    """Validate pasted row evidence against the ordinal-bound record.

    A copied displayed row (name/title fragments, date, status, amount) is
    checked against the selected record only: agreement binds, any
    contradiction (or unvalidatable content) clarifies. Evidence NEVER
    becomes a new query filter and NEVER triggers a fresh latest query.
    Returns ``(True, "")`` or ``(False, clarification_text)``.
    """
    from app.services import crm_vocabulary as _vocab
    from app.services.incident_sql import _normalize_for_match, mask_secrets

    ref = str(reference or "")
    if domain == "opportunity":
        row_text = " ".join(str(row.get(k) or "") for k in ("name", "customer_id"))
        row_date = str(row.get("created_on") or "")
        row_code = _code_text(row.get("status_code"))
        row_amount = row.get("estimated_value")
        known = _vocab.OPPORTUNITY_KNOWN_WORDS
        aliases = _vocab.OPPORTUNITY_STATUS_ALIASES.items()
        precedence = _vocab.OPPORTUNITY_PRECEDENCE
    else:
        row_text = " ".join(str(row.get(k) or "") for k in ("full_name", "company_name", "subject"))
        row_date = str(row.get("created_on") or "")
        row_code = _code_text(row.get("status_code"))
        row_amount = None
        known = _vocab.LEAD_KNOWN_WORDS
        aliases = _vocab.LEAD_ROUTER_PHRASES
        precedence = _vocab.LEAD_PRECEDENCE
    ref_norm = _normalize_for_match(ref)
    row_norm = _normalize_for_match(row_text)
    # Name/title fragments must appear in the bound record.
    stop = {
        "فرصت", "سرنخ", "لید", "تیکت", "کیس", "case", "مورد", "رکورد",
        "مالک", "مسئول", "مسعول", "مسئوول", "اونر", "owner",
        "وضعیت", "تاریخ", "ثبت", "عنوان", "موضوع", "خلاصه", "مبلغ",
        "اول", "دوم", "سوم", "چهارم", "پنجم", "اولی", "دومی", "سومی",
        "اولین", "دومین", "سومین", "این", "آن", "همین", "همون", "قبلی",
        "اش", "شان", "را", "رو", "و", "از", "با", "به", "در", "که",
        "برای", "چه", "چی", "چیه", "چیست", "کی", "کیه", "کیست", "کدام",
        "کدوم", "چند", "چنده", "است", "هست", "بود", "بوده", "دارد",
        "داره", "بگو", "بده", "عدد", "مورد", "تعداد",
    }
    name_tokens = [
        t for t in re.split(r"[\s\u200c]+", ref_norm) if t
        and re.search(r"[\u0600-\u06FFA-Za-z]", t)
        and t not in stop and not _vocab.any_status_present(t, known)
        and not re.fullmatch(r"[\d.,/\\-]+", t)
    ]
    name_tokens = [t for t in name_tokens if len(t) >= 2]
    if name_tokens and row_norm:
        # Every substantial fragment must occur in the bound record;
        # shared-prefix names («Alpha opp one» vs «Alpha opp two») must
        # not validate against each other.
        substantial = [t for t in name_tokens if len(t) >= 3]
        if substantial and not all(t in row_norm or row_norm in t for t in substantial):
            return False, (
                "مورد اشاره‌شده با رکورد انتخاب‌شده هم‌خوانی ندارد؛ "
                "لطفاً شماره مورد یا شناسه را مشخص کنید.")
    # Dates/years in the evidence must agree with the record timestamp.
    digits = ref.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    full_dates = re.findall(r"\d{4}[-/\.]\d{1,2}[-/\.]\d{1,2}", digits)
    years = [y for y in re.findall(r"\b(?:19|20)\d{2}\b|\b1[34]\d{2}\b", digits)
             if not any(y in d for d in full_dates)]
    row_day = row_date[:10]
    for found in full_dates:
        parts = found.replace("/", "-").replace(".", "-").split("-")
        norm_found = f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
        if row_day != norm_found:
            return False, (
                "تاریخ اشاره‌شده با رکورد انتخاب‌شده هم‌خوانی ندارد؛ "
                "لطفاً شماره مورد یا شناسه را مشخص کنید.")
    for year in years:
        if row_day[:4] != year:
            return False, (
                "سال اشاره‌شده با رکورد انتخاب‌شده هم‌خوانی ندارد؛ "
                "لطفاً شماره مورد یا شناسه را مشخص کنید.")
    # A status word in the evidence must agree with the record status.
    if _vocab.any_status_present(ref_norm, known):
        resolved = _vocab.resolve_statuses(ref_norm, aliases, precedence)
        codes: set[str] = set()
        if domain == "opportunity":
            plan = _vocab.build_opportunity_status_plan(resolved)
            codes.update(str(c) for c in (plan.status_codes or []))
        else:
            plan = _vocab.build_lead_status_plan(resolved)
            codes.update(str(c) for c in (plan.status_codes or []))
        if codes and row_code not in codes:
            return False, (
                "وضعیت اشاره‌شده با رکورد انتخاب‌شده هم‌خوانی ندارد؛ "
                "لطفاً شماره مورد یا شناسه را مشخص کنید.")
    # An amount in the evidence must agree with the record value.
    if domain == "opportunity":
        scrubbed = re.sub(r"\d{4}[-/\.]\d{1,2}[-/\.]\d{1,2}", " ", digits)
        scrubbed = re.sub(r"\b(?:19|20)\d{2}\b|\b1[34]\d{2}\b", " ", scrubbed)
        amounts = re.findall(r"\d[\d.,/]*", scrubbed)
        if amounts and row_amount is not None:
            try:
                row_num = float(row_amount)
            except (TypeError, ValueError):
                row_num = None
            if row_num is not None:
                ok_amount = False
                for raw in amounts:
                    try:
                        if abs(float(raw.replace(",", "")) - row_num) < 0.005:
                            ok_amount = True
                            break
                    except ValueError:
                        continue
                if not ok_amount:
                    return False, (
                        "مبلغ اشاره‌شده با رکورد انتخاب‌شده هم‌خوانی ندارد؛ "
                        "لطفاً شماره مورد یا شناسه را مشخص کنید.")
    return True, ""


def compatible_scope_rebuild(template: dict | None, fragment: str) -> str | None:
    """Rebuild a customer-change fragment against a compatible template.

    «برای مدیران چطور؟» after «۳ فرصت آخر نیرو فراب» becomes the
    equivalent request for مدیران: same domain/operation/count/filters and
    ordering, only the explicitly changed scope replaced. Alias spellings
    («نیروفراب», «نیرو‌فراب») are candidate discovery only; the rebuilt
    question still resolves canonically and authorizes downstream, and the
    rebuild is accepted only when it re-classifies to the template's own
    route (bidirectional validation). Returns ``None`` for anything that is
    not a compatible scope change.
    """
    if not isinstance(template, dict) or not template.get("raw_question"):
        return None
    tpl_route = str(template.get("route") or "")
    if tpl_route not in _COMPATIBLE_TEMPLATE_ROUTES:
        return None
    raw = str(template.get("raw_question") or "")
    text = " ".join(str(fragment or "").split())
    if not text or len(text.split()) > 6:
        return None
    if not _COMPAT_TAIL_RE.search(text):
        return None
    core = _COMPAT_TAIL_RE.sub("", text).strip("؟?،,!. ").strip()
    if not core:
        return None
    from app.services.incident_sql import (
        IncidentSqlService, is_plausible_entity_name, normalize_customer_name,
        strip_grammatical_wrapper,
    )

    candidate = strip_grammatical_wrapper(core).strip()
    if not candidate or not is_plausible_entity_name(candidate):
        return None
    from app.services.question_router import _norm as _router_norm

    qn = _router_norm(text)
    # Own operation/count/status/scope: an independent request that routes
    # on its own terms instead of inheriting the previous scope.
    if re.search(r"[\d۰-۹٠-٩]", qn):
        return None
    if _table_operation_words(text) or _has_global_scope(text):
        return None
    if _explicit_table_statuses(text, "فرصت") or _explicit_table_statuses(text, "سرنخ"):
        return None
    lowered = f" {qn} "
    if tpl_route.startswith(("OPPORTUNITY_", "LEAD_")) and any(
            f" {w} " in lowered for w in _COMPAT_FOREIGN_NOUNS):
        return None
    if "فرصت" in qn and not tpl_route.startswith("OPPORTUNITY_"):
        return None
    if ("سرنخ" in qn or "لید" in qn) and not tpl_route.startswith("LEAD_"):
        return None
    candidate_norm = normalize_customer_name(candidate)
    if not candidate_norm:
        return None
    old_norm = _template_scope_name(tpl_route, raw)
    norm_raw = _light_norm(raw)
    if old_norm:
        if old_norm not in norm_raw:
            return None
        idx = norm_raw.rfind(old_norm)
        end = idx + len(old_norm)
        if idx > 0 and norm_raw[idx - 1] not in (" ", "‌"):
            return None
        if end < len(norm_raw) and norm_raw[end] not in (" ", "‌"):
            return None
        rebuilt = (norm_raw[:idx] + candidate_norm + norm_raw[end:]).strip()
    else:
        rebuilt = f"{norm_raw} {candidate_norm}".strip()
    # A same-scope repeat («برای نیرو فراب چطور؟» after نیرو فراب) still
    # re-runs the preserved operation; only an empty rebuild is rejected.
    if not rebuilt:
        return None
    # Bidirectional validation: the rebuilt question must re-classify to
    # the template's own route, otherwise no simplified query executes.
    try:
        from app.services.question_router import get_question_router

        decision = get_question_router().classify(rebuilt)
    except Exception:  # noqa: BLE001 - fail closed on classifier errors
        return None
    if decision.route.value != tpl_route:
        return None
    return rebuilt


def fill_slots(template: dict | None, fragment: str) -> str | None:
    """Reconstruct a full question from a fragment + previous template.

    Returns the rebuilt question string, or ``None`` when the fragment cannot be
    filled (no template, a complete question, a "what-is" ask, or no usable
    slot). The rebuilt question is re-classified by the caller, never answered
    directly here.
    """
    compat = compatible_scope_rebuild(template, fragment)
    if compat is not None:
        return compat
    if not isinstance(template, dict) or not template.get("raw_question"):
        return None
    raw = template.get("raw_question") or ""
    prev_route = str(template.get("route") or "")
    q = " ".join((fragment or "").split()).strip("؟?،,!.")
    if not q:
        return None
    # Verbose («کامل بنویس») re-renders the previous entity/ticket in full.
    # A fragment that names its own entity («بتا کامل») is a new explicit
    # request: it routes on its own terms instead of inheriting the old one.
    from app.services.conversation_flow import is_full_list_request
    if is_full_list_request(q):
        return None
    if _VERBOSE_FRAGMENT_RE.search(q):
        if _fragment_entity_name(q):
            return None
        return f"{raw} کامل"

    # ---- Table-aware follow-ups (opportunity / lead) ------------------------
    # After «<company> چند فرصت داره؟» a fragment such as «چند تا فرصت برنده
    # داره» must keep the SAME company. It is longer than a normal slot
    # fragment (5 tokens), so it is rebuilt here BEFORE the is_slot_fragment gate.
    # A recognized field request («مالکش/وضعیتش/تاریخش…») is never rewritten
    # into a newly generated count sentence («... چند فرصت دارد؟»): the
    # earliest semantic mismatch is fixed here, not only its rendered answer.
    if prev_route.startswith(("OPPORTUNITY_", "LEAD_")):
        try:
            from app.services.incident_sql import extract_domain_field as _fill_field
            if _fill_field(q) is not None:
                return None
        except Exception:
            pass
        # Phase 2.5: an explicit whole-system turn never inherits a customer.
        if _has_global_scope(q):
            return None
        subject = "فرصت" if prev_route.startswith("OPPORTUNITY_") else "سرنخ"
        # An independent new request (explicit digits, latest/list/count/
        # definition terms, or a bare plural domain selection) routes on its
        # own terms; only true fragments (status/subject refinements without
        # their own operation) inherit the previous customer. Digits always
        # mark independence; bare operation words do so only without a
        # status phrase (e.g. «چند تا فرصت برنده داره» still refines).
        if re.search(r"[\d۰-۹٠-٩]", q):
            return None
        if _table_operation_words(q) and not _explicit_table_statuses(q, subject):
            return None
        # Current-turn validation precedes inheritance: a complete question
        # carrying an unknown/unsupported/foreign status (e.g. «بازنده»,
        # «لغوشده», or Lead «جدید» under an Opportunity subject) must clarify
        # on its own text. Inheriting the previous customer first would hide
        # the unsupported condition behind a rebuilt question.
        _explicit_statuses = _explicit_table_statuses(q, subject)
        _executable = (
            crm_vocabulary.OPPORTUNITY_STATUS_CODES
            if subject == "فرصت"
            else crm_vocabulary.LEAD_STATUS_CODES
        )
        if any(canon not in _executable for _, canon in _explicit_statuses):
            return None
        prev_entity = _previous_entity_name(raw)
        # A company named IN the fragment wins over the previous one.
        if prev_entity and not _previous_entity_name(q):
            has_subject = subject in q or ("لید" in q and subject == "سرنخ")
            # Phase 3: disjoint explicit statuses are preserved, never
            # collapsed. The original fragment is kept verbatim and only the
            # inherited customer is appended, so every requested status still
            # reaches the router and the coverage guard on the rebuilt text.
            # (Unsupported canonicals already returned None above, so every
            # status here is executable.)
            if len(_explicit_statuses) >= 2:
                if has_subject:
                    return f"{q} {prev_entity}"
                return None
            # An op-less bare status fragment (e.g. «برنده‌ها») must not be silently
            # synthesized into a synthetic count question: it must clarify.
            if re.search(r"^(?:فقط\s+)?(?:باز(?:ها)?|بسته(?:ها)?|برنده(?:ها)?|باخته(?:ها)?)$", q):
                return None
            status_phrase = _slot_status_phrase(q, subject) or _vocab_status_phrase(q, subject)
            if has_subject or status_phrase:
                parts = [prev_entity, "چند", subject]
                if status_phrase:
                    parts.append(status_phrase)
                parts.append("دارد؟")
                return " ".join(parts)

    # Fail closed inside the function too (not only at ask/stream hooks): direct
    # callers/tests must never inject the previous entity into a complete
    # question such as «کدام مشتری بیشترین تیکت بی-جواب را دارد؟».
    from app.services.question_router import get_question_router
    if not get_question_router().is_slot_fragment(q):
        return None

    # ---- Item 5 (repair batch): route-aware follow-ups ---------------------
    # The previous turn's ROUTE decides what a short fragment means. Without
    # this the reconstruction blindly appended «چند تیکت دارد؟», turning
    # «جوابش چی بود؟» into the nonsense «جوابش چی بود چند تیکت دارد؟».
    ticket_match = _CAS_TOKEN_RE.search(raw)
    # A fragment naming its own entity («تماس‌های بتا؟») is explicit: the
    # route-aware branches below must not rewrite it onto the previous
    # ticket/company. (The generic entity-slot path further down is exempt:
    # naming an entity IS its slot.)
    _own_route_entity = _fragment_entity_name(q)
    if prev_route in ("TICKET_THREAD", "LATEST_THREAD", "INCIDENT_TICKET_SQL"):
        if _own_route_entity:
            return None
        # A reply/why/status fragment stays on the SAME ticket, as a thread ask.
        if re.search(r"(?:جواب|پاسخ|چه\s*شد|چرا|کنسل|لغو|بسته|وضعیت|پیگیری)", q):
            if ticket_match:
                return f"جواب‌های تیکت {ticket_match.group(0)} چه بود؟"
            return f"{raw} و جوابش چه بود؟"
    if prev_route == "COMPANY_360":
        # «تماس هاش چیا بود؟» / «تیکتاش چنده؟» stay on the SAME company,
        # unless the fragment names its own («تماس‌های بتا؟» routes alone).
        if _own_route_entity:
            return None
        prev_entity = _previous_entity_name(raw)
        if prev_entity:
            if re.search(r"(?:تماس|مخاطب|شخص|contact)", q):
                return f"اطلاعات شرکت {prev_entity}"
            if re.search(r"(?:تیکت|کیس|چند|چنده|چندتا|تعداد)", q):
                return f"چند تیکت {prev_entity} دارد؟"
            return f"اطلاعات شرکت {prev_entity}"

    # A complete question (subject + verb) is not a fragment; leave it alone.
    if _SUBJECT_RE.search(q) and _VERB_RE.search(q):
        return None
    # A "what is X?" ask is a definition/identity question, not an entity slot.
    if _WHAT_IS_RE.search(q):
        return None
    ql = q.lower().replace("آ", "ا").replace("ي", "ی").replace("ك", "ک")
    # A range-recall fragment («این بازه چی؟») re-runs a bare count so the
    # session's date filter (the previous turn's range) is reused, instead of
    # being misread as an entity named «این بازه».
    if _RANGE_RECALL_RE.search(q):
        return "چند تیکت ثبت شده است؟"
    has_date = any(t in ql for t in _DATE_FRAGMENT_TOKENS) or any(
        _canon_month_name(m) in ql for m in timefilter.JALALI_MONTHS
    )
    slot = _QUESTION_TAIL_RE.sub("", q).strip()
    if not slot:
        return None
    if has_date:
        return f"{slot} چند تیکت ثبت شده است؟"
    # An entity fragment must be a short name-like phrase, not a full sentence
    # («این یوزر دسترسی ندارد» -> fall through to the general/agent path).
    if len(slot.split()) > 3:
        return None
    return f"{slot} چند تیکت دارد؟"


# Owner words shared by the plural-owner detector (whole-word matching
# only, so «تولید» never reads as owner «لید»).
_PLURAL_OWNER_WORDS = ("مالک", "مسئول", "مسعول", "مسئوول", "اونر", "owner")

# Customer-focus lifetime (turns) for possessive-latest binding. A 360
# profile establishes the focus; after this many accepted turns it expires
# and possessive asks clarify instead of reusing it.
_ACCOUNT_FOCUS_TTL_TURNS = 4
# Generic list continuation after an explicit count («نمایش بده» after
# «تعداد تیکت‌های امروز»). Bounded: only these verb forms with no new
# entity/date/status change the operation from count to list, preserving
# domain, scope, date boundaries and filters. Punctuation variants preserve
# semantics under identical session/filter conditions.
_COUNT_TO_LIST_RE = None  # compiled lazily to avoid import-time cost


def _is_count_to_list_fragment(question: str) -> bool:
    """True for a bare list ask that continues a previous count."""
    import re as _re

    global _COUNT_TO_LIST_RE
    if _COUNT_TO_LIST_RE is None:
        _COUNT_TO_LIST_RE = _re.compile(
            r"^\s*(?:نمایش\s*بده|نشان\s*بده|لیست\s*کن|نمایش\s*بدهید|نشان\s*بدهید|"
            r"لیست\s*را\s*بگو|نمایش\s*را\s*بگو|بگو|بده|لیست)\s*[؟?!.،,]*\s*$",
            _re.IGNORECASE,
        )
    text = (question or "").strip()
    return bool(_COUNT_TO_LIST_RE.match(text))
_PLURAL_OWNER_ORDINAL_WORDS = (
    "اول", "دوم", "سوم", "چهارم", "پنجم",
    "اولی", "دومی", "سومی", "اولین", "دومین", "سومین",
)


def _is_plural_owner_request(question: str, domain: str) -> bool:
    """True for an explicit plural owner ask («مالک فرصت‌ها»).

    Owner is already explicit, so this never means count/latest: it asks
    for the owners of a displayed set (or a targeted selection question
    when no set exists). Ordinals, counts, latest terms, statuses and
    digits disqualify — those route on their own terms.
    """
    from app.services import crm_vocabulary as _vocab

    text = question or ""
    nouns = ("فرصت",) if domain == "opportunity" else ("سرنخ", "لید")
    if not any(_vocab.contains_word(text, w) for w in nouns):
        return False
    if not any(_vocab.contains_word(text, w) for w in _PLURAL_OWNER_WORDS):
        return False
    if not re.search(r"(?:فرصت|سرنخ|لید)[\s\u200c]*(?:های|هاي|ها|هایی)", text):
        return False
    if any(_vocab.contains_word(text, w) for w in _PLURAL_OWNER_ORDINAL_WORDS):
        return False
    if re.search(r"[\d۰-۹٠-٩]", text):
        return False
    if any(_vocab.contains_word(text, w) for w in (
            "چند", "تعداد", "آخر", "اخر", "آخرین", "اخرین", "جدیدترین",
            "کدام", "کدوم")):
        return False
    if _vocab.any_status_present(
            text, _vocab.OPPORTUNITY_KNOWN_WORDS if domain == "opportunity"
            else _vocab.LEAD_KNOWN_WORDS):
        return False
    return True


def _definition_answer(question: str, *, snapshot=None) -> str:
    """Domain-aware table definition (no data query).

    Answers «X چیست؟» for the domain named in the question instead of
    always describing the incident table. Whole-token matching keeps larger
    words (e.g. «تولید») from triggering the lead subject.
    """
    from app.services import crm_vocabulary

    if snapshot is not None:
        from app.services.question_router import _norm
        from app.services.domain_registry import REGISTRY
        q = _norm(question)
        domain = next((key for key in ('incident','opportunity','lead')
            if any(crm_vocabulary.contains_word(q,_norm(alias)) for alias in REGISTRY[key].aliases)), None)
        if domain is None:
            from app.sql_agent.semantic_request import definition_entity
            domain=definition_entity(question,snapshot)
        concepts = {'incident':'اینسیدنت یا تیکت، پروندهٔ یک درخواست یا مسئلهٔ پشتیبانی در CRM است؛ توضیح مفهوم به معنی خواندن رکوردها نیست.',
                    'opportunity':'فرصت فروش، یک موقعیت فروش در حال پیگیری در CRM است.',
                    'lead':'سرنخ فروش، یک مشتری یا تقاضای بالقوه برای بررسی اولیه است.'}
        if domain is None:
            return 'نام جدول یا موجودیت موردنظر را مشخص کنید؛ توضیح ساختار می‌خواهید یا نمایش رکوردها؟'
        answer = concepts.get(domain) or ('«'+snapshot.sources[domain].get('semantic',{}).get('label_fa',domain)+
            '» یکی از موجودیت‌های ثبت‌شده در کاتالوگ این CRM است؛ این پاسخ معرفی ساختار است، نه خواندن رکوردها.')
        if any(w in q for w in ('جدول','ستون','ساختار','فیلد')):
            spec = snapshot.sources.get(domain)
            if spec is None or spec.get('metadata_status') != 'verified_visible_metadata':
                return answer + '\nجزئیات ساختار این منبع در دامنهٔ فعال و تأییدشده در دسترس نیست.'
            columns = spec.get('column_metadata', {})
            verified = [c+': '+columns[c]['data_type'] for c in spec['columns']
                        if columns.get(c,{}).get('data_type')]
            answer += '\nمنبع در metadata تأییدشده: '+spec.get('schema','')+'.'+spec['physical_name']
            answer += '\nستون‌های فعال دارای نوع تأییدشده: '+('، '.join(verified) or 'ثبت نشده')
            answer += '\nاین توضیح ساختار است؛ رکورد CRM خوانده نشد.'
        return answer

    qn = (question or "").replace("‌", " ")
    if crm_vocabulary.contains_word(qn, "لید") or "سرنخ" in qn:
        return (
            "جدول «lead» سرنخ‌های فروش (نام، شرکت، موضوع، وضعیت و تاریخ ثبت) "
            "را ذخیره می‌کند."
        )
    if "فرصت" in qn:
        return (
            "جدول «opportunity» فرصت‌های فروش (نام، مشتری، وضعیت، مبلغ و "
            "تاریخ ثبت) را ذخیره می‌کند."
        )
    return (
        "جدول «incident» تیکت‌های پشتیبانی شرکت را ذخیره می‌کند. "
        "فیلدهای اصلی آن: عنوان (Title)، توضیح (Description)، "
        "مالک (Owner)، مشتری (Customer) و تاریخ ثبت (CreatedOn)."
    )


def _format_schema_overview(snapshot=None) -> str:
    """Describe EVERY table in the schema catalog (item 6, no LLM).

    Previously «جدول‌ها را توضیح بده» answered with the single incident table.
    The list is read from ``schema_catalog.json`` so a table added to the
    catalog shows up here automatically instead of being silently omitted.
    """
    from app.sql_agent import catalog

    if snapshot is not None:
        lines=['منابع فعال در کاتالوگ این نصب:']
        for key,spec in snapshot.sources.items():
            parent=spec.get('parent_required') and not any(r['from']==key or r['to']==key for r in snapshot.relationships)
            lines.append('• '+spec.get('semantic',{}).get('label_fa',key)+' ('+spec['physical_name']+') — '+
                ('خواندن رکورد فقط با رابطهٔ تأییدشده به والد؛ این مسیر فعلاً فعال نیست.' if parent else
                 'پرسش خواندنی در ستون‌ها و قیود مجاز؛ نام، تاریخ و رابطهٔ نامشخص حدس زده نمی‌شوند.'))
        lines.append('ثبت metadata یک موجودیت به‌تنهایی به معنی فعال‌بودن خواندن آن نیست. هیچ رکوردی برای این معرفی خوانده نشد.')
        return '\n'.join(lines)

    lines = ["جدول‌های CRM که این سامانه می‌شناسد:"]
    for key in catalog.table_names():
        note = catalog.table_note(key) or ""
        physical = catalog.physical_name(key)
        columns = catalog.table_columns(key)
        shown = ", ".join(columns[:4])
        suffix = f" | {shown}" if shown else ""
        lines.append(f"• {key} ({physical}) — {note or 'جدول CRM'}{suffix}")
    rels = catalog.relationships()
    if rels:
        compact = "; ".join(
            f"{rel.get('from')}.{rel.get('from_column')}→{rel.get('to')}.{rel.get('to_column')}"
            for rel in rels
        )
        lines.append(f"روابط اصلی: {compact}")
    lines.append("منبع: schema_catalog.json")
    # Header + one line/table + one relationship line + source: currently 10
    # lines; never dump the complete catalog column inventory.
    return "\n".join(lines[:15])


def _resolution_note(value) -> str:
    """Human note for fuzzy/near-tie resolution, empty for an exact match."""
    if isinstance(value, str) and value.strip():
        return f"\nنکته: {value.strip()}"
    return ""


def _committable_table_result(route, result) -> bool:
    """True when a table-route result may become the session template.

    Only a successful deterministic execution (``query_executed is True``,
    including valid zero-row results) commits. Clarifications, unknown /
    unsupported statuses, coverage failures, and SQL exceptions never do,
    so a rejected turn cannot overwrite the previous valid context.
    """
    from app.services.question_router import QuestionRoute

    if route not in (
        QuestionRoute.OPPORTUNITY_COUNT_SQL, QuestionRoute.OPPORTUNITY_LIST_SQL,
        QuestionRoute.LEAD_COUNT_SQL, QuestionRoute.LEAD_LIST_SQL,
        QuestionRoute.INCIDENT_FOLLOWUP_SQL, QuestionRoute.INCIDENT_N_LATEST_SQL,
        QuestionRoute.CUSTOMER_COMPARE_SQL,
    ):
        return False
    return bool(result is not None and (result.meta or {}).get("query_executed") is True)


def _days_since(day_text: str | None) -> int | None:
    """Whole days from a ``YYYY-MM-DD`` string until today (None when unknown)."""
    from datetime import date as _date

    try:
        day = _date.fromisoformat(str(day_text or "")[:10])
    except ValueError:
        return None
    return (_date.today() - day).days


# ---- Pending-clarification vocabulary (whole-token, narrow) ----------------
# Ordinal words that can bind a displayed ticket list. «اول» inside «جداول»
# must never match: callers use _contains_word (Unicode-letter boundaries).
_TICKET_ORDINAL_WORDS = (
    ("اول", 1), ("دوم", 2), ("سوم", 3), ("چهارم", 4), ("پنجم", 5),
    ("اولی", 1), ("دومی", 2), ("سومی", 3),
    ("اولین", 1), ("دومین", 2), ("سومین", 3),
)
_AFFIRMATIVE_WORDS = ("بله", "باشه", "آره", "اره", "اوکی", "همون", "همان قبلی", "بله همان قبلی")
# Bare rejection words. «نه» alone rejects a pending confirmation; «نه تا»
# (nine) is a count fragment, never a rejection.
_NEGATIVE_WORDS = ("نه", "نخیر", "خیر")
# Correction conjunctions: «بله، ولی ...» carries a new scope/correction,
# never a bare confirmation.
_CORRECTION_CONJUNCTIONS = ("ولی", "اما", "ولیکن", "بلکه")


def _parse_ticket_ordinal(qn: str) -> int | None:
    """1-based ticket ordinal from a reply, or None.

    Accepts «تیکت اول/دوم», «مورد اول», «اولین/دومین تیکت», bare «اولی/دومی»
    and «همان اولی». Returns None for anything else (never raises).
    """
    from app.services import crm_vocabulary

    text = qn or ""
    has_ticket_noun = any(
        crm_vocabulary.contains_word(text, w)
        for w in ("تیکت", "کیس", "case", "مورد", "رکورد")
    )
    for word, index in _TICKET_ORDINAL_WORDS:
        if not crm_vocabulary.contains_word(text, word):
            continue
        if has_ticket_noun:
            return index
        # Bare ordinals («اولی») bind only as a pending reply; the caller
        # guarantees a compatible pending clarification exists.
        if word in ("اولی", "دومی", "سومی", "اولین", "دومین", "سومین"):
            return index
    return None


def _is_bare_affirmative(qn: str) -> bool:
    """True for a short confirmation with no other intent («بله، همان قبلی»).

    Never true when the message carries negation («نه، همون قبلی نه»),
    a count fragment («نه تا» is nine, not yes), a correction («بله، ولی
    ...») or its own entity («همون مشتری بتا» resolves Beta instead).
    """
    from app.services import crm_vocabulary

    text = " ".join((qn or "").split())
    if not text or len(text.split()) > 4:
        return False
    if _is_bare_negative(qn):
        return False
    if _parse_count_fragment(qn) is not None:
        return False
    if any(crm_vocabulary.contains_word(text, w) for w in _NEGATIVE_WORDS):
        return False
    if any(crm_vocabulary.contains_word(text, w) for w in _CORRECTION_CONJUNCTIONS):
        return False
    # Its own entity («همون مشتری بتا»): strip confirmation words first so
    # «بله، همان قبلی» still confirms while a real name vetoes.
    core_tokens = [
        t.strip("،,؟?!.") for t in text.split()
    ]
    core_tokens = [t for t in core_tokens if t not in (
        "بله", "باشه", "آره", "اره", "اوکی", "همون", "همان", "قبلی",
    )]
    if core_tokens and _fragment_entity_name(" ".join(core_tokens)):
        return False
    return any(
        crm_vocabulary.contains_word(text, w) or text == w
        for w in _AFFIRMATIVE_WORDS
    ) or text in ("بله", "باشه", "آره", "اره", "اوکی", "همون")


def _is_bare_negative(qn: str) -> bool:
    """True only for a whole-message rejection («نه», «نخیر», «خیر»).

    «نه تا» (nine) and longer negative sentences are not bare rejections;
    the former is a count fragment, the latter routes normally.
    """
    text = " ".join((qn or "").split()).strip("؟?!.،,")
    return text in _NEGATIVE_WORDS


def _has_effective_negation(qn: str) -> bool:
    """True when a message carries rejection that is not a bare count.

    Centralizes the decision so number parsing («نه تا» = nine) and
    dialogue control never conflate: a count fragment is numeric, anything
    else containing a whole-word negation token («نه، همون قبلی نه») is a
    rejection and can never confirm or replay an operation.
    """
    from app.services import crm_vocabulary as _vocab

    if _parse_count_fragment(qn) is not None:
        return False
    return any(_vocab.contains_word(qn or "", w) for w in _NEGATIVE_WORDS)


def _parse_count_fragment(qn: str) -> int | None:
    """Standalone retrieval-count fragment («۳ تا», «سه»), or None.

    Only whole-message forms qualify: digits (any script, normalized
    upstream) require an explicit «تا/تای» marker, while bare Persian
    cardinal words are unambiguous on their own. Bare digits alone, ordinals
    («اول»), ticket/customer nouns and aggregates («تعداد») never qualify,
    so IDs, ordinals and counts can never be confused here.
    """
    from app.services.incident_sql import _COUNT_WORDS

    text = " ".join((qn or "").split())
    if not text:
        return None
    match = re.fullmatch(
        r"(یک|دو|سه|سه|چهار|پنج|شش|هفت|هشت|نه|ده|-?\d+)\s*(تا|تای)?",
        text,
    )
    if not match:
        return None
    token, marker = match.group(1), match.group(2)
    # Dialogue control precedes number parsing: bare «نه» is rejection, not
    # the number nine. Only «نه تا/تای» (with the explicit count marker) may
    # represent nine; every other cardinal keeps its existing fragment use.
    if token == "نه" and not marker:
        return None
    if token.lstrip("-").isdigit():
        if not marker:
            return None
        try:
            return int(token)
        except ValueError:
            return None
    return _COUNT_WORDS.get(token)


# Domain/question/verb tokens that can never be (part of) an entity name in a
# short follow-up fragment. Used only by _fragment_entity_name below.
_FRAGMENT_NON_NAME_TOKENS = frozenset({
    "تیکت", "تیکتا", "کیس", "case", "incident", "رکورد", "مورد",
    "شرکت", "مشتری", "customer", "فرصت", "سرنخ", "لید", "قرارداد",
    "تماس", "مخاطب", "شخص", "contact",
    "مالک", "مسئول", "مسعول", "مسئوول", "owner",
    "وضعیت", "خلاصه", "تاریخ", "ثبت", "عنوان", "شرح",
    "چی", "چیه", "چیست", "چطور", "چطوره", "چنده", "چندتا", "چند",
    "چندتاست", "چیا", "کی", "کیه", "کیست", "کجا", "چرا", "چگونه",
    "بود", "هست", "است", "هستند", "باشه",
    "بگو", "بده", "نشان", "نشون", "ببین", "بنویس", "توضیح",
    "جواب", "پاسخ", "شد", "شده", "کرد", "کرده",
    "کامل", "جامع", "مفصل", "مفصّل", "جزئیات", "بیشتر", "تشریح", "تفصیل",
    "را", "رو", "و", "از", "با", "به", "در", "که",
    "برای", "براي", "درباره", "درمورد", "راجع",
    "این", "آن", "همین", "همون",
    "کن", "اش", "شان", "شان", "هاش", "های", "ها", "هاي", "هایی",
    "صورت", "صورتها", "صورت‌ها",
})
# Possessive/plural clitic glued to a noun («تیکتاش», «تماسشان»). Single
# left-to-right substitution with longest alternatives first, so «تیکتاش»
# becomes «تیکت» (dropped as domain vocabulary) and never «تیک». Single-letter
# clitics (م/ت/ش) strip only from tokens of length ≥ 4 so a short name is
# never eaten.
_FRAGMENT_CLITIC_RE = re.compile(
    r"(?:هایشان|هاشان|شان|شان|های|ها|هاي|هایی|اش|تان|مان|ات|ام|ش|م|ت)$",
    re.IGNORECASE,
)


def _fragment_entity_name(fragment: str) -> str | None:
    """Name-like remainder of a short fragment, or None.

    Guards slot-fill rewrites: a new fragment that independently names an
    entity («بتا کامل», «تماس‌های بتا؟») must route on its own terms instead
    of inheriting the previous turn's customer. Possessive referents
    («تیکتاش چنده», «جوابش چی بود») name nothing and never trigger.
    """
    from app.services.incident_sql import is_plausible_entity_name

    kept: list[str] = []
    for raw in re.split(r"[\s\u200c]+", fragment or ""):
        token = raw.strip("«»\"'()[]{}.,;:!؟?،؛–—-").lower()
        token = token.replace("ي", "ی").replace("ك", "ک")
        if not token or token in _FRAGMENT_NON_NAME_TOKENS:
            continue
        if token.isdigit():
            continue
        base = token
        stripped = _FRAGMENT_CLITIC_RE.sub("", token)
        # Single-letter clitics (م/ت/ش) apply only to longer tokens; a
        # multi-letter strip («اش», «شان») always applies.
        if stripped != token and (len(token) - len(stripped) > 1 or len(token) >= 4):
            base = stripped
        base = base.strip()
        if not base or len(base) < 2 or base in _FRAGMENT_NON_NAME_TOKENS:
            continue
        if base.isdigit():
            continue
        kept.append(base)
    remainder = " ".join(kept)
    if remainder and is_plausible_entity_name(remainder):
        return remainder
    return None


def _is_exact_entity_match(raw: str | None, resolved: str | None) -> bool:
    """True when a candidate equals its resolved name canonically.

    Exact matches auto-pick (existing behavior); only inexact matches with a
    disclosed alternative clarify as ambiguous.
    """
    from app.services.incident_sql import _normalize_for_match

    try:
        return bool(raw and resolved) and _normalize_for_match(raw) == _normalize_for_match(resolved)
    except Exception:  # noqa: BLE001
        return False


def _snapshot_context(ctx: dict | None) -> dict:
    """Detached copy of stored session context for guarded writers.

    The store getter returns the live object; writers must mutate this copy
    and commit it version-guarded, so a stale turn can never dirty shared
    state before its commit is rejected.
    """
    import copy

    base = _new_conversation_context()
    if isinstance(ctx, dict):
        for key, value in ctx.items():
            try:
                base[key] = copy.deepcopy(value)
            except Exception:  # noqa: BLE001 - store plainly on copy failure
                base[key] = value
    return base


def _pending_is_live(pending: dict | None, turn_version: int) -> bool:
    """A pending clarification is usable only within its turn TTL."""
    if not isinstance(pending, dict):
        return False
    try:
        age = int(turn_version) - int(pending.get("created_turn", 0))
    except (TypeError, ValueError):
        return False
    return 0 <= age <= SessionStore.PENDING_TTL_TURNS


def _semantic_continuation(question,pending,snapshot,turn_version):
    """Complete the existing server-bound request before model admission."""
    from app.sql_agent.semantic_request import norm,entities
    if (not pending or not _pending_is_live(pending,turn_version) or
            pending.get('catalog_version')!=snapshot.catalog_version or
            pending.get('semantic_version',snapshot.semantic_version)!=snapshot.semantic_version):return None
    reply=norm(question).strip(' ؟?');slot=pending.get('slot');name=pending.get('name','')
    if slot=='named_lookup':
        from app.core.text_normalization import normalize_text
        from app.sql_agent.local_role_read import norm_compact
        from app.sql_agent.pending_company import reply_name

        choices = pending.get('names', ())
        selected = reply_name(question, choices)
        if not selected or not any(norm_compact(selected) == norm_compact(label) for label in choices):
            return None
        original = pending['question']
        if name and original.count(name)==1:
            return original.replace(name, selected, 1)
        normalized = normalize_text(original)
        normalized_name = normalize_text(name)
        if normalized_name and normalized.count(normalized_name)==1:
            return normalized.replace(normalized_name, selected, 1)
        return None
    if slot=='last_reference':
        if any(w in reply for w in ('فهرست','لیست','همین','ردیف','آخری','اخری')):
            return pending['question'] + ' آخرین ردیف همین فهرست'
        if any(w in reply for w in ('جدید','تازه','جدیدترین','ثبت شده')):
            return 'جدیدترین ' + pending['question']
    if slot=='priority_confirmation' and reply in ('بله','آره','اره','بلی'):
        from app.services.conversation_flow import QUOTED
        parts=re.split(QUOTED,pending['question'])
        for i in range(0,len(parts),2):parts[i]=re.sub(r'(?<!\w)مهم(?!\w)','با اولویت بالا',parts[i])
        return ''.join(parts)
    if slot=='role' and reply in ('مالک','مشتری','مسئول','نام رکورد'):
        role='شرکت' if reply=='مشتری' else 'با نام' if reply=='نام رکورد' else reply
        return pending['question'].replace(name,role+' «'+name+'»',1) if name and pending['question'].count(name)==1 else None
    if slot=='dimension' and reply in ('statecode','statuscode','prioritycode','وضعیت کلی','دلیل وضعیت','جزئیات وضعیت'):
        dimension={'وضعیت کلی':'StateCode','دلیل وضعیت':'StatusCode','جزئیات وضعیت':'StatusCode'}.get(reply,reply)
        return re.sub(r'(به تفکیک|بر اساس|براساس)\s+وضعیت',r'\1 '+dimension,pending['question'])
    if slot=='status' and re.fullmatch(r'(?:statecode|statuscode)\s*=\s*\d+',reply):return pending['question']+'؛ '+reply
    if slot=='role_disambiguation':
        cands = list(pending.get('candidates', ()))
        ord_map = {'1':0, '۱':0, 'اول':0, 'اولی':0, '2':1, '۲':1, 'دوم':1, 'دومی':1, '3':2, '۳':2, 'سوم':2, 'سومی':2, '4':3, '۴':3, 'چهارم':3, 'چهارمی':3, '5':4, '۵':4, 'پنجم':4, 'پنجمی':4}
        m_ord = re.fullmatch(r'(?:گزینه|شماره|ردیف)?\s*(?:[«"]?([1-5۱-۵]|اول|اولی|دوم|دومی|سوم|سومی|چهارم|چهارمی|پنجم|پنجمی)[»"]?)(?:\s*(?:رو|را|رو میخوام|رو نشون بده|بده))?', reply)
        if m_ord and m_ord.group(1) in ord_map:
            idx = ord_map[m_ord.group(1)]
            if 0 <= idx < len(cands):
                c = cands[idx]
                return pending['question'].replace(name, f"{c['role']} «{c['name']}»", 1)
        from app.sql_agent.local_role_read import norm_compact
        r_compact = norm_compact(reply)
        if r_compact:
            exact = [c for c in cands if norm_compact(c.get('name')) == r_compact]
            if len(exact) == 1:
                c = exact[0]
                return pending['question'].replace(name, f"{c['role']} «{c['name']}»", 1)
            sub_c = [c for c in cands if r_compact in norm_compact(c.get('name')) or norm_compact(c.get('name')) in r_compact]
            if len(sub_c) == 1:
                c = sub_c[0]
                return pending['question'].replace(name, f"{c['role']} «{c['name']}»", 1)
        for c in cands:
            if c.get('name') and (c['name'] in question or question.strip() == c['name']):
                return pending['question'].replace(name, f"{c['role']} «{c['name']}»", 1)
        if reply in ('مالک', 'مسئول'):
            owner_c = [c for c in cands if c.get('role') in ('مالک', 'مسئول')]
            if len(owner_c) == 1:
                return pending['question'].replace(name, f"{owner_c[0]['role']} «{owner_c[0]['name']}»", 1)
            return pending['question'].replace(name, f"مالک «{name}»", 1)
        if reply in ('مشتری', 'شرکت'):
            cust_c = [c for c in cands if c.get('role') in ('مشتری', 'شرکت')]
            if len(cust_c) == 1:
                return pending['question'].replace(name, f"{cust_c[0]['role']} «{cust_c[0]['name']}»", 1)
            return pending['question'].replace(name, f"شرکت «{name}»", 1)
        if reply in ('بله', 'آره', 'بلی', 'اره') and len(cands) == 1:
            c = cands[0]
            return pending['question'].replace(name, f"{c['role']} «{c['name']}»", 1)
    if slot in ('owner_name', 'role_disambiguation') and question.strip() in pending.get('names',()):
        return pending['question'].replace(name,question.strip(),1) if name and pending['question'].count(name)==1 else None
    from app.services.current_message_intent import current_message_route
    from app.sql_agent.semantic_request import is_count_request
    if (slot in ('owner_correction','owner_name') and re.fullmatch(r'[\w\u200c]+(?:\s+[\w\u200c]+){1,3}',question.strip())
            and current_message_route(question)=='DATA' and not is_count_request(question)
            and not re.search(r'(?<!\w)(?:فهرست|لیست|مرتب|نشان|نمایش|لغو|موضوع)(?!\w)',reply)
            and not entities(question,snapshot)):
        return pending['question'].replace(name,question.strip(),1) if name and pending['question'].count(name)==1 else None
    return None


def _active_comparison(ctx: dict, turn_version: int) -> dict | None:
    """The live two-customer comparison, or None (absent/expired/malformed).

    Comparisons expire with the same turn TTL as pending clarifications so a
    stale comparison can never hijack a later ordinal reference.
    """
    comp = (ctx or {}).get("comparison")
    if not isinstance(comp, dict):
        return None
    if not ((comp.get("first") or {}).get("name") and (comp.get("second") or {}).get("name")):
        return None
    try:
        age = int(turn_version) - int(comp.get("created_turn", turn_version))
    except (TypeError, ValueError):
        return None
    if not 0 <= age <= SessionStore.PENDING_TTL_TURNS:
        return None
    return comp


def _table_status_meta(params: dict | None) -> dict:
    """Phase 3 status metadata for successful multi-status SQL results.

    Only safe plan values (canonical names + numeric codes), never raw user
    text or SQL parameters. Empty when no status filter applied.
    """
    params = params or {}
    codes = list(params.get("statuses") or [])
    if not codes:
        return {}
    canonicals = list(params.get("status_canonicals") or [])
    return {
        "requested_statuses": canonicals,
        "applied_statuses": canonicals,
        "status_codes": codes,
    }


def _new_conversation_context() -> dict:
    """Blank structured session context (see SessionStore)."""
    return {
        "customer": None,
        "recent_customers": [],
        "owner": None,
        "recent_owners": [],
        "last_record": None,
        "last_result_set": None,
        "comparison": None,
        # Domain namespacing (Phase 3): validated scope, sets and pending
        # retrievals are kept per domain so Incident IDs can never satisfy
        # Opportunity ordinals and Lead company text never becomes customer
        # scope. Historical domain state stays readable but inactive.
        "active_domain": None,
        "last_retrieval": None,
        "opp_last_set": None,
        "opp_last_retrieval": None,
        "opp_last_record": None,
        "lead_company": None,
        "lead_last_set": None,
        "lead_last_retrieval": None,
        "lead_last_record": None,
        # Canonical customer focus from the latest successful 360 profile
        # (AccountId + display label + turn version) and whether it
        # superseded a previously selected record.
        "account_focus": None,
        "record_superseded_by_focus": False,
    }


def _push_recent_customer(context: dict, name: str | None, limit: int = 5, customer_id: str | None = None, customer_type: int | None = None) -> None:
    """Record a successfully resolved customer (most-recent-first, distinct)."""
    name = (name or "").strip()
    if not name:
        return
    from app.services.incident_sql import normalize_canonical_guid
    if customer_id:
        customer_id = normalize_canonical_guid(customer_id)
    existing_cust = (context.get("customer") or {}) if isinstance(context.get("customer"), dict) else {}
    if not customer_id and existing_cust.get("name") == name and existing_cust.get("id"):
        customer_id = normalize_canonical_guid(existing_cust.get("id"))
    if customer_type is None and existing_cust.get("name") == name and "type" in existing_cust:
        customer_type = existing_cust.get("type")
    recent = [c for c in (context.get("recent_customers") or []) if (c.get("name") or "") != name]
    entry = {"name": name}
    if customer_id:
        entry["id"] = customer_id
    if customer_type is not None:
        entry["type"] = customer_type
    recent.insert(0, entry)
    context["recent_customers"] = recent[:limit]
    cust_obj = {"name": name}
    if customer_id:
        cust_obj["id"] = customer_id
    if customer_type is not None:
        cust_obj["type"] = customer_type
    context["customer"] = cust_obj


def _push_recent_owner(context: dict, name: str | None, limit: int = 5) -> None:
    """Record a successfully resolved owner (most-recent-first, distinct)."""
    name = (name or "").strip()
    if not name:
        return
    recent = [o for o in (context.get("recent_owners") or []) if (o.get("name") or "") != name]
    recent.insert(0, {"name": name})
    context["recent_owners"] = recent[:limit]
    context["owner"] = {"name": name}


def _session_owner_name(ctx: dict | None) -> str:
    """Current owner focus of the session (see _push_recent_owner)."""
    current = ((ctx or {}).get("owner") or {})
    return str(current.get("name") or "").strip()


# -- Implicit-scope inheritance helpers (Phase 3 §2.1) ----------------------
# All patterns are written as clean UTF-8 literals in this file; never patch
# them through an ASCII-only pipeline (that is what produced mojibake before).
# A bare «ش»/«شان» must follow a Persian/Arabic letter (so «شما» never
# matches) and must co-occur with a table subject (so «گزارش»/«نمایش» never
# inherit a customer). Multi-character clitics («هایش»، «هاش») are always
# attached suffixes and need no subject gate. Demonstratives («این»، «آن»)
# only count when they stand next to a customer/company noun phrase.
_POSSESSIVE_ATTACHED_RE = re.compile(
    r"(?:هایش|هاشان|هایشان|های(?=\s*ش)|هاش|آخرش|اخرش|آخرینش|اخرینش|شان(?=\s*(?:تیکت|کیس|درخواست|فرصت|سرنخ|مشتری|شرکت|کمپانی)))"
)
_POSSESSIVE_BARE_RE = re.compile(r"(?<=[ء-ي])ش(?:ان)?(?:[؟?!.…]|ِ|ً)*$")
_POSSESSIVE_DEMO_RE = re.compile(
    r"(?:همان|همین|این|آن|اون)\s*(?:مشتری|مشتریان|شرکت|کمپانی|حساب|سازمان|کلاینت)"
)
_ACTIVE_VERB_RE = re.compile(
    r"(?:^|[^\wء-ي])(?:زده(?:‌| )(?:است|اند)?|ثبت\s*کرده(?:‌| )(?:است|اند)?|باز\s*کرده(?:‌| )(?:است|اند)?|ایجاد\s*کرده(?:‌| )(?:است|اند)?|ارسال\s*کرده(?:‌| )(?:است|اند)?|داشته(?:‌| )(?:است|اند)?|داره|داشت|زده)(?:$|[^\wء-ي])"
)
_BARE_ORDINAL_WORDS = ("اول", "دوم", "سوم", "آخر", "دومی", "سومی")
_INCIDENT_SUBJECT_WORDS = ("تیکت", "کیس", "درخواست", "ticket", "case", "incident")


def _has_possessive_ref(question: str, has_subject: bool) -> bool:
    """True when ``question`` carries a possessive/demonstrative reference
    that should inherit the active session customer («تیکت هایش»، «آخرینش»،
    «این مشتری»). Clean UTF-8 patterns — no mojibake-tolerant hacks."""
    text = question or ""
    if _POSSESSIVE_ATTACHED_RE.search(text):
        return True
    if has_subject and _POSSESSIVE_BARE_RE.search(text):
        return True
    if has_subject and _ACTIVE_VERB_RE.search(text):
        return True
    return bool(_POSSESSIVE_DEMO_RE.search(text))


def _has_table_subject(question: str) -> bool:
    """True when the question names an opportunity/lead/incident subject.

    Incident subjects use substring matching («تیکتش»، «کیسش») because a
    word-boundary match cannot see a subject glued to a possessive clitic
    (Persian letters are not ``\\w`` in the ``re`` module)."""
    text = question or ""
    return (
        crm_vocabulary.is_table_subject(text, crm_vocabulary.OPPORTUNITY_SUBJECTS)
        or crm_vocabulary.is_table_subject(text, crm_vocabulary.LEAD_SUBJECTS)
        or any(s in text for s in _INCIDENT_SUBJECT_WORDS)
    )


def _apply_context_scope_inheritance(question: str, decision, ctx: dict | None) -> None:
    """Phase 3 §2.1: bind the session's active customer to a pronoun/ordinal
    follow-up («تعداد تیکت هایش چندتاست؟») and mark the params as inherited.

    ``is_inherited_context=True`` tells ``_coverage_guard`` that the customer
    filter derives from the session, not from the question text, so the guard
    must not demand the customer's name in the user's wording. The count ->
    customer route rewrite preserves the count intent so the handler can
    answer with a count, not a list.
    """
    from app.services.question_router import QuestionRoute

    # Truly organizational ranking/comparative routes must never be collapsed to a single customer
    if decision.route in (
        QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL,
        QuestionRoute.INCIDENT_TOP_OWNERS_SQL,
        QuestionRoute.INCIDENT_TOP_OWNERS_YEAR_SQL,
        QuestionRoute.GLOBAL_SQL_ANALYTICS,
        QuestionRoute.COMPANY_LIST_SQL,
        QuestionRoute.INCIDENT_DISTINCT_CUSTOMER_SQL,
        QuestionRoute.INCIDENT_OWNER_COMPARE_SQL,
        QuestionRoute.CUSTOMER_COMPARE_SQL,
        QuestionRoute.COMPANY_COMPARE_SQL,
        QuestionRoute.TASK_SQL,
    ):
        return

    _raw_cust = (ctx or {}).get("customer")
    active_customer = _raw_cust.get("name") if isinstance(_raw_cust, dict) else _raw_cust
    active_domain = (ctx or {}).get("active_domain")
    if active_domain in ("opportunity", "lead", "task"):
        return
    if decision.params and decision.params.get("name"):
        return
    if re.search(r"^(?:فقط\s+)?(?:باز(?:ها)?|بسته(?:ها)?)$", question.strip("؟?،,!. ")):
        if not decision.params:
            decision.params = {}
        if not active_customer:
            decision.params["name"] = ""
            decision.params["is_inherited_context"] = True
            decision.params["required_customer_scope"] = True
            decision.route = QuestionRoute.INCIDENT_CUSTOMER_SQL
            return
        decision.params["name"] = active_customer
        _act_id = _session_customer_id(ctx)
        _act_type = _session_customer_type(ctx)
        if _act_id:
            decision.params["customer_id"] = _act_id
        if _act_type is not None:
            decision.params["customer_type"] = _act_type
        decision.params["is_inherited_context"] = True
        decision.params["required_customer_scope"] = True
        decision.route = QuestionRoute.INCIDENT_CUSTOMER_SQL
        return
    has_subject = _has_table_subject(question)
    bare_ordinal = (
        not has_subject
        and any(w in question for w in _BARE_ORDINAL_WORDS)
    )
    if not (_has_possessive_ref(question, has_subject) or bare_ordinal):
        return
    if not decision.params:
        decision.params = {}
    if not active_customer:
        decision.params["name"] = ""
        decision.params["is_inherited_context"] = True
        decision.params["required_customer_scope"] = True
        decision.route = QuestionRoute.INCIDENT_CUSTOMER_SQL
        return
    decision.params["name"] = active_customer
    _act_id = _session_customer_id(ctx)
    _act_type = _session_customer_type(ctx)
    if _act_id:
        decision.params["customer_id"] = _act_id
    if _act_type is not None:
        decision.params["customer_type"] = _act_type
    decision.params["is_inherited_context"] = True
    if decision.route in (
        QuestionRoute.INCIDENT_COUNT_SQL,
        QuestionRoute.INCIDENT_DATE_COUNT_SQL,
        QuestionRoute.INCIDENT_YEAR_COUNT_SQL,
    ):
        decision.params["inherited_count_intent"] = True
        decision.route = QuestionRoute.INCIDENT_CUSTOMER_SQL
    elif decision.route is QuestionRoute.INCIDENT_DATE_LIST_SQL:
        decision.route = QuestionRoute.INCIDENT_CUSTOMER_SQL
    elif decision.route in (
        QuestionRoute.INCIDENT_LATEST_SQL,
        QuestionRoute.INCIDENT_N_LATEST_SQL,
    ):
        decision.route = QuestionRoute.INCIDENT_LATEST_ENTITY_SQL
        decision.params["kind"] = "customer"





def _format_capabilities_answer(*, local_sql_only: bool = False) -> str:
    return (
        "من دستیار پایلوت Dynamics Assistant (نسخهٔ فقط‌خواندنی) برای فروش و پشتیبانی هستم.\n\n"
        "**دامنهٔ پاسخ‌گویی مجاز من:**\n"
        "۱. **تیکت‌های پشتیبانی (Incident):**\n"
        "   • شمارش و فهرست تیکت‌های باز، بسته یا کل، به تفکیک زمان (امروز، این هفته، این ماه، امسال).\n"
        "   • استعلام تیکت‌های یک مشتری خاص، تیکت‌های تحت مالکیت کارشناس، یا بر اساس اولویت.\n"
        "   • جستجوی موضوعی پارامتریک در عنوان تیکت‌ها (مانند تیکت‌های لایسنس یا خدمات).\n"
        "   • مشاهده جزئیات تیکت، بررسی یادداشت‌ها، و سوژه‌های پرتکرار تیکت‌ها.\n"
        "۲. **فرصت‌های فروش (Opportunity):**\n"
        "   • شمارش و فهرست فرصت‌های باز یا بسته، فیلتر بازه زمانی ثبت.\n"
        "   • بزرگ‌ترین یا کوچک‌ترین فرصت‌های باز بر اساس مبلغ تخمینی (EstimatedValue) و مالک آن‌ها.\n"
        "   • جمع مبالغ فرصت‌ها برای یک مالک یا مشتری مشخص.\n"
        "۳. **سرنخ‌های تجاری (Lead):**\n"
        "   • شمارش سرنخ‌های باز و جدیدترین سرنخ‌ها.\n"
        "   • شناسایی سرنخ‌های بدون پیگیری (فاقد فعالیت و یادداشت).\n"
        "۴. **مشتریان حقوقی (Account):**\n"
        "   • استعلام شماره تلفن ثبت‌شده و مشخصات رسمی شرکت‌ها در دامنهٔ مجاز.\n\n"
        "**محدودیت‌ها و خطوط قرمز:**\n"
        "• سامانه ۱۰۰٪ فقط‌خواندنی است؛ ثبت، ویرایش، بستن تیکت یا تغییر داده در CRM انجام نمی‌شود.\n"
        "• دسترسی به فاکتورهای تاییدنشده، قراردادها، پیام‌های صوتی و داده‌های خارج از کاتالوگ فعال غیرمجاز است.\n"
        "• تمام کوئری‌ها پیش از اجرا اعتبارسنجی شده و نتایج بدون خروج ردیف‌های خام CRM تحلیل می‌شوند."
    )


def _is_capability_question(question: str, decision: Any = None) -> bool:
    if decision and getattr(decision, "reason", "") == "capability question":
        return True
    from app.services.question_router import _CAPABILITY_RE, _norm
    return bool(_CAPABILITY_RE.search(_norm(question)))


def _snapshot_scope_compatible(set_scope: str | None, current_scope: str | None) -> bool:
    """Ordinal snapshot scope check: bind only in a compatible context.

    Either side empty/unknown means the scope cannot be judged, so binding
    is allowed (preserves legacy and scope-free flows). Both sides known
    but different means the snapshot belongs to another customer scope:
    the caller must clarify, never guess.
    """
    a = (set_scope or "").strip()
    b = (current_scope or "").strip()
    if not a or not b:
        return True
    if a == b:
        return True
    try:
        return _normalize_for_match(a) == _normalize_for_match(b)
    except Exception:  # noqa: BLE001 - fail closed on normalization errors
        return False


def _session_customer_name(ctx: dict | None) -> str:
    """Current customer focus of the session (see _push_recent_customer)."""
    current = ((ctx or {}).get("customer") or {})
    return str(current.get("name") or "").strip()


def _session_customer_id(ctx: dict | None) -> str | None:
    """Current customer ID focus of the session (see _push_recent_customer)."""
    current = ((ctx or {}).get("customer") or {})
    cid = current.get("id")
    if not cid:
        return None
    from app.services.incident_sql import normalize_canonical_guid
    return normalize_canonical_guid(cid)


def _session_customer_type(ctx: dict | None) -> int | None:
    """Current customer type focus of the session (see _push_recent_customer)."""
    current = ((ctx or {}).get("customer") or {})
    ctype = current.get("type")
    return int(ctype) if ctype is not None else None


def _record_to_context_row(row: dict | None) -> dict | None:
    """Project an incident SQL row onto the minimal cached record shape.

    Select aliases differ per tool (``status`` vs ``status_code``), so both
    spellings are accepted here; downstream code uses the canonical keys.
    The fallback is None-aware (never truthiness-based): a present-but-None
    ``status_code`` falls back to ``status``, while a valid code ``0`` is
    preserved instead of being discarded as falsy.
    """
    if not isinstance(row, dict):
        return None
    status_code = row.get("status_code")
    if status_code is None:
        status_code = row.get("status")
    state_code = row.get("state_code")
    if state_code is None:
        state_code = row.get("state")
    return {
        "ticket": row.get("ticket"),
        "title": row.get("title"),
        "description": row.get("description"),
        "created": row.get("created"),
        "owner": row.get("owner"),
        "customer": row.get("customer"),
        "status_code": status_code,
        "status_label": row.get("status_label"),
        "state_code": state_code,
    }


def _expected_answer_type(question: str) -> str:
    """Coarse expected answer type for the result-kind compatibility guard."""
    from app.services.question_router import _norm

    q = _norm(question or "")
    if any(t in q for t in ("جدول", "جداول", "فیلد", "ساختار داده", "ستون")):
        return "schema"
    if any(t in q for t in ("تفاوت", "مقایسه", "فرق", "اختلاف")):
        return "comparison"
    if any(t in q for t in ("چند", "تعداد", "میانگین", "مجموع", "آمار")):
        return "count"
    if any(t in q for t in ("لیست", "نمایش", "آخرین", "اخرین", "جدیدترین")):
        return "record_list"
    if any(t in q for t in ("وضعیت", "ثبت", "مالک", "مسئول", "مسعول", "خلاصه", "تاریخ", "کیست", "کیه", "کجاست")):
        return "field"
    return "general"


def _check_result_kind(question: str, route_value: str, result) -> "ChatResult | None":
    """Result-kind compatibility guard (§11): reject mismatched answers.

    Returns a targeted clarification when a data-seeking question received a
    schema explanation, or a comparison-seeking question received a single
    profile. Returns ``None`` when the result is compatible. Never executes
    SQL and never touches session state; the caller restores the template.
    """
    if result is None or getattr(result, "kind", "") == "clarification":
        return None
    expected = _expected_answer_type(question)
    actual_kind = str(getattr(result, "kind", "") or "")
    meta = getattr(result, "meta", None) or {}
    route = str(meta.get("route") or route_value or "")
    if expected in ("field", "record_list", "record") and (
        actual_kind == "definition" or route in ("DEFINITION", "SCHEMA_OVERVIEW")
    ):
        return ChatResult(
            answer=(
                "به نظر می‌رسد درباره یک تیکت خاص پرسیده‌اید، اما پاسخی درباره "
                "ساختار جدول آماده شد که به سؤال شما مربوط نیست. لطفاً شماره "
                "تیکت یا نام مشتری را مشخص کنید."
            ),
            kind="clarification", sources=[], table={"columns": [], "rows": []},
            meta={"query_executed": False, "reason": "result_kind_mismatch", "route": route},
            session_id=getattr(result, "session_id", ""),
        )
    if expected == "comparison" and route in ("COMPANY_360",) and actual_kind != "clarification":
        second = meta.get("compared_with")
        if not second:
            return ChatResult(
                answer=(
                    "برای مقایسه به دو مشتری نیاز است. لطفاً هر دو مشتری را "
                    "مشخص کنید؛ مثلاً «تفاوت وضعیت نیرو فراب با ساتین چیست؟»."
                ),
                kind="clarification", sources=[], table={"columns": [], "rows": []},
                meta={"query_executed": False, "reason": "result_kind_mismatch", "route": route},
                session_id=getattr(result, "session_id", ""),
            )
    return None


def _coverage_guard(
    *,
    question: str,
    route: str,
    name_param=None,
    statuses=None,
    status_canonicals=None,
    effective_range=None,
    session_id: str = "",
    is_inherited_context: bool = False,
):
    """Filter-coverage gate for the deterministic count/list handlers (P2.2).

    Bidirectional: returns CLARIFY when the question carries a condition
    value the planned SQL does not apply (dropped filter), when the plan
    applies a value with no question-side basis (unexplained addition), or
    when applied status codes disagree with the canonical intent (no silent
    superset broadening). Otherwise ``None`` (proceed). NEVER executes a
    simplified version of the question.
    """
    from app.services.filter_coverage import (
        conditions_from_query_plan,
        extra_conditions,
        extract_question_conditions,
        missing_conditions,
        status_codes_match_canonicals,
    )

    try:
        extracted = extract_question_conditions(question, route=route)
        if is_inherited_context and not extracted.entity:
            name_param = None
        applied = conditions_from_query_plan(
            route=route,
            name_param=name_param,
            statuses=statuses,
            status_canonicals=status_canonicals,
            effective_range=effective_range,
        )
        missing = missing_conditions(extracted, applied)
        extra = extra_conditions(applied, extracted,
                                 check_status=bool(status_canonicals))
        codes_ok = status_codes_match_canonicals(route, statuses, status_canonicals)
        if not missing and not extra and codes_ok:
            return None
    except Exception as exc:
        logger.warning("Internal filter coverage exception for route %s: %s", route, exc)
        return ChatResult(
            answer="امکان ارزیابی شروط درخواست در حال حاضر وجود ندارد. لطفاً سؤال را به شکل ساده‌تر مطرح کنید.",
            kind="clarification",
            sources=[],
            table={"columns": [], "rows": []},
            session_id=session_id,
            meta={
                "reason": "filter_coverage_error",
                "query_executed": False,
                "route": route,
            },
        )
    # Actionable but deterministic (no LLM): name the unsupported dimension
    # without leaking internals. Keeps the historical «شرطی» wording the
    # golden suite pins, and executes zero SQL (caller returns immediately).
    detail = ""
    if "status" in missing:
        detail = " امکان اعمال یکی از وضعیت‌های درخواستی وجود ندارد؛ لطفاً وضعیت را جداگانه یا با یکی از وضعیت‌های پشتیبانی‌شده مطرح کنید."
    elif "entity" in extra:
        detail = " محدوده‌ای (مشتری) در اجرا لحاظ شده که در سؤال شما نیست؛ لطفاً مشتری را صراحتاً مشخص کنید."
    elif "status" in extra or not codes_ok:
        detail = " فیلتر وضعیتی اعمال می‌شود که درخواست نکرده‌اید؛ لطفاً وضعیت را صراحتاً مشخص کنید."
    return ChatResult(
        answer="سؤال شما شرطی دارد که در این مسیر اجرا نمی‌شود." + detail + " لطفاً سؤال را ساده‌تر بپرسید یا دقیق‌تر مشخص کنید.",
        kind="clarification",
        sources=[],
        session_id=session_id,
        meta={
            "reason": "filter_coverage",
            "missing_conditions": {dim: sorted(values) for dim, values in missing.items()},
            "extra_conditions": {dim: sorted(values) for dim, values in extra.items()},
            "query_executed": False,
            "route": route,
        },
    )


def _validated_ticket_answer(text: str, valid_tickets) -> str:
    """Drop hallucinated CAS-… references that are not backed by evidence.

    Any ``CAS-…`` token not present in ``valid_tickets`` is removed; if its digit
    block matches a real ticket it is replaced with that real ticket (otherwise
    removed outright). Real references are preserved verbatim.
    """
    if not text:
        return text
    valid = {str(t).strip().upper() for t in (valid_tickets or []) if t and str(t).strip()}
    if not valid:
        # Empty evidence must not permit invented references: unverifiable
        # CAS-looking tokens are removed instead of passed through.
        cleaned = _CAS_TOKEN_RE.sub("", text)
        cleaned = re.sub(r"(?<=\s)[؟?\)\]]+(?=\s|$)", "", cleaned)
        cleaned = re.sub(r"\s{2,}", " ", cleaned)
        return cleaned.strip()

    def _replace(match):
        candidate = match.group(0).upper()
        if candidate in valid:
            return candidate
        digits = "".join(ch for ch in candidate if ch.isdigit())
        for real in valid:
            if digits and digits in real:
                return real
        return ""

    cleaned = _CAS_TOKEN_RE.sub(_replace, text)
    cleaned = re.sub(r"(?<=\s)[؟?\)\]]+(?=\s|$)", "", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip()


def _guess_model_name(provider: ModelProvider) -> str:
    # Provider instances carrying a resolved model expose it directly.
    model = getattr(provider, "model", None) or getattr(provider, "_model", None)
    if model:
        return model
    settings = getattr(provider, "_settings", None)
    if settings is None:
        return ""
    if provider.name == "openai":
        return getattr(settings, "openai_model", "")
    if provider.name == "local":
        return getattr(settings, "ollama_model", "")
    return getattr(settings, "openai_model", getattr(settings, "ollama_model", ""))


@dataclass
class ChatResult:
    answer: str
    kind: str          # rag | analytics
    sources: list[dict]
    table: dict | None = None
    meta: dict | None = None
    retrieved_count: int = 0
    scores: list[float] = None
    used_threshold: bool = False
    usage: dict | None = None
    provider: str = ""
    model: str = ""
    session_id: str = ""
    status: str = "done"
    stream: bool = False
    chunks: list[str] = field(default_factory=list)
    progress: str = ""
    elapsed_ms: int = 0

    def __post_init__(self) -> None:
        """Mask credentials in EVERY outgoing layer (security choke point).

        Layer 1 (``answer``) was already masked by the individual formatters,
        but layers 2/3 (``table.rows`` and ``sources``) were masked by only one
        route, so a ticket-lookup row shipped ``password: ...`` verbatim to the
        UI while the prose above it was masked.

        Doing it here — on the single object every route must return — makes the
        guarantee structural: a new route cannot forget to mask, because it
        cannot return a result without passing through this constructor.
        """
        self.answer = mask_secrets(self.answer) if self.answer else self.answer
        # Walk the complete structures, not only ``sources[*].text`` or flat
        # row cells: future/nested evidence payloads must inherit the guarantee.
        if isinstance(self.table, dict):
            self.table = mask_meta(self.table)
        if self.sources:
            self.sources = mask_meta(self.sources)
        if isinstance(self.meta, dict):
            self.meta = mask_meta(self.meta)


class SessionStore:
    """In-memory per-session state (single-process deployment only).

    Deployment model: ``run_production.py`` runs ONE uvicorn worker without
    reload, so this in-process store is the single source of truth. It is
    NOT safe across workers/replicas. Execution policy is OPTIMISTIC with
    version-guarded commits, not turn serialization: only version assignment
    (``begin_turn``) holds the per-session lock; SQL/LLM work runs
    concurrently and every interpretation-affecting write (structured
    context, templates, date filters) commits only when the originating
    turn version still matches, so stale completions are rejected instead
    of overwriting newer state. History appends are append-only (ordering
    only, never overwrites).
    """

    # Pending clarifications / failed-topic markers expire after this many
    # accepted turns. Turn-counting (not wall-clock) keeps expiry fully
    # deterministic and testable without sleeps.
    PENDING_TTL_TURNS = 4

    def __init__(self) -> None:
        import threading

        self._threading = threading
        self._sessions: dict[str, list[dict[str, str]]] = {}
        self._date_filters: dict[str, tuple[int, str]] = {}
        self._templates: dict[str, tuple[int, dict]] = {}
        # Structured conversation context (Route A follow-ups, ordinals,
        # comparisons). Written only through version-guarded commit_context
        # after successful validated turns.
        self._contexts: dict[str, dict] = {}
        self._locks: dict[str, threading.RLock] = {}
        self._versions: dict[str, int] = {}
        self._state_seqs: dict[str, int] = {}
        self._owners: dict[str, tuple[str, str]] = {}
        self._meta_lock = threading.RLock()

    def bind_session(self, session_id: str, org_id: str = "default_org", user_id: str = "default_user") -> None:
        """Bind session to a specific organization and user principal."""
        with self._meta_lock:
            self._owners[session_id] = (str(org_id or "default_org"), str(user_id or "default_user"))

    def get_owner(self, session_id: str) -> tuple[str, str] | None:
        with self._meta_lock:
            return self._owners.get(session_id)

    def check_ownership(self, session_id: str, org_id: str, user_id: str) -> bool:
        """Verify that session belongs to the given principal."""
        with self._meta_lock:
            owner = self._owners.get(session_id)
            if owner is None:
                return False
            return owner == (str(org_id or "default_org"), str(user_id or "default_user"))

    def get(self, session_id: str) -> list[dict[str, str]]:
        return self._sessions.setdefault(session_id, [])

    def append(self, session_id: str, role: str, content: str, *, meta=None) -> None:
        with self._lock_for(session_id):
            message = {"role": role, "content": content}
            if meta is not None:
                message['meta'] = dict(meta)
            self.get(session_id).append(message)

    def append_exchange(self, session_id: str, question: str, answer: str, *, meta=None) -> int:
        """Use the existing append path; publish the pair or preserve history.

        The session RLock also protects ordinary append calls, so rolling back
        this pair cannot remove another request's messages.
        """
        with self._lock_for(session_id):
            messages = self.get(session_id)
            before = len(messages)
            try:
                self.append(session_id, 'user', question)
                self.append(session_id, 'assistant', answer, meta=meta)
            except Exception:
                del messages[before:]
                raise
            return before

    def last(self, session_id: str, limit: int = 8) -> list[dict[str, str]]:
        return self.get(session_id)[-limit:]

    def date_filter(self, session_id: str, value: str | None = None) -> str:
        if value is not None:
            self._date_filters[session_id] = (self.current_version(session_id), value)
        stored = self._date_filters.get(session_id)
        return stored[1] if stored is not None else "all"

    def set_date_filter_guarded(
        self, session_id: str, value: str, expected_version: int,
    ) -> bool:
        """Version-guarded date-filter write; False leaves newer state intact."""
        with self._lock_for(session_id):
            if int(self._versions.get(session_id, 0)) != int(expected_version):
                return False
            self._date_filters[session_id] = (int(expected_version), value)
            return True

    def set_template(self, session_id: str, template: dict) -> None:
        self._templates[session_id] = (self.current_version(session_id), template)

    def set_template_guarded(
        self, session_id: str, template: dict, expected_version: int,
    ) -> bool:
        """Version-guarded template write; False leaves newer state intact."""
        with self._lock_for(session_id):
            if int(self._versions.get(session_id, 0)) != int(expected_version):
                return False
            self._templates[session_id] = (int(expected_version), template)
            return True

    def get_template(self, session_id: str) -> dict | None:
        stored = self._templates.get(session_id)
        if stored is None:
            return None
        if isinstance(stored, tuple):
            return stored[1]
        return stored

    def clear_template(self, session_id: str) -> None:
        """Drop the slot-fill template (result-kind guard rollback)."""
        self._templates.pop(session_id, None)

    def clear_template_guarded(self, session_id: str, expected_version: int) -> bool:
        """Version-guarded template clear; False leaves newer state intact."""
        with self._lock_for(session_id):
            if int(self._versions.get(session_id, 0)) != int(expected_version):
                return False
            current = self._templates.get(session_id)
            if isinstance(current, tuple) and int(current[0]) != int(expected_version):
                return False
            self._templates.pop(session_id, None)
            return True

    def get_conversation_context(self, session_id: str) -> dict | None:
        return self._contexts.get(session_id)

    def preview_owner_turn(self, question, session_id):
        from app.services.conversation_flow import plan_turn
        import copy
        with self._lock_for(session_id):
            return plan_turn(question,copy.deepcopy(self._contexts.get(session_id) or {}),
                copy.deepcopy(self.get(session_id)),session_id,self.current_version(session_id)+1)

    def commit_owner_turn(self, result, plan, expected_version, requested_provider, requested_model):
        """One namespace in the existing context, guarded by accepted turn order."""
        import copy
        meta=result.meta or {};sid=result.session_id
        with self._lock_for(sid):
            if self.current_version(sid)!=expected_version:return 'rejected_stale'
            ctx=copy.deepcopy(self._contexts.get(sid) or {})
            state=ctx.get('dialogue_v1') or {};status=meta.get('status','error')
            if plan.interpreted and plan.explicit_topic_change and status in ('done','clarify','unsupported'):
                for key in ('sql','current_record','row_reference','last_list','subject'):state.pop(key,None)
                p=plan.interpreted
                if p['name']:state['subject']=dict(name=p['name'],role=p['role'],entity=p['entity'])
            if (plan.reason=='number_kind_ambiguous' and plan.target_entity
                    and plan.target_entity!=(state.get('row_reference') or {}).get('entity')):
                for key in ('sql','current_record','row_reference','last_list'):state.pop(key,None)
            source=meta.get('source_type','system')
            previous_sql=state.get('sql') or {}
            info=getattr(result,'_dialogue_sql',None)
            sql_ref=None
            if status=='done' and meta.get('query_executed') is True and info:
                state['sql']={**info,'source_request_id':meta.get('request_id'),'interpreted':getattr(plan, 'interpreted', None)}
                sql_ref=meta.get('request_id')
            elif status in ('done','clarify') and plan.sql and not plan.explicit_topic_change:
                sql_ref=previous_sql.get('source_request_id')
            state.update(version=1,last_turn=dict(turn=expected_version,status=status,source=source,
                route=meta.get('route'),request_id=meta.get('request_id'),sql_ref=sql_ref,
                requested_provider=requested_provider,requested_model=requested_model,
                provider=result.provider,model=result.model))
            if isinstance(meta.get('name_options'),list):state['recent_choices']=list(meta['name_options'])[:20]
            reference=getattr(result,'_row_reference',None)
            fingerprints=getattr(result,'_record_fingerprints',None)
            if fingerprints:
                state['record_guard']=dict(created=time.time(),digests=list(dict.fromkeys([
                    *fingerprints,*((state.get('record_guard') or {}).get('digests') or [])]))[:512])
            # Only a successful replacement data result replaces references.
            # Public conversation, errors and tool/model changes keep them.
            if status=='done' and reference is not None:
                state['row_reference']=reference;state['last_list']=reference
                state.pop('current_record',None)
                if (getattr(result,'_selected_unique_record',False) is True
                        and len(reference.get('row_ids',()))==1):
                    state['current_record']=dict(result_id=reference['result_id'],index=0)
            elif status=='done' and meta.get('answer_type')=='detail' and meta.get('result_id')==(state.get('row_reference') or {}).get('result_id'):
                state['row_reference']={**state['row_reference'],'turn':expected_version}
                state['last_list']=state['row_reference']
                state['current_record']=dict(result_id=meta['result_id'],index=getattr(plan, 'row_index', 0))
            elif status=='done' and meta.get('answer_type')=='single_record':
                rows = (result.table or {}).get('rows') or []
                if len(rows)==1:
                    rid_val = meta.get('result_id') or 'single_record'
                    state['current_record']=dict(result_id=rid_val,index=0)
            elif status=='done' and meta.get('query_executed') and meta.get('answer_type')=='list':
                state.pop('row_reference',None);state.pop('last_list',None);state.pop('current_record',None)
            state['public_refs']=[]
            index=getattr(result,'_history_pair_index',None)
            if source=='general_chat' and status in ('done','incomplete') and type(index) is int:
                from app.services.conversation_flow import MAX_PUBLIC_PAIRS
                state['public_refs']=[*plan.window.references,dict(index=index,turn=expected_version,
                    request_id=meta.get('request_id'))][-MAX_PUBLIC_PAIRS:]
                state['public_topics']=list(plan.public_topics)
            state['updated_at']=time.time()
            if status=='done':state['last_success_ref']=meta.get('request_id')
            ctx['dialogue_v1']=state
            return 'committed' if self.commit_context(sid,ctx,expected_version) else 'rejected_stale'

    def _lock_for(self, session_id: str):
        """The per-session serialization lock (shared identity, RLock)."""
        with self._meta_lock:
            lock = self._locks.get(session_id)
            if lock is None:
                lock = self._threading.RLock()
                self._locks[session_id] = lock
            return lock

    def begin_turn(self, session_id: str) -> int:
        """Accept one serialized turn; returns its version (turn counter).

        Callers hold no lock across SQL/LLM work; the returned version is
        presented back at commit time so stale completions are rejected.
        """
        with self._lock_for(session_id):
            version = int(self._versions.get(session_id, 0)) + 1
            self._versions[session_id] = version
            return version

    def current_version(self, session_id: str) -> int:
        return int(self._versions.get(session_id, 0))

    def commit_context(self, session_id: str, context: dict, expected_version: int) -> bool:
        """Version-guarded structured-context write.

        Returns True (committed) only when ``expected_version`` still matches
        the session's current version; a stale turn gets False
        (rejected_stale) and the newer state is left untouched. Guards the
        validated context, pending clarification, failed-topic marker and
        active comparison alike, since all live inside this one dict.
        """
        with self._lock_for(session_id):
            if int(self._versions.get(session_id, 0)) != int(expected_version):
                return False
            self._contexts[session_id] = context
            self._state_seqs[session_id] = int(self._state_seqs.get(session_id, 0)) + 1
            return True

    def state_seq(self, session_id: str) -> int:
        """Monotonic structured-state counter (bumps only on commit)."""
        return int(self._state_seqs.get(session_id, 0))


class ChatService:
    def __init__(
        self,
        file_service: FileService,
        repository: FileRepository,
        router: HybridRouter,
        rag_pipeline_factory,
        analytics_factory,
    ) -> None:
        self._file_service = file_service
        self._repo = repository
        self._router = router
        self._rag_pipeline_factory = rag_pipeline_factory
        self._analytics_factory = analytics_factory
        self._settings = get_settings()
        self._sessions = SessionStore()
        self._sql_service = None
        self._sql_analytics_service = None
        self._incident_sql_service = None
        self._sql_agent_service = None

    @property
    def session_store(self) -> SessionStore:
        return self._sessions

    def _sql_analytics(self):
        """Lazy, memoized Global SQL Analytics service (database-wide questions)."""
        if self._sql_analytics_service is None:
            from app.services.sql_analytics import SqlAnalyticsService
            self._sql_analytics_service = SqlAnalyticsService(self._settings, self._router)
        return self._sql_analytics_service

    def _incident_sql(self):
        """Lazy deterministic Incident SQL tools for exact/count/latest asks."""
        if self._incident_sql_service is None:
            from app.services.incident_sql import IncidentSqlService

            self._incident_sql_service = IncidentSqlService(self._settings)
        return self._incident_sql_service

    def _sql_agent(self):
        """Lazy SQL-Agent used by the router's final fallback route."""
        if self._sql_agent_service is None:
            from app.sql_agent.agent import SqlAgent

            self._sql_agent_service = SqlAgent(self._settings, self._router)
        return self._sql_agent_service

    # ------------------------------------------------ SQL knowledge helpers
    def _sql_rag(self):
        """Lazy, memoized SQL-table RAG service (indexes into the ``sql_rag``
        collection). Constructing it never fails eagerly; connectivity is probed
        inside retrieval so a down SQL server degrades to normal chat."""
        if self._sql_service is None:
            from app.services.table_rag_service import TableRagService
            self._sql_service = TableRagService(self._settings)
        return self._sql_service

    def _resolve_range(
        self,
        question: str,
        date_filter: str | None,
        session_id: str,
        turn_version: int | None = None,
        time_filter: Any = None,
    ):
        preset = date_filter
        custom_start = None
        custom_end = None
        if time_filter is not None:
            if hasattr(time_filter, "preset") and time_filter.preset:
                preset = time_filter.preset
            elif isinstance(time_filter, dict) and time_filter.get("preset"):
                preset = time_filter["preset"]

            if hasattr(time_filter, "start") and time_filter.start:
                custom_start = time_filter.start
            elif isinstance(time_filter, dict) and time_filter.get("start"):
                custom_start = time_filter["start"]

            if hasattr(time_filter, "end") and time_filter.end:
                custom_end = time_filter.end
            elif isinstance(time_filter, dict) and time_filter.get("end"):
                custom_end = time_filter["end"]

        if preset is not None and turn_version is not None:
            # Guarded persist: a stale turn must not overwrite a newer UI
            # selection. The read below always uses the current value.
            self._sessions.set_date_filter_guarded(session_id, preset, turn_version)
        elif preset is not None:
            self._sessions.date_filter(session_id, preset)
        active = self._sessions.date_filter(session_id)
        return timefilter.resolve_effective_range(question, active, custom_start=custom_start, custom_end=custom_end)

    @staticmethod
    def _rag_dates(effective_range) -> tuple[str | None, str | None]:
        if not effective_range.start or not effective_range.end:
            return None, None
        return effective_range.start_iso, (effective_range.end - timedelta(days=1)).isoformat()

    @staticmethod
    def _range_result(answer: str, effective_range, *, empty: bool = False, entity: str = "incident") -> str:
        if empty:
            if entity == "opportunity":
                answer = "در این بازه فرصتی ثبت نشده"
            elif entity == "lead":
                answer = "در این بازه سرنخی ثبت نشده"
            else:
                answer = "در این بازه تیکتی ثبت نشده"
        display = effective_range.display()
        return f"{answer}\n{display}" if display else answer

    @staticmethod
    def _direct_result_is_empty(result: ChatResult) -> bool:
        """Detect a genuine empty SQL result without treating missing tables as empty."""
        if result.table is None:
            return False
        rows = result.table.get("rows") or []
        if not rows:
            return True
        return any(
            key in row and int(row.get(key) or 0) == 0
            for row in rows
            for key in ("total_count", "customer_count")
        )

    def _retrieve_sql(self, question: str, start_date: str | None, end_date: str | None, top_k: int = 4, request_id: str = "") -> list[dict]:
        """Retrieve relevant SQL chunks (time-filtered) for the question.

        Returns display-ready source dicts, or ``[]`` when SQL is unreachable,
        not indexed, or nothing is relevant. Never raises.
        """
        started = time.perf_counter()
        try:
            logger.info("[STREAM] sql_started request_id=%s", request_id or "-")
            svc = self._sql_rag()
            ping = svc._sql().ping_cached()
            if ping.get("status") != "ok":
                return []
            err, records = svc.retrieve_records(
                question,
                table=None,
                top_k=top_k,
                start_date=start_date,
                end_date=end_date,
            )
            if err or not records:
                return []
            threshold = self._settings.rag_sql_relevance_threshold
            keep = [r for r in records if r.distance is None or r.distance <= threshold]
            result = [
                {
                    "text": mask_secrets(r.text),
                    "score": r.distance,
                    "distance": r.distance,
                    "record_id": r.metadata.get("record_id"),
                    "database": r.metadata.get("database") or "",
                    "table": r.metadata.get("table") or "",
                    "date": r.metadata.get("date"),
                    "type": "sql",
                    "metadata": mask_meta(dict(r.metadata or {})),
                }
                for r in keep
            ]
            logger.info("[STREAM] sql_completed request_id=%s elapsed_ms=%d records=%d", request_id or "-", int((time.perf_counter() - started) * 1000), len(result))
            return result
        except Exception as exc:  # noqa: BLE001
            logger.debug("[CHAT] SQL retrieval skipped: %s", exc)
            logger.info("[STREAM] sql_completed request_id=%s elapsed_ms=%d records=0 status=skipped", request_id or "-", int((time.perf_counter() - started) * 1000))
            return []

    def _max_tokens_for_question(self, question: str, requested: int | None = None) -> int:
        """Token budget for a question.

        Budget reflects the *intended* length:
          - explicit user override wins;
          - "complete/detailed" (and analysis) -> generous cloud budget so a
            comprehensive answer can actually be produced;
          - plain / "summary" asks -> short cloud budget.
        Local models receive the budget verbatim as num_predict (no floor).
        """
        if requested:
            return requested
        st = style_for(question)
        if st == "detail" or st == "heavy":
            return self._settings.complex_task_max_tokens
        return self._settings.default_max_tokens

    def _session_history(self, session_id: str) -> list[dict[str, str]]:
        return self._sessions.last(session_id, 8)

    @staticmethod
    def _normalize_client_history(history: list[dict[str, str]] | None, limit: int) -> list[dict[str, str]]:
        """Sanitize client-provided history (oldest first) and cap its length.

        Only user/assistant turns with non-empty text survive, so a malformed
        payload cannot poison the prompt. An empty result lets the caller fall
        back to the in-memory session store (single-question behaviour intact).
        """
        if not history:
            return []
        clean = [
            {"role": str(m.get("role") or "").strip(), "content": str(m.get("content") or "").strip()}
            for m in history
            if isinstance(m, dict)
        ]
        clean = [m for m in clean if m["role"] in {"user", "assistant"} and m["content"]]
        return clean[-limit:]

    def _message_budget(self, session_id: str) -> list[dict[str, str]]:
        history = self._session_history(session_id)
        return history[-4:]

    def _trim_history(self, history: list[dict[str, str]], limit: int = 8) -> list[dict[str, str]]:
        return history[-limit:]

    # -- Organisation-level identity preamble (Phase 3 §1) --
    _SYSTEM_IDENTITY = (
        "شما دستیار تخصصی پاسخ به سؤالات کاری با زبان طبیعی "
        "در Microsoft Dynamics 365 CRM سازمان لوناتک هستید.\n"
        "قواعد بنیادین:\n"
        "۱. این محصول یک چت‌بات عمومی، دستیار سرگرمی "
        "یا ابزار فهم خودکار هر دیتابیس نیست.\n"
        "۲. به سؤالات خارج از حوزهٔ کاری (مانند لطیفه، آب‌وهوا، شعر، متفرقه) "
        "مطلقاً پاسخ ندهید و فقط بگویید: "
        "\"من دستیار تخصصی CRM لوناتک هستم و تنها می‌توانم به سؤالات "
        "مرتبط با داده‌ها و فرآیندهای داینامیکس ۳۶۵ پاسخ دهم.\"\n"
        "۳. دسترسی شما به داده‌ها فقط از طریق داده‌های مستند ارسالی "
        "در کانتکست است. از هرگونه حدس، اضافه کردن فرضیات و توهم بپرهیزید. "
        "لحن شما رسمی، اداری و موجز است."
    )

    def _general_system_prompt(self, question: str, is_local: bool) -> str:
        # Length-aware: "خلاصه" -> short, "کامل/جامع/با جزئیات" -> full,
        # cloud default -> short & direct, local default -> natural (never
        # pushed to truncate).
        return (self._SYSTEM_IDENTITY + "\nبه احوال‌پرسی، کوتاه و طبیعی به فارسی پاسخ بده. "
                "بدون شاهد، ادعای اتصال موفق یا مشاهدهٔ داده‌های CRM نکن.\n\n" + system_prompt(question, is_local))

    def _file_system_prompt(self, question: str) -> str:
        return "دقیق و مستند به فایل پاسخ بده. " + system_prompt(question, is_local=False)

    def _is_descriptive_question(self, question: str) -> bool:
        q = question.strip().lower()
        return any(token in q for token in ["این فایل راجع به چیست", "این فایل درباره چیست", "این دیتاست چیست", "چه اطلاعاتی در این فایل وجود دارد", "خلاصه فایل چیست", "موضوع فایل چیست", "این فایل چیست"])

    def _is_general_followup(self, question: str, history: list[dict[str, str]]) -> bool:
        # If the question references previous context, keep conversation memory active.
        return any(word in question for word in ["حالا", "بعد", "آن", "همان", "او", "ایشان", "سیب", "چند", "کدام"]) and len(history) > 0

    @staticmethod
    def _cancel_requested(cancel_event) -> bool:
        try:
            return bool(cancel_event is not None and cancel_event.is_set())
        except Exception:  # noqa: BLE001 - foreign event objects must not break staging
            return False

    def _cancelled_result(self, session_id: str, request_id: str) -> ChatResult:
        logger.info("[CHAT] cancel_requested request_id=%s stage=ask outcome=cancelled",
                    request_id or "-")
        return ChatResult(
            answer="", kind="cancelled", sources=[], session_id=session_id,
            meta={"query_executed": False, "status": "cancelled",
                  "code": "provider_cancelled", "request_id": request_id or ""},
        )

    def _free_cloud_answer(self,question,session_id,request_id,principal,model,cancel_event,
                           file_ids=None,all_files=False,image_b64=None):
        if getattr(principal, 'auth_source', '') == 'local_owner_session':
            from app.sql_agent.trace import register_owner_request, set_owner_interactive
            register_owner_request(request_id)
            set_owner_interactive(True)
        from app.providers.base import ModelServiceError
        from app.services.cloud_chat import answer
        if file_ids or all_files or image_b64:
            raise ModelServiceError('CLOUD_CONTEXT_FORBIDDEN','چت آزاد ابری فقط پیام جاری را می‌پذیرد؛ فایل، تصویر و CRM ارسال نمی‌شوند.',400)
        started=time.perf_counter()
        response=answer(self._settings,principal,question,model,request_id,cancel_event)
        return ChatResult(answer=response.content,kind='general',sources=[],session_id=session_id,
            provider=response.provider,model=response.model,usage=response.usage,
            elapsed_ms=int((time.perf_counter()-started)*1000),
            meta={'route':'FREE_CLOUD_CHAT','status':'done','query_executed':False,
                  'context_scope':'current_message_only','history_sent':False})

    def ask(
        self,
        question: str,
        file_ids: list[str] | None = None,
        all_files: bool = False,
        max_tokens: int | None = None,
        session_id: str | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        image_b64: str | None = None,
        request_id: str = "",
        date_filter: str | None = None,
        history: list[dict[str, str]] | None = None,
        cancel_event=None,
        principal=None,
        time_filter=None,
        connection_profile=None,
        owner_turn_plan=None,
        candidate_id=None,
    ) -> ChatResult:
        import time
        from app.services.progress import stage_label
        rid = request_id or ""
        logger.info("[CHAT] service.ask started request_id=%s", rid or "-")

        started = time.perf_counter()
        from app.services.session_ids import resolve_service_session_id

        # Exactly-once identity: the HTTP layer validates/generates first, so
        # a provided value is reused verbatim here. ``None`` (direct caller)
        # mints one fresh id. The shared "default" session no longer exists.
        session_id = resolve_service_session_id(session_id)
        if provider_mode == 'gemini' and getattr(principal,'sql_grant',None) is None:
            return self._free_cloud_answer(question,session_id,rid,principal,model_override,cancel_event,
                                           file_ids,all_files,image_b64)
        # Accept one serialized turn: the version versions every structured
        # state write below, so stale concurrent completions are rejected.
        turn_version = self._sessions.begin_turn(session_id)
        # Server-side SessionStore is authoritative; client-provided history is ignored to prevent spoofing:
        history = self._trim_history(self._session_history(session_id))
        if getattr(principal, "sql_grant", None) is not None:
            return self._personal_sql_answer(question, session_id, rid, principal, history,
                                             provider_mode, model_override, cancel_event, date_filter, time_filter,
                                             max_tokens=max_tokens, turn_version=turn_version,
                                             connection_profile=connection_profile,owner_turn_plan=owner_turn_plan,candidate_id=candidate_id)
        # Pending-clarification / failed-topic pre-route hook: ordinal
        # choices, confirmations and explicit overrides consume control state
        # before classification; anything else routes normally.
        _pending_result = self._maybe_continue_pending(
            question, session_id, turn_version, request_id or "")
        if _pending_result is not None and _pending_result != "release":
            _pending_result.progress = stage_label("done")
            _pending_result.elapsed_ms = int((time.perf_counter() - started) * 1000)
            return _pending_result
        max_tokens = self._max_tokens_for_question(question, max_tokens)
        has_image = bool(image_b64)
        selected_ids = file_ids or []
        if all_files:
            selected_ids = [record.id for record in self._repo.list()]
        selected_ids = list(dict.fromkeys(selected_ids))
        effective_range = self._resolve_range(question, date_filter, session_id, turn_version, time_filter=time_filter)
        start_date, end_date = self._rag_dates(effective_range)
        logger.info("[CHAT] time filter resolved start=%s end_exclusive=%s label=%s", effective_range.start_iso or "-", effective_range.end_iso or "-", effective_range.label or "-")
        if effective_range.needs_clarification:
            return ChatResult(answer="بازه را مشخص کنید", kind="clarification", sources=[], session_id=session_id)
        result: ChatResult
        # Bug B: a GENERAL question (greeting / capability / joke / small talk)
        # must never retrieve incident chunks, so the router decision is taken
        # once here and used to gate retrieval further down as well.
        is_chat_only = _is_simple_chat(question)
        if not has_image and not is_chat_only:
            from app.services.question_router import QuestionRoute, get_question_router

            _ctx_active = self._sessions.get_conversation_context(session_id) or {}
            _active_dom = _ctx_active.get("active_domain")

            is_task_intent = (
                any(w in question for w in ("تسک", "تسک‌ها", "تسکها", "وظیفه", "وظایف", "فعالیت", "فعالیت‌ها", "task", "tasks"))
                or (_active_dom == "task" and not any(w in question for w in ("تیکت", "اینسیدنت", "فرصت", "سرنخ")))
            )

            # Task / Activity domain handling (Directive: Dedicated vertical slice)
            if is_task_intent:
                _task_res = self._answer_task(
                    question=question,
                    session_id=session_id,
                    request_id=rid,
                    turn_version=turn_version,
                    provider_mode=provider_mode,
                    model_override=model_override,
                    principal=principal,
                    effective_range=effective_range,
                    time_filter=time_filter,
                )
                if _task_res is not None:
                    _task_res.progress = stage_label("done")
                    _task_res.elapsed_ms = int((time.perf_counter() - started) * 1000)
                    return _task_res

            route = get_question_router().classify(question, history=history).route

            # Compatible scope change («برای X چطور؟») after a table/360
            # answer reuses the previous operation/count/filters/ordering
            # with only the scope replaced. Validated inside the helper
            # (rebuilt text must re-classify to the template's own route).
            if route is QuestionRoute.COMPANY_360:
                _compat_rebuilt = compatible_scope_rebuild(
                    self._sessions.get_template(session_id), question)
                if _compat_rebuilt:
                    question = _compat_rebuilt
                    route = get_question_router().classify(question, history=history).route
                    effective_range = self._resolve_range(question, date_filter, session_id, turn_version, time_filter=time_filter)
                    start_date, end_date = self._rag_dates(effective_range)
                    logger.info("[CHAT] compatible rebuilt_len=%d route=%s", len(question), route.value)
            # Slot-filling: a short fragment («دیروز چی», «نیرو فراب چطور؟») after
            # a data answer reuses the previous template instead of falling to
            # SQL_AGENT / CLARIFY. The rebuilt question is re-classified normally.
            if (
                route in (QuestionRoute.SQL_AGENT, QuestionRoute.CLARIFY)
                and get_question_router().is_slot_fragment(question)
            ):
                rebuilt = fill_slots(self._sessions.get_template(session_id), question)
                if rebuilt:
                    question = rebuilt
                    route = get_question_router().classify(question, history=history).route
                    effective_range = self._resolve_range(question, date_filter, session_id, turn_version, time_filter=time_filter)
                    start_date, end_date = self._rag_dates(effective_range)
                    logger.info("[CHAT] slot-fill rebuilt_len=%d route=%s", len(question), route.value)
                else:
                    # A true fragment without prior context is not a fresh SQL
                    # question. Ask for a complete question instead of letting
                    # sql_agent invent an intent/count.
                    return ChatResult(
                        answer="لطفاً سؤال را کامل‌تر مطرح کنید.",
                        kind="clarification", sources=[], session_id=session_id,
                        meta={"query_executed": False, "reason": "orphan_slot_fragment"},
                    )
            # Table-aware ellipsis: an opportunity/lead follow-up keeps the
            # previous company. Unlike the branch above, a missing template is
            # harmless here, so the fresh-session whole-system answer stands.
            # Phase 2.5 (context-safe coverage): the CURRENT turn's explicit
            # filters are validated BEFORE any inherited context can discard
            # one of them, and an explicit «در کل» never inherits a customer.
            decision = get_question_router().classify(question, history=history)

            _ctx = self._sessions.get_conversation_context(session_id) or {}
            _apply_context_scope_inheritance(question, decision, _ctx)

            route = decision.route

            if route in (
                QuestionRoute.OPPORTUNITY_COUNT_SQL, QuestionRoute.OPPORTUNITY_LIST_SQL,
                QuestionRoute.LEAD_COUNT_SQL, QuestionRoute.LEAD_LIST_SQL,
            ):
                _orig_decision = decision
                _orig_params = _orig_decision.params or {}
                if not _orig_params.get("unknown_status") and _orig_params.get("kind") != "domain_compound_ordinal":
                    _pre = _coverage_guard(
                        question=question, route=_orig_decision.route.value,
                        name_param=_orig_params.get("name"),
                        statuses=_orig_params.get("statuses"),
                        status_canonicals=_orig_params.get("status_canonicals"),
                        effective_range=effective_range, session_id=session_id,
                        is_inherited_context=_orig_params.get("is_inherited_context", False)
                    )
                    if _pre is not None:
                        _pre.progress = stage_label("done")
                        _pre.elapsed_ms = int((time.perf_counter() - started) * 1000)
                        return _pre
                if _has_global_scope(question):
                    logger.info("[CHAT] table slot-fill skipped (explicit global scope)")
                else:
                    rebuilt = fill_slots(self._sessions.get_template(session_id), question)
                    if rebuilt:
                        question = rebuilt
                        decision = get_question_router().classify(question, history=history)
                        route = decision.route
                        effective_range = self._resolve_range(question, date_filter, session_id, turn_version)
                        start_date, end_date = self._rag_dates(effective_range)
                        logger.info("[CHAT] table slot-fill rebuilt_len=%d route=%s", len(question), route.value)
            # Table routes (opportunity/lead) commit their template ONLY after a
            # successful deterministic execution (see below): a clarification,
            # unknown/unsupported status, coverage failure, or SQL exception
            # must never create or overwrite the session's valid context.
            # Incident follow-ups, N-latest lists and customer comparisons
            # follow the same rule: their raw questions carry pronouns, so a
            # committed template would poison later slot-fills.
            # All other routes keep the historical pre-execution commit.
            # Snapshot for the result-kind guard: a mismatched answer must not
            # mutate session state, so the pre-execution template is restored.
            _template_snapshot = self._sessions.get_template(session_id)
            if route not in (QuestionRoute.GENERAL, QuestionRoute.CLARIFY) and route not in (
                QuestionRoute.OPPORTUNITY_COUNT_SQL, QuestionRoute.OPPORTUNITY_LIST_SQL,
                QuestionRoute.LEAD_COUNT_SQL, QuestionRoute.LEAD_LIST_SQL,
                QuestionRoute.INCIDENT_FOLLOWUP_SQL, QuestionRoute.INCIDENT_N_LATEST_SQL,
                QuestionRoute.CUSTOMER_COMPARE_SQL,
            ):
                self._sessions.set_template_guarded(
                    session_id, {"route": route.value, "raw_question": question}, turn_version)
            direct_result = None
            # Count-to-list continuation: «تعداد تیکت‌های امروز» -> count ->
            # «نمایش بده» becomes a bounded matching list with preserved
            # domain/scope/date boundaries/status. Never recomputes “today”
            # across midnight: the stored interval is reused verbatim.
            if _is_count_to_list_fragment(question):
                _cont = self._continue_count_to_list(session_id, turn_version, rid, decision)
                if _cont is not None:
                    return _cont
                # If there is no continuable count/context in session, clarify without retrieval or SQL Agent
                return ChatResult(
                    answer="فهرست چه موردی را می‌خواهید؟ لطفاً موضوع یا نام مشتری را مشخص کنید؛ مثلاً «تیکت‌های شرکت ساتین» یا «فرصت‌های باز».",
                    kind="clarification",
                    sources=[],
                    session_id=session_id,
                    meta={"query_executed": False, "reason": "empty_context_list_ask"},
                )

            # Check for domain-sticky status refinement (e.g. «فقط بازها» after opportunity/lead turns)
            _ctx_active = self._sessions.get_conversation_context(session_id) or {}
            _active_dom = _ctx_active.get("active_domain")
            if _active_dom in ("opportunity", "lead") and route is QuestionRoute.CLARIFY and any(w in question for w in ("فقط", "لیست", "نمایش", "نشان", "همه", "تعداد", "چند")):
                from app.services import crm_vocabulary
                if _active_dom == "opportunity":
                    _res_statuses = crm_vocabulary.resolve_statuses(
                        question,
                        crm_vocabulary.OPPORTUNITY_STATUS_ALIASES.items(),
                        crm_vocabulary.OPPORTUNITY_PRECEDENCE,
                    )
                    if _res_statuses:
                        _opp_plan = crm_vocabulary.build_opportunity_status_plan(_res_statuses)
                        if _opp_plan.status_codes:
                            _cust = _session_customer_name(_ctx_active)
                            _cust_id = _session_customer_id(_ctx_active)
                            _cust_type = _session_customer_type(_ctx_active)
                            decision = self._SimpleDecision({
                                "name": _cust,
                                "customer_id": _cust_id,
                                "customer_type": _cust_type,
                                "statuses": list(_opp_plan.status_codes),
                                "status_canonicals": list(_opp_plan.canonical_statuses),
                                "is_inherited_context": bool(_cust),
                                "required_customer_scope": bool(_cust),
                            })
                            decision.route = QuestionRoute.OPPORTUNITY_LIST_SQL
                            route = QuestionRoute.OPPORTUNITY_LIST_SQL
                elif _active_dom == "lead":
                    _res_statuses = crm_vocabulary.resolve_statuses(
                        question,
                        crm_vocabulary.LEAD_STATUS_ALIASES.items(),
                        crm_vocabulary.LEAD_PRECEDENCE,
                    )
                    if _res_statuses:
                        _lead_plan = crm_vocabulary.build_lead_status_plan(_res_statuses)
                        if _lead_plan.status_codes:
                            _cust = _session_customer_name(_ctx_active)
                            decision = self._SimpleDecision({
                                "name": _cust,
                                "statuses": list(_lead_plan.status_codes),
                                "status_canonicals": list(_lead_plan.canonical_statuses),
                                "is_inherited_context": bool(_cust),
                                "required_customer_scope": bool(_cust),
                            })
                            decision.route = QuestionRoute.LEAD_LIST_SQL
                            route = QuestionRoute.LEAD_LIST_SQL

            if route is QuestionRoute.CLARIFY:
                return ChatResult(
                    answer="متوجه منظورتان نشدم. لطفاً سؤال را واضح‌تر و کامل‌تر مطرح کنید.",
                    kind="clarification", sources=[], session_id=session_id,
                    meta={"query_executed": False, "reason": "unrecognized_input"},
                )
            if route is QuestionRoute.GENERAL:
                _is_explain = any(w in question for w in ("توضیح بده", "توضیحش بده", "بیشتر بگو", "شرح بده", "خلاصش کن", "خلاصه کن"))
                if _is_explain:
                    _fp_dec = self._SimpleDecision({"intent": "summary", "scope": "bare", "ordinal": None})
                    _fp_res = self._answer_incident_followup(question, _fp_dec, session_id, rid, turn_version)
                    if _fp_res is not None and _fp_res.kind != "clarification":
                        return _fp_res

                if _is_capability_question(question, decision):
                    ans = _format_capabilities_answer()
                    self._sessions.append(session_id, "user", question)
                    self._sessions.append(session_id, "assistant", ans)
                    return ChatResult(
                        answer=ans,
                        kind="general",
                        sources=[],
                        meta={
                            "source_type": "capability",
                            "query_executed": False,
                            "category": "capabilities",
                            "request_id": rid,
                        },
                        session_id=session_id,
                        provider="system",
                        model="catalog",
                    )

                ans = "من یک دستیار تخصصی CRM هستم. این سوال در دامنه اطلاعات من قرار ندارد."
                self._sessions.append(session_id, "user", question)
                self._sessions.append(session_id, "assistant", ans)
                return ChatResult(
                    answer=ans,
                    kind="general",
                    sources=[],
                    meta={"source_type": "general", "query_executed": False, "request_id": rid},
                    session_id=session_id,
                    provider="system",
                    model="rule-based",
                )
            elif route is QuestionRoute.SQL_AGENT:
                if self._cancel_requested(cancel_event):
                    return self._cancelled_result(session_id, rid)
                snapshot, guard_result = self._sql_agent_sources(session_id, rid)
                if guard_result is None:
                    guard_result = self._guard_sql_agent_dispatch(question, session_id, rid, snapshot=snapshot)
                if guard_result is not None:
                    return guard_result
                direct_result = self._maybe_answer_sql_agent(
                    question, history, session_id, max_tokens=max_tokens,
                    provider_mode=provider_mode, model_override=model_override,
                    request_id=rid, effective_range=effective_range,
                    cancel_event=cancel_event, snapshot=snapshot,
                )
                if self._cancel_requested(cancel_event):
                    return self._cancelled_result(session_id, rid)
            else:
                # Preserves handlers for every deterministic Incident route,
                # INCIDENT_TEXT_SQL, GLOBAL_SQL_ANALYTICS and HYBRID. Routes
                # intentionally handled by the later RAG flow (e.g. ENTITY)
                # return None here and continue safely below.
                direct_result = self._maybe_answer_incident_sql(
                    question, history, session_id, max_tokens=max_tokens,
                    provider_mode=provider_mode, model_override=model_override,
                    request_id=rid, effective_range=effective_range,
                    turn_version=turn_version,
                    decision=decision,
                )
            if direct_result is not None:
                # Record-bound follow-ups answer from a selected record or
                # displayed ordinal: dates inside the question (e.g. copied
                # row evidence) are never range filters, and their empty
                # table payload must never read as an empty result.
                if effective_range.start and route not in (
                        QuestionRoute.INCIDENT_TICKET_SQL,
                        QuestionRoute.INCIDENT_FOLLOWUP_SQL,
                ) and (direct_result.meta or {}).get("source_type") != "sql_agent" and route is not QuestionRoute.SQL_AGENT and not direct_result.answer.endswith(effective_range.display()):
                    direct_result.answer = self._range_result(
                        direct_result.answer,
                        effective_range,
                        empty=self._direct_result_is_empty(direct_result),
                    )
                _kind_mismatch = _check_result_kind(
                    question, route.value if route else "", direct_result)
                if _kind_mismatch is not None:
                    if _template_snapshot is not None:
                        self._sessions.set_template_guarded(
                            session_id, _template_snapshot, turn_version)
                    else:
                        self._sessions.clear_template_guarded(session_id, turn_version)
                    _kind_mismatch.progress = stage_label("done")
                    _kind_mismatch.elapsed_ms = int((time.perf_counter() - started) * 1000)
                    return _kind_mismatch
                direct_result.progress = stage_label("done")
                direct_result.elapsed_ms = int((time.perf_counter() - started) * 1000)
                if _committable_table_result(route, direct_result):
                    self._sessions.set_template_guarded(
                        session_id, {"route": route.value, "raw_question": question}, turn_version)
                _mutation = self._commit_conversation_context(session_id, direct_result, turn_version)
                self._update_control_state(
                    session_id, question, route.value if route else "", direct_result, turn_version)
                try:
                    direct_result.meta = {**(direct_result.meta or {}),
                                          "session_version": int(turn_version),
                                          "context_mutation": _mutation}
                except Exception:  # noqa: BLE001 - meta stamping is best-effort
                    pass
                return direct_result
        # Non-stream cancellation gate: after the SQL-agent stage, no new
        # RAG retrieval or provider work starts once cancelled.
        if self._cancel_requested(cancel_event):
            return self._cancelled_result(session_id, rid)
        if not selected_ids or has_image:
            if not has_image:
                # No-file semantic questions keep their established SQL RAG or
                # general-chat path after deterministic SQL routes above.
                # ``is_chat_only`` also covers the router's GENERAL verdict, so
                # small talk cannot pull incident chunks into the prompt (Bug B).
                sql_sources = [] if is_chat_only else self._retrieve_sql(question, start_date, end_date, top_k=self._settings.rag_sql_top_k)
                if sql_sources:
                    result = self._answer_sql(
                        question, sql_sources, history, session_id,
                        max_tokens=max_tokens, provider_mode=provider_mode,
                        model_override=model_override,
                    )
                else:
                    result = self._answer_general(
                        question, history, session_id,
                        max_tokens=max_tokens, provider_mode=provider_mode,
                        model_override=model_override, image_b64=None,
                        file_count=len(selected_ids),
                    )
            else:
                # Image is answered by a vision-capable model, optionally
                # alongside the selected document context.
                result = self._answer_general(
                    question, history, session_id,
                    max_tokens=max_tokens, provider_mode=provider_mode,
                    model_override=model_override, image_b64=image_b64,
                    file_count=len(selected_ids),
                )
        else:
            records = []
            for file_id in selected_ids:
                record = self._repo.get(file_id)
                if not record:
                    raise ValueError("یکی از فایل‌های انتخاب‌شده یافت نشد.")
                if not is_ready(record.status):
                    raise ValueError(f"فایل «{record.filename}» آماده نیست (وضعیت: {record.status}).")
                records.append(record)

            # Relevance gate (no extra LLM call): a general question must NOT
            # pull file chunks into the prompt. That would waste input tokens.
            from app.services.relevance import is_file_relevant

            if not is_file_relevant(question, file_count=len(records)):
                result = self._answer_general(
                    question, history, session_id,
                    max_tokens=max_tokens, provider_mode=provider_mode,
                    model_override=model_override, image_b64=None,
                    file_count=len(records),
                )
                result.progress = stage_label("done")
                result.elapsed_ms = int((time.perf_counter() - started) * 1000)
                return result

            try:
                text_records = [record for record in records if record.kind == "text"]
                tabular_records = [record for record in records if record.kind == "tabular"]
                if text_records and not tabular_records:
                    result = self._answer_text(text_records, question, history, session_id, max_tokens=max_tokens, provider_mode=provider_mode, model_override=model_override, start_date=start_date, end_date=end_date)
                elif tabular_records and not text_records and len(tabular_records) == 1:
                    result = self._answer_tabular(tabular_records[0].id, tabular_records[0].filename, question, history, session_id, max_tokens=max_tokens, provider_mode=provider_mode, model_override=model_override)
                elif tabular_records and not text_records:
                    result = self._answer_multi_tabular(tabular_records, question, history, session_id, max_tokens=max_tokens, provider_mode=provider_mode, model_override=model_override)
                else:
                    result = self._answer_mixed(text_records, tabular_records, question, history, session_id, max_tokens=max_tokens, provider_mode=provider_mode, model_override=model_override)
            except ValueError:
                raise
            except Exception as exc:
                provider_name = getattr(self._router, "_settings", None)
                provider_name = getattr(provider_name, "default_provider", "ناشناسان")
                raise ValueError(
                    f"خطا در صدا زدن به سرویس هوش مصنوعی (provider: {provider_name}). "
                    f"تنظیمات DEFAULT_PROVIDER و کلید/آدرس API مربوطه را بررسی کنید. جزئیات: {exc}"
                ) from exc
        result.progress = stage_label("done")
        result.elapsed_ms = int((time.perf_counter() - started) * 1000)
        return result

    def _answer_task(
        self,
        question: str,
        session_id: str,
        request_id: str = "",
        turn_version: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        principal=None,
        force_fail_model: bool = False,
        effective_range=None,
        time_filter=None,
    ) -> ChatResult:
        """Execute bounded CRM task query plan (Directive 3 & 4 & 5 & 6)."""
        from app.services.crm_task_service import CrmTaskService
        from app.services.structured_interpreter import (
            StructuredQuestionInterpreter,
            ModelInterpretationError,
        )

        # 0. Check conflicting time filter (textual vs UI intersection empty)
        if effective_range is not None and getattr(effective_range, "empty", False):
            return ChatResult(
                answer="شرط زمانی متن با فیلتر انتخابی تناقض دارد و اشتراک آن‌ها تهی است.",
                kind="clarification",
                sources=[],
                table={"columns": [], "rows": []},
                meta={
                    "source_type": "crm_task",
                    "query_executed": False,
                    "reason": "conflicting_time_filters",
                    "error_code": "conflicting_time_filters",
                    "request_id": request_id,
                },
                session_id=session_id,
            )

        ctx = self._sessions.get_conversation_context(session_id) or {}
        interpreter = StructuredQuestionInterpreter()

        try:
            plan = interpreter.interpret(
                question,
                session_context=ctx,
                provider_mode=provider_mode,
                model_override=model_override,
                force_fail_model=force_fail_model,
            )
        except ModelInterpretationError as exc:
            logger.warning("[TASK] Model interpretation failed: %s", exc)
            return ChatResult(
                answer="خطا در ارتباط با مدل هوش مصنوعی یا تفسیر ساختاریافته پرسش. لطفاً مجدداً تلاش کنید.",
                kind="error",
                sources=[],
                table={"columns": [], "rows": []},
                meta={
                    "source_type": "crm_task",
                    "query_executed": False,
                    "reason": "model_interpretation_error",
                    "error_detail": str(exc),
                    "request_id": request_id,
                },
                session_id=session_id,
            )

        task_service = CrmTaskService()

        # Resolve principal from session owner if missing
        effective_principal = principal
        if effective_principal is None:
            owner = self._sessions.get_owner(session_id)
            if owner:
                from app.core.auth import Principal
                effective_principal = Principal(user_id=owner[1], organization_id=owner[0], auth_source="session_owner")

        # 1. Handle ordinal follow-up
        if plan.operation == "ordinal":
            try:
                ord_idx = int(plan.reference or "1")
            except (ValueError, TypeError):
                ord_idx = 1
            last_recs = ctx.get("last_records") or []
            task = task_service.get_task_by_ordinal(ord_idx, last_recs, principal=effective_principal)
            if not task:
                return ChatResult(
                    answer=f"مورد شماره {ord_idx} در نتایج قبلی یافت نشد یا دسترسی به آن مجاز نیست.",
                    kind="clarification",
                    sources=[],
                    table={"columns": [], "rows": []},
                    meta={"source_type": "crm_task", "query_executed": False, "reason": "ordinal_not_found", "request_id": request_id},
                    session_id=session_id,
                )
            answer_text = task_service.format_task_detail_answer(task, ordinal_num=ord_idx)
            table_data = {"columns": list(task.keys()), "rows": [task]}
            meta_data = {
                "source_type": "crm_task",
                "query_executed": True,
                "operation": "ordinal",
                "ordinal": ord_idx,
                "activity_id": task.get("activity_id"),
                "customer": task.get("regarding_name"),
                "mapping_id": task_service.mapping_id,
                "mapping_version": task_service.mapping_version,
                "catalog_version": task_service.catalog_version,
                "request_id": request_id,
            }
            if turn_version is not None:
                self._sessions.commit_context(session_id, {
                    **ctx,
                    "active_domain": "task",
                    "customer": task.get("regarding_name"),
                    "last_record": task,
                    "last_plan": plan.to_dict(),
                }, turn_version)
            return ChatResult(
                answer=answer_text,
                kind="crm_task",
                sources=[{"table": "ActivityPointerBase", "record_id": task.get("activity_id"), "type": "crm_task"}],
                table=table_data,
                meta=meta_data,
                session_id=session_id,
            )

        # 2. Handle details follow-up (Directive: Step 4 in vertical chain)
        if plan.operation == "details":
            task = ctx.get("last_record")
            if not task and ctx.get("last_records") and len(ctx["last_records"]) == 1:
                task = ctx["last_records"][0]
            if not task:
                return ChatResult(
                    answer="تسک مشخصی برای نمایش جزئیات انتخاب نشده است. لطفاً ابتدا یک تسک را از فهرست انتخاب کنید.",
                    kind="clarification",
                    sources=[],
                    table={"columns": [], "rows": []},
                    meta={"source_type": "crm_task", "query_executed": False, "reason": "no_task_selected", "request_id": request_id},
                    session_id=session_id,
                )
            # Re-verify tenant boundary
            act_id = task.get("activity_id")
            for fix in task_service._fixtures:
                if fix.get("activity_id") == act_id:
                    if effective_principal is not None and fix.get("org_id") != effective_principal.organization_id:
                        return ChatResult(
                            answer="دسترسی به این تسک مجاز نیست.",
                            kind="clarification",
                            sources=[],
                            table={"columns": [], "rows": []},
                            meta={"source_type": "crm_task", "query_executed": False, "reason": "unauthorized", "request_id": request_id},
                            session_id=session_id,
                        )
                    break
            answer_text = task_service.format_task_detail_answer(task)
            table_data = {"columns": list(task.keys()), "rows": [task]}
            meta_data = {
                "source_type": "crm_task",
                "query_executed": True,
                "operation": "details",
                "activity_id": task.get("activity_id"),
                "customer": task.get("regarding_name"),
                "mapping_id": task_service.mapping_id,
                "mapping_version": task_service.mapping_version,
                "catalog_version": task_service.catalog_version,
                "request_id": request_id,
            }
            return ChatResult(
                answer=answer_text,
                kind="crm_task",
                sources=[{"table": "ActivityPointerBase", "record_id": task.get("activity_id"), "type": "crm_task"}],
                table=table_data,
                meta=meta_data,
                session_id=session_id,
            )

        # 3. Handle list / query
        status_filter = plan.filters.get("status")
        customer = plan.scope or ctx.get("customer")

        # Time filtering
        start_date = None
        end_date = None
        date_field = getattr(time_filter, "field", None) if time_filter else None
        if effective_range is not None:
            start_date = effective_range.start_iso
            end_date = effective_range.end_iso

        records = task_service.list_tasks(
            customer_name=customer,
            status=status_filter,
            limit=5,
            sort=plan.sort,
            principal=effective_principal,
            start_date=start_date,
            end_date=end_date,
            date_field=date_field,
        )

        answer_text = task_service.format_task_list_answer(customer, records, status_filter=status_filter)
        cols = list(records[0].keys()) if records else []
        table_data = {"columns": cols, "rows": records}
        meta_data = {
            "source_type": "crm_task",
            "query_executed": True,
            "operation": "list",
            "customer": customer,
            "status_filter": status_filter,
            "total_count": len(records),
            "mapping_id": task_service.mapping_id,
            "mapping_version": task_service.mapping_version,
            "catalog_version": task_service.catalog_version,
            "request_id": request_id,
        }
        if len(records) == 0:
            meta_data["reason"] = "no_records_found"

        if effective_range and (effective_range.start or effective_range.label):
            meta_data["effective_time_filter"] = {
                "requested_preset": getattr(time_filter, "preset", None) if time_filter else None,
                "effective_start": f"{effective_range.start_iso}T00:00:00+03:30" if effective_range.start_iso else None,
                "effective_end": f"{effective_range.end_iso}T00:00:00+03:30" if effective_range.end_iso else None,
                "date_field": "CreatedOn" if (date_field or "").lower() in ("created_on", "createdon") else "ScheduledEnd",
                "status": "applied",
                "label": effective_range.label or "",
            }

        if turn_version is not None:
            self._sessions.commit_context(session_id, {
                **ctx,
                "active_domain": "task",
                "customer": customer,
                "last_records": records,
                "last_plan": plan.to_dict(),
            }, turn_version)

        return ChatResult(
            answer=answer_text,
            kind="crm_task",
            sources=[{"table": "ActivityPointerBase", "record_id": r["activity_id"], "type": "crm_task"} for r in records],
            table=table_data,
            meta=meta_data,
            session_id=session_id,
        )

    def _answer_general(
        self,
        question: str,
        history: list[dict[str, str]],
        session_id: str,
        max_tokens: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        image_b64: str | None = None,
        file_count: int = 0,
        request_id: str = '',
        connection_profile: dict | None = None,
        current_message_only: bool = False,
        owner_policy=None,
        cancel_event=None,
        public_window=None,
        emit_chunk=None,
    ) -> ChatResult:
        if owner_policy is not None:
            from app.services.current_message_intent import GENERAL_SYSTEM_PROMPT
            from app.services.gates import ProviderBusy,ProviderWaitTimeout,ProviderCancelled
            from app.sql_agent.trace import event,stage_timer
            meta=dict(source_type='general_chat',route='GENERAL_CHAT',intent='GENERAL',status='done',
                query_executed=False,history_sent=False,context_scope='current_message_only',request_id=request_id)
            started=time.perf_counter()
            try:
                if public_window is not None and public_window.conversation not in ('',session_id):
                    raise ModelServiceError('GENERAL_PAYLOAD_BLOCKED','گفتگو متعلق به این درخواست نیست.',403)
                provider=owner_policy.create_general(question,public_window=public_window)
                with provider_call('owner-general',cancel_event=cancel_event):
                    remaining=float(self._settings.stream_buffer_timeout_seconds)-(time.perf_counter()-started)
                    if remaining<=0:raise ModelServiceError('REQUEST_DEADLINE','مهلت درخواست پایان یافت.',504)
                    event(request_id,'llm_called',stage='general_response')
                    with stage_timer(request_id,'generation'):
                        general_limit=int(getattr(self._settings,'general_chat_max_tokens',2048))
                        from app.core.text_normalization import normalize_text
                        if re.search(r'(?<!\w)(?:کامل|مفصل|جزئیات|بیشتر|مثال|مرحله به مرحله|گام به گام)(?!\w)',normalize_text(question)):
                            general_limit=max(general_limit,int(getattr(self._settings,'general_chat_detail_max_tokens',4096)))
                        output_limit=general_limit if max_tokens is None else max(1,min(max_tokens,general_limit))
                        if emit_chunk is None:
                            response=provider.generate(question,system=GENERAL_SYSTEM_PROMPT,max_tokens=output_limit,
                                timeout_seconds=remaining)
                        else:
                            from app.providers.base import ModelResponse
                            parts=[];size=0;terminal=None
                            for piece in provider.stream(question,system=GENERAL_SYSTEM_PROMPT,max_tokens=output_limit,
                                    timeout_seconds=remaining,cancel_event=cancel_event):
                                if self._cancel_requested(cancel_event):raise ProviderCancelled()
                                if piece.content:
                                    parts.append(piece.content);size+=len(piece.content)
                                    if size>262144:raise ModelServiceError('GENERAL_STREAM_INCOMPLETE','سقف فنی پاسخ جریانی تمام شد.',502)
                                    emit_chunk(piece.content)
                                if piece.done:terminal=piece
                            if terminal is None:raise ModelServiceError('GENERAL_STREAM_INCOMPLETE','پایان پاسخ جریانی دریافت نشد.',502)
                            response=ModelResponse(content=''.join(parts),usage=terminal.usage,provider=terminal.provider,
                                model=terminal.model or provider.model,finish_reason=terminal.finish_reason)
                            meta['generation_streamed']=True
                if self._cancel_requested(cancel_event):return self._cancelled_result(session_id,request_id)
                if time.perf_counter()-started>=float(self._settings.stream_buffer_timeout_seconds):
                    raise ModelServiceError('REQUEST_DEADLINE','مهلت درخواست پایان یافت.',504)
                answer=(response.content or '').strip()
                if not answer:raise ModelServiceError('GENERAL_EMPTY_RESPONSE','پاسخ متنی معتبر دریافت نشد.',502)
                if response.finish_reason not in ('stop','length'):
                    raise ModelServiceError('GENERAL_OUTPUT_INCOMPLETE','پاسخ عمومی کامل دریافت نشد.',502)
                history_sent=bool(public_window and public_window.messages)
                actual_prov = response.provider or provider.name or owner_policy.profile.get('provider', 'system')
                meta.update(provider_service=actual_prov,finish_reason=response.finish_reason,output_token_limit=output_limit,
                    history_sent=history_sent,context_scope='recent_public_contiguous',
                    public_history_pairs=len(public_window.messages)//2 if public_window else 0)
                if response.finish_reason=='length':
                    meta.update(status='incomplete',can_continue=True,notice='پاسخ ناتمام است؛ برای ادامه «ادامه بده» بنویسید.')
                result=ChatResult(answer=answer,kind='general',sources=[],session_id=session_id,
                    provider=response.provider or provider.name,model=response.model or provider.model,
                    usage=response.usage,meta=meta)
                result._policy_history_pending=True
                return result
            except ProviderCancelled:return self._cancelled_result(session_id,request_id)
            except Exception as exc:
                if self._cancel_requested(cancel_event):return self._cancelled_result(session_id,request_id)
                code=getattr(exc,'code','GENERAL_PROVIDER_FAILED')
                if not isinstance(code,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,64}',code):code='GENERAL_PROVIDER_FAILED'
                status=('timeout' if 'TIMEOUT' in code or 'DEADLINE' in code else
                    'provider_busy' if isinstance(exc,ProviderBusy) else 'provider_wait_timeout' if isinstance(exc,ProviderWaitTimeout) else 'generation_failed')
                answer=('پاسخ عمومی کامل دریافت نشد؛ متن ناتمام به‌عنوان پاسخ موفق ثبت نشد.' if code=='GENERAL_OUTPUT_INCOMPLETE' else
                    'مهلت دریافت پاسخ عمومی پایان یافت؛ پاسخ موفقی دریافت نشد.' if status=='timeout' else
                    f'دریافت پاسخ عمومی از {owner_policy.profile.get("provider", "مدل")} انجام نشد؛ خطای سرویس یا سهمیه را بررسی کنید.')
                return ChatResult(answer=answer,kind='general',sources=[],session_id=session_id,
                    provider=owner_policy.profile['provider'],model=owner_policy.profile['model'],
                    meta={**meta,'status':status,'code':code})
        if connection_profile and connection_profile.get('provider') in ('openai', 'anthropic', 'gemini', 'custom'):
            try:
                from app.providers.factory import ProviderFactory
                if hasattr(ProviderFactory, 'create_from_profile'):
                    provider = ProviderFactory(self._settings).create_from_profile(connection_profile)
                else:
                    raise TypeError('Profile factory unavailable')
            except (TypeError, AttributeError):
                raise ModelServiceError('PROFILE_UNAVAILABLE','پروفایل انتخاب‌شده قابل استفاده نیست؛ مدل دیگری جایگزین نشد.',503) from None
        else:
            provider = self._router.get_selected_provider(
                provider_mode, TaskCategory.DEFAULT,
                model_override=model_override,
                question=question, has_image=bool(image_b64), file_count=file_count,
            )
        budget = ([] if current_message_only or getattr(provider,'name','local') in ('custom','openai','anthropic','gemini')
                  else self._message_budget(session_id))
        messages = list(budget)
        if image_b64:
            # Vision models accept an image part on the user content.
            messages.append({
                "role": "user",
                "content": question,
                "image_b64": image_b64,
            })
        else:
            messages.append({"role": "user", "content": question})
        from app.sql_agent.trace import event
        event(request_id,'llm_called',stage='general_response')
        response = self._chat_with_image(
            provider, messages, image_b64, max_tokens=max_tokens,
            system=self._general_system_prompt(question, is_local=(getattr(provider, "name", "") == "local")),
        )
        answer = (response.content or "").strip()
        if not answer:
            raise ValueError("مدل پاسخ متنی برنگرداند. تنظیمات provider و مدل را بررسی کنید.")
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(answer=answer, kind="general", sources=[], usage=response.usage, provider=response.provider or provider.name, model=response.model or _guess_model_name(provider), session_id=session_id)

    def _answer_sql(
        self,
        question: str,
        sql_sources: list[dict],
        history: list[dict[str, str]],
        session_id: str,
        max_tokens: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
    ) -> ChatResult:
        provider = self._router.get_selected_provider(
            provider_mode, TaskCategory.DEFAULT,
            model_override=model_override,
            question=question, file_count=0,
        )
        context = "\n\n---\n\n".join(f"[SQL {s.get('table')} {s.get('record_id')}]\n{s['text']}" for s in sql_sources)
        messages = list(self._message_budget(session_id))
        messages.append({
            "role": "user",
            "content": f"منابع پایگاه‌داده SQL:\n{context}\n\nسؤال کاربر:\n{question}",
        })
        system = (
            "تو یک دستیار فارسی هستی که بر اساس داده‌های بازیابی‌شده از پایگاه‌دادهٔ SQL پاسخ می‌دهی. "
            "Retrieved chunks فقط شواهد جزئی هستند؛ آن‌ها کل دیتابیس یا جدیدترین رکوردها نیستند. "
            "فقط بر اساس متن‌های context پاسخ بده؛ اگر context حاوی دادهٔ کافی نیست، صریحاً بگو. "
            "در صورت استفاده از یک رکورد، شناسه (record id) و جدول آن را ذکر کن."
        )
        with provider_call("answer-sql"):
            response = provider.chat(messages, system=system, max_tokens=max_tokens)
        answer = (response.content or "").strip()
        if not answer:
            raise ValueError("مدل پاسخ متنی برنگرداند. تنظیمات provider و مدل را بررسی کنید.")
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer,
            kind="rag",
            sources=sql_sources,
            retrieved_count=len(sql_sources),
            scores=[s["score"] for s in sql_sources if s.get("score") is not None],
            usage=response.usage,
            provider=response.provider or provider.name,
            model=response.model or _guess_model_name(provider),
            session_id=session_id,
        )

    def _maybe_answer_global_sql(
        self,
        question: str,
        history: list[dict[str, str]],
        session_id: str,
        max_tokens: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        request_id: str = "",
        effective_range=None,
    ) -> ChatResult | None:
        """Return a ChatResult when the question routes to GLOBAL_SQL_ANALYTICS
        and the analytics pipeline produces an answer; otherwise ``None`` to let
        the caller fall back to the existing SQL/RAG hybrid or general chat."""
        if getattr(self, '_owner_snapshot_loader', None) is not None:
            return ChatResult(
                answer='این درخواست خارج از مسیر خواندنیِ تأییدشدهٔ مالک است؛ پرس‌وجویی اجرا نشد.',
                kind='sql_agent', sources=[], session_id=session_id, provider='system', model='',
                meta={'status': 'denied', 'code': 'OUTSIDE_LOCAL_OWNER_SCOPE',
                      'reason': 'outside_local_owner_scope', 'error_category': 'permission_denied',
                      'source_type': 'sql_agent', 'request_id': request_id,
                      'query_executed': False})
        from app.services.question_router import get_question_router, QuestionRoute

        decision = get_question_router().classify(question, history=history)
        rid = request_id or ""
        if decision.route not in {QuestionRoute.GLOBAL_SQL_ANALYTICS, QuestionRoute.HYBRID}:
            return None
        logger.info("[ROUTER] route=%s request_id=%s confidence=%.2f reason=%s", decision.route.value, rid or "-", decision.confidence, decision.reason)

        try:
            payload = self._sql_analytics().handle(
                question,
                provider_mode=provider_mode,
                model_override=model_override,
                max_tokens=max_tokens,
                request_id=rid,
                session_id=session_id,
                start_date=effective_range.start_iso if effective_range else None,
                end_date=effective_range.end_iso if effective_range else None,
                deterministic_answer=decision.route is QuestionRoute.GLOBAL_SQL_ANALYTICS,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[SQL_ANALYTICS] global pipeline failed request_id=%s %s", rid or "-", exc)
            return self._sql_required_result(session_id, rid)

        if payload is None:
            # A global question must never silently fall through to top-K RAG.
            # SQL may be offline or generation may be rejected, but retrieved
            # chunks are not a database-wide answer in either case.
            return self._sql_required_result(session_id, rid)

        if decision.route is QuestionRoute.HYBRID:
            payload = self._combine_hybrid_evidence(
                question, payload, history, session_id, max_tokens,
                provider_mode, model_override, rid, effective_range,
            )

        answer = payload.get("answer") or ""
        if effective_range and effective_range.start:
            rows = ((payload.get("table") or {}).get("rows") or [])
            answer = self._range_result(answer, effective_range, empty=not rows)
            payload["meta"] = {**(payload.get("meta") or {}), "effective_range": {"start_date": effective_range.start_iso, "end_date": effective_range.end_iso, "label": effective_range.label}}
        if answer:
            self._sessions.append(session_id, "user", question)
            self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer,
            kind=payload.get("kind", "sql_global"),
            sources=payload.get("sources", []),
            table=payload.get("table"),
            meta=payload.get("meta"),
            retrieved_count=payload.get("retrieved_count", 0),
            usage=payload.get("usage"),
            provider=payload.get("provider", ""),
            model=payload.get("model", ""),
            session_id=session_id,
        )

    def _answer_incident_text_sql(
        self,
        question: str,
        history: list[dict[str, str]],
        session_id: str,
        max_tokens: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        request_id: str = "",
        effective_range=None,
    ) -> ChatResult:
        """Safe Text-to-SQL fallback for analytical incident questions.

        The generated SQL is passed through the fail-closed validator in
        :mod:`app.services.incident_text_sql`; nothing reaches SQL Server
        unless the validator accepts it. If SQL is unavailable or the query
        cannot be generated/validated safely, a clear Persian message is
        returned instead of executing anything.
        """
        from app.services.incident_text_sql import IncidentTextSqlService

        rid = request_id or ""
        service = IncidentTextSqlService(self._settings, self._router)
        try:
            payload = service.handle(
                question,
                provider_mode=provider_mode,
                model_override=model_override,
                max_tokens=max_tokens,
                request_id=rid,
                session_id=session_id,
                start_date=effective_range.start_iso if effective_range else None,
                end_date=effective_range.end_iso if effective_range else None,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[INCIDENT_TEXT_SQL] failed request_id=%s %s", rid or "-", exc)
            payload = None

        if payload is None:
            return ChatResult(
                answer="این سؤال تحلیلی درباره دادهٔ incident است، اما پرس‌وجوی SQL به‌شکل امن تولید یا اعتبارسنجی نشد؛ بنابراین چیزی اجرا نگردید. لطفاً عبارت را دوباره بپرسید یا با پشتیبان سامانه تماس بگیرید.",
                kind="incident_text_sql_unavailable",
                sources=[],
                meta={"source_type": "incident_text_sql", "request_id": rid, "query_executed": False, "intent": "incident_analytical_fallback"},
                session_id=session_id,
            )

        answer = payload.get("answer") or ""
        if effective_range and effective_range.start:
            rows = ((payload.get("table") or {}).get("rows") or [])
            answer = self._range_result(answer, effective_range, empty=not rows)
            payload["meta"] = {**(payload.get("meta") or {}), "effective_range": {"start_date": effective_range.start_iso, "end_date": effective_range.end_iso, "label": effective_range.label}}
        if answer:
            self._sessions.append(session_id, "user", question)
            self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer,
            kind=payload.get("kind", "incident_text_sql"),
            sources=payload.get("sources", []),
            table=payload.get("table"),
            meta=payload.get("meta"),
            retrieved_count=payload.get("retrieved_count", 0),
            usage=payload.get("usage"),
            provider=payload.get("provider", ""),
            model=payload.get("model", ""),
            session_id=session_id,
        )

    # Terminal SQL-agent statuses whose answers must never enter history:
    # infrastructure/cancel/timeout/overflow carry no committable content and
    # the secure-query failure text must not poison the next turn's HISTORY.
    _SQL_AGENT_NON_COMMITTABLE = frozenset({
        "cancelled", "provider_busy", "provider_wait_timeout",
        "generation_failed", "execution_failed", "validation_rejected",
        "empty_sql",
    })

    def _resolve_customer_canonical_strict(
        self,
        name: str,
        session_id: str = "",
        route_val: str = "",
        source_type: str = "incident_sql",
        *, snapshot=None, request_id='',
    ) -> tuple[bool, str | None, str | None, int | None, ChatResult | None]:
        """Strict canonical customer resolver allowlist.

        Returns (is_valid, customer_id, canonical_name, customer_type, terminal_result).
        Accepts ONLY outcome['status'] == 'unique' with a non-empty string GUID.
        All other outcomes (ambiguous, none, malformed, exception) fail closed immediately
        with zero data SQL execution.
        """
        cand_name = (name or "").strip()
        if not cand_name:
            res = ChatResult(
                answer="مشتری مشخصی برای این درخواست یافت نشد. لطفاً نام دقیق مشتری را مشخص کنید.",
                kind="clarification",
                sources=[],
                table={"columns": [], "rows": []},
                meta={
                    "source_type": source_type,
                    "query_executed": False,
                    "reason": "customer_not_found",
                    "route": route_val,
                    "topic_change": {"outcome": "customer_not_found", "attempted": ""},
                },
                session_id=session_id,
            )
            return False, None, None, None, res

        try:
            if snapshot is not None and snapshot.access_grant is not None:
                # The local operator must never fall back to the legacy admin
                # connection or global discovery caches. Exact bounded lookup;
                # an unknown/duplicate name clarifies instead of guessing.
                from app.sql_agent.executor import CatalogIncidentSqlService
                service = CatalogIncidentSqlService(self._settings, snapshot, self._sql_agent()._executor, request_id)
                _, qualified, _ = service._mapping('account')
                rows, _ = service._execute(
                    f'SELECT TOP 2 AccountId AS account_id, Name AS name FROM {qualified} WHERE Name=? ORDER BY AccountId',
                    [cand_name], 'account', 2)
                outcome = {'status':'unique' if len(rows)==1 else ('ambiguous' if rows else 'none'),
                           'account':rows[0] if len(rows)==1 else None, 'alternatives':rows}
            else:
                from app.services.company_360 import Company360Service
                outcome = Company360Service(self._settings).resolve_account_canonical(cand_name)
        except Exception as exc:
            logger.warning("Canonical resolution failed session_id=%s exc_type=%s", session_id or "-", type(exc).__name__)
            res = ChatResult(
                answer=f"امکان دسترسی به اطلاعات مشتری «{cand_name}» در حال حاضر وجود ندارد. لطفاً بعداً تلاش کنید.",
                kind="incident_sql_unavailable",
                sources=[],
                table={"columns": [], "rows": []},
                meta={
                    "source_type": source_type,
                    "query_executed": False,
                    "reason": "customer_resolve_error",
                    "route": route_val,
                    "topic_change": {"outcome": "customer_resolve_error", "attempted": cand_name},
                },
                session_id=session_id,
            )
            return False, None, None, None, res

        if not isinstance(outcome, dict):
            res = ChatResult(
                answer=f"اطلاعات مشتری «{cand_name}» معتبر نمی‌باشد. لطفاً نام دقیق مشتری را مشخص کنید.",
                kind="clarification",
                sources=[],
                table={"columns": [], "rows": []},
                meta={
                    "source_type": source_type,
                    "query_executed": False,
                    "reason": "customer_resolve_malformed",
                    "route": route_val,
                    "topic_change": {"outcome": "customer_not_found", "attempted": cand_name},
                },
                session_id=session_id,
            )
            return False, None, None, None, res

        status = outcome.get("status")
        if status == "ambiguous":
            res = ChatResult(
                answer=f"چند حساب کاربری با نام «{cand_name}» پیدا شد. لطفاً شناسه یا اطلاعات تکمیلی مشتری را مشخص کنید.",
                kind="clarification",
                sources=[],
                table={"columns": [], "rows": []},
                meta={
                    "source_type": source_type,
                    "query_executed": False,
                    "reason": "customer_ambiguous",
                    "route": route_val,
                    "topic_change": {"outcome": "customer_ambiguous", "attempted": cand_name},
                },
                session_id=session_id,
            )
            return False, None, None, None, res

        if status == "none":
            res = ChatResult(
                answer=f"حساب کاربری یا مشتری با نام «{cand_name}» یافت نشد. لطفاً نام دقیق مشتری را بررسی کنید.",
                kind="clarification",
                sources=[],
                table={"columns": [], "rows": []},
                meta={
                    "source_type": source_type,
                    "query_executed": False,
                    "reason": "customer_not_found",
                    "route": route_val,
                    "topic_change": {"outcome": "customer_not_found", "attempted": cand_name},
                },
                session_id=session_id,
            )
            return False, None, None, None, res

        if status == "unique":
            acct = outcome.get("account")
            if isinstance(acct, dict):
                cust_id = acct.get("account_id") or acct.get("id")
                from app.services.incident_sql import normalize_canonical_guid
                norm_id = normalize_canonical_guid(cust_id)
                if norm_id:
                    canonical_name = str(acct.get("name") or cand_name).strip()
                    # Customer type 1 = Account according to Company360Service contract
                    # (Dynamics CRM Account entity type code 1).
                    return True, norm_id, canonical_name, 1, None

        # Any malformed or unrecognized status is rejected fail-closed
        res = ChatResult(
            answer=f"اطلاعات مشتری «{cand_name}» معتبر نمی‌باشد. لطفاً نام دقیق مشتری را مشخص کنید.",
            kind="clarification",
            sources=[],
            table={"columns": [], "rows": []},
            meta={
                "source_type": source_type,
                "query_executed": False,
                "reason": "customer_unrecognized_status",
                "route": route_val,
                "topic_change": {"outcome": "customer_not_found", "attempted": cand_name},
            },
            session_id=session_id,
        )
        return False, None, None, None, res

    def _owner_policy_for_turn(self,connection_profile,provider_mode,model_override):
        policy=getattr(self._sql_agent(),'_profile_factory',None)
        if getattr(policy,'catalog_llm',False) is True:
            selected=connection_profile or policy.select_profile(provider_mode,model_override)
            return policy.for_profile(selected)
        return policy

    def _named_owner_result(self, engine, question, session_id, rid, principal, policy, turn_version):
        from app.sql_agent.unified_chat import analytics_request, basic_ticket_request, engine_response, ordinary_table
        from app.text2sql.entity_names import choice_index, named_request
        from app.text2sql.list_followup import followup

        analytics = analytics_request(question, engine.list_limit)
        if (not basic_ticket_request(question) and not analytics and named_request(question) is None
                and choice_index(question) is None and not followup(question)):
            return None
        context = _snapshot_context(self._sessions.get_conversation_context(session_id))
        previous = context.get('entity_session') or {}
        engine_session = previous.get('id') if previous.get('turn') == turn_version - 1 else None
        profile = policy.profile
        reply = engine.turn(principal, question, engine_session, None,
                            selection=(profile['provider'], profile['model']), request_id=rid)
        answer, status, _ = engine_response(reply)
        choices = reply.get('choices', ())
        table = ordinary_table(reply)
        context['entity_session'] = dict(id=reply.get('session_id'), turn=turn_version)
        if status == 'done':
            dialogue = context.get('dialogue_v1') or {}
            for key in ('sql', 'last_list', 'row_reference', 'current_record', 'subject'):
                dialogue.pop(key, None)
        self._sessions.commit_context(session_id, context, turn_version)
        result = ChatResult(answer=answer, kind='prepared_sql' if table else 'clarification',
            sources=[], session_id=session_id, table=table,
            provider=reply.get('executed_provider', 'system'), model=reply.get('executed_model', 'catalog'),
            meta=dict(status=status, reason=reply['code'], request_id=rid, execution_path=reply.get('execution_path', 'prepared'),
                      executed_model=reply.get('executed_model'), query_executed=bool(reply.get('sql')),
                      executed_sql=reply.get('executed_sql', []),
                      entity_options=[choice['label'] for choice in choices]))
        return self._persist_policy_history(question, result)

    def _understood_owner_result(self, engine, question, session_id, rid, principal, policy,
                                 turn_version, cancel_event, candidate_id=None):
        from app.sql_agent.unified_chat import compound_display, ordinary_table

        context = _snapshot_context(self._sessions.get_conversation_context(session_id))
        profile = policy.profile

        def is_current():
            return (not self._cancel_requested(cancel_event)
                    and self._sessions.current_version(session_id) == turn_version)

        reply = engine.turn(principal, question, context.get('understood_session'), candidate_id,
                            selection=(profile['provider'], profile['model']), request_id=rid,
                            history=self._sessions.last(session_id, 6), is_current=is_current,
                            conversation_id=session_id)
        if not is_current() or reply['code'] == 'cancelled':
            return self._cancelled_result(session_id, rid)
        if reply['code'] == 'session':
            context.pop('understood_session', None)
        elif reply.get('session_id'):
            context['understood_session'] = reply['session_id']
        if not self._sessions.commit_context(session_id, context, turn_version):
            return self._cancelled_result(session_id, rid)
        path = reply.get('execution_path', 'understand')
        status = {'done': 'done', 'clarification': 'clarify'}.get(reply['status'], 'execution_failed')
        refusal = reply['code'] in ('policy', 'reference_scope_unavailable', 'closed_date_unavailable',
                                    'opportunity_state_unavailable', 'unsupported_concept')
        if refusal:
            status = 'unsupported'
            path = 'scope_refusal'
        elif status == 'execution_failed':
            path = 'error'
        answer, tables = compound_display(reply) if reply.get('queries') else (reply['answer'], [])
        table = ordinary_table(reply)
        sql = reply.get('executed_sql', [])
        general = path in ('chitchat', 'general')
        source_type = ('general_chat' if general else 'scope_refusal' if refusal else
                       'result_followup' if path == 'followup' and not sql else 'sql_agent')
        fluent = getattr(engine, "fluent_answers", None)
        if fluent is not None and status == "done" and sql and (table or tables):
            from app.text2sql.fluent_display import display_projection

            if table:
                table = {**table, **display_projection(table)}
            tables = [{**item, **display_projection(item)} for item in tables]
        result = self._persist_policy_history(question, ChatResult(
            answer=answer, kind='general' if general else 'sql_agent' if status == 'done' else 'clarification',
            sources=[], session_id=session_id, table=table,
            provider=reply.get('executed_provider', 'system'), model=reply.get('executed_model', ''),
            meta=dict(status=status, reason=reply['code'], request_id=rid, execution_path=path,
                      source_type=source_type, response_source=source_type, intent='GENERAL' if general else 'DATA',
                      executed_model=reply.get('executed_model'), understanding_model=reply.get('understanding_model'),
                      corrected_question=reply.get('corrected_question'), query_executed=bool(sql),
                      row_count=len((table or {}).get('rows', ())), executed_sql=sql,
                      related_tables=tables, record_detail=reply.get('record_detail'), candidate_options=reply.get('choices', []),
                      status_distribution=reply.get('status_distribution'),
                      scope_label=reply.get('scope_label'), source_alternative=reply.get('source_alternative'),
                      scope_remove=reply.get('scope_remove'),
                      **({'choice_kind': reply['choice_kind']} if 'choice_kind' in reply else {}),
                      entity_options=[choice['label'] for choice in reply.get('choices', ())])))
        if fluent is not None and result.meta.get("status") == "done" and sql and (result.table or tables):
            shown = ([result.table] if result.table else []) + result.meta.get("related_tables", [])
            result_id = fluent.capture(principal, session_id, (profile["provider"], profile["model"]),
                                       question, sql, shown, guidance=reply.get("semantic_guidance", ""),
                                       header=result.meta.get("scope_label") or "")
            if result_id:
                result.meta["fluent_result"] = {"id": result_id, "session": session_id,
                                                "provider": profile["provider"], "model": profile["model"]}
                result.answer = "\n".join(part for part in (result.meta.get("scope_label"), reply.get("page_summary")) if part)
        return result

    def _personal_sql_answer(self, question, session_id, rid, principal, history,
                             provider_mode, model_override, cancel_event, date_filter=None, time_filter=None,
                             *, max_tokens=None, turn_version=None, connection_profile=None, owner_turn_plan=None, emit_chunk=None, candidate_id=None):
        if getattr(principal, 'auth_source', '') == 'local_owner_session':
            from app.sql_agent.trace import register_owner_request, set_owner_interactive
            register_owner_request(rid)
            set_owner_interactive(True)
        asked_question = question
        company_continuation = False
        unified = getattr(self, '_unified_sql', None) if (
            getattr(self._settings, 'unified_chat_enabled', False)
            and getattr(self._settings, 'text2sql_enabled', False)
            and getattr(principal, 'auth_source', '') == 'local_owner_session') else None
        if unified is not None and getattr(unified, 'model_first', False):
            policy = self._owner_policy_for_turn(connection_profile, provider_mode, model_override)
            return self._understood_owner_result(unified, question, session_id, rid, principal, policy,
                                                 turn_version, cancel_event, candidate_id)
        track_company = (getattr(self._settings, 'text2sql_enabled', False)
                         and getattr(principal, 'auth_source', '') == 'local_owner_session')
        if track_company:
            from app.sql_agent.pending_company import consume

            context = _snapshot_context(self._sessions.get_conversation_context(session_id))
            pending_company = context.pop('pending_question', None)
            if pending_company and self._sessions.commit_context(session_id, context, turn_version):
                continued_question = consume(pending_company, turn_version, question)
                if continued_question:
                    question, company_continuation = continued_question, True
        from app.core.text_normalization import normalize_question_spelling
        ingress_policy=self._owner_policy_for_turn(connection_profile,provider_mode,model_override)
        corrected=question if getattr(ingress_policy,'catalog_llm',False) else normalize_question_spelling(question)
        if corrected!=question:question=corrected;owner_turn_plan=None
        from app.sql_agent.trace import event, measured_request
        is_local_turn = bool(provider_mode == 'local' or getattr(ingress_policy, 'profile', {}).get('provider') == 'local')
        turn_budget = float('inf') if is_local_turn else float(getattr(self._settings,'stream_buffer_timeout_seconds',60.0))
        with measured_request(rid,budget_seconds=turn_budget) as counts:
            from app.sql_agent.trace import owner_sink,public_trace_id
            sink=owner_sink();context_before=None;initial_route=None
            if sink is not None:
                from app.sql_agent.owner_diagnostics import text_template,state_summary
                sink.bind(rid,session_id,turn_version)
                context_before=state_summary(self._sessions.get_conversation_context(session_id),turn_version)
                event(rid,'request_started',question_template=text_template(question,sink.snapshot),context_before=context_before)
            plan=None
            policy=self._owner_policy_for_turn(connection_profile,provider_mode,model_override)
            if unified is not None and not self._cancel_requested(cancel_event):
                named = self._named_owner_result(unified, question, session_id, rid, principal, policy, turn_version)
                if named is not None:
                    return named
            if getattr(policy,'catalog_llm',False):
                from app.services.conversation_flow import TurnPlan,public_window
                context=_snapshot_context(self._sessions.get_conversation_context(session_id))
                plan=TurnPlan(question,'DATA',turn_version,window=public_window(context,self._sessions.get(session_id),session_id),
                    visible_result_id=getattr(owner_turn_plan,'visible_result_id',None))
                initial_route='MODEL_PENDING'
            elif getattr(principal,'general_chat_enabled',False):
                from app.services.conversation_flow import plan_turn
                plan=owner_turn_plan or plan_turn(question,_snapshot_context(self._sessions.get_conversation_context(session_id)),
                    self._sessions.get(session_id),session_id,turn_version)
                initial_route=plan.route
            # The installed owner runtime always enables this shared LLM
            # coordinator. Prepared reads/local formatters are internal tools,
            # not an alternate conversational route. Legacy isolated tool
            # fixtures can still exercise the tools without a real provider.
            policy=self._owner_policy_for_turn(connection_profile,provider_mode,model_override)
            coordinated=False;coordinator_snapshot=None;agent_failure=None
            prepared_gap = False
            explicit_limit = None
            pending=(_snapshot_context(self._sessions.get_conversation_context(session_id)).get('semantic_pending') or {})
            if agent_failure is None and plan and getattr(policy,'conversational',False) and (plan.route!='GENERAL_CHAT' or getattr(policy,'catalog_llm',False)):
                from app.sql_agent.readonly_policy import policy_reason
                from datetime import datetime,timezone
                grant=getattr(principal,'sql_grant',None)
                if not policy_reason(question) and grant and datetime.now(timezone.utc)<grant.expires_at:
                    from app.sql_agent.conversational_agent import prepare,admit,resolve
                    from app.sql_agent.trace import request_remaining
                    from app.providers.base import ModelServiceError
                    from dataclasses import replace
                    snapshot,blocked=self._sql_agent_sources(session_id,rid,access_grant=grant)
                    if blocked is not None:return blocked
                    coordinator_snapshot = snapshot
                    from app.sql_agent.concept_scope import MISSING_REFERENCE, missing_reference
                    lead_state = None
                    if unified is not None:
                        from app.core.text_normalization import normalize_text
                        from app.sql_agent.unified_chat import UNVERIFIED_MEANING, lead_new_state

                        if UNVERIFIED_MEANING.search(normalize_text(question)):
                            return self._defer_policy_history(ChatResult(
                                answer='فعلاً پشتیبانی نمی‌شود. معیار این درخواست در دادهٔ مجاز تأیید نشده است.',
                                kind='clarification', sources=[], session_id=session_id, provider='system', model='catalog',
                                meta=dict(status='unsupported', reason='reference_scope_unavailable',
                                          query_executed=False, request_id=rid, execution_path='prepared')))
                        new_lead, lead_state = lead_new_state(question, snapshot)
                        if new_lead and lead_state is None:
                            return self._defer_policy_history(ChatResult(
                                answer='فعلاً پشتیبانی نمی‌شود. وضعیت «جدید» در StateCode سرنخ تأیید نشده است.',
                                kind='clarification', sources=[], session_id=session_id, provider='system', model='catalog',
                                meta=dict(status='unsupported', reason='reference_scope_unavailable',
                                          query_executed=False, request_id=rid, execution_path='prepared')))
                    if missing_reference(question, snapshot.sources, snapshot.relationships):
                        return self._defer_policy_history(ChatResult(
                            answer='فعلاً پشتیبانی نمی‌شود. '+MISSING_REFERENCE, kind='clarification', sources=[], session_id=session_id,
                            provider='system', model='catalog',
                            meta=dict(status='unsupported', reason='reference_scope_unavailable',
                                      query_executed=False, request_id=rid,
                                      **({'execution_path': 'prepared'} if unified is not None else {}))))
                    try:
                        context=_snapshot_context(self._sessions.get_conversation_context(session_id))
                        invoice_slots = None
                        question_for_model, date_bounds = question, ()
                        owner_turn, owner_record, owner_index = False, None, None
                        followup_slots = None
                        customer_switch = False
                        modeled = False
                        if unified is not None:
                            from app.sql_agent.unified_chat import invoice_total_slots, prepared_intent_gap
                            from app.sql_agent.requested_limit import requested_limit
                            from app.sql_agent.owner_followups import customer_switch_name, owner_reference, ticket_followup
                            from app.sql_agent.temporal_contract import question_date_bounds

                            prepared_gap = prepared_intent_gap(question, snapshot)
                            explicit_limit = requested_limit(question, self._settings.sql_agent_max_rows)
                            try:
                                question_for_model, date_bounds = question_date_bounds(question)
                            except ValueError:
                                return self._defer_policy_history(ChatResult(
                                    answer='لطفاً روز، ماه و سال معتبر یا بازهٔ کامل شمسی را مشخص کنید.',
                                    kind='clarification', sources=[], session_id=session_id, provider='system', model='catalog',
                                    meta=dict(status='clarify', reason='date_range_invalid', query_executed=False, request_id=rid)))
                            owner_turn, owner_record, owner_index = owner_reference(
                                question, context, snapshot, plan.visible_result_id)
                            followup_slots, inherited_dates = ticket_followup(question, context, snapshot)
                            customer_switch = bool(customer_switch_name(question))
                            date_bounds = date_bounds or inherited_dates
                            subject = context.get('dialogue_v1', {}).get('subject') or {}
                            invoice_slots = invoice_total_slots(
                                question_for_model, snapshot, subject.get('name') if subject.get('role') == 'customer' else None)
                        pending=context.get('semantic_pending') or {}
                        continued=_semantic_continuation(question,pending,snapshot,turn_version)
                        if continued:
                            plan=replace(plan,question=continued,route='DATA')
                            question=continued
                        elif snapshot.catalog_llm:
                            plan=replace(plan,question=question)
                        if (not snapshot.catalog_llm and pending.get('slot')=='role' and question.strip(' ؟?') in ('مالک','مشتری','مسئول','نام رکورد') and not continued):
                            if not _pending_is_live(pending,turn_version):raise ModelServiceError('PENDING_EXPIRED','درخواست معلق منقضی شده است؛ سؤال اصلی را دوباره بنویسید.',409)
                            raise ModelServiceError('PENDING_VALUE_MISSING','درخواست معلق نام معتبر و قابل تکمیل ندارد؛ سؤال اصلی را دوباره بنویسید.',409)
                        if continued:plan=replace(plan,question=continued,route='DATA')
                        inactive = None
                        prev_sql = context.get('dialogue_v1', {}).get('sql') or (getattr(plan, 'sql', None) or {})
                        from app.services.conversation_flow import is_full_list_request
                        is_show_all = bool(
                            (getattr(plan, 'sql', None) and plan.sql.get('show_full'))
                            or (prev_sql.get('operation') in ('list', 'count') and is_full_list_request(question))
                        )
                        if prepared_gap:
                            approved = True
                        elif owner_turn:
                            if owner_record is None:
                                plan = replace(plan, route='CLARIFY', reason='current_record_missing',
                                               answer='ابتدا تیکت یا ردیف موردنظر را مشخص کنید.')
                            else:
                                plan = replace(plan, route='ROW_DETAIL', row_mode='owner',
                                               row_reference=owner_record, row_index=owner_index)
                            approved = True
                        elif followup_slots is not None:
                            plan = replace(plan, route='SEMANTIC', target_entity='incident', interpreted=followup_slots)
                            approved = True
                        elif customer_switch:
                            plan = replace(plan, route='CLARIFY', reason='customer_scope_missing',
                                           answer='برای این مشتری چه اطلاعاتی می‌خواهید؟ ابتدا نوع درخواست را مشخص کنید.')
                            approved = True
                        elif explicit_limit and explicit_limit[2] and 'incident' in snapshot.sources:
                            from app.sql_agent.requested_limit import latest_ticket_slots

                            plan = replace(plan, route='SEMANTIC', target_entity='incident',
                                           interpreted=latest_ticket_slots(explicit_limit[0]))
                            approved = True
                        elif is_show_all and prev_sql:
                            p = dict(prev_sql.get('interpreted') or {})
                            if not p:
                                state_pred = next((pred for pred in prev_sql.get('predicates', []) if pred.get('column') == 'StateCode'), None)
                                if state_pred and state_pred.get('values'):
                                    status_val = 'open' if list(state_pred['values']) == [0] else f"StateCode:{','.join(map(str, state_pred['values']))}"
                                else:
                                    status_val = 'preserve'
                                priority_pred = next((pred for pred in prev_sql.get('predicates', []) if pred.get('column') == 'PriorityCode'), None)
                                p = dict(
                                    entity=prev_sql.get('entity', 'incident'),
                                    operation='list',
                                    status=status_val,
                                    priority='high' if priority_pred and list(priority_pred.get('values', [])) == [1] else 'preserve',
                                    sort=prev_sql.get('sort_by', 'created_desc'),
                                    reference='scope',
                                    mode='detail',
                                    limit=50,
                                    relationships=[],
                                    role='none',
                                    name=prev_sql.get('bound_customer', {}).get('name', ''),
                                    topic_action='preserve',
                                    clarification='none',
                                    requested_field='default',
                                    date_period=prev_sql.get('date_period', 'none'),
                                    pending_action='preserve'
                                )
                            else:
                                p['limit'] = 50
                                p['operation'] = 'list'
                                p['clarification'] = 'none'
                            from app.services.conversation_flow import TurnPlan
                            plan = TurnPlan(question, 'SEMANTIC', turn_version, sql={**prev_sql, 'limit': 50, 'show_full': True}, interpreted=p, target_entity=p['entity'])
                            approved = True
                        else:
                            request=prepare(question_for_model if date_bounds else plan.question,snapshot,plan,context)
                            inactive=None  # Modern intent is decided by the typed model plan; inactive sources are not SQL authority.
                            if inactive:
                                agent_failure=ChatResult(answer='این موجودیت در کاتالوگ شناخته شده است، اما خواندن دادهٔ آن در مجوز اجرایی فعلی فعال نیست؛ هیچ داده‌ای از آن خوانده نشد.',
                                    kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                                    meta=dict(status='unsupported',source_type='catalog_policy',reason='catalog_entity_inactive',entity=inactive,query_executed=False,request_id=rid))
                            admit_timeout = 900.0 if is_local_turn else 30.0
                            if request_remaining(admit_timeout)<=0:raise ModelServiceError('REQUEST_DEADLINE','مهلت درخواست پایان یافت.')
                            approved=(True if inactive else admit(policy,request,snapshot=snapshot,rid=rid,timeout=request_remaining(admit_timeout),cancel_event=cancel_event))
                            modeled = not inactive
                            if isinstance(approved,dict):
                                event(rid,'agent_proposal',stage='conversation_agent',route=approved['route'],entity=approved['entity'],operation=approved['operation'],reason=approved['mode'])
                                if request.document()['state'].get('semantic_contract'):
                                    event(rid,'semantic_slots',stage='conversation_agent',reference_kind='ordinal' if type(approved['reference']) is int else approved['reference'] or 'none',
                                        role=approved['role'],topic_action=approved['topic_action'],requested_field=approved['requested_field'],clarification=approved['clarification'],date_period=approved['date_period'])
                                if invoice_slots is not None:
                                    plan=replace(plan, route='SEMANTIC', interpreted=invoice_slots, target_entity='invoice')
                                else:
                                    if lead_state is not None:
                                        if approved.get('entity') != 'lead' or approved.get('route') != 'SQL':
                                            raise ModelServiceError('AGENT_INTENT_INVALID','درخواست وضعیت سرنخ روشن نشد.')
                                        approved = {**approved, 'status': 'StateCode:' + str(lead_state)}
                                    plan=resolve(approved,request,snapshot,plan,_snapshot_context(self._sessions.get_conversation_context(session_id)))
                                if approved.get('_fallback_notice'):
                                    plan = replace(plan, fallback_notice=approved['_fallback_notice'])
                                if approved.get('_model'):
                                    plan = replace(plan, executed_model=approved['_model'])
                                if approved.get('_provider'):
                                    plan = replace(plan, executed_provider=approved['_provider'])
                                approved=True
                        if date_bounds:
                            if plan.route != 'SEMANTIC' and not prepared_gap:
                                plan = replace(plan, route='CLARIFY', reason='date_scope_unavailable',
                                               answer='فعلاً پشتیبانی نمی‌شود. منبع تاریخ این درخواست تأیید نشده است.')
                            elif plan.interpreted:
                                plan = replace(plan, sql={**(plan.sql or {}), 'resolved_date_bounds': date_bounds},
                                               interpreted={**plan.interpreted, 'date_period': 'none',
                                                            'date_start': '', 'date_end': ''})
                        coordinated=modeled
                        coordinator_snapshot=snapshot
                        if self._sessions.current_version(session_id)!=turn_version:
                            approved=False
                        if not approved:plan=replace(plan,route='CLARIFY',answer='طرح یا مرجع گفتگو نیاز به روشن‌سازی دارد؛ درخواست را دوباره مشخص کنید.',reason='agent_clarification')
                    except Exception as exc:
                        from app.sql_agent.failure_category import exception_category
                        failure_category=exception_category(exc,'interpretation')
                        code=getattr(exc,'code','AGENT_PLAN_UNAVAILABLE')
                        if isinstance(exc,PermissionError) and ('ACCEPTANCE_BUDGET_EXHAUSTED' in str(exc) or 'BUDGET_EXHAUSTED' in str(exc)):
                            code='BUDGET_EXHAUSTED'
                        elif isinstance(exc,ValueError) and str(exc) in ('LANGUAGE_CONTRACT','AGENT_CONTRACT'):code='INTERPRETATION_CONTRACT_INVALID'
                        if not isinstance(code,str) or not re.fullmatch(r'[A-Z_]{1,64}',code):code='AGENT_PLAN_UNAVAILABLE'
                        pending_failure=code in ('PENDING_VALUE_MISSING','PENDING_EXPIRED')
                        if pending_failure:
                            context.pop('semantic_pending',None);self._sessions.commit_context(session_id,context,turn_version)
                        event(rid,'interpretation_failed',stage='conversation_agent',code=code,error_type=type(exc).__name__)
                        safe_failure={
                            'BUDGET_EXHAUSTED':'سقف بودجهٔ پایلوت تکمیل شده است؛ هیچ فراخوانی مدل مجاز نیست.',
                            'ACCEPTANCE_BUDGET_EXHAUSTED':'سقف بودجهٔ پایلوت تکمیل شده است؛ هیچ فراخوانی مدل مجاز نیست.',
                            'LOCAL_MODELS_UNAVAILABLE':'متأسفانه مدل‌های محلی سیستم در حال حاضر امکان پاسخگویی نداشتند. لطفاً در صورت تمایل از منوی بالای صفحه یکی از مدل‌های ابری را انتخاب بفرمایید.',
                            'PROVIDER_ALL_UNAVAILABLE':'متأسفانه در حال حاضر به دلیل ناپایداری ارتباط با تمامی مدل‌ها، امکان پاسخگویی به درخواست شما فراهم نشد. لطفاً دقایقی دیگر مجدداً تلاش نمایید.',
                            'MODEL_JSON_INVALID':'ساختار پاسخ مدل با قرارداد مکالمه سازگار نبود؛ هیچ ابزار داده اجرا نشد.',
                            'MODEL_OUTPUT_EMPTY':'مدل پاسخ خالی داد؛ هیچ ابزار داده اجرا نشد.',
                            'MODEL_OUTPUT_INCOMPLETE':'خروجی مدل ناقص بود؛ هیچ ابزار داده اجرا نشد.',
                            'OPENAI_QUOTA':'ارائه‌دهنده درخواست را با محدودیت نرخ یا سهمیه نپذیرفت؛ ابزار داده اجرا نشد و retry خودکار انجام نشد.',
                            'GEMINI_QUOTA':'سهمیهٔ مصرف Google Gemini تمام شد؛ ابزار داده اجرا نشد.',
                            'OPENAI_TIMEOUT':'مهلت پاسخ ارائه‌دهنده به پایان رسید؛ ابزار داده اجرا نشد.',
                            'GEMINI_TIMEOUT':'مهلت پاسخ Google Gemini به پایان رسید؛ ابزار داده اجرا نشد.',
                            'MODEL_TIMEOUT':'مهلت پاسخ مدل انتخاب‌شده پایان یافت؛ ابزار داده اجرا نشد.',
                            'OPENAI_CONNECT_ERROR':'اتصال به ارائه‌دهنده مدل برقرار نشد؛ اتصال شبکه یا فیلترشکن را بررسی کنید.',
                            'OPENAI_NETWORK_ERROR':'خطای شبکه در ارتباط با ارائه‌دهنده مدل؛ ابزار داده اجرا نشد.',
                            'GEMINI_UNAVAILABLE':'سرویس ابری Google Gemini در دسترس نیست؛ ابزار داده اجرا نشد.',
                            'MODEL_REQUEST_REJECTED':'درخواست مدل توسط ارائه‌دهنده رد شد؛ مدل یا پارامترهای ارسالی را بررسی کنید.',
                            'OPENAI_AUTH_FAILED':'احراز هویت ارائه‌دهنده ناموفق بود؛ کلید API را بررسی کنید.',
                            'AUTH_ERROR':'احراز هویت ارائه‌دهنده ناموفق بود؛ کلید API را بررسی کنید.',
                            'PROFILE_CHANGED':'پروفایل انتخاب‌شده تغییر کرده یا نامعتبر است.',
                            'PROFILE_UNAVAILABLE':'پروفایل انتخاب‌شده در دسترس نیست؛ مدل دیگری انتخاب کنید.',
                            'INTERPRETATION_CONTRACT_INVALID':'قرارداد تفسیر مکالمه با تنظیمات پایلوت همخوان نیست؛ ابزار داده اجرا نشد.',
                            'REQUEST_DEADLINE':'مهلت اجرای کل درخواست به پایان رسید؛ پاسخی تولید نشد.',
                        }.get(code, f'خطای ارائه‌دهنده مدل ({code})؛ هیچ ابزار داده اجرا نشد.')
                        agent_failure=ChatResult(answer=str(exc) if pending_failure else safe_failure,
                            kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                            meta=dict(status='clarify' if pending_failure else 'generation_failed',error_category='clarification' if pending_failure else failure_category,source_type='conversation_agent',reason=code.lower(),code=code,
                                query_executed=False,request_id=rid))
            if prepared_gap and not agent_failure:
                from app.sql_agent.unified_chat import UNSUPPORTED

                result = ChatResult(answer='مسیر آماده برای این نوع گزارش ابزار ندارد.', kind='clarification',
                                    sources=[], session_id=session_id, provider='system', model='catalog',
                                    meta=dict(status='unsupported', reason=UNSUPPORTED, query_executed=False))
            else:
                result = agent_failure or self._personal_sql_answer_impl(question,session_id,rid,principal,history,
                    provider_mode,model_override,cancel_event,date_filter,time_filter,
                    max_tokens=max_tokens,turn_version=turn_version,connection_profile=connection_profile,dialogue_plan=plan,
                    request_snapshot=coordinator_snapshot,emit_chunk=emit_chunk)
            if unified is not None:
                from app.sql_agent.unified_chat import can_dispatch, compound_display, engine_response, ordinary_table

                result.meta = {**(result.meta or {}), 'execution_path': 'prepared'}
                if (can_dispatch(result.meta, question) and not self._cancel_requested(cancel_event)
                        and self._sessions.current_version(session_id) == turn_version):
                    profile = policy.profile
                    context = _snapshot_context(self._sessions.get_conversation_context(session_id))
                    previous = context.get('entity_session') or {}
                    engine_session = previous.get('id') if previous.get('turn') == turn_version - 1 else None
                    reply = unified.turn(principal, question, engine_session, None,
                                         selection=(profile['provider'], profile['model']), request_id=rid)
                    context['entity_session'] = dict(id=reply.get('session_id'), turn=turn_version)
                    self._sessions.commit_context(session_id, context, turn_version)
                    answer, status, options = engine_response(reply)
                    related_tables = []
                    if reply.get('queries'):
                        answer, related_tables = compound_display(reply)
                    result = ChatResult(answer=answer, kind='sql_agent' if status == 'done' else 'clarification',
                        sources=[], session_id=session_id, table=ordinary_table(reply),
                        provider=reply.get('executed_provider', 'system'), model=reply.get('executed_model', ''),
                        meta=dict(status=status, reason=reply['code'], route='SQL_AGENT', intent='DATA',
                                  execution_path=reply.get('execution_path', 'text2sql'), response_source='text2sql', source_type='sql_agent',
                                  query_executed=bool(reply.get('sql') or related_tables),
                                  row_count=len((reply.get('table') or {}).get('rows', ())), related_tables=related_tables,
                                  executed_sql=reply.get('executed_sql', []),
                                  executed_model=reply.get('executed_model'), request_id=rid, clarification_options=options))
                    result._policy_history_pending = True
                if explicit_limit and explicit_limit[1] and result.meta.get('status') == 'done':
                    result.answer += f"\nحداکثر {explicit_limit[0]} مورد نمایش داده شد."
            from app.sql_agent.failure_category import result_category
            category=result_category(result.meta or {})
            if category:result.meta['error_category']=category
            if coordinated:
                exec_m = getattr(plan, 'executed_model', '') or policy.profile['model']
                exec_p = getattr(plan, 'executed_provider', '') or policy.profile['provider']
                fb_m = getattr(plan, 'fallback_model', None)
                if not getattr(policy,'selected_model_only',False):
                    fb_m = fb_m or (exec_m if exec_m != policy.profile['model'] else None)
                elif result.model in ('catalog', 'template', ''):
                    result.model = exec_m
                fb_not = getattr(plan, 'fallback_notice', None)
                result.meta.update(conversation_agent=True,interpretation_attempts=counts.get('interpretation_attempts',1),
                                   interpreter_provider=policy.profile['provider'],interpreter_model=policy.profile['model'],
                                   executed_provider=exec_p,executed_model=exec_m,fallback_model=fb_m,fallback_notice=fb_not)
            elif agent_failure is not None:result.meta['interpretation_attempts']=counts.get('interpretation_attempts',0)
            # Complete the successful data envelope from verified execution,
            # not by relaxing the UI's failure check or disguising an error.
            data_meta=result.meta or {};data_rows=(result.table or {}).get('rows')
            if (data_meta.get('status')=='done' and data_meta.get('source_type')=='prepared_sql'
                    and data_meta.get('query_executed') is True and data_meta.get('intent') is None
                    and isinstance(data_rows,list) and type(data_meta.get('row_count')) is int
                    and data_meta['row_count']==len(data_rows)):
                result.meta['intent']='DATA'
            if coordinator_snapshot is not None and result.meta.get('status')=='done' and result.meta.get('query_executed'):
                from app.sql_agent.catalog_answers import status_union_note
                note=status_union_note(question,coordinator_snapshot)
                if note:result.answer=note+'\n'+result.answer
            from app.sql_agent.trace import request_remaining
            if request_remaining(1)<=0 and (result.meta or {}).get('status')=='done':
                result=ChatResult(answer='مهلت کل درخواست پایان یافت؛ پاسخ موفقی ثبت نشد.',kind='clarification',sources=[],session_id=session_id,
                    provider='system',model='',meta=dict(status='timeout',code='REQUEST_DEADLINE',query_executed=bool(counts['data_reads']),request_id=rid))
            result_snapshot=getattr(result,'_semantic_snapshot',None)
            if result_snapshot is not None:
                from app.sql_agent.incident_natural import result_reference,restrict_list_display
                result.meta['semantic_version']=result_snapshot.semantic_version
                restrict_list_display(result,result_snapshot)
                result._row_reference=result_reference(result,result_snapshot,turn_version,session_id=session_id,access_scope=getattr(principal.sql_grant,'scope_id',None))
            if (result.meta or {}).get('status')=='done' and result.table:
                from app.services.public_payload import record_fingerprints
                result._record_fingerprints=record_fingerprints(result.table)
            if plan and self._cancel_requested(cancel_event):
                result=self._cancelled_result(session_id,rid)
            if track_company:
                from app.sql_agent.pending_company import REASONS, RETRYABLE

                meta = result.meta or {}
                if (company_continuation and meta.get('reason') in RETRYABLE
                        and not pending_company.get('retry_message')):
                    context = _snapshot_context(self._sessions.get_conversation_context(session_id))
                    context['pending_question'] = dict(pending_company, turn=turn_version, retry_message=asked_question)
                    self._sessions.commit_context(session_id, context, turn_version)
                elif (meta.get('status') == 'clarify' and meta.get('reason') in REASONS
                      and not meta.get('name_options')):
                    options = meta.get('clarification_options') or [
                        item['name'] for item in meta.get('candidates', ()) if item.get('name')]
                    if options:
                        meta['clarification_options'] = options[:5]
                    context = _snapshot_context(self._sessions.get_conversation_context(session_id))
                    context['pending_question'] = dict(turn=turn_version, question=question, options=options[:5])
                    self._sessions.commit_context(session_id, context, turn_version)
            if getattr(result, '_policy_history_pending', False):
                result._policy_history_pending = False
                stamp=None
                if plan and (result.meta or {}).get('source_type')=='general_chat':
                    stamp=dict(status=result.meta['status'],source_type='general_chat',
                        general_authorized_v1=dict(turn=turn_version,request_id=rid))
                result = self._persist_policy_history(asked_question if company_continuation else question,
                                                      result,history_meta=stamp)
            if plan:
                if getattr(plan, 'fallback_notice', None) and getattr(result, 'answer', None):
                    if plan.fallback_notice not in result.answer:
                        result.answer = (result.answer or '') + plan.fallback_notice
                result.meta['dialogue_context_status']=self._sessions.commit_owner_turn(
                    result,getattr(result,'_interpreted_row_plan',plan),turn_version,provider_mode,model_override)
        rows = (result.table or {}).get('rows') or []
        result.meta = {**(result.meta or {}),'response_row_count':len(rows),
                       'llm_calls':counts['llm_calls'],'data_reads':counts['data_reads'],
                       'external_model_attempts':counts['external_model_attempts'],'stage_ms':counts['stage_ms']}
        if sink is not None:
            result.meta['trace_id']=public_trace_id(rid)
            result.meta['native_sql_attempts']=counts.get('native_sql_attempts',0)
            from app.sql_agent.readonly_policy import policy_reason
            event(rid,'request_finished',answer_template=text_template(result.answer,sink.snapshot),
                route_initial=initial_route or 'REQUEST',route_final=result.meta.get('route') or (plan.route if plan else 'REQUEST'),
                error_category=result.meta.get('error_category'),
                policy='denied' if policy_reason(question) else 'passed',status=result.meta.get('status'),code=result.meta.get('code'),
                entity=result.meta.get('entity'),
                source_type=result.meta.get('source_type'),response_source=result.meta.get('response_source'),
                context_before=context_before,context_after=state_summary(self._sessions.get_conversation_context(session_id),turn_version),
                response_rows=len(rows),query_executed=bool(result.meta.get('query_executed')),truncated=bool(result.meta.get('truncated')),
                llm_calls=counts['llm_calls'],native_sql_attempts=counts.get('native_sql_attempts',0),
                external_model_attempts=counts['external_model_attempts'])
        event(rid,'response_contract',route=result.meta.get('route'),intent=result.meta.get('intent'),
              status=result.meta.get('status'),response_rows=len(rows),
              executor_rows=result.meta.get('row_count'),truncated=result.meta.get('truncated',False),
              summary_source='formatter' if result.meta.get('source_type')=='sql_agent' and result.meta.get('status')=='done' else 'server_handler',
              context_status=result.meta.get('context_status'))
        event(rid,'dispatch_outcome',route=result.meta.get('route'),reason=result.meta.get('reason'),
              response_source=result.meta.get('response_source'),llm_calls=counts['llm_calls'],
              data_reads=counts['data_reads'],reference_entity=result.meta.get('reference_entity'))
        if getattr(self,'_owner_snapshot_loader',None) is not None:
            from app.sql_agent.log import write_run_log
            write_run_log(dict(request_id=rid,status=result.meta.get('status'),event='owner_dispatch',stage='owner_dispatch',
                code=result.meta.get('code'),reason=result.meta.get('reason'),route=result.meta.get('route'),
                provider_status='failed' if agent_failure is not None else 'response_validated' if coordinated else 'not_called',
                llm_calls=counts['llm_calls'],attempts=[],
                **({'provider_diagnostic':counts['provider_diagnostic']} if 'provider_diagnostic' in counts else {})),self._settings)
        if unified is not None and result.table and result.meta.get('execution_path') == 'prepared':
            from app.text2sql.entity_display import presentation

            source = result.meta.get('entity')
            result.table = presentation(result.table, source=source, spec=unified.installation.sources.get(source))
        return result

    @staticmethod
    def _defer_policy_history(result):
        # Request-local marker, never response metadata or a shared cache.
        if (result.meta or {}).get('status') in ('clarify', 'unsupported'):
            result._policy_history_pending = True
        return result

    def _persist_policy_history(self, question, result, *, history_meta=None):
        meta = result.meta or {}
        if history_meta is None:
            history_meta = {'status': meta['status'], 'source_type': meta.get('source_type', 'sql_agent')}
        try:
            result._history_pair_index=self._sessions.append_exchange(result.session_id, question, result.answer, meta=history_meta)
        except Exception as exc:
            logger.warning('[HISTORY] write_failed request_id=%s error_type=%s',
                           meta.get('request_id'), type(exc).__name__)
            return ChatResult(answer='ثبت این پاسخ در سابقه انجام نشد؛ سابقهٔ گفتگو به‌روز نشده است.',
                kind='sql_agent', sources=[], session_id=result.session_id, provider='system', model='',
                meta={'status': 'pipeline_failed', 'code': 'HISTORY_WRITE_FAILED',
                      'source_type': 'sql_agent', 'request_id': meta.get('request_id'),
                      'query_executed': False})
        return result

    def _readonly_policy_result(self, question, session_id, rid, *, reason=None):
        from app.sql_agent.readonly_policy import policy_reason, policy_message
        reason = reason or policy_reason(question)
        if not reason:
            return None
        meta = dict(source_type='sql_agent', response_source='policy', route='SQL_AGENT',
                    status='unsupported', intent='DATA', reason=reason, request_id=rid,
                    query_executed=False, row_count=0, llm_calls=0, data_reads=0)
        if reason == 'ungrounded_action_claim':
            # This is an output failure, possibly after generation/execution;
            # only measured_request may report those actual counters.
            meta.pop('llm_calls')
            meta.pop('data_reads')
        answer = policy_message(reason)
        result = ChatResult(answer=answer, kind='sql_agent', sources=[], meta=meta,
                            session_id=session_id, provider='system', model='')
        return self._persist_policy_history(question, result, history_meta=meta)

    def _semantic_tool_answer(self,question,session_id,rid,principal,plan,snapshot,cancel_event,turn_version):
        if snapshot is None:
            snapshot, _ = self._sql_agent_sources(session_id, rid, access_grant=getattr(principal, 'sql_grant', None))
        """One validated plan, existing tools, transactional session context."""
        from app.sql_agent.owner_tools import semantic_read
        from app.sql_agent.executor import PreparedReadCancelled
        p=plan.interpreted;context=_snapshot_context(self._sessions.get_conversation_context(session_id))
        date_bounds=(plan.sql or {}).get('resolved_date_bounds', ())
        previous=context.get('dialogue_v1',{}).get('sql') or {}
        def response(answer,status,reason):
            return ChatResult(answer=answer,kind='clarification',sources=[],session_id=session_id,provider='system',model='catalog',
                meta=dict(status=status,reason=reason,source_type='semantic_tool',route='SEMANTIC',query_executed=False,request_id=rid,entity=p['entity']))
        clarification=p['clarification']
        if clarification.startswith('unsupported_'):
            return self._defer_policy_history(response('این فیلد، رابطه یا شاخص در کاتالوگ و مجوز اجرایی فعلی تأیید نشده است؛ داده یا رابطه حدس زده نشد.','unsupported',clarification))
        if p['entity']=='lead' and (p['mode']=='owner' or p['requested_field']=='owner'):
            return self._defer_policy_history(response('مسیر معتبر خواندن نام مالک سرنخ در سقف دسترسی فعلی وجود ندارد؛ مالک حدس زده نشد.','unsupported','owner_field_unavailable'))
        if date_bounds and (p['entity'] not in ('incident','invoice','quote','salesorder')
                            or 'CreatedOn' not in snapshot.sources.get(p['entity'], {}).get('columns', ())
                            or p['entity']=='incident' and p['role'] in ('owner','record')
                            or p['requested_field'] not in ('default','amount')):
            return self._defer_policy_history(response('فعلاً پشتیبانی نمی‌شود. ستون یا مرجع تاریخ تأیید نشده است.',
                                                       'unsupported','date_scope_unavailable'))
        has_active_list = bool((context.get('dialogue_v1') or {}).get('last_list') or (context.get('dialogue_v1') or {}).get('row_reference'))
        if p['mode'] == 'last':
            if p.get('name') or (not has_active_list and not any(w in question for w in ('همین فهرست', 'این لیست', 'همین لیست', 'از این فهرست', 'ردیف'))):
                p['sort'] = 'created_desc'
                p['limit'] = 1
                p['operation'] = 'list'
                clarification = 'none'
            elif clarification == 'none':
                clarification = 'last_reference'
        elif p['mode'] == 'number' and clarification == 'none':
            clarification = 'number_kind'
        if p['name'] and p['role'] == 'none' and clarification == 'none':
            clarification = 'role'
        if clarification != 'none' or p['route'] == 'CLARIFY':
            clarif_count = context.get('clarification_count', 0)
            if clarif_count >= 1:
                context.pop('semantic_pending', None)
                context['clarification_count'] = 0
                self._sessions.commit_context(session_id, context, turn_version)
                return self._defer_policy_history(response('متوجه منظور شما نشدم. لطفاً سؤال خود را به صورت کامل با ذکر نام یا شماره رکورد بفرمایید.', 'clarify', 'clarification_limit_reached'))
            context['clarification_count'] = clarif_count + 1
            entity_label = 'تیکت' if p['entity'] == 'incident' else ('فرصت' if p['entity'] == 'opportunity' else ('سرنخ' if p['entity'] == 'lead' else 'رکورد'))
            messages = dict(
                role='این نام چه نقشی دارد: نام خود رکورد، مالک یا مشتری مرتبط؟ شرط‌های سؤال حفظ می‌شوند.',
                number_kind='منظورتان شماره تلفن، شماره تیکت یا شناسه است؟ رابطهٔ مدیر شرکت باید در کاتالوگ تأیید شده باشد.',
                last_reference=f'منظورتان آخرین ردیف همین فهرست است یا جدیدترین {entity_label}؟',
                missing_record='رکورد جاری مشخص نیست؛ ابتدا رکورد یا ردیف را انتخاب کنید.',
                missing_pending='درخواست معلق معتبر نیست؛ سؤال اصلی را دوباره بنویسید.'
            )
            reason = dict(role='role_ambiguous', number_kind='number_kind_ambiguous', last_reference='last_reference_ambiguous').get(clarification, 'semantic_ambiguity')
            if clarification == 'missing_pending' and context.get('semantic_pending') and not _pending_is_live(context['semantic_pending'], turn_version):
                reason = 'pending_expired'
                context.pop('semantic_pending', None)
            if clarification in ('role', 'number_kind', 'last_reference'):
                context['semantic_pending'] = dict(
                    slot=clarification, name=p['name'], question=question,
                    request=p, created_turn=turn_version, catalog_version=snapshot.catalog_version, semantic_version=snapshot.semantic_version
                )
            elif plan.explicit_topic_change:
                context.pop('semantic_pending', None)
            state = context.setdefault('dialogue_v1', {})
            if p['name'] and p['role'] != 'none':
                state['subject'] = dict(name=p['name'], role=p['role'], entity=p['entity'])
            if plan.explicit_topic_change:
                for key in ('sql', 'row_reference', 'last_list', 'current_record'):
                    state.pop(key, None)
            self._sessions.commit_context(session_id, context, turn_version)
            result = response(messages.get(clarification, 'لطفاً موجودیت، فیلد یا مرجع موردنظر را مشخص کنید.'), 'clarify', reason)
            if clarification == 'role':
                result.meta['clarification_options'] = ['مشتری', 'مالک', 'نام رکورد']
            elif clarification == 'last_reference':
                result.meta['clarification_options'] = ['آخرین ردیف همین فهرست', f'جدیدترین {entity_label}']
            return self._defer_policy_history(result)
        sales_contract=bool(snapshot.owner_decisions.get('sales_read_v1'))
        if (getattr(self, '_unified_sql', None) is not None and p['entity'] == 'invoice'
                and p['operation'] == 'sum' and p['role'] == 'customer' and not p['name']):
            from app.sql_agent.unified_chat import invoice_total_slots

            if invoice_total_slots(question, snapshot) is not None:
                return self._defer_policy_history(response('نام کامل کدام شرکت را در نظر دارید؟','clarify','missing_company_name'))
        if p['requested_field'] not in ('default','description') and not (sales_contract and p['requested_field'] in ('related','sales_documents','amount','notes','emails','calls','responses','unpursued','subject_rank')) and not (p['entity']=='incident' and p['role']=='record' and p['name'] and p['requested_field'] in ('identifier','status')) and not (p['entity']=='account' and p['role']=='customer' and p['name'] and p['requested_field']=='phone'):
            return self._defer_policy_history(response('خواندن این فیلد از این مسیر تأیید نشده است؛ رابطه یا شماره‌ای ساخته نشد.','unsupported','field_not_supported'))
        try:
            data,scope=None,None
            if sales_contract:
                from app.sql_agent.sales_documents import answer
                data,scope=answer(p,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event,plan.row_reference,plan.row_index,date_bounds=date_bounds)
            if data is None:data,scope=semantic_read(p,previous,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event,date_bounds=date_bounds)
        except PreparedReadCancelled:return self._cancelled_result(session_id,rid)
        except Exception as exc:
            from app.sql_agent.trace import event
            from app.sql_agent.failure_category import exception_category
            event(rid,'semantic_tool_failed',stage='semantic_tool',error_type=type(exc).__name__)
            category=exception_category(exc,'sql')
            result=response('مجوز خواندن این داده معتبر نیست.' if category=='permission_denied' else 'اجرای خواندن SQL ناموفق بود؛ این خطا ابهام در سؤال نیست.','execution_failed','semantic_tool_failed')
            result.meta['error_category']=category
            return result
        if data is None:return self._defer_policy_history(response('این ترکیب فیلد و فیلتر در ابزارهای مجاز فعلی پشتیبانی نمی‌شود؛ SQL جایگزین اجرا نشد.','unsupported','tool_contract_unavailable'))
        result=ChatResult(session_id=session_id,**data);result._policy_history_pending=True;result._semantic_snapshot=snapshot
        if result.meta.get('status')=='clarify' and result.meta.get('reason') in ('owner_ambiguous','customer_ambiguous'):
            names = list(result.meta.get('name_options') or result.meta.get('clarification_options') or
                         [item['name'] for item in result.meta.get('candidates', ()) if item.get('name')])[:5]
            if names and p.get('name'):
                result.meta['name_options'] = names
                result.meta.pop('clarification_options', None)
                result.meta.pop('candidates', None)
                context['semantic_pending'] = dict(slot='named_lookup', question=question, name=p['name'],
                    names=names, catalog_version=snapshot.catalog_version, semantic_version=snapshot.semantic_version,
                    created_turn=turn_version)
                self._sessions.commit_context(session_id, context, turn_version)
        if result.meta.get('status')=='done':
            context['clarification_count'] = 0
            if p.get('pending_action')!='preserve':context.pop('semantic_pending',None)
            if p['name']:context.setdefault('dialogue_v1',{})['subject']=dict(name=p['name'],role=p['role'],entity=p['entity'])
            if (result.meta.get('zero_result') and p.get('requested_field') not in ('notes', 'emails', 'calls', 'responses')) or (result.table and not result.table.get('rows')):
                context.pop('current_record', None)
                context.pop('row_reference', None)
            self._sessions.commit_context(session_id,context,turn_version)
            if scope is not None:result._dialogue_sql=scope
            if p['operation']=='list' and (p['limit']==1 or p['role']=='record' and p['name']):result._selected_unique_record=True
        return result

    def _personal_sql_answer_impl(self, question, session_id, rid, principal, history,
                             provider_mode, model_override, cancel_event, date_filter=None, time_filter=None,
                             *, max_tokens=None, turn_version=None, connection_profile=None, dialogue_plan=None, language_attempted=False, request_snapshot=None, emit_chunk=None):
        """Reuse dialogue routing; CRM data stays on the protected SQL agent."""
        from app.services.question_router import get_question_router, QuestionRoute
        from app.sql_agent.executor import PreparedReadCancelled
        from app.sql_agent.catalog import CatalogConfigError
        turn_policy=self._owner_policy_for_turn(connection_profile,provider_mode,model_override)

        if self._cancel_requested(cancel_event):
            return self._cancelled_result(session_id, rid)
        refused = self._readonly_policy_result(question, session_id, rid)
        if refused is not None:
            return refused
        from app.sql_agent.semantic_request import response_count_unverified
        if not getattr(turn_policy,'catalog_llm',False) and response_count_unverified(question):
            return self._defer_policy_history(ChatResult(answer='نقش شخص نام‌برده و معنای «جواب داده» روشن نیست؛ رابطهٔ پاسخ‌دهنده و پاسخ ثبت‌شده با تیکت در کاتالوگ فعال تأیید نشده است. مالکیت یا وضعیت را جای پاسخ‌دادن نمی‌گیرم و تعداد حدسی نمی‌دهم.',
                kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                meta=dict(status='unsupported',source_type='structured_request',route='CLARIFY',entity='incident',
                    reason='response_relationship_unverified',query_executed=False,request_id=rid)))
        if dialogue_plan is not None:
            if dialogue_plan.expected_version!=turn_version:
                return self._defer_policy_history(ChatResult(answer='گفتگو در این فاصله تغییر کرد؛ لطفاً پیگیری را دوباره ارسال کنید.',
                    kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                    meta=dict(status='clarify',source_type='local_context',route='CLARIFY',reason='conversation_changed',query_executed=False,request_id=rid)))
            if dialogue_plan.route in ('LOCAL','CLARIFY'):
                if dialogue_plan.route=='CLARIFY':
                    context=_snapshot_context(self._sessions.get_conversation_context(session_id))
                    had_pending=(context.pop('semantic_pending',None) is not None) if not (dialogue_plan.interpreted and dialogue_plan.interpreted.get('pending_action')=='preserve') else False
                    if dialogue_plan.reason=='number_kind_ambiguous' and request_snapshot is not None:
                        context['semantic_pending']=dict(slot='number_kind',question=question,created_turn=turn_version,
                            catalog_version=request_snapshot.catalog_version,semantic_version=request_snapshot.semantic_version)
                        had_pending=True
                    if had_pending:
                        self._sessions.commit_context(session_id,context,turn_version)
                status='done' if dialogue_plan.route=='LOCAL' else 'clarify'
                result=ChatResult(answer=dialogue_plan.answer or 'لطفاً درخواست عمومی و داده‌ای را جدا کنید یا مرجع سؤال را مشخص کنید.',kind='general' if status=='done' else 'clarification',
                    sources=[],session_id=session_id,provider='system',model='context',
                    meta=dict(status=status,source_type='local_context',route=dialogue_plan.route,
                        reason=dialogue_plan.reason,intent='CONTEXT',query_executed=False,request_id=rid))
                result._policy_history_pending=True
                return result
            if dialogue_plan.route=='SEMANTIC':
                return self._semantic_tool_answer(question,session_id,rid,principal,dialogue_plan,request_snapshot,cancel_event,turn_version)
            question=dialogue_plan.question
            if dialogue_plan.route in ('CAPABILITIES','CONCEPT','OWNER_FIELD'):
                from app.sql_agent.catalog_answers import catalog_response
                snapshot=request_snapshot
                if snapshot is None:
                    snapshot,blocked=self._sql_agent_sources(session_id,rid,access_grant=principal.sql_grant)
                    if blocked is not None:return blocked
                result=ChatResult(session_id=session_id,**catalog_response(snapshot,dialogue_plan.route,question,dialogue_plan.target_entity,rid))
                context=_snapshot_context(self._sessions.get_conversation_context(session_id))
                if context.pop('semantic_pending',None) is not None:
                    self._sessions.commit_context(session_id,context,turn_version)
                result._policy_history_pending=True
                return result
        general_route=None
        if getattr(principal,'general_chat_enabled',False) and getattr(principal,'auth_source','')=='local_owner_session':
            from app.services.current_message_intent import current_message_route
            general_route=dialogue_plan.route if dialogue_plan else current_message_route(question)
            pending=(_snapshot_context(self._sessions.get_conversation_context(session_id)).get('semantic_pending') or {})
            if (pending.get('slot')=='owner_name' and question.strip() in pending.get('names',()) and
                    (dialogue_plan is None or _pending_is_live(pending,turn_version))):
                general_route='DATA'
            if general_route in ('GENERAL_CHAT','CLARIFY') and not (dialogue_plan and dialogue_plan.interpreted and dialogue_plan.interpreted.get('pending_action')=='preserve'):
                context=_snapshot_context(self._sessions.get_conversation_context(session_id))
                if context.pop('semantic_pending',None) is not None:
                    self._sessions.commit_context(session_id,context,turn_version)
            if general_route=='GENERAL_CHAT':
                from app.services.public_payload import public_record_risk
                guard=(_snapshot_context(self._sessions.get_conversation_context(session_id)).get('dialogue_v1') or {}).get('record_guard')
                if public_record_risk(question,guard):
                    return self._defer_policy_history(ChatResult(answer='این پیام ممکن است شامل اطلاعات رکورد باشد؛ برای توضیح همان تیکت از «این تیکت را توضیح بده» استفاده کنید. متن به مدل عمومی ارسال نشد.',
                        kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                        meta=dict(status='clarify',route='CLARIFY',reason='public_record_value_blocked',query_executed=False,request_id=rid)))
                return self._answer_general(question,[],session_id,max_tokens=max_tokens,
                    current_message_only=True,owner_policy=turn_policy,
                    request_id=rid,cancel_event=cancel_event,public_window=dialogue_plan.window if dialogue_plan else None,emit_chunk=emit_chunk)
            if general_route=='CLARIFY':
                return self._defer_policy_history(ChatResult(answer='لطفاً سؤال عمومی و درخواست داده واقعی CRM را جدا بپرسید، یا رکورد و فیلتر موردنظر را روشن کنید؛ هیچ مدل یا SQL اجرا نشد.',
                    kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                    meta={'status':'clarify','route':'CLARIFY','reason':'general_data_ambiguous','query_executed':False,'request_id':rid}))
            from datetime import datetime,timezone
            if datetime.now(timezone.utc)>=principal.sql_grant.expires_at:
                return self._defer_policy_history(ChatResult(answer='مجوز زمانی اجرای SQL پایان یافته است؛ تمدید صریح مالک لازم است. گفتگوی عمومی همچنان قابل استفاده است.',
                    kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                    meta={'status':'unsupported','route':'SQL_AGENT','reason':'sql_authorization_expired','query_executed':False,'request_id':rid}))
        from app.sql_agent.trace import stage_timer
        with stage_timer(rid,'routing'):
            if getattr(turn_policy,'catalog_llm',False) and dialogue_plan and dialogue_plan.route=='ROW_DETAIL':
                from app.services.question_router import RouteDecision
                decision=RouteDecision(QuestionRoute.SQL_AGENT,1.0,'validated model record reference')
            else:
                decision = get_question_router().classify(question, history=history, allow_data_lookup=False)
        if general_route=='DATA' and decision.route is QuestionRoute.GENERAL:
            from app.services.question_router import RouteDecision
            decision=RouteDecision(QuestionRoute.SQL_AGENT,1.0,'current message requires data contract')
        # The authorized catalog, not the ticket-only classifier vocabulary,
        # decides whether a clear CRM question can use the generic pipeline.
        from app.sql_agent.semantic_request import entities, parse_request
        context_before = _snapshot_context(self._sessions.get_conversation_context(session_id))
        pending = context_before.get('semantic_pending') or {}
        if (getattr(principal,'general_chat_enabled',False) and pending and
                (type(pending.get('created_turn')) is not int or not _pending_is_live(pending,turn_version))):
            context_before.pop('semantic_pending',None);pending={}
            self._sessions.commit_context(session_id,context_before,turn_version)
        snapshot = None
        if pending or decision.route is not QuestionRoute.GENERAL or dialogue_plan and dialogue_plan.route=='ROW_DETAIL' or re.search(r'(?:چیست|چیه|یعنی چه|یعنی چی|توضیح بده)[؟?!.،, ]*$',question):
            snapshot, blocked = self._sql_agent_sources(session_id, rid, snapshot=request_snapshot, access_grant=principal.sql_grant)
            if blocked is not None:
                return blocked
            if dialogue_plan and dialogue_plan.route=='ROW_DETAIL':
                from app.sql_agent.incident_natural import read_ordinal
                try:
                    policy=turn_policy
                    analyze=(getattr(policy,'catalog_llm',False) is True and dialogue_plan.row_mode in ('advice','summary'))
                    data=read_ordinal(dialogue_plan.row_reference,dialogue_plan.row_index,snapshot,
                        self._settings,self._sql_agent()._executor,rid,cancel_event,mode='detail' if analyze else dialogue_plan.row_mode,session_id=session_id)
                    if analyze:
                        from app.sql_agent.record_analysis import analyze_current
                        data=analyze_current(data,question,dialogue_plan.row_reference,dialogue_plan.row_index,snapshot,
                            self._settings,self._sql_agent()._executor,policy,profile=connection_profile,rid=rid,cancel_event=cancel_event)
                    result=ChatResult(session_id=session_id,**data)
                except PreparedReadCancelled:
                    return self._cancelled_result(session_id,rid)
                except CatalogConfigError as exc:
                    result=ChatResult(answer=str(exc),kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                        meta=dict(status='clarify',reason='row_reference_clarify',query_executed=False,request_id=rid))
                except ModelServiceError as exc:
                    from app.sql_agent.failure_category import exception_category
                    result=ChatResult(answer=str(exc),kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                        meta=dict(status='timeout' if exc.status_code==504 else 'generation_failed',error_category=exception_category(exc,'provider'),reason='record_analysis_failed',code=exc.code,request_id=rid))
                except Exception as exc:
                    from app.sql_agent.catalog import SqlAccessDenied
                    reason=('note_access_denied' if isinstance(exc,(SqlAccessDenied,PermissionError)) or getattr(exc,'reason','')=='permission' else
                            'note_timeout' if isinstance(exc,TimeoutError) or getattr(exc,'reason','')=='timeout' else 'note_read_error')
                    if dialogue_plan.row_mode=='note':
                        return self._defer_policy_history(ChatResult(answer={'note_access_denied':'دسترسی خواندن یادداشت مجاز نیست.','note_timeout':'مهلت خواندن یادداشت پایان یافت.','note_read_error':'خواندن یادداشت با خطا متوقف شد.'}[reason],kind='clarification',sources=[],session_id=session_id,provider='system',model='',meta=dict(status='timeout' if reason=='note_timeout' else 'execution_failed',reason=reason,query_executed=False,request_id=rid)))
                    result=ChatResult(answer='جزئیات این ردیف خوانده نشد؛ مرجع، مجوز، نسخه منابع یا مهلت را بررسی و فهرست را دوباره درخواست کنید.',
                        kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                        meta=dict(status='execution_failed',error_category='permission_denied' if reason=='note_access_denied' else 'sql_error',reason='analysis_data_read_failed' if analyze else 'row_read_unavailable',query_executed=False,request_id=rid))
                result._policy_history_pending=True
                return result
            semantic_store=getattr(self,'_semantic_catalog_store',None)
            declared=entities(question,semantic_store.base) if semantic_store is not None else ()
            _allowed_sales_routes = (
                QuestionRoute.OPPORTUNITY_COUNT_SQL,
                QuestionRoute.OPPORTUNITY_LIST_SQL,
                QuestionRoute.LEAD_COUNT_SQL,
                QuestionRoute.LEAD_LIST_SQL,
            )
            from app.sql_agent.owner_scope import catalog_request
            account_contract=catalog_request(question,snapshot) if declared and declared[0]=='account' else None
            account_list=bool(account_contract and account_contract['entity']=='account' and account_contract['operation']=='list')
            if (declared and declared[0]!='incident' and not account_list
                    and declared[0] not in (snapshot.chat_entities or tuple(snapshot.sources))
                    and decision.route not in _allowed_sales_routes):
                label=semantic_store.base.sources[declared[0]].get('semantic',{}).get('label_fa') or declared[0]
                return self._defer_policy_history(ChatResult(answer=label+' در این نسخه فعال نیست؛ انتخاب آن در پنل فقط پیش‌نویس می‌سازد و مجوز خواندن تازه ایجاد نمی‌کند.',
                    kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                    meta=dict(status='unsupported',reason='catalog_entity_inactive',query_executed=False,request_id=rid)))
            if semantic_store is not None and 'incident' not in snapshot.sources and 'incident' in entities(question,semantic_store.base):
                return self._defer_policy_history(ChatResult(answer='منبع تیکت در کاتالوگ غیرفعال است؛ هیچ SQL یا مدل اجرا نشد.',
                    kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                    meta=dict(status='unsupported',reason='catalog_source_disabled',query_executed=False,request_id=rid)))
            from app.sql_agent.semantic_request import definition_entity
            if definition_entity(question,snapshot):
                from app.services.question_router import RouteDecision
                decision=RouteDecision(QuestionRoute.DEFINITION,1.0,'catalog concept only')
        context_before = _snapshot_context(self._sessions.get_conversation_context(session_id))
        pending = context_before.get('semantic_pending') or {}
        from app.sql_agent.semantic_request import norm
        reply = norm(question).strip(' ؟?')
        if pending and snapshot is not None and pending.get('semantic_version',snapshot.semantic_version)!=snapshot.semantic_version:
            context_before.pop('semantic_pending',None);self._sessions.commit_context(session_id,context_before,turn_version)
            return self._defer_policy_history(ChatResult(answer='نسخه کاتالوگ از زمان سؤال قبلی تغییر کرده است؛ سؤال را دوباره بپرسید.',
                kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                meta=dict(status='clarify',reason='pending_catalog_changed',query_executed=False,request_id=rid)))
        if not pending and reply in ('مالک','مشتری','مسئول','نام رکورد'):
            return self._defer_policy_history(ChatResult(answer='لطفاً سؤال کامل و نام موردنظر را بنویسید؛ سؤال نام‌داری برای ادامه در این گفتگو ندارم.',
                kind='clarification',sources=[],session_id=session_id,provider='system',model='',
                meta={'status':'clarify','reason':'role_without_question','query_executed':False,'llm_calls':0,'data_reads':0,'request_id':rid}))
        continuation=_semantic_continuation(question,pending,snapshot,turn_version) if snapshot is not None else None
        if continuation:
            question = continuation
            context_before.pop('semantic_pending',None)
            self._sessions.commit_context(session_id,context_before,turn_version)
            decision = get_question_router().classify(question, history=None, allow_data_lookup=False)
        elif pending:
            # A new topic consumes no filters from the earlier question.
            context_before.pop('semantic_pending',None)
            self._sessions.commit_context(session_id,context_before,turn_version)
        known_entities = entities(question,snapshot) if snapshot is not None else ()
        from app.sql_agent.trace import event, fingerprint
        from app.services.question_router import reference_question_kind, explicit_ticket_field_request, _norm
        context = _snapshot_context(self._sessions.get_conversation_context(session_id))
        reference = context.get('last_record') or {}
        event(rid, 'semantic_context', session_hash=fingerprint(session_id), input_hash=fingerprint(question),
              normalized_hash=fingerprint(_norm(question)), reference_present=bool(reference.get('id')),
              reference_entity=reference.get('entity'), reference_hash=fingerprint(reference.get('id')) if reference.get('id') else None,
              reference_request_id=reference.get('source_request_id'))
        event(rid, 'selected_route', route=decision.route.value, reason=decision.reason)
        logger.info("[CHAT] local_dispatch request_id=%s classifier_route=%s",
                    rid or "-", decision.route.value)
        requested_model = str(model_override or getattr(self._settings, 'ollama_model', ''))
        from app.sql_agent.owner_scope import owner_scope_active, request_stop, temporal_stop, PAYLOAD_MESSAGE
        owner_scope=owner_scope_active(principal)
        def owner_stop(reason,message):
            return self._defer_policy_history(ChatResult(answer=message,kind='clarification',sources=[],
                session_id=session_id,provider='system',model='',meta={'source_type':'owner_scope',
                'status':'unsupported','reason':reason,'query_executed':False,'request_id':rid,
                'llm_calls':0,'data_reads':0,'sql_agent_invoked':False}))
        def language_fallback(request):
            from app.sql_agent.language_interpreter import contract,interpret,canonical,row_target
            from dataclasses import replace
            from app.sql_agent.trace import request_remaining
            policy=turn_policy
            try:
                remaining=request_remaining(float(self._settings.stream_buffer_timeout_seconds))
                if remaining<=0:raise ModelServiceError('REQUEST_DEADLINE','مهلت درخواست پایان یافت.',504)
                safe_request=contract(question,snapshot,dialogue_plan)
                proposal=interpret(policy,safe_request,snapshot=snapshot,rid=rid,timeout=remaining,cancel_event=cancel_event)
                if request_remaining(1)<=0:raise ModelServiceError('REQUEST_DEADLINE','مهلت درخواست پایان یافت.',504)
                rewritten=canonical(proposal,safe_request,snapshot,dialogue_plan)
                row=row_target(proposal,safe_request,dialogue_plan)
            except Exception as exc:
                if self._cancel_requested(cancel_event):return self._cancelled_result(session_id,rid)
                code=getattr(exc,'code','INTERPRETATION_FAILED')
                if not isinstance(code,str) or not re.fullmatch(r'[A-Z_]{1,64}',code):code='INTERPRETATION_FAILED'
                return ChatResult(answer='تفسیر درخواست کامل دریافت نشد؛ هیچ SQL اجرا نشد. سؤال را روشن‌تر بنویسید یا دوباره تلاش کنید.',
                    kind='clarification',sources=[],session_id=session_id,provider=policy.profile['provider'],model=policy.profile['model'],
                    meta=dict(status='timeout' if 'TIMEOUT' in code or 'DEADLINE' in code else 'generation_failed',
                        source_type='language_interpretation',route='CLARIFY',code=code,request_id=rid,query_executed=False))
            if row is not None:
                plan=replace(dialogue_plan,route='ROW_DETAIL',row_index=row[0],row_mode=row[1])
                result=self._personal_sql_answer_impl(question,session_id,rid,principal,history,provider_mode,model_override,
                    cancel_event,date_filter,time_filter,max_tokens=max_tokens,turn_version=turn_version,
                    connection_profile=connection_profile,dialogue_plan=plan,language_attempted=True,request_snapshot=snapshot)
                result._interpreted_row_plan=plan
                result.meta.update(interpretation_attempts=1,interpreter_provider=policy.profile['provider'],interpreter_model=policy.profile['model'])
                return result
            if rewritten is None:
                if request and request.issue:return None
                text=('می‌خواهید همین فهرست تیکت‌ها را مرتب، فیلتر یا خلاصه کنید؟' if dialogue_plan and dialogue_plan.sql else
                    'منظورتان راهنمای کار با CRM است یا خواندن اطلاعات؟ برای خواندن، نوع اطلاعات و شرط را مشخص کنید.')
                result=owner_stop('language_ambiguous',text);result.meta.update(status='clarify',route='CLARIFY',interpretation_attempts=1)
                return result
            plan=replace(dialogue_plan,question=rewritten,route='DATA') if dialogue_plan else None
            result=self._personal_sql_answer_impl(rewritten,session_id,rid,principal,history,provider_mode,model_override,
                cancel_event,date_filter,time_filter,max_tokens=max_tokens,turn_version=turn_version,
                connection_profile=connection_profile,dialogue_plan=plan,language_attempted=True,request_snapshot=snapshot)
            result.meta.update(interpretation_attempts=1,interpreter_provider=policy.profile['provider'],interpreter_model=policy.profile['model'])
            return result
        if owner_scope:
            temporal_rejection = temporal_stop(question, date_filter, time_filter,
                whole_period=getattr(turn_policy,'catalog_llm',False) is True and snapshot.owner_decisions.get('creation_time',{}).get('period_end')=='next_period_start')
            if temporal_rejection:
                return owner_stop(*temporal_rejection)
        ticket_field = explicit_ticket_field_request(question)
        if ticket_field:
            if snapshot is None:
                snapshot, blocked = self._sql_agent_sources(session_id,rid,access_grant=principal.sql_grant)
                if blocked is not None:return blocked
            if self._settings.sql_agent_max_rows < 2:
                return self._defer_policy_history(ChatResult(answer='سقف خواندن فعلی برای احراز یکتایی شمارهٔ تیکت کافی نیست؛ هیچ پرس‌وجویی اجرا نشد.',
                    kind='clarification',sources=[],session_id=session_id,provider='system',model='catalog',
                    meta={'status':'clarify','reason':'ticket_lookup_bound_insufficient','query_executed':False,'request_id':rid}))
            record_range = self._resolve_range(question,date_filter,session_id,turn_version,time_filter=time_filter)
            if (not ticket_field['complete'] or record_range.start or record_range.empty
                    or record_range.needs_clarification):
                return self._defer_policy_history(ChatResult(answer='قیود اضافی یا فیلتر زمانی این درخواست تأیید نشده است؛ هیچ قیدی حذف و هیچ پرس‌وجویی اجرا نشد.',
                    kind='clarification',sources=[],session_id=session_id,provider='system',model='catalog',
                    meta={'status':'clarify','reason':'ticket_field_scope_unverified','query_executed':False,'request_id':rid}))
            result = self._personal_record_followup(ticket_field['kind'],
                {'entity':'incident','catalog_version':snapshot.catalog_version},snapshot,session_id,rid,
                question=question,cancel_event=cancel_event,ticket_number=ticket_field['ticket'])
            result.meta['conversation_context_commit'] = self._commit_conversation_context(
                session_id,result,turn_version,source_snapshot=snapshot)
            # Use the same immutable result identity as list/ordinal tools.
            # Duplicate/missing/failed key reads do not establish a current.
            result._semantic_snapshot=snapshot
            result._selected_unique_record=(result.meta.get('status')=='done'
                and len((result.table or {}).get('rows') or [])==1)
            return result
        reference_kind = reference_question_kind(question)
        if (decision.route is QuestionRoute.CLARIFY and reference_kind is None and not known_entities and not getattr(principal,'general_chat_enabled',False)
                and not parse_request(question,snapshot).issue):
            return self._defer_policy_history(ChatResult(
                answer="لطفاً مشخص کنید چه اطلاعاتی از کدام بخش CRM می‌خواهید و چه فیلتری مدنظر است.",
                kind="clarification", sources=[], session_id=session_id, provider='system', model='',
                meta={"source_type": "general", "route": "CLARIFY", "status": "clarify",
                      "query_executed": False, "request_id": rid, "requested_model": requested_model}))
        if decision.route is QuestionRoute.GENERAL and reference_kind is None:
            if decision.reason in ('greeting','wellbeing') or _is_capability_question(question, decision):
                greeting = decision.reason in ('greeting','wellbeing')
                answer = ("ممنون، آماده‌ام کمک کنم. می‌توانید دربارهٔ اطلاعات مجاز CRM سؤال بپرسید."
                          if decision.reason=='wellbeing' else
                          "سلام! من دستیار فارسی CRM لوناتک هستم. سؤال خود را دربارهٔ اطلاعات مجاز CRM بپرسید."
                          if greeting else _format_capabilities_answer(local_sql_only=True))
                result = ChatResult(answer=answer, kind="general", sources=[], session_id=session_id,
                                    provider="system", model="catalog", meta={"category": decision.reason if greeting else "capabilities"})
                result._policy_history_pending = True
            else:
                if owner_scope:
                    return owner_stop('provider_payload_unverified',PAYLOAD_MESSAGE)
                result = self._answer_general(
                    question, history, session_id, max_tokens=self._max_tokens_for_question(question, max_tokens),
                    provider_mode=provider_mode, model_override=model_override, request_id=rid,
                    connection_profile=connection_profile, current_message_only=True)
            result.meta = {**(result.meta or {}), "source_type": "general", "route": "GENERAL",
                           "status": "done", "query_executed": False, "request_id": rid,
                           "requested_model": requested_model}
            event(rid, 'response_source', source='system' if result.provider=='system' else 'general_model')
            return result
        # Do not enable the router's legacy SQL/Task/RAG handlers for this identity.
        if snapshot is None:
            snapshot, blocked = self._sql_agent_sources(session_id,rid,access_grant=principal.sql_grant)
            if blocked is not None:return blocked
        from app.sql_agent.amount_request import answer_amount
        from app.sql_agent.executor import PreparedReadCancelled
        try:
            amount=answer_amount(question,reference,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event)
        except PreparedReadCancelled:
            return self._cancelled_result(session_id,rid)
        if amount is not None:
            result=ChatResult(session_id=session_id,**amount)
            result._policy_history_pending=True
            result.meta['context_status']='unchanged'
            return result
        if decision.route in (QuestionRoute.DEFINITION, QuestionRoute.SCHEMA_OVERVIEW):
            answer = (_format_schema_overview(snapshot) if decision.route is QuestionRoute.SCHEMA_OVERVIEW
                      else _definition_answer(question, snapshot=snapshot))
            result=ChatResult(answer=answer, kind='definition', sources=[], session_id=session_id,
                provider='system', model='catalog', meta={'source_type':'definition','route':decision.route.value,
                    'intent':'DEFINITION','status':'done','query_executed':False,'request_id':rid})
            result._policy_history_pending=True
            return result
        if reference_kind is not None:
            return self._personal_record_followup(reference_kind, reference, snapshot, session_id, rid,
                                                  question=question, cancel_event=cancel_event)
        if owner_scope and getattr(principal,'catalog_questions',False):
            from app.sql_agent.local_role_read import incident_role
            from app.core.text_normalization import original_span
            customer_role=incident_role(question)
            if customer_role and customer_role['role']=='مشتری':
                role_text=original_span(question,*customer_role['role_span'])
                if role_text:question=question.replace(role_text,'شرکت',1)
        prepared = get_question_router().match_prepared(question, decision,
            status_templates=getattr(self._settings,'pilot_incident_status_templates',False),
            account_customer=any(r['name']=='incident_customer_account' for r in snapshot.relationships),owner_open=owner_scope)
        if owner_scope and getattr(principal,'catalog_questions',False) and date_filter in (None,'','all') and (time_filter is None or getattr(time_filter,'preset','all')=='all' and not getattr(time_filter,'start',None) and not getattr(time_filter,'end',None)):
            from app.sql_agent.owner_tools import customer_read
            try:
                scoped=customer_read(question,dialogue_plan,prepared,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event)
            except PreparedReadCancelled:return self._cancelled_result(session_id,rid)
            except Exception:
                scoped=(dict(answer='خواندن دامنهٔ مشتری انجام نشد؛ فیلتر، مرجع یا دسترسی را بررسی کنید.',kind='clarification',sources=[],provider='system',model='',meta=dict(status='execution_failed',reason='customer_scope_unavailable',query_executed=False)),None)
            if scoped is not None:
                data,scope=scoped;result=ChatResult(session_id=session_id,**data);result._policy_history_pending=True
                result._semantic_snapshot=snapshot
                if scope is not None:result._dialogue_sql=scope
                return result
        if owner_scope and getattr(principal,'catalog_questions',False):
            from app.sql_agent.local_role_read import incident_role,answer_owner
            from app.core.text_normalization import original_span
            scope=incident_role(question)
            if scope and scope['role']=='مشتری':
                a,b=scope['role_span']
                original_role=original_span(question,a,b)
                if original_role:question=question.replace(original_role,'شرکت',1)
            try:
                from app.sql_agent.linked_leads import answer_linked_leads
                owned=answer_linked_leads(question,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event)
                if owned is None:
                    owned=answer_owner(question,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event)
            except PreparedReadCancelled:
                return self._cancelled_result(session_id,rid)
            except Exception:
                owned=dict(answer='خواندن اطلاعات CRM انجام نشد؛ خطای اعتبارسنجی، اتصال یا مهلت اجرا رخ داد.',
                    kind='prepared_sql_unavailable',sources=[],provider='system',model='',
                    meta={'status':'execution_failed','source_type':'prepared_sql','query_executed':False,'request_id':rid})
            if owned is not None:
                scope_info = owned.pop('scope', None)
                result=ChatResult(session_id=session_id,**owned)
                if scope:
                    result.meta.setdefault('entity','incident')
                    result._semantic_snapshot=snapshot
                if scope_info is not None:
                    result._dialogue_sql = scope_info
                result._policy_history_pending=True
                context_before.pop('semantic_pending',None)
                if result.meta.get('candidates') and scope:
                    context_before['semantic_pending']=dict(question=question,slot='role_disambiguation',name=scope['name'],
                        candidates=result.meta['candidates'],names=result.meta.get('name_options') or [c['name'] for c in result.meta['candidates']],
                        catalog_version=snapshot.catalog_version,semantic_version=snapshot.semantic_version,
                        source_request_id=rid,created_turn=turn_version,created_at=time.time(),expires_at=time.time()+900)
                elif result.meta.get('name_options') and scope:
                    context_before['semantic_pending']=dict(question=question,slot='owner_name',name=scope['name'],
                        names=result.meta['name_options'],catalog_version=snapshot.catalog_version,source_request_id=rid,created_turn=turn_version)
                    context_before['semantic_pending']['semantic_version']=snapshot.semantic_version
                elif scope and result.meta.get('reason') in ('owner_not_found','owner_ambiguous','entity_not_found','customer_not_found'):
                    context_before['semantic_pending']=dict(question=question,slot='owner_correction',name=scope['name'],
                        catalog_version=snapshot.catalog_version,semantic_version=snapshot.semantic_version,
                        source_request_id=rid,created_turn=turn_version)
                self._sessions.commit_context(session_id,context_before,turn_version)
                if getattr(principal,'general_chat_enabled',False):
                    from app.services.conversation_flow import validated_sql
                    result._dialogue_sql=validated_sql(question,snapshot,result.meta)
                return result
        from app.sql_agent.trace import event, fingerprint
        from app.services.question_router import _norm
        prepared = get_question_router().match_prepared(question, decision,
            status_templates=getattr(self._settings, 'pilot_incident_status_templates', False),
            account_customer=any(r['name']=='incident_customer_account' for r in snapshot.relationships),owner_open=owner_scope)
        event(rid, 'template_match' if prepared else 'template_miss',
              template_id=prepared['template_id'] if prepared else None,
              selected_route=decision.route.value, input_hash=fingerprint(question), normalized_hash=fingerprint(_norm(question)))
        req_model = str(model_override or getattr(self._settings, 'ollama_model', ''))
        def clarify(message):
            return self._defer_policy_history(ChatResult(answer=message, kind="clarification", sources=[], session_id=session_id,
                              meta={"source_type": "sql_agent", "status": "clarify",
                                    "query_executed": False, "request_id": rid,
                                    "provider": "system", "model": "", "requested_model": req_model},
                              provider="system", model=""))
        semantic_request = parse_request(question,snapshot) if prepared is None else None
        if (owner_scope and getattr(principal,'general_chat_enabled',False) and prepared is None and not language_attempted
                and (semantic_request and (not semantic_request.entity or semantic_request.issue=='filter_unsupported'
                    or semantic_request.issue=='role_ambiguous' and re.search(r'مرتب|اولویت|خلاصه|دسته|تفکیک',question)))):
            interpreted=language_fallback(semantic_request)
            if interpreted is not None:return interpreted
            language_attempted=True
        if semantic_request and semantic_request.issue:
            result = clarify(semantic_request.message)
            status = ('clarify' if semantic_request.slot else 'unsupported')
            result.meta.update(route='CLARIFY',status=status,reason=semantic_request.issue,
                               source_type='structured_request',response_source='policy',sql_agent_invoked=False,
                               entity=semantic_request.entity)
            context_before.pop('semantic_pending',None)
            if semantic_request.slot and status=='clarify':
                context_before['semantic_pending'] = dict(question=question,slot=semantic_request.slot,
                    name=semantic_request.unresolved_name,entity=semantic_request.entity,
                    catalog_version=snapshot.catalog_version,source_request_id=rid,created_turn=turn_version)
                context_before['semantic_pending']['semantic_version']=snapshot.semantic_version
                if semantic_request.slot=='role':
                    result.meta['clarification_options']=['مشتری','مالک','نام رکورد']
                elif semantic_request.slot=='priority_confirmation':
                    result.meta['confirmation_options']=['بله','نه']
            self._sessions.commit_context(session_id,context_before,turn_version)
            return result
        from app.services.timefilter import has_temporal_filter
        temporal_scope=bool(has_temporal_filter(question) or date_filter not in (None,'','all') or
            time_filter is not None and (getattr(time_filter,'start',None) or getattr(time_filter,'end',None) or
                                        getattr(time_filter,'preset','all') not in (None,'all')))
        if owner_scope and getattr(principal,'catalog_questions',False) and not temporal_scope:
            from app.sql_agent.incident_natural import answer_list
            request=semantic_request or parse_request(question,snapshot)
            try:
                natural=(answer_list(request,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event,question=question)
                    if prepared is None or request.sort_by or getattr(self,'_semantic_catalog_store',None) is not None else None)
            except PreparedReadCancelled:return self._cancelled_result(session_id,rid)
            except CatalogConfigError as exc:return clarify(str(exc))
            except Exception:
                natural=dict(answer='خواندن فهرست تیکت انجام نشد؛ خطای اعتبارسنجی، اتصال یا مهلت رخ داد.',
                    kind='prepared_sql_unavailable',sources=[],provider='system',model='',
                    meta=dict(status='execution_failed',query_executed=False,request_id=rid))
            if natural is not None:
                result=ChatResult(session_id=session_id,**natural);result._policy_history_pending=True
                result._semantic_snapshot=snapshot
                if result.meta.get('status')=='done':
                    from app.services.conversation_flow import validated_sql
                    result._dialogue_sql=validated_sql(question,snapshot,result.meta)
                return result
        if (owner_scope and getattr(principal,'catalog_questions',False) and semantic_request is not None
                and not temporal_scope):
            from app.sql_agent.local_name_read import answer_name_request
            try:
                named=answer_name_request(semantic_request,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event)
            except PreparedReadCancelled:
                return self._cancelled_result(session_id,rid)
            except Exception:
                return ChatResult(answer='خواندن با فیلتر نام انجام نشد؛ خطای اعتبارسنجی، اتصال یا مهلت اجرا را بررسی کنید.',
                    kind='prepared_sql_unavailable',sources=[],session_id=session_id,provider='system',model='',
                    meta={'status':'execution_failed','source_type':'prepared_sql','query_executed':False,'request_id':rid})
            if named is not None:
                result=ChatResult(session_id=session_id,**named)
                result._policy_history_pending=True
                result.meta['context_status']=self._commit_conversation_context(session_id,result,turn_version,source_snapshot=snapshot)
                return result
        if owner_scope:
            from app.sql_agent.owner_scope import bounded_sales_count,bounded_catalog_count
            stopped=None if temporal_scope else request_stop(semantic_request,prepared,
                bounded_sales=bounded_sales_count(semantic_request,snapshot),
                catalog_count=getattr(getattr(self._sql_agent(),'_profile_factory',None),'catalog_llm',False) is True
                    and bounded_catalog_count(semantic_request or parse_request(question,snapshot),snapshot))
            if stopped is not None:
                return owner_stop(*stopped)
        if semantic_request is not None and not temporal_scope:
            from app.sql_agent.owner_tools import sales_read
            try:data=sales_read(semantic_request,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event)
            except PreparedReadCancelled:return self._cancelled_result(session_id,rid)
            except Exception:
                data=dict(answer='پرس‌وجوی فروش انجام نشد؛ نتیجهٔ خالی یا عدد جایگزین ساخته نشد.',kind='clarification',sources=[],provider='system',model='',meta=dict(status='execution_failed',reason='sales_read_failed',query_executed=False,request_id=rid))
            if data is not None:
                from app.services.conversation_flow import validated_sql
                result=ChatResult(session_id=session_id,**data);result._policy_history_pending=True
                result._semantic_snapshot=snapshot;result._dialogue_sql=validated_sql(question,snapshot,result.meta)
                return result
        if prepared and prepared['method'] == 'clarify_open_incidents':
            result = clarify('منظورتان از «باز»، تیکت‌های «فعال» است؟ تعریف کسب‌وکاری «باز» هنوز تأیید نشده و شمارش اجرا نشد. برای شمارش وضعیت ثبت‌شدهٔ فعال بپرسید «چند تیکت فعال داریم؟».')
            result.meta.update(source_type='structured_request', response_source='policy', route='CLARIFY',
                               template_id=prepared['template_id'], intent='CLARIFY',
                               reason='open_definition_unverified', sql_agent_invoked=False)
            event(rid, 'response_source', source='policy', status='clarify')
            return result
        count_scope = (None if (semantic_request and semantic_request.entity) or prepared and (
                       prepared.get('account_only') or prepared['method'] in ('incident_status_summary', 'count_active_incidents','count_open_incidents','list_open_incidents'))
                       else get_question_router().incident_count_scope(question, decision))
        if count_scope:
            role = count_scope['role']
            if role == 'ambiguous':
                result = clarify('منظورتان تیکت‌های این نام به‌عنوان مشتری است یا به‌عنوان مالک تیکت؟ لطفاً نقش را صریح مشخص کنید؛ هیچ پرس‌وجویی اجرا نشد.')
                reason = 'count_role_ambiguous'
            elif role == 'owner':
                result = clarify('شمارش بر اساس مالک به نگاشت تأییدشدهٔ هویت و مالک CRM نیاز دارد؛ این مسیر هنوز فعال نیست و شمارش مشتری یا کل جایگزین نشد.')
                result.meta['status'] = 'unsupported'
                reason = 'owner_count_unverified'
            elif not count_scope['eligible']:
                result = clarify('نام مشتری و شرط‌های این درخواست در قالب محدود شمارش مشتری قابل پوشش نیستند؛ نام و نقش را روشن کنید. هیچ شرطی حذف و هیچ شمارش کلی اجرا نشد.')
                result.meta['status'] = 'unsupported'
                reason = 'customer_count_filter_unsupported'
            else:
                result = None
            if result is not None:
                result.meta.update(route='CLARIFY', reason=reason, source_type='structured_request',
                                   response_source='policy', sql_agent_invoked=False)
                event(rid, 'count_scope_rejected', role=role, reason=reason)
                return result
        # The legacy classifier also calls qualified/named latest questions
        # "candidate". A template miss is not permission to forget that scope
        # in generation. Only unscoped, supported requests may proceed below.
        candidate = (decision.params or {}).get('name') or ''
        if (prepared is None and decision.route is QuestionRoute.INCIDENT_LATEST_ENTITY_SQL
                and candidate.split() and candidate.split()[0] not in ('با','بدون','دارای','که','در','از','تا','برای')):
            result = clarify('این پرسش هم مرجع نام‌دار و هم شرطی خارج از الگوی قطعی دارد. حفظ شناسه و تمام شرط‌ها در مسیر مولد این حالت هنوز پشتیبانی نشده است؛ نام کامل و نوع مرجع مشتری را روشن کنید. هیچ فیلتر حذف و هیچ فهرست عمومی جایگزین نشد.')
            result.meta.update(source_type='structured_request',response_source='policy',route='CLARIFY',
                               intent='CLARIFY',status='unsupported',reason='customer_scope_unproven',sql_agent_invoked=False)
            return result
        if any(word in question for word in ("پاسخ نگرفته", "پاسخ‌نگرفته", "بی پاسخ", "بی‌پاسخ")):
            return clarify("محل و معیار پاسخ واقعی در CRM هنوز تأیید نشده است؛ فعلاً می‌توان تیکت‌ها را با وضعیت و اولویت ثبت‌شده فهرست کرد.")
        if any(word in question for word in ("همین", "این‌ها", "اینها", "این تیکت", "این سرنخ")):
            return clarify("پیگیری روی مجموعهٔ قبلی هنوز به شناسه‌های نتیجه مقید نشده است؛ لطفاً سؤال مستقل با فیلتر صریح بپرسید. هیچ پرس‌وجوی تازه‌ای اجرا نشد.")
        lead_options=snapshot.sources.get('lead', {}).get('option_values', {})
        if ("سرنخ" in question and ("تبدیل" in question or ("باز" in question and 'StateCode' not in lead_options))):
            return clarify("معنای وضعیت باز و معیار تبدیل سرنخ در این نصب هنوز تأیید نشده است؛ فهرست سرنخ با کدهای وضعیت ثبت‌شده قابل درخواست است.")
        from app.services.timefilter import resolve_effective_range, EffectiveRange, has_temporal_filter
        effective_range = resolve_effective_range(question, date_filter,
            custom_start=getattr(time_filter, 'start', None), custom_end=getattr(time_filter, 'end', None),
            week_start=getattr(principal, 'week_start', 5),whole_period=getattr(turn_policy,'catalog_llm',False) is True and snapshot.owner_decisions.get('creation_time',{}).get('period_end')=='next_period_start')
        if effective_range.needs_clarification or (has_temporal_filter(question) and not effective_range.start):
            return clarify('بازهٔ زمانی مشخص نیست؛ تاریخ شروع و پایان یا یک بازهٔ مشخص را بیان کنید. هیچ پرس‌وجویی اجرا نشد.')
        selected_date = date_filter not in (None, '', 'all') or (
            time_filter is not None and (getattr(time_filter,'start',None) or getattr(time_filter,'end',None)
                or getattr(time_filter,'preset','all') not in (None,'all')))
        if effective_range.start or selected_date:
            relevant = ([snapshot.sources[prepared['domain']]] if prepared and prepared['domain'] in snapshot.sources
                        else [snapshot.sources[k] for k in known_entities if 'CreatedOn' in snapshot.sources[k]['columns']])
            if (not effective_range.start or not relevant or
                    any(s.get('crm_semantics', {}).get('timezone') != 'UTC' for s in relevant) or
                    getattr(time_filter, 'field', None) not in (None, '', 'created_on')):
                result = clarify(f"{effective_range.display() or 'فیلتر زمانی پنل انتخاب شده است'}؛ منطقهٔ نمایش Asia/Tehran؛ شروع هفته={getattr(principal, 'week_start', 5)} (دوشنبه=۰، شنبه=۵). "
                                 "مبنای ذخیرهٔ تاریخ CRM یا فیلد تاریخ هنوز تأیید نشده است؛ فیلتر حذف نشد و هیچ پرس‌وجویی اجرا نشد.")
                result.meta.update(template_id=prepared['template_id'] if prepared else None, reason='date_configuration_unverified')
                return result
            from app.sql_agent.temporal_contract import utc_bounds
            lo,hi=utc_bounds(effective_range)
            effective_range = EffectiveRange(lo,hi,effective_range.label,explicit=True)
        if prepared is not None:
            result = self._prepared_sql_answer(prepared, snapshot, question, session_id, rid, effective_range, cancel_event,
                resolve_option_labels=getattr(principal,'catalog_questions',False))
            if result.meta.get('status') in ('clarify','unsupported'):
                self._defer_policy_history(result)
            result.meta['context_status'] = self._commit_conversation_context(
                session_id, result, turn_version, source_snapshot=snapshot)
            result._semantic_snapshot=snapshot
            if getattr(principal,'general_chat_enabled',False):
                from app.services.conversation_flow import validated_sql
                result._dialogue_sql=validated_sql(question,snapshot,result.meta)
            return result
        from app.sql_agent.owner_scope import public_sql_question
        if (owner_scope and not public_sql_question(principal, question, snapshot)
                and getattr(getattr(self._sql_agent(),'_profile_factory',None),'catalog_llm',False) is not True):
            if getattr(principal,'auth_source','')=='local_owner_session':
                if getattr(principal,'catalog_questions',False):
                    if not language_attempted and getattr(principal,'general_chat_enabled',False):
                        interpreted=language_fallback(semantic_request)
                        if interpreted is not None:return interpreted
                    return owner_stop('catalog_request_unresolved',
                        'می‌خواهید فهرست رکوردها را ببینید، تعدادشان را بدانید یا شرطی اضافه کنید؟ نوع اطلاعات و شرط را مشخص کنید.')
                return owner_stop('local_public_question_required',
                    'ارسال به مدل در این پایلوت فقط برای پرسش‌های عمومی آزمایشیِ نمونه مجاز است؛ '
                    'از نمونهٔ «تعداد تیکتهای باز به تفکیک StateCode» استفاده کنید. هیچ مدل یا پرس‌وجویی اجرا نشد.')
            return owner_stop('provider_payload_unverified',PAYLOAD_MESSAGE)
        event(rid, 'sql_agent_dispatch', selected_route='SQL_AGENT')
        if context_before.pop('semantic_pending',None) is not None:
            self._sessions.commit_context(session_id,context_before,turn_version)
        result = self._maybe_answer_sql_agent(
            question, history, session_id, provider_mode=provider_mode,
            model_override=model_override or getattr(self._settings, 'ollama_model', ''), request_id=rid, cancel_event=cancel_event,
            snapshot=snapshot, effective_range=effective_range, connection_profile=connection_profile)
        result = result or clarify("لطفاً منبع، اطلاعات و فیلتر موردنظر CRM را روشن‌تر مشخص کنید. جست‌وجوی اسناد در این مسیر فعال نیست.")
        result.meta = {**(result.meta or {}), "route": "SQL_AGENT", "classifier_route": decision.route.value}
        result._semantic_snapshot=snapshot
        result.meta['context_status'] = self._commit_conversation_context(
            session_id, result, turn_version, source_snapshot=snapshot)
        if getattr(principal,'general_chat_enabled',False):
            from app.services.conversation_flow import validated_sql
            result._dialogue_sql=validated_sql(question,snapshot,result.meta)
        return result

    def _personal_record_followup(self, kind, reference, snapshot, session_id, rid, *, question='', cancel_event=None,
                                  ticket_number=None):
        """No text-history identity, unscoped SQL or guessed reply relationship."""
        from app.sql_agent.trace import event, fingerprint
        from app.sql_agent.catalog import require_pilot_data_access
        from app.services.incident_sql import normalize_canonical_guid
        require_pilot_data_access(snapshot)
        meta = {'source_type':'record_context','response_source':'record_context',
                'route':'INCIDENT_FOLLOWUP_SQL','status':'clarify','intent':'CLARIFY',
                'query_executed':False,'request_id':rid,'llm_calls':0,'data_reads':0}
        source = snapshot.sources.get(reference.get('entity'))
        record_id = normalize_canonical_guid(reference.get('id')) if reference.get('id') else None
        if not (record_id or ticket_number) or reference.get('entity') != 'incident':
            reason, answer = 'reference_missing', 'تیکت مرجع مشخص نیست؛ ابتدا یک تیکت مشخص را نمایش دهید یا شناسهٔ آن را بیان کنید.'
        elif (source is None or source.get('id_column') not in source['columns']
                or reference.get('catalog_version') != snapshot.catalog_version):
            reason, answer = 'reference_not_authorized', 'منبع یا ستون شناسهٔ تیکت مرجع در دامنهٔ مجاز این درخواست فعال نیست؛ هیچ رکوردی خوانده نشد.'
        else:
            meta.update(reference_entity='incident', reference_hash=fingerprint(record_id or ticket_number),
                        reference_request_id=reference.get('source_request_id'))
            if kind == 'reply_guidance':
                reason, answer = 'reply_guidance_unavailable', 'در این اجرای محدود، پیشنهاد خودکار پاسخ یا راه‌حل از دادهٔ تیکت پشتیبانی نمی‌شود؛ از عنوان یا کد وضعیت راه‌حل حدس نمی‌زنم. دادهٔ تیکت به مدل ارسال نمی‌شود. می‌توانید شرح ثبت‌شده یا وضعیت همین تیکت را بخواهید.'
                meta['status'] = 'unsupported'
            elif kind == 'reply':
                # Existing catalog explicitly disables both possible parent
                # edges; Email is metadata-only. A note is not proof of reply.
                reason, answer = 'reply_source_unverified', 'مرجع، همان تیکت نمایش‌داده‌شدهٔ قبلی است. منبع و معیار «پاسخ به مشتری» در این نصب تأیید نشده است؛ یادداشت داخلی یا فعالیت تکمیل‌شده را پاسخ قطعی نمی‌دانم. هیچ خواندنی برای پاسخ انجام نشد.'
                meta['status'] = 'unsupported'
            elif kind == 'manager':
                reason, answer = 'manager_ambiguous', 'منظورتان مسئول این تیکت است یا مدیر مشتری؟ مرجع همان تیکت قبلی باقی می‌ماند؛ مسئول فعلی، مدیر تاریخی محسوب نمی‌شود.'
            elif kind in ('explain','record'):
                # Only fields with proven projection lineage were committed.
                # Recheck today's selection; old permission is not a new grant.
                fields = {c:v for c,v in (reference.get('fields') or {}).items() if c in source['columns']}
                labels = {'TicketNumber':'شمارهٔ تیکت','Title':'عنوان','Description':'شرح ثبت‌شده',
                          'CreatedOn':'زمان ثبت (مبنای ذخیره تأیید نشده)'}
                lines = [label+': '+str(fields[col]) for col,label in labels.items() if fields.get(col) is not None]
                if fields.get('Description') is None:
                    lines.append('شرح مسئله در نتیجهٔ مرجع موجود نیست یا در این درخواست مجاز نیست؛ از عنوان استنتاج نشد.')
                lines.append('منشأ: نتیجهٔ همان درخواست قبلی؛ زمان دریافت: '+str(reference.get('observed_at') or 'ثبت نشده')+'. این بازخوانی وضعیت فعلی نیست.')
                reason, answer = 'reference_explained', '\n'.join(lines)
                meta.update(status='done',intent='CONTEXT')
            elif kind in ('status','owner','customer'):
                from app.sql_agent.executor import CatalogIncidentSqlService
                from app.sql_agent.formatter import field_label
                fields={'status':('StateCode','StatusCode'),'owner':('OwnerId','OwnerIdName'),
                        'customer':('CustomerIdName','CustomerIdType')}[kind]
                selected = [c for c in fields if c in source['columns']]
                if kind=='customer' and len(selected)!=len(fields):selected=[]
                if not selected:
                    reason, answer = 'reference_field_not_active', 'ستون موردنیاز برای این تیکت در دامنهٔ فعال نیست؛ مرجع تیکت حفظ شد و فهرست عمومی خوانده نشد.'
                    meta['status'] = 'unsupported'
                else:
                    try:
                        if self._cancel_requested(cancel_event): return self._cancelled_result(session_id,rid)
                        service = CatalogIncidentSqlService(self._settings,snapshot,self._sql_agent()._executor,rid,
                            cancel_event=cancel_event)
                        rows, details = service.incident_record(record_id,selected,ticket_number=ticket_number)
                        if self._cancel_requested(cancel_event): return self._cancelled_result(session_id,rid)
                        # Guard again before publishing after an awaited read.
                        require_pilot_data_access(snapshot)
                        if ticket_number is not None and len(rows)>1:
                            answer = 'این شماره به بیش از یک تیکت مربوط است؛ شناسهٔ یکتای تیکت را مشخص کنید. هیچ رکوردی به‌جای دیگری انتخاب نشد.'
                            meta.update(details,status='clarify',reason='ticket_number_ambiguous',row_count=0,
                                source_type='prepared_sql',data_reads=1)
                            self._sessions.append(session_id,'user',question)
                            self._sessions.append(session_id,'assistant',answer,meta={'status':'clarify','source_type':'prepared_sql'})
                            return ChatResult(answer=answer,kind='clarification',sources=[],session_id=session_id,
                                meta=meta,provider='system',model='template')
                        reason = 'reference_read' if rows else 'reference_not_found'
                        lines, value_labels, label_context = [], {}, []
                        label_complete = True
                        metadata_reads = 0
                        for col in selected:
                            if not rows: break
                            value = rows[0].get(col)
                            if col in ('StateCode','StatusCode'):
                                from app.sql_agent.formatter import approved_option_labels
                                labels = approved_option_labels(source, col)
                                lang_id = source.get('option_values',{}).get(col,{}).get('language_id')
                                if value is not None and value not in labels:
                                    metadata_reads += 1
                                    try:
                                        labels, lang_id = service.record_option_labels('incident', col)
                                    except Exception:
                                        # A metadata failure is not evidence that CRM has no label.
                                        labels = {}
                                label = labels.get(value) if type(value) is int else None
                                label_complete &= value is None or label is not None
                                label_context.append({'entity':'incident','field':col,'language_id':lang_id})
                                if label:
                                    value_labels[col] = {str(value):label+' (کد '+str(value)+')'}
                                name = 'وضعیت کلی' if col=='StateCode' else 'دلیل وضعیت'
                                lines.append(f'{name} ({col}): '+('NULL (ثبت نشده)' if value is None else str(value))+(' — '+label if label else '؛ برچسب معتبر در زبان انتخاب‌شده بازیابی نشد؛ کد اصلی نمایش داده شد.'))
                            elif kind=='customer':
                                customer_type=rows[0].get('CustomerIdType')
                                account_type=snapshot.entity_codes.get('account')
                                contact_type=snapshot.entity_codes.get('contact')
                                label=('شرکت' if type(customer_type) is int and customer_type==account_type else
                                       'شخص' if type(customer_type) is int and customer_type==contact_type else 'نوع تأییدنشده')
                                if col=='CustomerIdName':
                                    lines.append('نام ثبت‌شدهٔ مشتری ('+label+'): '+('ثبت نشده' if value is None else str(value)))
                                else:
                                    lines.append('نوع مشتری ثبت‌شده: '+label)
                                    if label=='شخص':lines.append('مشتری این تیکت شخص است؛ شرکت را از رابطهٔ شخص به شرکت حدس نمی‌زنم.')
                                    if value is not None:value_labels[col]={str(value):label+' (کد '+str(value)+')'}
                            else:
                                lines.append(('شناسهٔ مالک فعلی' if col=='OwnerId' else 'نام ثبت‌شدهٔ مالک فعلی')+': '+('NULL' if value is None else str(value)))
                        if kind=='owner' and rows:
                            lines.append('نوع مالک (کاربر یا تیم) و مسئول تاریخی از این فیلدها احراز نشده است.')
                        if kind=='status' and rows:
                            catalog_language = source.get('option_values',{}).get('StateCode',{}).get('language_id')
                            language_name = {1065:'فارسی',1033:'انگلیسی'}.get(catalog_language,'نامعلوم')
                            # StringMap label presence proves neither enabled languages,
                            # the organization's base language nor this user's UI locale.
                            lines.append(f'زبان برچسب‌های کاتالوگ این نصب: {language_name} ({catalog_language}). '
                                'زبان رابط کاربر Dynamics، زبان پایه و زبان‌های فعال محیط هنوز تأیید نشده‌اند؛ '
                                'این نمایش، fallback تأییدشدهٔ زبان پایه نیست.')
                        if self._cancel_requested(cancel_event): return self._cancelled_result(session_id,rid)
                        require_pilot_data_access(snapshot)
                        from datetime import datetime, timezone
                        observed = datetime.now(timezone.utc).isoformat()
                        answer = '\n'.join(lines)+f'\nمنشأ: خواندن تازهٔ همان شناسهٔ تیکت، زمان UTC: {observed}.' if rows else 'خواندن موفق بود؛ تیکت مرجع در دامنهٔ مجاز این درخواست یافت نشد.'
                        meta.update(details,source_type='prepared_sql',response_source='prepared_sql',
                            template_id='INCIDENT_REFERENCE_'+kind.upper(),status='done',intent='DATA',
                            row_count=len(rows),data_reads=1+metadata_reads,observed_at=observed,reason=reason)
                        if ticket_number is not None:
                            meta.update(entity='incident',answer_type='list',
                                context_projection={c:c for c in rows[0]} if rows else {})
                        if kind=='status':
                            meta.update(label_resolution='complete' if label_complete else 'partial',
                                label_language_id=source.get('option_values',{}).get('StateCode',{}).get('language_id'),
                                label_language_resolution='unverified',base_language_fallback=False,
                                label_context=label_context)
                        # This projection is narrower than the original record;
                        # retain the reference and original explanation fields.
                        self._sessions.append(session_id,'user',question)
                        self._sessions.append(session_id,'assistant',answer,meta={'status':'done','source_type':'prepared_sql'})
                        return ChatResult(answer=answer,kind='prepared_sql',sources=[],session_id=session_id,
                            table={'columns':list(rows[0]) if rows else [],'rows':rows,'value_labels':value_labels,
                                   'column_labels':{c:field_label(c) for c in rows[0]} if rows else {}},meta=meta,provider='system',model='template')
                    except Exception:
                        reason, answer = 'structured_execution_failed', 'خواندن تیکت مرجع انجام نشد؛ خطای مجوز، اتصال یا مهلت اجرا را بررسی کنید. نتیجهٔ قبلی جایگزین وضعیت فعلی نشد.'
                        meta.update(status='execution_failed',intent='DATA',source_type='prepared_sql',data_reads=1)
            else:
                reason, answer = 'reference_field_unresolved', 'تیکت مرجع مشخص است؛ ویژگی موردنظر باید از یک مسیر خواندنِ مقید به همان شناسه بررسی شود. در این مسیر هنوز پشتیبانی نشده و فهرست عمومی جایگزین نشد.'
        meta['reason'] = reason
        event(rid,'reference_resolution', reason=reason, reference_entity=meta.get('reference_entity'),
              reference_hash=meta.get('reference_hash'), reference_request_id=meta.get('reference_request_id'))
        if meta['status']=='done':
            self._sessions.append(session_id,'user',question)
            self._sessions.append(session_id,'assistant',answer)
        return self._defer_policy_history(ChatResult(answer=answer,kind='record_context' if meta['status']=='done' else 'clarification',sources=[],session_id=session_id,
                          meta=meta,provider='system',model='catalog'))

    def _prepared_sql_answer(self, match, snapshot, question, session_id, rid, effective_range, cancel_event, *, resolve_option_labels=False):
        """Existing prepared builders with request-local authorization/validation."""
        from app.sql_agent.executor import CatalogIncidentSqlService, IncidentStatusClarification, PreparedReadCancelled
        from app.sql_agent.trace import event
        from app.sql_agent.catalog import CatalogConfigError, SqlAccessDenied
        from app.sql_agent.validator import SqlValidationError
        meta = {'source_type':'prepared_sql', 'response_source':'prepared_sql', 'route':match['template_id'],
                'template_id':match['template_id'], 'entity':match['domain'], 'intent':'DATA',
                'answer_type':'count' if match['method'].startswith('count') else 'list',
                'request_id':rid, 'query_executed':False, 'status_codes':list(match['statuses']),
                'catalog_version':snapshot.catalog_version, 'sql_agent_invoked':False}
        event(rid, 'prepared_handler_entered', template_id=match['template_id'], entity=match['domain'])
        try:
            if self._cancel_requested(cancel_event): return self._cancelled_result(session_id, rid)
            spec = snapshot.sources.get(match['domain'])
            if spec is None: raise CatalogConfigError('این داده در این نصب فعال نیست.')
            from app.services.timefilter import has_temporal_filter
            date_required = bool(has_temporal_filter(question) or effective_range.start or effective_range.end)
            if date_required and (not effective_range.start or not effective_range.end
                    or effective_range.start >= effective_range.end
                    or spec.get('crm_semantics', {}).get('timezone') != 'UTC'):
                meta.update(status='clarify', reason='date_configuration_unverified', llm_calls=0, data_reads=0)
                return ChatResult(answer='بازهٔ زمانی معتبر یا مبنای ذخیرهٔ تاریخ CRM تأیید نشده است؛ هیچ پرس‌وجویی اجرا نشد.',
                    kind='clarification', sources=[], session_id=session_id, meta=meta, provider='system', model='')
            if match['method']=='latest_incidents' and 'CreatedOn' not in spec['columns']:
                raise CatalogConfigError('ستون تاریخ ثبت در این نصب فعال نیست.')
            statuses = list(match['statuses'])
            if statuses:
                info = spec.get('option_values', {}).get('StatusCode', {})
                verified = {v['value'] for v in info.get('values', ())}
                if info.get('status') != 'observed_metadata_unambiguous' or not set(statuses) <= verified:
                    raise CatalogConfigError('معنای وضعیت این قالب در metadata نصب تأیید نشده است.')
            service = CatalogIncidentSqlService(self._settings, snapshot, self._sql_agent()._executor, rid,
                cancel_event=cancel_event, range_source=match['domain'],
                required_range=(effective_range.start_iso,effective_range.end_iso) if date_required else None)
            args = [effective_range.start, effective_range.end]
            if match['domain'] != 'incident': args.insert(0, statuses or None)
            if meta['answer_type'] == 'list': args.insert(1 if match['domain'] != 'incident' else 0,
                min(match['limit'], self._settings.sql_agent_max_rows))
            if match['method'] == 'incident_status_summary':
                value, details = service.incident_status_summary(effective_range.start, effective_range.end,
                                                                 dimension=match['status_dimension'])
            elif match['method'] == 'count_active_incidents':
                value, details = service.count_active_incidents(effective_range.start, effective_range.end)
            elif match['method'] in ('latest_customer_incident','count_customer_incidents','list_customer_incidents'):
                options = ({'account_only':True,'open_only':match.get('open_only',False)}
                           if match.get('account_only') else {})
                if match['method']=='list_customer_incidents':options['limit']=match['limit']
                if match.get('state_intent'):options['state_intent']=match['state_intent']
                value, details = getattr(service,match['method'])(match['name'],effective_range.start,effective_range.end,**options)
                resolution = details['resolution']
                from app.sql_agent.trace import fingerprint
                event(rid,'customer_resolution',outcome=resolution,
                      customer_hash=fingerprint(details['context_customer_id']) if details.get('context_customer_id') else None)
                if resolution!='unique':
                    messages = {'customer_relationship_unverified':'رابطهٔ تیکت با مشتری و قید نوع آن در کاتالوگ این پایلوت تأیید و فعال نشده است؛ نام مشتری به مالک تیکت تعبیر نشد و هیچ جست‌وجوی عمومی یا فراخوانی مدل انجام نشد.',
                                'customer_resolution_limit_unverified':'سقف نتیجه برای تشخیص نام تکراری کافی نیست؛ شمارش اجرا نشد.',
                        'customer_ambiguous':'بیش از یک مشتری مجاز با این نام پیدا شد؛ نام کامل و نوع مشتری (سازمانی یا شخص) را مشخص کنید. هیچ تیکتی خوانده نشد.',
                        'customer_not_found':'مشتری مجاز با این نام دقیق پیدا نشد؛ نام کامل ثبت‌شده را بررسی کنید. هیچ تیکتی خوانده نشد.'}
                    unsupported = resolution in ('customer_relationship_unverified','customer_resolution_limit_unverified')
                    if resolution == 'customer_ambiguous' and match['method']=='count_customer_incidents':
                        messages[resolution] = 'چند مشتری مجاز با این نام پیدا شد؛ این قالب انتخاب بین مشتریان هم‌نام را پشتیبانی نمی‌کند. نام یکتای ثبت‌شده لازم است و هیچ شمارشی اجرا نشد.'
                    if match.get('account_only') and resolution=='customer_not_found':
                        messages[resolution]='شرکتی با این نام پیدا نشد؛ هیچ پرس‌وجوی اصلی تیکت اجرا نشد.'
                    meta.update(status='unsupported' if unsupported else 'clarify',
                        intent='CLARIFY',reason=resolution,llm_calls=0,data_reads=0 if unsupported else details['lookup_count'])
                    meta.update(lookup_executed=not unsupported, business_query_executed=False)
                    choices=details.get('candidates',[]) if resolution=='customer_ambiguous' else []
                    return ChatResult(answer=messages[resolution],kind='clarification',sources=[],session_id=session_id,
                        meta=meta,provider='system',model='template',
                        table={'columns':['account_id','name'],'rows':choices} if choices else None)
            else:
                value, details = getattr(service, match['method'])(*args)
            if self._cancel_requested(cancel_event): return self._cancelled_result(session_id, rid)
            if match['method'] == 'incident_status_summary':
                rows, columns = value, ['وضعیت', 'کد وضعیت', 'تعداد تیکت']
                definition = 'وضعیت کلی تیکت‌ها' if details['status_column'] == 'StateCode' else 'دلیل و جزئیات وضعیت تیکت‌ها'
                answer = (f"بر اساس {definition}؛ تعداد کل در دامنهٔ مجاز: {details['total_count']}. "
                          f"{len(rows)} گروه نمایش داده شد؛ جمع گروه‌ها با شمارش کل هم‌دامنه تطبیق دارد.")
                if details['unmapped_groups']:
                    answer += '\nبرای بعضی کدها برچسب فارسی معتبر موجود نیست؛ این گروه‌ها از شمارش حذف نشده‌اند.'
                meta['answer_type'] = 'grouped_count'
            elif meta['answer_type'] == 'count':
                rows, columns = [{'total_count':value}], ['total_count']
                label = {'incident':'تیکت','opportunity':'فرصت','lead':'سرنخ'}[match['domain']]
                answer = (f"تعداد تیکت‌های مشتری انتخاب‌شده: {value}" if match['method']=='count_customer_incidents'
                          else f"تعداد {label}: {value}")
                if match['method'] == 'count_active_incidents':
                    answer = f"بر اساس وضعیت کلی تیکت‌ها؛ تعداد تیکت‌های فعال در دامنهٔ مجاز: {value}. برچسب «فعال» از نگاشت فارسی معتبر خوانده شد."
                elif match['method'] == 'count_open_incidents':
                    answer = f"تعداد تیکت‌های {match.get('state_label','باز')} در دامنهٔ مجاز: {value}؛ مطابق قرارداد مالک، StateCode=0 و شامل تمام دلایل وضعیت آن است."
            else:
                rows = value
                columns = list(rows[0]) if rows else []
                label = {'incident':'تیکت','opportunity':'فرصت','lead':'سرنخ'}[match['domain']]
                answer = f"{len(rows)} {label} در نتیجهٔ محدود این پرس‌وجو نمایش داده شد." if rows else f"پرس‌وجو موفق بود؛ هیچ {label} مطابق فیلتر یافت نشد."
                if match['method']=='latest_customer_incident' and rows:
                    answer = 'آخرین تیکت مشتریِ منطبق با نام ثبت‌شده؛ مرتب‌سازی بر اساس زمان ثبت و شناسه.\n'+answer
            meta.update(details, status='done', query_executed=True, row_count=len(rows), response_row_count=len(rows))
            meta.update(llm_calls=0,data_reads=details.get('data_reads', details.get('lookup_count',2)+1 if match['method'] in ('latest_customer_incident','count_customer_incidents','list_customer_incidents') else 1),
                        context_projection={alias:column for alias,column in service._mapping(match['domain'])[2].items()})
            if effective_range.start:
                meta['effective_range'] = {'start_date':effective_range.start_iso, 'end_date':effective_range.end_iso,
                                           'label':effective_range.label, 'storage_timezone':'UTC', 'display_timezone':'Asia/Tehran'}
            if details.get('truncated'): answer += '\nنتیجه محدود شده است؛ این فهرست کل داده نیست.'
            from app.sql_agent.formatter import prepared_display, approved_option_labels
            projection=service._mapping(match['domain'])[2]
            option_labels={}
            if resolve_option_labels and match['domain']=='incident' and rows:
                for alias,column in projection.items():
                    if column not in ('StateCode','StatusCode') or alias not in columns:continue
                    known=approved_option_labels(spec,column)
                    if not any(row.get(alias) is not None and row[alias] not in known for row in rows):continue
                    try:
                        labels,language=service.record_option_labels('incident',column)
                        option_labels[column]=labels
                        meta['label_language_id']=language
                        meta['label_resolution']='complete' if all(row.get(alias) is None or row[alias] in labels for row in rows) else 'partial'
                    except PreparedReadCancelled:raise
                    except Exception:
                        meta.update(label_resolution='partial',label_lookup_failed=True)
            display=prepared_display(columns,rows,spec,projection,option_labels)
            if option_labels and meta.get('label_language_id'):
                language_name={1065:'فارسی',1033:'انگلیسی'}.get(meta['label_language_id'],'کد زبان')
                display['display_notes'].append('زبان نگاشت وضعیت: '+language_name+' ('+str(meta['label_language_id'])+')'+
                    '؛ زبان رابط Dynamics و زبان پایه محیط از این خواندن احراز نمی‌شود.')
            self._sessions.append(session_id, 'user', question)
            self._sessions.append(session_id, 'assistant', answer, meta={'status':'done','source_type':'prepared_sql'})
            event(rid, 'response_source', source='prepared_sql', status='done')
            return ChatResult(answer=answer, kind='prepared_sql', sources=[], table={'columns':columns,'rows':rows,**display},
                              meta=meta, provider='system', model='template', session_id=session_id)
        except PreparedReadCancelled:
            return self._cancelled_result(session_id, rid)
        except IncidentStatusClarification as exc:
            meta.update(status='clarify', query_executed=False, reason='status_definition_unverified', llm_calls=0)
            return ChatResult(answer=str(exc), kind='clarification', sources=[], meta=meta,
                              provider='system', model='', session_id=session_id)
        except (CatalogConfigError, SqlAccessDenied, SqlValidationError) as exc:
            status, message = 'validation_rejected', str(exc)
        except Exception:
            status, message = 'execution_failed', 'پرس‌وجوی آماده اجرا نشد؛ اتصال یا مهلت اجرا را بررسی کنید.'
        meta.update(status=status, query_executed=False,reason='structured_execution_failed',llm_calls=0)
        event(rid, 'request_failed', source='prepared_sql', status=status)
        return ChatResult(answer=message, kind='prepared_sql_unavailable', sources=[], meta=meta,
                          provider='system', model='template', session_id=session_id)

    def _sql_agent_sources(self, session_id, rid, *, snapshot=None, customer_lookup=False, access_grant=None):
        """Resolve one request's sources before SQL_AGENT can perform CRM I/O."""
        from app.sql_agent import catalog

        message = None
        try:
            if snapshot is None:
                owner_loader=getattr(self,'_owner_snapshot_loader',None)
                snapshot = owner_loader() if owner_loader is not None else catalog.get_active_sources()
                if access_grant is not None:
                    from dataclasses import replace
                    snapshot = replace(snapshot, access_grant=access_grant)
            if not snapshot.sources:
                message = "هیچ منبع SQL در این نصب فعال نیست."
            else:
                # Source selection and panel login do not authorize CRM rows.
                # Stop before canonical lookup as well as agent generation.
                catalog.require_pilot_data_access(snapshot)
                semantic_store=getattr(self,'_semantic_catalog_store',None)
                if snapshot.semantic_version:
                    if semantic_store is None or snapshot.execution_policy is not semantic_store:
                        raise catalog.CatalogConfigError('snapshot معنایی به این runtime تعلق ندارد.')
                    # Already approved and narrowed ONCE for this request.
                    # Do not re-add a dependency or refresh during generation
                    # or repair. The live admission guard detects revocation.
                else:
                    snapshot = catalog.with_approved_contracts(snapshot)
                    if semantic_store is not None:snapshot=semantic_store.apply(snapshot)
            if not message and customer_lookup:
                account = snapshot.sources.get("account")
                # The existing canonical lookup reads exactly these columns.
                required = {"AccountId", "Name", "Telephone1", "Address1_City"}
                if account is None or not required.issubset(account["columns"]):
                    message = "منابع لازم برای بررسی مشتری در این نصب فعال نیستند."
        except catalog.CatalogConfigError:
            message = "پیکربندی منابع SQL نامعتبر یا خواندنی نیست."
        except catalog.SqlAccessDenied:
            message = catalog.SQL_ACCESS_DENIED_MESSAGE
        if message:
            return None, ChatResult(
                answer=message, kind="sql_agent_unavailable", sources=[], session_id=session_id,
                meta={"source_type": "sql_agent", "request_id": rid,
                      "query_executed": False, "status": "pipeline_failed"},
            )
        return snapshot, None

    def _guard_sql_agent_dispatch(
        self,
        question: str,
        session_id: str = "",
        rid: str = "",
        *, snapshot=None,
    ) -> ChatResult | None:
        """Pre-dispatch guard for SQL_AGENT before calling _maybe_answer_sql_agent.

        Enforces:
        1. Explicit customer entity in question -> strict canonical resolution allowlist.
           On failure (exception, none, ambiguous, invalid GUID) -> fail closed immediately
           with terminal clarification / unavailable and zero SQL Agent calls.
        2. Ordinal or follow-up request:
           - If bound to a customer -> strictly validated by customer resolver.
           - If bare / referential without customer -> check session context (last_result_set / last_record).
             If session is empty or context missing -> terminal clarification.
             If ordinal index out of bounds -> terminal clarification.
        3. Returns None if allowed to proceed to SQL Agent dispatch.
        """
        from app.services.incident_sql import (
            IncidentSqlService,
            normalize_customer_name,
            _validate_candidate,
        )

        snapshot, blocked = self._sql_agent_sources(session_id, rid, snapshot=snapshot)
        if blocked is not None:
            return blocked

        # 1. Customer scope check
        cand_cust = None
        extracted = IncidentSqlService.extract_entity_candidate(question)
        if extracted is not None and extracted[0] == "customer" and extracted[1]:
            cand_cust = extracted[1]
        if not cand_cust:
            m = re.search(r"(?:مشتری|شرکت)\s+([^؟?]+)", question, re.IGNORECASE)
            if m:
                c = _validate_candidate(normalize_customer_name(m.group(1)))
                if c:
                    cand_cust = c

        if cand_cust:
            _, blocked = self._sql_agent_sources(session_id, rid, snapshot=snapshot, customer_lookup=True)
            if blocked is not None:
                return blocked
            ok, cid, cname, ctype, terminal = self._resolve_customer_canonical_strict(
                cand_cust, session_id=session_id, route_val="SQL_AGENT", source_type="sql_agent", snapshot=snapshot, request_id=rid
            )
            if not ok:
                if terminal is not None:
                    terminal.meta = {**(terminal.meta or {}), "request_id": rid}
                    if terminal.kind == "incident_sql_unavailable":
                        terminal.kind = "sql_agent_unavailable"
                return terminal

        # 2. Ordinal and referential follow-up check (CRM entity/ticket scoped)
        from app.services.question_router import _ticket_ordinal_index, _bare_ordinal_index
        ord_idx = _ticket_ordinal_index(question) or _bare_ordinal_index(question)
        is_ordinal = ord_idx is not None

        referential_words = (
            "این مورد", "همین تیکت", "این تیکت", "مورد قبلی", "تیکت قبلی",
            "همان تیکت", "همین یکی", "این درخواست", "همین پرونده", "تیکت بعدی", "مورد بعدی",
        )
        is_referential = any(rw in question for rw in referential_words)

        # If it's an ordinal or referential query WITHOUT an explicit customer name:
        if (is_ordinal or is_referential) and not cand_cust:
            ctx = self._sessions.get_conversation_context(session_id) or {}
            result_set = ctx.get("last_result_set") if isinstance(ctx.get("last_result_set"), dict) else None
            record = ctx.get("last_record") if isinstance(ctx.get("last_record"), dict) else None
            tickets = [t for t in (result_set.get("tickets") or []) if t] if result_set else []

            if not tickets and not record:
                return ChatResult(
                    answer="زمینه‌ای برای ارجاع ترتیبی یا پیگیری در این گفتگو یافت نشد. لطفاً نام مشتری یا شماره تیکت مورد نظر را مشخص کنید.",
                    kind="clarification",
                    sources=[],
                    table={"columns": [], "rows": []},
                    meta={
                        "source_type": "sql_agent",
                        "query_executed": False,
                        "reason": "ordinal_no_context" if is_ordinal else "followup_no_context",
                        "route": "SQL_AGENT",
                        "request_id": rid,
                    },
                    session_id=session_id,
                )
            if is_ordinal and ord_idx is not None and ord_idx > 0 and tickets and ord_idx > len(tickets):
                return ChatResult(
                    answer=f"مورد شماره {ord_idx} در فهرست تیکت‌های قبلی موجود نیست (تعداد موارد: {len(tickets)}).",
                    kind="clarification",
                    sources=[],
                    table={"columns": [], "rows": []},
                    meta={
                        "source_type": "sql_agent",
                        "query_executed": False,
                        "reason": "ordinal_out_of_bounds",
                        "route": "SQL_AGENT",
                        "request_id": rid,
                    },
                    session_id=session_id,
                )

        return None

    def _maybe_answer_sql_agent(
        self,
        question: str,
        history: list[dict[str, str]],
        session_id: str,
        max_tokens: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        request_id: str = "",
        effective_range=None,
        cancel_event=None,
        *, snapshot=None,
        connection_profile: dict | None = None,
    ) -> ChatResult | None:
        """Run SQL-Agent for A1's default route and consume its intent safely.

        ``CHAT`` intentionally returns ``None`` so the established general-chat
        path generates the conversational reply. ``DOCS`` returns ``None`` too:
        the selected-file/document RAG flow below remains the actual document
        answer producer. ``DATA`` and ``clarify`` are terminal: a data request
        must never silently fall through to top-K RAG/general chat.

        Outcome mapping (never collapse infra into the secure-query text):
        busy/wait-timeout/cancelled keep their own status, user text and
        kind; only validation/parse/execution failures use the secure-query
        message. Failure/cancelled answers are never appended to history.
        """
        from app.services.gates import ProviderBusy, ProviderCancelled, ProviderWaitTimeout

        rid = request_id or ""
        if cancel_event is not None and cancel_event.is_set():
            logger.info("[SQL_AGENT] cancel_requested request_id=%s stage=entry outcome=cancelled", rid or "-")
            return ChatResult(
                answer="", kind="sql_agent_cancelled", sources=[],
                meta={"source_type": "sql_agent", "request_id": rid,
                      "query_executed": False, "status": "cancelled"},
                session_id=session_id,
            )

        refused = self._readonly_policy_result(question, session_id, rid)
        if refused is not None:
            return refused
        snapshot, blocked = self._sql_agent_sources(session_id, rid, snapshot=snapshot)
        if blocked is not None:
            return blocked

        # Generic catalog semantics already handle roles without borrowing the
        # legacy ticket/customer extractor. Keep that guard for legacy callers.
        from app.sql_agent.semantic_request import entities
        generic_request = bool(entities(question,snapshot))
        cand_cust = None
        from app.services.incident_sql import IncidentSqlService
        extracted = IncidentSqlService.extract_entity_candidate(question)
        if not generic_request and extracted is not None and extracted[0] == "customer" and extracted[1]:
            cand_cust = extracted[1]
        elif not generic_request and not extracted:
            from app.services.incident_sql import normalize_customer_name, _validate_candidate
            m = re.search(r"(?:مشتری|شرکت)\s+([^؟?]+)", question, re.IGNORECASE)
            if m:
                c = _validate_candidate(normalize_customer_name(m.group(1)))
                if c:
                    cand_cust = c

        if cand_cust:
            _, blocked = self._sql_agent_sources(session_id, rid, snapshot=snapshot, customer_lookup=True)
            if blocked is not None:
                return blocked
            ok, cid, cname, ctype, terminal = self._resolve_customer_canonical_strict(
                cand_cust, session_id=session_id, route_val="SQL_AGENT", source_type="sql_agent", snapshot=snapshot, request_id=rid
            )
            if not ok:
                if terminal is not None:
                    terminal.meta = {**(terminal.meta or {}), "request_id": rid}
                    if terminal.kind == "incident_sql_unavailable":
                        terminal.kind = "sql_agent_unavailable"
                return terminal
        try:
            payload = self._sql_agent().answer(
                question,
                session_id=session_id,
                provider_mode=provider_mode,
                request_id=rid,
                history=history,
                start_date=effective_range.start_iso if effective_range else None,
                end_date=effective_range.end_iso if effective_range else None,
                cancel_event=cancel_event, snapshot=snapshot,
                model_override=model_override,
                connection_profile=connection_profile,
            )
        except ProviderCancelled:
            logger.info("[SQL_AGENT] stage_cancelled request_id=%s stage=agent outcome=cancelled", rid or "-")
            return ChatResult(
                answer="", kind="sql_agent_cancelled", sources=[],
                meta={"source_type": "sql_agent", "request_id": rid,
                      "query_executed": False, "status": "cancelled"},
                session_id=session_id,
            )
        except ProviderBusy as exc:
            logger.error("[SQL_AGENT] stage_failed request_id=%s stage=agent outcome=provider_busy exc_type=%s",
                         rid or "-", type(exc).__name__)
            return ChatResult(
                answer=exc.message, kind="sql_agent_unavailable", sources=[],
                meta={"source_type": "sql_agent", "request_id": rid,
                      "query_executed": False, "status": "provider_busy",
                      "code": getattr(exc, "code", "provider_busy")},
                session_id=session_id,
            )
        except ProviderWaitTimeout as exc:
            logger.error("[SQL_AGENT] stage_failed request_id=%s stage=agent outcome=provider_wait_timeout exc_type=%s",
                         rid or "-", type(exc).__name__)
            return ChatResult(
                answer=exc.message, kind="sql_agent_unavailable", sources=[],
                meta={"source_type": "sql_agent", "request_id": rid,
                      "query_executed": False, "status": "provider_wait_timeout",
                      "code": getattr(exc, "code", "provider_wait_timeout")},
                session_id=session_id,
            )
        except Exception as exc:  # noqa: BLE001
            # Safe log: type only; question/SQL/raw internals never logged.
            logger.warning("[SQL_AGENT] pipeline failed request_id=%s exc_type=%s",
                           rid or "-", type(exc).__name__)
            return ChatResult(
                answer="متأسفانه این سؤال با پرس‌وجوی امن قابل پاسخ‌گویی نبود. لطفاً سؤال را واضح‌تر یا با جزئیات بیشتر مطرح کنید.",
                kind="sql_agent_unavailable",
                sources=[],
                meta={"source_type": "sql_agent", "request_id": rid,
                      "query_executed": False, "status": "pipeline_failed",
                      "exc_type": type(exc).__name__},
                session_id=session_id,
            )

        if not isinstance(payload, dict) or not isinstance(payload.get("meta"), dict) or payload["meta"].get("source_type") != "sql_agent":
            payload = {"answer": "پاسخ معتبر از SQL Agent دریافت نشد.", "meta": {
                "source_type": "sql_agent", "status": "pipeline_failed", "query_executed": False}}
        meta = payload.get("meta") or {}
        status = str(meta.get("status") or "")
        count = meta.get("row_count")
        valid_count = type(count) is int and count >= 0
        # Capacity/cancelled payloads from the agent keep their own user text
        # (never the secure-query message) and never touch history/fallbacks.
        if status in ("provider_busy", "provider_wait_timeout", "cancelled"):
            kind = "sql_agent_cancelled" if status == "cancelled" else "sql_agent_unavailable"
            return ChatResult(
                answer=payload.get("answer") or "", kind=kind, sources=[],
                table=None, meta=meta,
                retrieved_count=count if valid_count else 0,
                session_id=session_id,
                provider=str(meta.get("provider") or "local"),
                model=str(meta.get("model") or model_override or ""),
            )
        intent = str(meta.get("intent") or "").upper()
        clarify = payload.get("clarify")
        from app.sql_agent.readonly_policy import ungrounded_action_claim, controlled_clarification
        if clarify and ungrounded_action_claim(clarify):
            return self._readonly_policy_result(question, session_id, rid, reason='ungrounded_action_claim')
        if isinstance(clarify, str) and clarify.strip():
            clarify = controlled_clarification(clarify)
        if status == 'unsupported' and meta.get('reason') in ('write_intent', 'secret_intent', 'ungrounded_action_claim'):
            return self._readonly_policy_result(question, session_id, rid, reason=meta['reason'])
        if intent in {"CHAT", "DOCS"} and status == f"routed_{intent.lower()}" and not clarify and meta.get("query_executed") is False and valid_count and count == 0:
            return None

        answer = clarify or payload.get("answer") or ""
        valid_clarify = status == "clarify" and isinstance(clarify, str) and bool(clarify.strip()) and meta.get("query_executed") is False and valid_count and count == 0
        success = status == "done" and intent == "DATA" and meta.get("query_executed") is True and valid_count and not clarify and isinstance(answer, str) and bool(answer.strip())
        if success and meta.get('answer_source') != 'formatter' and not payload.get('table') and ungrounded_action_claim(answer):
            return self._readonly_policy_result(question, session_id, rid, reason='ungrounded_action_claim')
        if not success and not valid_clarify and status not in {"timeout", "unsupported", "validation_rejected", "execution_failed", "generation_failed", "pipeline_failed", "empty_sql", "disabled"}:
            answer = "پاسخ معتبر از SQL Agent دریافت نشد."
            meta = {**meta, "status": "pipeline_failed", "query_executed": False}
            clarify = None
        if not isinstance(answer, str) or not answer.strip():
            answer = "پاسخ معتبر از SQL Agent دریافت نشد."
        if success and count == 0:
            answer = "پرس‌وجو با موفقیت اجرا شد؛ هیچ ردیفی در نتیجه نیست."
        if success and effective_range and effective_range.start:
            answer = self._range_result(answer, effective_range)
            meta["effective_range"] = {"start_date": effective_range.start_iso, "end_date": effective_range.end_iso, "label": effective_range.label}
        # Commit only real answers: failure/cancel/timeout/overflow text
        # (including the secure-query message) must not enter history.
        # ``clarify`` prompts and ``done`` DATA answers commit; every other
        # status (generation/execution/validation failures, empty_sql,
        # busy/wait-timeout/cancelled) commits nothing.
        if answer and success:
            self._sessions.append(session_id, "user", question)
            self._sessions.append(session_id, "assistant", answer, meta={'status':status,'source_type':'sql_agent'})
        result = ChatResult(
            answer=answer,
            kind="sql_agent",
            sources=[],
            table=payload.get("table") if success else None,
            meta=meta,
            retrieved_count=count if success else 0,
            session_id=session_id,
            provider=str(meta.get("provider") or (model_override and "local") or ""),
            model=str(meta.get("model") or model_override or ""),
        )
        if answer and valid_clarify:
            return self._persist_policy_history(question, result,
                history_meta={'status': status, 'source_type': 'sql_agent'})
        return self._defer_policy_history(result)

    def _answer_incident_topic_search(
        self,
        question: str,
        decision,
        history: list[dict[str, str]],
        session_id: str,
        max_tokens: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        request_id: str = "",
        effective_range=None,
    ) -> ChatResult:
        rid = request_id or ""
        params = decision.params or {}
        keyword = str(params.get("keyword") or "").strip()
        
        try:
            service = self._incident_sql()
            rows, meta = service.search_incidents(
                [keyword], limit=5,
                start_date=effective_range.start_iso if effective_range else None,
                end_date=effective_range.end_iso if effective_range else None,
            )
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("[INCIDENT_TOPIC_SEARCH] failed request_id=%s %s", rid or "-", exc)
            return self._unavailable_result(session_id, rid)

        if not rows:
            answer = f"هیچ تیکتی با موضوع یا حاوی کلمه «{keyword}» پیدا نشد."
            if effective_range and effective_range.start:
                answer = self._range_result(answer, effective_range, empty=True)
            return ChatResult(
                answer=answer, kind="incident_topic_search", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "incident_topic_search", "query_executed": True, "keyword": keyword, "route": "INCIDENT_TOPIC_SEARCH_SQL", "context_tickets": []},
                session_id=session_id,
            )

        lines = [f"تیکت‌های مرتبط با موضوع «{keyword}»:"]
        for row in rows:
            ticket = row.get("ticket") or "?"
            title = row.get("title") or "بدون عنوان"
            customer = row.get("customer") or "نامشخص"
            created = str(row.get("created") or "")[:10]
            desc = str(row.get("description") or "").replace("\n", " ")[:150]
            lines.append(f" - {ticket} | {title} (مشتری: {customer}، تاریخ: {created})\n   خلاصه: {desc}...")
        
        lines.append("\nمنبع: SQL Server / incident")
        answer = "\n".join(lines)
        if effective_range and effective_range.start:
            answer = self._range_result(answer, effective_range, empty=False)

        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)

        return ChatResult(
            answer=answer, kind="incident_topic_search", sources=[],
            table={"columns": list(rows[0].keys()) if rows else [], "rows": rows},
            meta={
                "source_type": "incident_topic_search", "query_executed": True,
                "keyword": keyword, "route": "INCIDENT_TOPIC_SEARCH_SQL",
                "context_tickets": [r.get("ticket") for r in rows if r.get("ticket")]
            },
            session_id=session_id,
        )

    def _answer_incident_semantic(
        self,
        question: str,
        history: list[dict[str, str]],
        session_id: str,
        max_tokens: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        request_id: str = "",
        effective_range=None,
    ) -> ChatResult:
        """Bug C: answer a ticket-*content* question with real relevant tickets.

        Two grounded evidence sources are combined, never an aggregate count:
          1. a deterministic keyword ``LIKE`` search over title/description
             (guarantees the tickets really contain the topic), and
          2. the semantic SQL RAG chunks (catches paraphrases the keywords miss).

        The final Persian summary is produced by the LLM strictly from that
        evidence. If the LLM is unavailable, the deterministic list is returned
        as-is, so the user still gets relevant tickets rather than a bare number.
        """
        from app.services.incident_sql import format_semantic_search_answer

        rid = request_id or ""
        service = self._incident_sql()
        topic = service.extract_topic(question) or question.strip()
        terms = service.extract_search_terms(question)

        rows: list[dict] = []
        meta: dict = {"source_type": "incident_semantic", "request_id": rid, "query_executed": False}
        if terms:
            try:
                rows, sql_meta = service.search_incidents(
                    terms, limit=8,
                    start_date=effective_range.start_iso if effective_range else None,
                    end_date=effective_range.end_iso if effective_range else None,
                )
                meta = {**sql_meta, "source_type": "incident_semantic", "request_id": rid, "search_terms": terms}
            except Exception as exc:  # noqa: BLE001
                logger.warning("[INCIDENT_SEMANTIC] keyword search failed request_id=%s %s", rid or "-", exc)

        # Semantic retrieval adds paraphrase coverage the LIKE terms cannot see.
        rag_start, rag_end = self._rag_dates(effective_range) if effective_range else (None, None)
        rag_sources = self._retrieve_sql(question, rag_start, rag_end, top_k=self._settings.rag_sql_top_k, request_id=rid)

        deterministic_answer = format_semantic_search_answer(topic, rows)
        if not rows and not rag_sources:
            return ChatResult(
                answer=self._range_result(deterministic_answer, effective_range, empty=bool(effective_range and effective_range.start)),
                kind="incident_semantic",
                sources=[],
                table={"columns": [], "rows": []},
                meta={**meta, "rag_evidence_count": 0},
                session_id=session_id,
            )

        sources = [
            {
                "text": (
                    f"تیکت {r.get('ticket')} — {mask_secrets(r.get('title'))} "
                    f"(مشتری: {mask_secrets(r.get('customer'))}، مالک: {mask_secrets(r.get('owner'))}، تاریخ: {r.get('created')})\n"
                    f"{mask_secrets(str(r.get('description') or '').strip())[:600]}"
                ),
                "record_id": r.get("ticket"),
                "table": meta.get("table") or "incident",
                "database": self._settings.sql_database or "",
                "score": None,
                "type": "sql",
                "metadata": {"record_id": r.get("ticket"), "table": "incident", "match": "keyword"},
            }
            for r in rows
        ]
        # Keep RAG chunks that the keyword search did not already cover.
        seen = {str(r.get("ticket") or "") for r in rows}
        for source in rag_sources:
            if not any(ticket and ticket in (source.get("text") or "") for ticket in seen):
                sources.append(source)

        answer = deterministic_answer
        try:
            provider = self._router.get_selected_provider(
                provider_mode, TaskCategory.DEFAULT, model_override=model_override,
                question=question, file_count=0,
            )
            evidence = "\n\n---\n\n".join(s["text"] for s in sources[:8])
            with provider_call("answer-incident-summary"):
                response = provider.chat(
                    [{"role": "user", "content": f"تیکت‌های مرتبط:\n{evidence}\n\nسؤال کاربر:\n{question}"}],
                    system=(
                        "تو یک دستیار فارسی CRM هستی. بر اساس تیکت‌های واقعی زیر یک خلاصهٔ روان و طبیعی "
                        "به فارسی بنویس که بگوید چه مشکلات/درخواست‌هایی در این موضوع ثبت شده است. "
                        "دسته‌های تکرارشونده را گروه‌بندی کن و برای هر مورد شمارهٔ تیکت را ذکر کن. "
                        "فقط از همین تیکت‌ها استفاده کن، هیچ عدد یا موردی از خودت نساز، "
                        "و اگر رمز/گذرواژه‌ای در متن بود آن را بازگو نکن."
                    ),
                    max_tokens=max_tokens or self._settings.complex_task_max_tokens,
                )
            content = (response.content or "").strip()
            if content:
                valid_tickets = {str(r.get("ticket") or "") for r in rows}
                valid_tickets |= {str(s.get("record_id") or "") for s in sources}
                content = _validated_ticket_answer(content, valid_tickets)
                answer = f"{content}\n\nمنبع: SQL Server / incident ({len(rows)} تیکت مرتبط)"
        except (ProviderBusy, ProviderWaitTimeout):
            # Capacity rejection is never degraded into a partial answer.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("[INCIDENT_SEMANTIC] summary synthesis skipped request_id=%s %s", rid or "-", exc)

        self._sessions.append(session_id, "user", question)
        if effective_range and effective_range.start:
            answer = self._range_result(answer, effective_range)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer,
            kind="incident_semantic",
            sources=sources,
            table={"columns": list(rows[0].keys()) if rows else [], "rows": mask_rows(rows)},
            meta={**meta, "topic": topic, "rag_evidence_count": len(rag_sources)},
            retrieved_count=len(sources),
            session_id=session_id,
        )

    def _maybe_answer_incident_sql(
        self,
        question: str,
        history: list[dict[str, str]],
        session_id: str,
        max_tokens: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        request_id: str = "",
        effective_range=None,
        turn_version: int | None = None,
        decision=None,
    ) -> ChatResult | None:
        """Answer exact Incident requests with deterministic read-only SQL.

        Returns ``None`` when the router did not identify a ticket/count/latest
        request so normal global SQL and RAG routing can continue unchanged.
        ``turn_version`` versions structured-context writes; callers that omit
        it fall back to the current version (same-turn best effort).
        """
        from app.services.incident_sql import (
            format_average_per_customer_answer,
            format_count_answer,
            format_customer_answer,
            format_customer_count_answer,
            format_customer_summary_answer,
            format_date_count_answer,
            format_date_list_answer,
            format_date_range_count_answer,
            format_distinct_customers_answer,
            format_latest_answer,
            format_latest_entity_answer,
            format_latest_field_answer,
            format_lead_answer,
            format_lead_count_answer,
            format_opportunity_answer,
            format_opportunity_count_answer,
            format_owner_comparison_answer,
            format_owner_count_answer,
            format_semantic_search_answer,
            format_ticket_answer,
            format_top_customers_answer,
            format_top_customers_sum_answer,
            format_top_owners_answer,
            format_top_owners_year_answer,
            format_year_count_answer,
            lead_status_display,
            opportunity_status_display,
        )
        from app.services.question_router import QuestionRoute, get_question_router

        if decision is None:
            decision = get_question_router().classify(question, history=history)

        # -- Phase 3 §2.1 & 2.3: Implicit Scope Inheritance & Domain Stickiness --
        _ctx = self._sessions.get_conversation_context(session_id) or {}
        _apply_context_scope_inheritance(question, decision, _ctx)

        _active_domain = _ctx.get("active_domain")
        if _active_domain in ("opportunity", "lead"):
            from app.services import crm_vocabulary
            _incident_subjects = ("تیکت", "کیس", "درخواست", "ticket", "case", "incident")
            if not any(crm_vocabulary.contains_word(question, s) for s in _incident_subjects):
                _is_list = any(w in question for w in ("لیست", "نمایش", "نشان", "همه", "بازها", "بسته‌ها"))
                _is_count = any(w in question for w in ("تعداد", "چندتا", "چقدر"))
                if _is_list or _is_count or (decision.route in (
                    QuestionRoute.INCIDENT_LATEST_SQL, QuestionRoute.INCIDENT_N_LATEST_SQL,
                    QuestionRoute.INCIDENT_DATE_LIST_SQL, QuestionRoute.INCIDENT_CUSTOMER_SQL,
                    QuestionRoute.INCIDENT_COUNT_SQL,
                )):
                    _old_route = getattr(decision, "route", None)
                    _cust = _session_customer_name(_ctx)
                    _params = dict(decision.params or {})
                    if _cust:
                        _params.setdefault("name", _cust)
                        _cid = _session_customer_id(_ctx)
                        _ctype = _session_customer_type(_ctx)
                        if _cid:
                            _params.setdefault("customer_id", _cid)
                        if _ctype is not None:
                            _params.setdefault("customer_type", _ctype)
                        _params["is_inherited_context"] = True
                        _params["required_customer_scope"] = True
                    if _active_domain == "opportunity":
                        _res_statuses = crm_vocabulary.resolve_statuses(
                            question,
                            crm_vocabulary.OPPORTUNITY_STATUS_ALIASES.items(),
                            crm_vocabulary.OPPORTUNITY_PRECEDENCE,
                        )
                        if _res_statuses:
                            _opp_plan = crm_vocabulary.build_opportunity_status_plan(_res_statuses)
                            if _opp_plan and _opp_plan.status_codes:
                                _params["statuses"] = list(_opp_plan.status_codes)
                                _params["status_canonicals"] = list(_opp_plan.canonical_statuses)
                        decision = self._SimpleDecision(_params)
                        if _old_route in (QuestionRoute.INCIDENT_COUNT_SQL, QuestionRoute.INCIDENT_CUSTOMER_SQL) or _is_count:
                            decision.route = QuestionRoute.OPPORTUNITY_COUNT_SQL
                        else:
                            decision.route = QuestionRoute.OPPORTUNITY_LIST_SQL
                    elif _active_domain == "lead":
                        _res_statuses = crm_vocabulary.resolve_statuses(
                            question,
                            crm_vocabulary.LEAD_STATUS_ALIASES.items(),
                            crm_vocabulary.LEAD_PRECEDENCE,
                        )
                        if _res_statuses:
                            _lead_plan = crm_vocabulary.build_lead_status_plan(_res_statuses)
                            if _lead_plan and _lead_plan.status_codes:
                                _params["statuses"] = list(_lead_plan.status_codes)
                                _params["status_canonicals"] = list(_lead_plan.canonical_statuses)
                        decision = self._SimpleDecision(_params)
                        if _old_route in (QuestionRoute.INCIDENT_COUNT_SQL, QuestionRoute.INCIDENT_CUSTOMER_SQL) or _is_count:
                            decision.route = QuestionRoute.LEAD_COUNT_SQL
                        else:
                            decision.route = QuestionRoute.LEAD_LIST_SQL
        deterministic_routes = {
            QuestionRoute.INCIDENT_TICKET_SQL,
            QuestionRoute.INCIDENT_COUNT_SQL,
            QuestionRoute.INCIDENT_LATEST_SQL,
            QuestionRoute.INCIDENT_LATEST_FIELD_SQL,
            QuestionRoute.INCIDENT_LATEST_ENTITY_SQL,
            QuestionRoute.INCIDENT_OWNER_SQL,
            QuestionRoute.INCIDENT_TOP_OWNERS_SQL,
            QuestionRoute.INCIDENT_TOP_OWNERS_YEAR_SQL,
            QuestionRoute.INCIDENT_OWNER_COMPARE_SQL,
            QuestionRoute.INCIDENT_CUSTOMER_SQL,
            QuestionRoute.INCIDENT_CUSTOMER_SUMMARY_SQL,
            QuestionRoute.INCIDENT_DATE_COUNT_SQL,
            QuestionRoute.INCIDENT_DATE_LIST_SQL,
            QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL,
            QuestionRoute.INCIDENT_DISTINCT_CUSTOMER_SQL,
            QuestionRoute.INCIDENT_YEAR_COUNT_SQL,
            QuestionRoute.INCIDENT_AVG_CUSTOMER_SQL,
            QuestionRoute.OPPORTUNITY_COUNT_SQL,
            QuestionRoute.OPPORTUNITY_LIST_SQL,
            QuestionRoute.LEAD_COUNT_SQL,
            QuestionRoute.LEAD_LIST_SQL,
            QuestionRoute.COMPANY_360,
            QuestionRoute.TICKET_THREAD,
            QuestionRoute.LATEST_THREAD,
            QuestionRoute.COMPANY_LIST_SQL,
            QuestionRoute.COMPANY_COMPARE_SQL,
            QuestionRoute.SCHEMA_OVERVIEW,
            QuestionRoute.INCIDENT_FOLLOWUP_SQL,
            QuestionRoute.INCIDENT_TOPIC_SEARCH_SQL,
            QuestionRoute.INCIDENT_N_LATEST_SQL,
            QuestionRoute.CUSTOMER_COMPARE_SQL,
        }
        if decision.route is QuestionRoute.INCIDENT_TOPIC_SEARCH_SQL:
            return self._answer_incident_topic_search(
                question, decision, history, session_id, max_tokens=max_tokens,
                provider_mode=provider_mode, model_override=model_override,
                request_id=request_id, effective_range=effective_range,
            )
        # Bug C: semantic ticket-content questions get their own handler that
        # combines a deterministic keyword search with RAG evidence.
        if decision.route is QuestionRoute.INCIDENT_SEMANTIC_SQL:
            return self._answer_incident_semantic(
                question, history, session_id, max_tokens=max_tokens,
                provider_mode=provider_mode, model_override=model_override,
                request_id=request_id, effective_range=effective_range,
            )
        if decision.route is QuestionRoute.INCIDENT_TEXT_SQL:
            return self._answer_incident_text_sql(
                question, history, session_id, max_tokens=max_tokens,
                provider_mode=provider_mode, model_override=model_override,
                request_id=request_id, effective_range=effective_range,
            )
        if decision.route is QuestionRoute.SCHEMA_OVERVIEW:
            return ChatResult(
                answer=_format_schema_overview(),
                kind="definition",
                sources=[],
                meta={"source_type": "schema_overview", "query_executed": False},
                session_id=session_id,
            )
        if decision.route is QuestionRoute.DEFINITION:
            return ChatResult(
                answer=_definition_answer(question),
                kind="definition",
                sources=[],
                meta={"source_type": "definition", "query_executed": False},
                session_id=session_id,
            )
        # Required customer scope gate (Phase 3 required-scope):
        # If the question is bound to a customer scope (e.g. inherited context from anaphoric
        # follow-up or explicit required scope), fail closed if the route's query builder
        # cannot guarantee customer scope. Never fall back to whole-organization count or unscoped SQL.
        rid = request_id or ""
        from app.sql_agent.incident_states import requested as requested_states
        if (decision.route.value.startswith('INCIDENT_') and decision.route is not QuestionRoute.INCIDENT_CUSTOMER_SQL
                and requested_states(question)):
            return self._followup_clarification('این مسیر predicate وضعیت تیکت را پشتیبانی نمی‌کند؛ درخواست با فیلتر تأییدشده لازم است.','status_predicate_unsupported',session_id,rid)
        has_required_customer_scope = bool(
            (decision.params or {}).get("is_inherited_context")
            or (decision.params or {}).get("required_customer_scope")
        )
        if has_required_customer_scope:
            _allowed_customer_routes = {
                QuestionRoute.INCIDENT_CUSTOMER_SQL,
                QuestionRoute.INCIDENT_CUSTOMER_SUMMARY_SQL,
                QuestionRoute.INCIDENT_LATEST_ENTITY_SQL,
                QuestionRoute.COMPANY_360,
                QuestionRoute.CUSTOMER_COMPARE_SQL,
                QuestionRoute.INCIDENT_FOLLOWUP_SQL,
                QuestionRoute.OPPORTUNITY_COUNT_SQL,
                QuestionRoute.OPPORTUNITY_LIST_SQL,
                QuestionRoute.LEAD_COUNT_SQL,
                QuestionRoute.LEAD_LIST_SQL,
            }
            if decision.route not in _allowed_customer_routes:
                logger.warning(
                    "[REQUIRED_SCOPE_GUARD] Execution blocked: route=%s request_id=%s reason=scope_not_guaranteed",
                    decision.route.value,
                    rid or "-",
                )
                return ChatResult(
                    answer="امکان اجرای ایمن این درخواست با محدوده مشتری در این مسیر وجود ندارد. لطفاً سؤال را دقیق‌تر مطرح کنید.",
                    kind="clarification",
                    sources=[],
                    table={"columns": [], "rows": []},
                    meta={
                        "source_type": "incident_sql",
                        "query_executed": False,
                        "reason": "scope_not_guaranteed",
                        "route": decision.route.value,
                    },
                    session_id=session_id,
                )

            # Check if customer scope is explicitly missing or marked ambiguous in params:
            _req_name = str((decision.params or {}).get("name") or "").strip()
            _is_ambiguous = bool(
                (decision.params or {}).get("customer_ambiguous")
                or (decision.params or {}).get("ambiguous")
            )
            if (decision.params or {}).get("is_inherited_context") and not _req_name:
                logger.warning(
                    "[REQUIRED_SCOPE_GUARD] Execution blocked: route=%s request_id=%s reason=missing_customer_identity",
                    decision.route.value,
                    rid or "-",
                )
                return ChatResult(
                    answer="مشتری این درخواست مشخص نیست و در زمینه گفتگو یافت نشد. لطفاً نام مشتری را ذکر کنید.",
                    kind="clarification",
                    sources=[],
                    table={"columns": [], "rows": []},
                    meta={
                        "source_type": "incident_sql",
                        "query_executed": False,
                        "reason": "missing_customer_identity",
                        "route": decision.route.value,
                    },
                    session_id=session_id,
                )
            if _is_ambiguous:
                logger.warning(
                    "[REQUIRED_SCOPE_GUARD] Execution blocked: route=%s request_id=%s reason=customer_ambiguous",
                    decision.route.value,
                    rid or "-",
                )
                return ChatResult(
                    answer="نام مشتری در این درخواست مشخص یا یکتا نیست. لطفاً نام دقیق شرکت را ذکر کنید.",
                    kind="clarification",
                    sources=[],
                    table={"columns": [], "rows": []},
                    meta={
                        "source_type": "incident_sql",
                        "query_executed": False,
                        "reason": "customer_ambiguous",
                        "route": decision.route.value,
                    },
                    session_id=session_id,
                )

        if decision.route not in deterministic_routes:
            return self._maybe_answer_global_sql(
                question, history, session_id, max_tokens=max_tokens,
                provider_mode=provider_mode, model_override=model_override,
                request_id=request_id, effective_range=effective_range,
            )

        rid = request_id or ""
        logger.info("[ROUTER] route=%s request_id=%s reason=%s", decision.route.value, rid or "-", decision.reason)
        range_start = effective_range.start_iso if effective_range else None
        range_end = effective_range.end_iso if effective_range else None
        meta: dict | None = None
        if effective_range and effective_range.empty:
            return ChatResult(
                answer=self._range_result("", effective_range, empty=True), kind="incident_sql",
                sources=[], table={"columns": [], "rows": []}, session_id=session_id,
            )
        try:
            service = self._incident_sql()
            if decision.route is QuestionRoute.COMPANY_360:
                return self._answer_company_360(question, decision, session_id, rid)
            if decision.route is QuestionRoute.TICKET_THREAD:
                return self._answer_ticket_thread(question, decision, session_id, rid)
            if decision.route is QuestionRoute.COMPANY_COMPARE_SQL:
                return self._answer_company_compare(question, decision, session_id, rid, effective_range)
            if decision.route is QuestionRoute.CUSTOMER_COMPARE_SQL:
                return self._answer_customer_compare(question, decision, session_id, rid, effective_range)
            if decision.route is QuestionRoute.INCIDENT_FOLLOWUP_SQL:
                return self._answer_incident_followup(
                    question, decision, session_id, rid,
                    turn_version if turn_version is not None else self._sessions.current_version(session_id),
                )
            if decision.route is QuestionRoute.COMPANY_LIST_SQL:
                return self._answer_company_list(question, decision, session_id, rid, effective_range)
            if decision.route is QuestionRoute.LATEST_THREAD:
                return self._answer_latest_thread(question, decision, session_id, rid)
            if decision.route is QuestionRoute.INCIDENT_TICKET_SQL:
                ticket = service.extract_ticket(question)
                if not ticket:
                    return None
                # FIX 5: write-intent verbs (ببندش، ببند، حذف کن، آپدیت کن، تغییر بده، بسته کن)
                # must be answered honestly — the system is read-only.
                if re.search(r"\b(?:ببندش|ببند|حذف\s*کن|آپدیت\s*کن|تغییر\s*ده|بسته\s*کن)\b", question):
                    answer = "سیستم فعلاً فقط-خواندنی است و امکان تغییر رکورد را ندارد."
                    meta = {"source_type": "incident_sql", "query_executed": False, "read_only": True}
                    return ChatResult(
                        answer=answer,
                        kind="incident_sql",
                        sources=[],
                        table={"columns": [], "rows": []},
                        meta=meta,
                        session_id=session_id,
                    )
                row, meta = service.get_incident_by_ticket(ticket)
                answer = format_ticket_answer(ticket, row)
                if row and effective_range and effective_range.start:
                    created = str(row.get("created") or "")[:10]
                    if created and not (range_start <= created < range_end):
                        answer += "\nاین تیکت خارج از بازه انتخابی است"
                table = {"columns": list(row.keys()), "rows": [row]} if row else {"columns": [], "rows": []}
                if row:
                    meta = {**meta, "context_customer": row.get("customer"),
                            "context_record": _record_to_context_row(row)}
            elif decision.route is QuestionRoute.INCIDENT_COUNT_SQL:
                _coverage = _coverage_guard(question=question, route=decision.route.value, effective_range=effective_range, session_id=session_id, is_inherited_context=(decision.params or {}).get("is_inherited_context", False))
                if _coverage is not None:
                    return _coverage
                count, meta = service.count_incidents(range_start, range_end)
                meta = {**meta, "retrieval_range": {"start": range_start, "end": range_end}}
                answer = format_count_answer(count)
                table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
            elif decision.route is QuestionRoute.INCIDENT_LATEST_SQL:
                # Bug A: no number in the question => exactly TOP 1.
                rows, meta = service.latest_incidents(service.extract_latest_limit(question), range_start, range_end)
                answer = format_latest_answer(rows)
                table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
            elif decision.route is QuestionRoute.INCIDENT_LATEST_FIELD_SQL:
                # Bug A: company/owner of the latest ticket => TOP 1 + one field.
                field_key = service.extract_latest_field(question) or "ticket"
                row, resolved, meta = service.latest_incident_field(field_key, range_start, range_end)
                answer = format_latest_field_answer(resolved, row)
                table = {"columns": list(row.keys()), "rows": [row]} if row else {"columns": [], "rows": []}
            elif decision.route is QuestionRoute.INCIDENT_LATEST_ENTITY_SQL:
                # Latest ticket OF a named owner/customer (entity AFTER subject).
                # No-match guard: an empty LIKE must answer «پیدا نشد», never fall
                # back to an unfiltered whole-system latest.
                entity = decision.params or {}
                kind = str(entity.get("kind") or "owner").strip()
                name = str(entity.get("name") or "").strip()
                from app.services.incident_sql import _REFERRAL_RE as _REF_RE

                if kind == "referential" or (not name and _REF_RE.search(question or "")):
                    _rname, _rres = self._resolve_referential_or_confirm(
                        session_id, "incident", "latest_one", 1, 1,
                        range_start, range_end,
                        turn_version if turn_version is not None else self._sessions.current_version(session_id),
                        rid)
                    if _rres is not None:
                        return _rres
                    kind, name = "candidate", _rname or ""
                if not name:
                    return None
                answer_note = ""
                if kind == "owner":
                    owners, _customers = service.distinct_entity_lists()
                    from app.services.incident_sql import resolve_person_matches
                    st, resolved, matches = resolve_person_matches(name, owners)
                    if st == "ambiguous":
                        cands_str = "، ".join(matches[:5])
                        answer = f"چند مالک با نام «{name}» پیدا شد: {cands_str}. لطفاً نام کامل را مشخص کنید."
                        return self._followup_clarification(answer, "ambiguous_owner_name", session_id, rid)
                    if st == "none":
                        meta = {"source_type": "incident_sql", "query_executed": False,
                                "topic_change": {"outcome": "owner_not_found", "attempted": name}}
                        return ChatResult(
                            answer=format_latest_entity_answer("owner", name, None),
                            kind="incident_sql", sources=[],
                            table={"columns": [], "rows": []}, meta=meta,
                            session_id=session_id,
                        )
                    name = resolved or name
                elif kind == "candidate":
                    # Bare name: decide owner/customer against the DB name lists,
                    # not by wording. Neither match -> «پیدا نشد» (no fallback).
                    owners, customers = service.distinct_entity_lists()
                    kind, resolved, ambiguous = disambiguate_entity(name, owners, customers)
                    if kind == "owner_ambiguous":
                        cands = ambiguous if isinstance(ambiguous, list) else []
                        cands_str = "، ".join(cands[:5])
                        answer = f"چند مالک با نام «{name}» پیدا شد: {cands_str}. لطفاً نام کامل را مشخص کنید."
                        return self._followup_clarification(answer, "ambiguous_owner_name", session_id, rid)
                    if kind == "none":
                        meta = {"source_type": "incident_sql", "query_executed": False,
                                "topic_change": {"outcome": "customer_not_found", "attempted": name}}
                        return ChatResult(
                            answer=format_latest_entity_answer("none", name, None),
                            kind="incident_sql", sources=[],
                            table={"columns": [], "rows": []}, meta=meta,
                            session_id=session_id,
                        )
                    if ambiguous and not _is_exact_entity_match(name, resolved):
                        # Genuinely ambiguous new customer: clarify with the
                        # singular operation retained; never auto-pick.
                        return self._clarify_entity_choice(
                            name, owners, customers, "latest", 1,
                            session_id, rid,
                            turn_version if turn_version is not None else self._sessions.current_version(session_id),
                            range_start, range_end,
                        )
                    name = resolved or name
                    answer_note = _resolution_note(ambiguous) if not isinstance(ambiguous, list) else ""

                cust_id = None
                cust_type = 1
                if kind == "customer":
                    cust_id = entity.get("customer_id")
                    cust_type = entity.get("customer_type") or 1
                    if not cust_id:
                        ok, cid, cname, ctype, terminal = self._resolve_customer_canonical_strict(
                            name, session_id=session_id, route_val=decision.route.value
                        )
                        if not ok:
                            return terminal
                        cust_id = cid
                        name = cname
                        cust_type = ctype or 1

                field_key = "customer" if kind == "customer" else "owner"
                row, meta = service.latest_incident_by_entity(
                    field_key, name, start_date=range_start, end_date=range_end,
                    customer_id=cust_id, customer_type=cust_type,
                )
                # Parity with lists/follow-ups: the latest record's status
                # goes through the same shared StringMap resolver.
                _latest_label = ""
                if row is not None:
                    _latest_code = row.get("status_code")
                    if _latest_code is None:
                        _latest_code = row.get("status")
                    if _latest_code is not None and _code_text(_latest_code) != "":
                        _latest_label = service.incident_status_labels(
                            {_latest_code}).get(_code_text(_latest_code), "")
                answer = format_latest_entity_answer(kind, name, row, _latest_label or None)
                if answer_note:
                    answer += answer_note
                table = {"columns": list(row.keys()), "rows": [row]} if row else {"columns": [], "rows": []}
                if row:
                    _ctx_cust = row.get("customer") or (name if kind == "customer" else None)
                    _ctx_own = row.get("owner") or (name if kind == "owner" else None)
                    meta = {**meta, "context_customer": _ctx_cust,
                            "context_customer_id": cust_id,
                            "context_customer_type": cust_type,
                            "context_owner": _ctx_own,
                            "context_record": _record_to_context_row(row),
                            "requested_count": 1,
                            "retrieval_range": {"start": range_start, "end": range_end}}
                elif name and (str(entity.get("kind") or "") == "candidate"
                               or (kind == "customer" and self._verified_customer_name(service, name))):
                    if kind == "customer":
                        meta = {**meta, "context_customer": name, "context_customer_id": cust_id, "context_customer_type": cust_type}
                    else:
                        meta = {**meta, "context_clear_record": True}
                elif name:
                    # Unverified name with zero rows (marker-kind garbage like
                    # «نام‌ساختگی»): fail closed exactly like a candidate miss
                    # so no scope is ever adopted from an unresolved name.
                    outcome = "customer_not_found" if kind == "customer" else "owner_not_found"
                    meta = {"source_type": "incident_sql", "query_executed": False,
                            "topic_change": {"outcome": outcome, "attempted": name}}
                    return ChatResult(
                        answer=format_latest_entity_answer(
                            "none" if kind == "customer" else kind, name, None),
                        kind="incident_sql", sources=[],
                        table={"columns": [], "rows": []}, meta=meta,
                        session_id=session_id,
                    )
            elif decision.route is QuestionRoute.INCIDENT_N_LATEST_SQL:
                # Bounded N-latest list for one resolved owner/customer,
                # newest first. No-match entity -> «پیدا نشد», never an
                # unfiltered whole-system list.
                from app.services.incident_sql import format_ticket_list_answer, N_LATEST_MAX

                entity = decision.params or {}
                kind = str(entity.get("kind") or "owner").strip()
                name = str(entity.get("name") or "").strip()
                try:
                    limit = max(1, min(int(entity.get("limit") or 1), N_LATEST_MAX))
                except (TypeError, ValueError):
                    limit = 1
                # Pre-execution cardinality contract (§7): the requested
                # count must reach the tool intact. Anything else clarifies
                # with zero SQL instead of silently executing limit=1.
                _requested_raw = entity.get("requested_count", limit)
                _requested_n = _requested_raw if isinstance(_requested_raw, int) and not isinstance(_requested_raw, bool) else None
                _count_reason = str(entity.get("count_reason") or "ok")
                if (
                    kind == "count_invalid"
                    or _count_reason != "ok"
                    or _requested_n is None
                    or not 1 <= _requested_n <= N_LATEST_MAX
                    or limit != max(1, min(_requested_n, N_LATEST_MAX))
                ):
                    return self._clarify_count(
                        entity, _requested_n,
                        _count_reason if _count_reason != "ok" else "contract_mismatch",
                        session_id, rid,
                        turn_version if turn_version is not None else self._sessions.current_version(session_id),
                        range_start, range_end,
                    )
                from app.services.incident_sql import _REFERRAL_RE as _REF_RE2

                if kind == "referential" or (not name and _REF_RE2.search(question or "")):
                    _rname, _rres = self._resolve_referential_or_confirm(
                        session_id, "incident", "latest_list", _requested_n, limit,
                        range_start, range_end,
                        turn_version if turn_version is not None else self._sessions.current_version(session_id),
                        rid)
                    if _rres is not None:
                        return _rres
                    kind, name = "candidate", _rname or ""
                if not name:
                    return None
                answer_note = ""
                if kind == "candidate":
                    owners, customers = service.distinct_entity_lists()
                    kind, resolved, ambiguous = disambiguate_entity(name, owners, customers)
                    if kind == "none":
                        meta = {"source_type": "incident_sql", "query_executed": False,
                                "topic_change": {"outcome": "customer_not_found", "attempted": name}}
                        return ChatResult(
                            answer=format_latest_entity_answer("none", name, None),
                            kind="incident_sql", sources=[],
                            table={"columns": [], "rows": []}, meta=meta,
                            session_id=session_id,
                        )
                    if ambiguous and not _is_exact_entity_match(name, resolved):
                        # Genuinely ambiguous new customer (inexact match with
                        # ≥1 plausible alternative): clarify for the NEW request
                        # with the count retained; never auto-pick, never resume
                        # old Alpha state.
                        return self._clarify_entity_choice(
                            name, owners, customers, "n_latest", limit,
                            session_id, rid,
                            turn_version if turn_version is not None else self._sessions.current_version(session_id),
                            range_start, range_end,
                        )
                    name = resolved or name
                    answer_note = _resolution_note(ambiguous)
                field_key = "customer" if kind == "customer" else "owner"
                rows, meta = service.latest_incidents_by_entity(field_key, name, limit, range_start, range_end)
                labels = service.incident_status_labels({r.get("status") for r in rows if r.get("status") is not None})
                for row in rows:
                    code = _code_text(row.get("status"))
                    if code:
                        row["status_label"] = labels.get(code, "")
                answer = format_ticket_list_answer(rows, name, limit)
                if answer_note:
                    answer += answer_note
                table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
                meta = {**meta, "requested_count": limit,
                        "retrieval_range": {"start": range_start, "end": range_end}}
                if rows:
                    meta = {**meta, "context_customer": name,
                            "context_tickets": [r.get("ticket") for r in rows if r.get("ticket")]}
                elif str(entity.get("kind") or "") == "candidate":
                    # Disambiguated entity with zero tickets: adopt the
                    # validated scope (customer) or invalidate the stale
                    # pointer (owner) without inventing rows.
                    if kind == "customer":
                        meta = {**meta, "context_customer": name, "context_tickets": []}
                    else:
                        meta = {**meta, "context_clear_record": True}
                elif (kind == "customer" and self._verified_customer_name(service, name)):
                    # Verified customer, zero tickets: adopt the scope without
                    # inventing rows. Marker garbage falls through to the
                    # fail-closed branch below instead.
                    meta = {**meta, "context_customer": name, "context_tickets": []}
                else:
                    outcome = "customer_not_found" if kind == "customer" else "owner_not_found"
                    meta = {"source_type": "incident_sql", "query_executed": False,
                            "topic_change": {"outcome": outcome, "attempted": name}}
            elif decision.route is QuestionRoute.INCIDENT_AVG_CUSTOMER_SQL:
                average, total, customers, meta = service.average_incidents_per_customer(range_start, range_end)
                answer = format_average_per_customer_answer(average, total, customers)
                table = {
                    "columns": ["average_per_customer", "total_count", "customer_count"],
                    "rows": [{"average_per_customer": average, "total_count": total, "customer_count": customers}],
                }
            elif decision.route is QuestionRoute.INCIDENT_CUSTOMER_SUMMARY_SQL:
                cand = None
                from app.services.incident_sql import normalize_customer_name, _validate_candidate
                extracted = service.extract_entity_candidate(question)
                if extracted and extracted[0] == "customer" and extracted[1]:
                    cand = extracted[1]
                if not cand:
                    m = re.search(r"(?:مشتری|شرکت)\s+([^؟?]+)", question, re.IGNORECASE)
                    if m:
                        cand = _validate_candidate(normalize_customer_name(m.group(1)))
                if not cand:
                    k, cand, _ = service.resolve_entity(question)
                    if k == "none":
                        cand = None
                if not cand:
                    return ChatResult(
                        answer="مشتری مشخصی برای این درخواست یافت نشد. لطفاً نام دقیق مشتری را مشخص کنید.",
                        kind="clarification",
                        sources=[],
                        table={"columns": [], "rows": []},
                        meta={"source_type": "incident_sql", "query_executed": False, "reason": "customer_not_found"},
                        session_id=session_id,
                    )
                ok, cid, cname, ctype, terminal = self._resolve_customer_canonical_strict(
                    cand, session_id=session_id, route_val=decision.route.value
                )
                if not ok:
                    return terminal
                count, latest, meta = service.customer_summary(
                    cname, range_start, range_end, customer_id=cid, customer_type=ctype
                )
                answer = format_customer_summary_answer(cname, count, latest)
                row = {"customer": cname, "total_count": count, **({"latest_ticket": latest.get("ticket")} if latest else {})}
                table = {"columns": list(row.keys()), "rows": [row]}
            elif decision.route is QuestionRoute.INCIDENT_TOP_OWNERS_YEAR_SQL:
                params = decision.params or {}
                year = params.get("year") or service.extract_year(question)
                if year is None:
                    rows, meta = service.top_owners(service.extract_limit(question, default=10), range_start, range_end)
                    answer = format_top_owners_answer(rows)
                else:
                    limit = 1 if any(t in question for t in ("کدام", "کدوم", "چه کسی", "کی ")) else service.extract_limit(question, default=10)
                    # The central resolver already intersects the explicit year
                    # with the active UI range; use the same parameterized tool.
                    rows, meta = service.top_owners(limit, range_start, range_end)
                    resolved_year = int(year)
                    answer = format_top_owners_year_answer(resolved_year, rows)
                table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
            elif decision.route is QuestionRoute.INCIDENT_OWNER_COMPARE_SQL:
                names = service.extract_comparison_names(question)
                if not names:
                    return None
                first_count, _f1, _p1, meta = service.count_by_owner(names[0], start_date=range_start, end_date=range_end)
                second_count, _f2, _p2, _meta2 = service.count_by_owner(names[1], start_date=range_start, end_date=range_end)
                answer = format_owner_comparison_answer(names[0], first_count, names[1], second_count)
                table = {
                    "columns": ["owner", "ticket_count"],
                    "rows": [
                        {"owner": names[0], "ticket_count": first_count},
                        {"owner": names[1], "ticket_count": second_count},
                    ],
                }
            elif decision.route is QuestionRoute.INCIDENT_DATE_LIST_SQL:
                _coverage = _coverage_guard(question=question, route=decision.route.value, effective_range=effective_range, session_id=session_id, is_inherited_context=(decision.params or {}).get("is_inherited_context", False))
                if _coverage is not None:
                    return _coverage
                if range_start and range_end:
                    rows, meta = service.list_by_date_range(
                        range_start, range_end,
                        service.extract_limit(question, default=50),
                    )
                    start = date.fromisoformat(range_start)
                    end = date.fromisoformat(range_end)
                else:
                    day = service.extract_day(question) or date.today()
                    start, end = day, day + timedelta(days=1)
                    rows, meta = service.list_by_date_range(start, end, service.extract_limit(question, default=50))
                answer = format_date_list_answer(start, end, rows)
                table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
            elif decision.route is QuestionRoute.INCIDENT_OWNER_SQL:
                # Count by entity (owner or customer), resolved through the one
                # shared chain. No-match -> «پیدا نشد», never a whole-system total.
                _coverage = _coverage_guard(
                    question=question, route=decision.route.value,
                    name_param=(decision.params or {}).get("name"),
                    effective_range=effective_range, session_id=session_id,
                    is_inherited_context=(decision.params or {}).get("is_inherited_context", False),
                )
                if _coverage is not None:
                    return _coverage
                from app.services.incident_sql import (
                    _REFERRAL_RE as _REF_RE,
                    _is_bare_referential as _is_bare_ref,
                )

                _ref_forced_owner: str | None = None
                _ref_candidate = service.extract_entity_candidate(question)
                _ref_rest = (_ref_candidate[1] or "") if _ref_candidate else ""
                if _REF_RE.search(question or "") and _is_bare_ref(_ref_rest):
                    _rname, _rres = self._resolve_referential_or_confirm(
                        session_id, "incident", "count", None, 1,
                        range_start, range_end,
                        turn_version if turn_version is not None else self._sessions.current_version(session_id),
                        rid)
                    if _rres is not None:
                        return _rres
                    _ref_forced_owner = _rname or ""
                kind, resolved_name, resolution = service.resolve_entity(question)
                name = resolved_name or str((decision.params or {}).get("name") or "").strip() or ""
                if _ref_forced_owner is not None:
                    kind, name, resolution = ("customer", _ref_forced_owner, False)
                if kind == "none" or not name:
                    # «پیدا نشد» is ONLY for a valid candidate that matches
                    # nothing. An empty/invalid candidate («؟», digits, single
                    # char) must surrender, never render «نامِ «؟» پیدا نشد».
                    if not name:
                        extracted = service.extract_entity_candidate(question)
                        name = str(extracted[1]).strip() if (extracted and extracted[1]) else ""
                    if not name:
                        return None
                    answer = format_latest_entity_answer("none", name, None)
                    table = {"columns": ["total_count"], "rows": [{"total_count": 0}]}
                elif kind == "owner_ambiguous":
                    # Multiple owners share the surname — clarify, never auto-pick.
                    cands = resolution if isinstance(resolution, list) else []
                    cands_str = "، ".join(str(c) for c in cands[:5])
                    answer = f"چند مالک با نام «{name}» پیدا شد: {cands_str}. لطفاً نام کامل را مشخص کنید."
                    return ChatResult(
                        answer=answer, kind="clarification", sources=[],
                        table={"columns": [], "rows": []},
                        meta={"source_type": "incident_sql", "query_executed": False,
                              "reason": "ambiguous_owner_name",
                              "route": decision.route.value},
                        session_id=session_id,
                    )
                elif kind == "customer":
                    cust_id = (decision.params or {}).get("customer_id")
                    cust_type = (decision.params or {}).get("customer_type") or 1
                    if not cust_id:
                        ok, cid, cname, ctype, terminal = self._resolve_customer_canonical_strict(
                            name, session_id=session_id, route_val=decision.route.value
                        )
                        if not ok:
                            return terminal
                        cust_id = cid
                        name = cname
                        cust_type = ctype or 1
                    count, meta = service.count_by_customer(name, customer_id=cust_id, customer_type=cust_type, start_date=range_start, end_date=range_end)
                    answer = format_customer_count_answer(name, count) + _resolution_note(resolution)
                    table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
                    # Customer scope travels in meta so session focus follows
                    # this turn (ordinal snapshot compatibility). Owner-kind
                    # names below deliberately stay out of customer scope.
                    meta = {**meta, "context_customer": name, "context_customer_id": cust_id, "context_customer_type": cust_type}
                else:
                    answered = any(term in question.lower() for term in ("جواب داده", "پاسخ داده"))
                    count, _field, used_modified_by, meta = service.count_by_owner(name, answered=answered, start_date=range_start, end_date=range_end)
                    answer = format_owner_count_answer(name, count, used_modified_by) + _resolution_note(resolution)
                    table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
                    # Owner scope travels in meta so session focus follows
                    # this turn for possessive follow-ups («آخرین تیکتش»).
                    meta = {**meta, "context_owner": name}
            elif decision.route is QuestionRoute.INCIDENT_TOP_OWNERS_SQL:
                rows, meta = service.top_owners(service.extract_limit(question, default=10), range_start, range_end)
                answer = format_top_owners_answer(rows)
                table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
            elif decision.route is QuestionRoute.INCIDENT_CUSTOMER_SQL:
                _params = decision.params or {}
                from app.sql_agent.incident_states import requested, resolve
                from app.sql_agent.catalog import get_active_sources
                _state_intents=requested(question)
                try:_state_codes=resolve(get_active_sources().sources['incident'],_state_intents)
                except Exception:
                    return self._followup_clarification('وضعیت درخواست از metadata تأیید نشد؛ هیچ داده‌ای خوانده نشد.','status_unverified',session_id,rid)
                _coverage = _coverage_guard(
                    question=question, route=decision.route.value,
                    name_param=_params.get("name"), statuses=list(_state_codes), status_canonicals=list(_state_intents),
                    effective_range=effective_range, session_id=session_id,
                    is_inherited_context=_params.get("is_inherited_context", False),
                )
                if _coverage is not None:
                    return _coverage
                if _params.get("is_inherited_context"):
                    # Session-derived customer: the question carries only a
                    # pronoun («تعداد تیکت هایش»), so re-resolving from its
                    # text would miss the name. The inherited name is the plan.
                    kind = "customer"
                    name = str(_params.get("name") or "").strip()
                    resolution = False
                else:
                    _pname = str(_params.get("name") or "").strip()
                    if _pname:
                        kind = "customer"
                        name = _pname
                        resolution = False
                    else:
                        kind, name, resolution = service.resolve_entity(question)
                if has_required_customer_scope and (kind != "customer" or not name or resolution == "ambiguous"):
                    answer = "مشتری مشخصی برای این درخواست یافت نشد یا نام مشتری مبهم است. لطفاً نام دقیق مشتری را مشخص کنید."
                    table = {"columns": [], "rows": []}
                    meta = {"source_type": "incident_sql", "query_executed": False,
                            "reason": "customer_unresolved_or_ambiguous",
                            "topic_change": {"outcome": "customer_not_found", "attempted": name or ""}}
                    return ChatResult(answer=answer, kind="clarification", sources=[], table=table, meta=meta, session_id=session_id)
                elif kind == "none" or not name:
                    answer = format_customer_answer(name or "؟", [])
                    table = {"columns": [], "rows": []}
                    meta = {"source_type": "incident_sql", "query_executed": False,
                            "topic_change": {"outcome": "customer_not_found",
                                             "attempted": name or ""}}
                else:
                    cust_id = _params.get("customer_id")
                    cust_type = _params.get("customer_type") or 1
                    if not cust_id:
                        ok, cid, cname, ctype, terminal = self._resolve_customer_canonical_strict(
                            name, session_id=session_id, route_val=decision.route.value
                        )
                        if not ok:
                            return terminal
                        cust_id = cid
                        name = cname
                        cust_type = ctype or 1
                    if _params.get("inherited_count_intent"):
                        # A count follow-up routed here by inheritance («چندتاست؟»)
                        # answers with a count, not a list, scoped to the customer.
                        count, meta = service.count_by_customer(name, customer_id=cust_id, customer_type=cust_type, start_date=range_start, end_date=range_end, state_codes=_state_codes)
                        answer = format_customer_count_answer(name, count)
                        table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
                        meta = {**meta, "context_customer": name, "context_customer_id": cust_id, "context_customer_type": cust_type}
                    else:
                        rows, meta = service.list_by_customer(name, service.extract_limit(question, default=50), customer_id=cust_id, customer_type=cust_type, start_date=range_start, end_date=range_end, state_codes=_state_codes)
                        answer = format_customer_answer(name, rows) + _resolution_note(resolution)
                        table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
                        meta = {**meta, "context_customer": name, "context_customer_id": cust_id, "context_customer_type": cust_type,
                                "context_tickets": [r.get("ticket") for r in rows if r.get("ticket")]}
            elif decision.route is QuestionRoute.OPPORTUNITY_COUNT_SQL:
                # Count opportunities for a customer (resolved via unified chain), or whole-system with status filter
                params = decision.params or {}
                unknown_status = params.get("unknown_status")
                if unknown_status:
                    # Unknown status word - honest clarification (fail-closed:
                    # no SQL, no template commit - see _committable_table_result).
                    # Lists only executable Opportunity choices: لغو is
                    # intentionally unsupported and must not be advertised.
                    return ChatResult(
                        answer=(
                            f"وضعیت \"{unknown_status}\" وجود ندارد؛ "
                            "وضعیت‌های قابل استفاده برای فرصت‌ها: "
                            "باز/در جریان، متوقف/معلق، برنده و پیش‌فروش."
                        ),
                        kind="clarification",
                        sources=[],
                        table={"columns": [], "rows": []},
                        meta={"source_type": "opportunity_sql", "query_executed": False, "reason": "unknown_status", "unknown_status": unknown_status, "route": decision.route.value},
                        session_id=session_id,
                    )
                else:
                    _coverage = _coverage_guard(
                        question=question, route=decision.route.value,
                        name_param=params.get("name"), statuses=params.get("statuses"),
                        status_canonicals=params.get("status_canonicals"),
                        effective_range=effective_range, session_id=session_id,
                        is_inherited_context=params.get("is_inherited_context", False),
                    )
                    if _coverage is not None:
                        return _coverage
                    from app.services.incident_sql import (
                        _REFERRAL_RE as _REF_RE,
                        _is_bare_referential as _is_bare_ref,
                    )

                    _ref_forced: str | None = None
                    _ref_candidate = service.extract_entity_candidate(question)
                    _ref_rest = (_ref_candidate[1] or "") if _ref_candidate else ""
                    if _REF_RE.search(question or "") and _is_bare_ref(_ref_rest):
                        _rname, _rres = self._resolve_referential_or_confirm(
                            session_id, "opportunity", "count", None, 1,
                            range_start, range_end,
                            turn_version if turn_version is not None else self._sessions.current_version(session_id),
                            rid)
                        if _rres is not None:
                            return _rres
                        _ref_forced = _rname or ""
                    kind, resolved_name, resolution = service.resolve_entity(question)
                    name = resolved_name or str(params.get("name") or "").strip() or ""
                    if _ref_forced is not None:
                        kind, name, resolution = ("customer", _ref_forced, False)
                    statuses = params.get("statuses")
                    if kind == "none" or not name:
                        if not name:
                            extracted = service.extract_entity_candidate(question)
                            cand_name = str(extracted[1]).strip() if (extracted and extracted[1]) else ""
                            if cand_name and is_plausible_entity_name(cand_name) and cand_name not in ("با وضعیت", "وضعیت", "فروش"):
                                name = cand_name
                        if not name:
                            if has_required_customer_scope:
                                return ChatResult(
                                    answer="مشتری مشخصی برای این درخواست یافت نشد. لطفاً نام مشتری را مشخص کنید.",
                                    kind="clarification",
                                    sources=[],
                                    table={"columns": [], "rows": []},
                                    meta={"source_type": "opportunity_sql", "query_executed": False, "reason": "missing_customer_scope", "route": decision.route.value},
                                    session_id=session_id,
                                )
                            # Whole-system count with status filter
                            count, meta = service.count_opportunities(statuses, range_start, range_end)
                            meta = {**meta, **_table_status_meta(params)}
                            canonicals = list(params.get("status_canonicals") or [])
                            multi = opportunity_status_display(canonicals, statuses) if len(canonicals) > 1 else ""
                            if multi:
                                answer = f"در کل {count} فرصت با وضعیت‌های «{multi}» وجود دارد.\nمنبع: SQL Server / opportunity"
                            else:
                                status_label = ""
                                disclaimer = ""
                                if statuses:
                                    if set(statuses) == {1}:
                                        status_label = " (در جریان)"
                                    elif set(statuses) in ({1, 2}, {1, 2, 5}):
                                        status_label = " (باز)"
                                    elif set(statuses) == {3}:
                                        status_label = " (برنده)"
                                        disclaimer = " (توجه: وضعیت برنده بودن در فرصت‌های فروش، به معنی فروش قطعی یا درآمد ثبت‌شده نیست)"
                                    elif set(statuses) == {2}:
                                        status_label = " (معلق)"
                                answer = f"در کل {count} فرصت{status_label} وجود دارد{disclaimer}.\nمنبع: SQL Server / opportunity"
                            table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
                        else:
                            answer = format_latest_entity_answer("none", name, None)
                            table = {"columns": ["total_count"], "rows": [{"total_count": 0}]}
                    else:
                        _opp_cust_id = params.get("customer_id")
                        _opp_cust_type = params.get("customer_type") or 1
                        if not _opp_cust_id and name:
                            ok, cid, cname, ctype, terminal = self._resolve_customer_canonical_strict(
                                name, session_id=session_id, route_val=decision.route.value, source_type="opportunity_sql"
                            )
                            if not ok:
                                return terminal
                            _opp_cust_id = cid
                            name = cname
                            _opp_cust_type = ctype or 1
                        count, meta = service.count_opportunities_of(name, statuses, range_start, range_end, customer_id=_opp_cust_id, customer_type=_opp_cust_type)
                        meta = {**meta, **_table_status_meta(params), "context_customer": name, "context_customer_id": _opp_cust_id, "context_customer_type": _opp_cust_type}
                        answer = format_opportunity_count_answer(
                            name, count, statuses, list(params.get("status_canonicals") or [])
                        ) + _resolution_note(resolution)
                        table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
            elif decision.route is QuestionRoute.OPPORTUNITY_LIST_SQL:
                params = decision.params or {}
                if params.get("kind") == "domain_compound_ordinal":
                    _c_name = str(params.get("name") or "").strip()
                    _c_ordinal = int(params.get("ordinal", 1))
                    _c_op = str(params.get("field") or params.get("operation") or "summary")
                    _rk, _rn, _rnote = service.resolve_entity(_c_name)
                    _target_name = _rn if _rk != "none" and _rn else _c_name
                    rows, meta = service.list_opportunities_of(_target_name, limit=50)
                    if not rows:
                        return ChatResult(
                            answer=f"فرصتی برای مشتری «{_target_name}» پیدا نشد.\nمنبع: SQL Server / opportunity",
                            kind="incident_sql", sources=[],
                            table={"columns": [], "rows": []},
                            meta={**meta, "source_type": "opportunity_sql", "route": decision.route.value},
                            session_id=session_id,
                        )
                    _idx = (len(rows) - 1) if _c_ordinal == -1 else (_c_ordinal - 1)
                    if not (0 <= _idx < len(rows)):
                        return self._followup_clarification(
                            f"شماره {_c_ordinal} در فهرست فرصت‌های «{_target_name}» ({len(rows)} مورد) وجود ندارد.",
                            "domain_ordinal_out_of_range", session_id, rid,
                        )
                    _sel_row = rows[_idx]
                    _sel_id = str(_sel_row.get("opportunity_id") or "")
                    from app.services.incident_sql import format_opportunity_detail_answer as _format_opp_detail
                    answer = _format_opp_detail(_sel_row, _c_op)
                    _ver = turn_version if turn_version is not None else self._sessions.current_version(session_id)
                    ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
                    ctx["active_domain"] = "opportunity"
                    if _sel_id:
                        ctx["opp_last_record"] = {"id": _sel_id}
                    ctx["opp_last_set"] = {
                        "ids": [str(r.get("opportunity_id")) for r in rows if r.get("opportunity_id")],
                        "count": len(rows),
                        "version": int(_ver),
                        "operation": "list",
                        "customer": _target_name,
                        "outcome": "ok",
                    }
                    _push_recent_customer(ctx, _target_name)
                    self._sessions.commit_context(session_id, ctx, _ver)
                    return ChatResult(
                        answer=answer,
                        kind="incident_sql",
                        sources=[],
                        table={"columns": list(_sel_row.keys()), "rows": [_sel_row]},
                        meta={**meta, "source_type": "opportunity_sql", "route": decision.route.value,
                              "context_customer": _target_name, "selected_id": _sel_id},
                        session_id=session_id,
                    )
                unknown_status = params.get("unknown_status")
                if unknown_status:
                    # Unknown status word - honest clarification (fail-closed:
                    # no SQL, no template commit - see _committable_table_result).
                    # Lists only executable Opportunity choices: لغو is
                    # intentionally unsupported and must not be advertised.
                    return ChatResult(
                        answer=(
                            f"وضعیت \"{unknown_status}\" وجود ندارد؛ "
                            "وضعیت‌های قابل استفاده برای فرصت‌ها: "
                            "باز/در جریان، متوقف/معلق، برنده و پیش‌فروش."
                        ),
                        kind="clarification",
                        sources=[],
                        table={"columns": [], "rows": []},
                        meta={"source_type": "opportunity_sql", "query_executed": False, "reason": "unknown_status", "unknown_status": unknown_status, "route": decision.route.value},
                        session_id=session_id,
                    )
                else:
                    # Plural owner («مالک فرصت‌ها») is already an explicit
                    # owner operation: answer from the displayed set or ask
                    # a targeted selection question. Never the generic
                    # count/latest/list clarification.
                    if _is_plural_owner_request(question, "opportunity"):
                        _set_owner_ver = (turn_version if turn_version is not None
                                          else self._sessions.current_version(session_id))
                        return self._answer_opportunity_set_owner(
                            question, session_id, rid, _set_owner_ver)
                    _dom_action, _dom_limit = self._domain_list_operation(params)
                    _ver = turn_version if turn_version is not None else self._sessions.current_version(session_id)
                    if _dom_action in ("unspecified", "invalid"):
                        return self._clarify_domain_operation(
                            "opportunity", _dom_action, params, session_id, rid,
                            _ver, range_start, range_end)
                    _coverage = _coverage_guard(
                        question=question, route=decision.route.value,
                        name_param=params.get("name"), statuses=params.get("statuses"),
                        status_canonicals=params.get("status_canonicals"),
                        effective_range=effective_range, session_id=session_id,
                        is_inherited_context=params.get("is_inherited_context", False),
                    )
                    if _coverage is not None:
                        return _coverage
                    _forced_scope: str | None = None
                    _forced_note = False
                    if _dom_action == "latest":
                        # Strict scope for latest operations: resolve the
                        # extractor binding (never the whole question), fail
                        # closed on miss/ambiguity, and never fall back to a
                        # global list.
                        _lop = str(params.get("operation") or "latest_list")
                        _lname = str(params.get("name") or "").strip()
                        _lkind = str(params.get("name_kind") or "")
                        from app.services.incident_sql import _REFERRAL_RE as _REF_RE

                        if _lkind == "referential" or (not _lname and _REF_RE.search(question or "")):
                            _rname, _rres = self._resolve_referential_or_confirm(
                                session_id, "opportunity", _lop,
                                params.get("requested_count"), _dom_limit,
                                range_start, range_end, _ver, rid)
                            if _rres is not None:
                                return _rres
                            _forced_scope, _forced_note = (_rname or ""), False
                        elif _lname and _lkind == "candidate":
                            _o, _c = service.distinct_entity_lists()
                            _ck, _cr, _camb = disambiguate_entity(_lname, _o, _c)
                            if _ck == "none":
                                return ChatResult(
                                    answer=f"مشتری با نام «{_lname}» پیدا نشد.\nمنبع: SQL Server / opportunity",
                                    kind="incident_sql", sources=[],
                                    table={"columns": [], "rows": []},
                                    meta={"source_type": "opportunity_sql", "query_executed": False,
                                          "topic_change": {"outcome": "customer_not_found", "attempted": _lname}},
                                    session_id=session_id,
                                )
                            if _camb and not _is_exact_entity_match(_lname, _cr):
                                return self._clarify_entity_choice(
                                    _lname, _o, _c, "domain_latest", _dom_limit,
                                    session_id, rid, _ver, range_start, range_end,
                                    domain="opportunity", operation=_lop)
                            _forced_scope, _forced_note = (_cr or _lname), _resolution_note(_camb)
                        elif _lname:
                            _rk, _rn, _rnote = service.resolve_entity(question)
                            if _rk == "none" or not _rn:
                                return ChatResult(
                                    answer=f"مشتری با نام «{_lname}» پیدا نشد.\nمنبع: SQL Server / opportunity",
                                    kind="incident_sql", sources=[],
                                    table={"columns": [], "rows": []},
                                    meta={"source_type": "opportunity_sql", "query_executed": False,
                                          "topic_change": {"outcome": "customer_not_found", "attempted": _lname}},
                                    session_id=session_id,
                                )
                            _forced_scope, _forced_note = _rn, _resolution_note(_rnote)
                        else:
                            _forced_scope, _forced_note = "", False
                    kind, name, resolution = service.resolve_entity(question)
                    if _dom_action == "latest" and _forced_scope is not None:
                        kind, name, resolution = (
                            ("customer", _forced_scope, _forced_note) if _forced_scope
                            else ("none", None, False))
                    if (kind == "none" or not name) and params.get("name"):
                        kind, name, resolution = ("customer", str(params.get("name")).strip(), False)
                    statuses = params.get("statuses")
                    _list_limit = _dom_limit if _dom_action == "latest" else service.extract_limit(question, default=10)
                    if kind == "none" or not name:
                        if has_required_customer_scope:
                            return ChatResult(
                                answer="مشتری مشخصی برای این درخواست یافت نشد. لطفاً نام مشتری را مشخص کنید.",
                                kind="clarification",
                                sources=[],
                                table={"columns": [], "rows": []},
                                meta={"source_type": "opportunity_sql", "query_executed": False, "reason": "missing_customer_scope", "route": decision.route.value},
                                session_id=session_id,
                            )
                        # Whole-system list with status filter
                        rows, meta = service.list_opportunities(statuses, _list_limit, range_start, range_end)
                        meta = {**meta, **_table_status_meta(params)}
                        if _dom_action == "latest":
                            meta = {**meta, "requested_count": params.get("requested_count"),
                                    "applied_limit": _list_limit,
                                    "domain_operation": params.get("operation"),
                                    "retrieval_range": {"start": range_start, "end": range_end}}
                        canonicals = list(params.get("status_canonicals") or [])
                        multi = opportunity_status_display(canonicals, statuses) if len(canonicals) > 1 else ""
                        if not rows:
                            if multi:
                                answer = f"فرصتی با وضعیت‌های «{multi}» پیدا نشد.\nمنبع: SQL Server / opportunity"
                            else:
                                status_label = ""
                                if statuses:
                                    if set(statuses) in ({1, 2}, {1, 2, 5}):
                                        status_label = " (باز)"
                                    elif set(statuses) == {3}:
                                        status_label = " (برنده)"
                                    elif set(statuses) == {2}:
                                        status_label = " (معلق)"
                                answer = f"فرصتی{status_label} پیدا نشد.\nمنبع: SQL Server / opportunity"
                        else:
                            if multi:
                                answer = f"فرصت‌ها با وضعیت‌های «{multi}» ({len(rows)} مورد):"
                            else:
                                status_label = ""
                                if statuses:
                                    if set(statuses) in ({1, 2}, {1, 2, 5}):
                                        status_label = " (باز)"
                                    elif set(statuses) == {3}:
                                        status_label = " (برنده)"
                                    elif set(statuses) == {2}:
                                        status_label = " (معلق)"
                                answer = f"فرصت‌ها{status_label} ({len(rows)} مورد):"
                            for index, row in enumerate(rows, start=1):
                                opp_name = row.get("name") or "بدون نام"
                                status = row.get("status_label") or (_code_text(row.get("status_code")) or "نامشخص")
                                value = row.get("estimated_value_display") or "بدون مبلغ"
                                created = str(row.get("created_on") or "")[:10] if row.get("created_on") else "تاریخ نامشخص"
                                answer += f"\n{index}) {opp_name} — {status} — {value} — {created}"
                            answer += "\nمنبع: SQL Server / opportunity"
                        table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
                        try:
                            _lf0 = str((params.get("field") or "")).strip().lower()
                            _lop0 = str(params.get("operation") or "")
                            if _dom_action == "latest" and _lop0 == "latest_one" and _lf0 in ("owner", "status", "date") and len(rows) == 1:
                                from app.services.incident_sql import format_opportunity_detail_answer as _opp_detail0
                                _intent0 = {"owner": "owner", "status": "status", "date": "date"}[_lf0]
                                answer = _opp_detail0(rows[0], _intent0)
                        except Exception:
                            pass
                    else:
                        _opp_cust_id = params.get("customer_id")
                        _opp_cust_type = params.get("customer_type") or 1
                        if not _opp_cust_id and name:
                            ok, cid, cname, ctype, terminal = self._resolve_customer_canonical_strict(
                                name, session_id=session_id, route_val=decision.route.value, source_type="opportunity_sql"
                            )
                            if not ok:
                                return terminal
                            _opp_cust_id = cid
                            name = cname
                            _opp_cust_type = ctype or 1
                        rows, meta = service.list_opportunities_of(name, statuses, _list_limit, range_start, range_end, customer_id=_opp_cust_id, customer_type=_opp_cust_type)
                        meta = {**meta, **_table_status_meta(params), "context_customer": name, "context_customer_id": _opp_cust_id, "context_customer_type": _opp_cust_type}
                        if _dom_action == "latest":
                            meta = {**meta, "requested_count": params.get("requested_count"),
                                    "applied_limit": _dom_limit,
                                    "domain_operation": params.get("operation"),
                                    "retrieval_range": {"start": range_start, "end": range_end}}
                        answer = format_opportunity_answer(
                            name, rows, statuses, list(params.get("status_canonicals") or [])
                        ) + _resolution_note(resolution)
                        table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
                    # Explicit latest_one + field («مالک/وضعیت/تاریخ آخرین فرصت B»)
                    # executes latest_one + approved field projection, never a
                    # plain list or Company 360. Single-row success answers the
                    # field; multi-row/empty keeps the list/empty contract.
                    try:
                        _lf = str((params.get("field") or "")).strip().lower()
                        _lop3 = str(params.get("operation") or "")
                        if _dom_action == "latest" and _lop3 == "latest_one" and _lf in ("owner", "status", "date") and len(rows) == 1:
                            from app.services.incident_sql import format_opportunity_detail_answer as _opp_detail
                            _intent = {"owner": "owner", "status": "status", "date": "date"}[_lf]
                            answer = _opp_detail(rows[0], _intent)
                            # Keep single-row table for ID invariant; reduce
                            # free-text projection is a handler concern, but
                            # masking remains structural via ChatResult.
                            table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
                    except Exception:
                        pass
            elif decision.route is QuestionRoute.LEAD_COUNT_SQL:
                # Count leads for a company (resolved via unified chain), or whole-system with status filter
                params = decision.params or {}
                unknown_status = params.get("unknown_status")
                valid_statuses = params.get("valid_statuses", "جدید/تماس گرفته شده/قابل پذیرش/از دیگری خرید کرده/موفق به تماس نکردیم/دیگر علاقمند نیستند/لغو شده")
                if unknown_status:
                    # Unknown status word - honest clarification (fail-closed:
                    # no SQL, no template commit - see _committable_table_result).
                    return ChatResult(
                        answer=f"وضعیت \"{unknown_status}\" وجود ندارد؛ وضعیت‌ها: {valid_statuses}",
                        kind="clarification",
                        sources=[],
                        table={"columns": [], "rows": []},
                        meta={"source_type": "lead_sql", "query_executed": False, "reason": "unknown_status", "unknown_status": unknown_status, "route": decision.route.value},
                        session_id=session_id,
                    )
                else:
                    _coverage = _coverage_guard(
                        question=question, route=decision.route.value,
                        name_param=params.get("name"), statuses=params.get("statuses"),
                        status_canonicals=params.get("status_canonicals"),
                        effective_range=effective_range, session_id=session_id,
                        is_inherited_context=params.get("is_inherited_context", False),
                    )
                    if _coverage is not None:
                        return _coverage
                    from app.services.incident_sql import (
                        _REFERRAL_RE as _REF_RE,
                        _is_bare_referential as _is_bare_ref,
                    )

                    _ref_forced_lead: str | None = None
                    _ref_candidate = service.extract_entity_candidate(question)
                    _ref_rest = (_ref_candidate[1] or "") if _ref_candidate else ""
                    if _REF_RE.search(question or "") and _is_bare_ref(_ref_rest):
                        _rname, _rres = self._resolve_referential_or_confirm(
                            session_id, "lead", "count", None, 1,
                            range_start, range_end,
                            turn_version if turn_version is not None else self._sessions.current_version(session_id),
                            rid)
                        if _rres is not None:
                            return _rres
                        _ref_forced_lead = _rname or ""
                    kind, resolved_name, resolution = service.resolve_entity(question)
                    lead_extracted = service.extract_entity_candidate(question)
                    # Leads filter on CompanyName, which is often a short/variant
                    # name; prefer the question's own company text over the
                    # canonical account name resolved via CustomerIdName.
                    name = (
                        str(params.get("name") or "").strip()
                        or (str(lead_extracted[1]).strip() if lead_extracted and lead_extracted[1] else "")
                        or resolved_name
                        or ""
                    )
                    if _ref_forced_lead is not None:
                        name = _ref_forced_lead
                    statuses = params.get("statuses")
                    if not name:
                        if has_required_customer_scope:
                            return ChatResult(
                                answer="مشتری مشخصی برای این درخواست یافت نشد. لطفاً نام مشتری را مشخص کنید.",
                                kind="clarification",
                                sources=[],
                                table={"columns": [], "rows": []},
                                meta={"source_type": "lead_sql", "query_executed": False, "reason": "missing_customer_scope", "route": decision.route.value},
                                session_id=session_id,
                            )
                        # Whole-system count with status filter, state_code, or opportunity condition
                        lead_sc = params.get("state_code")
                        lead_ho = params.get("has_qualifying_opportunity")
                        count, meta = service.count_leads(
                            statuses, range_start, range_end,
                            state_code=lead_sc,
                            has_qualifying_opportunity=lead_ho,
                        )
                        meta = {**meta, **_table_status_meta(params)}
                        canonicals = list(params.get("status_canonicals") or [])
                        multi = lead_status_display(canonicals, statuses) if len(canonicals) > 1 else ""
                        if multi:
                            answer = f"در کل {count} سرنخ با وضعیت‌های «{multi}» وجود دارد.\nمنبع: SQL Server / lead"
                        elif lead_sc == 0:
                            answer = f"در کل {count} سرنخ (باز) وجود دارد.\nمنبع: SQL Server / lead"
                        elif lead_ho is True:
                            answer = f"در کل {count} سرنخ دارای فرصت فروش وجود دارد.\nمنبع: SQL Server / lead"
                        else:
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
                                    status_label = " (موفق به تماس نکردیم)"
                                elif set(statuses) == {6}:
                                    status_label = " (دیگر علاقمند نیستند)"
                                elif set(statuses) == {7}:
                                    status_label = " (لغو شده)"
                            answer = f"در کل {count} سرنخ{status_label} وجود دارد.\nمنبع: SQL Server / lead"
                        table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
                    else:
                        count, meta = service.count_leads_of(name, statuses, range_start, range_end)
                        meta = {**meta, **_table_status_meta(params), "context_company": name}
                        answer = format_lead_count_answer(
                            name, count, statuses, list(params.get("status_canonicals") or [])
                        ) + _resolution_note(resolution)
                        table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
            elif decision.route is QuestionRoute.LEAD_LIST_SQL:
                params = decision.params or {}
                unknown_status = params.get("unknown_status")
                valid_statuses = params.get("valid_statuses", "جدید/تماس گرفته شده/قابل پذیرش/از دیگری خرید کرده/موفق به تماس نکردیم/دیگر علاقمند نیستند/لغو شده")
                if unknown_status:
                    # Unknown status word - honest clarification (fail-closed:
                    # no SQL, no template commit - see _committable_table_result).
                    return ChatResult(
                        answer=f"وضعیت \"{unknown_status}\" وجود ندارد؛ وضعیت‌ها: {valid_statuses}",
                        kind="clarification",
                        sources=[],
                        table={"columns": [], "rows": []},
                        meta={"source_type": "lead_sql", "query_executed": False, "reason": "unknown_status", "unknown_status": unknown_status, "route": decision.route.value},
                        session_id=session_id,
                    )
                else:
                    # Plural lead owner («مالک سرنخ‌ها») is owner-explicit:
                    # lead exposes no verified owner relationship, so this
                    # is explicit unsupported, never a generic operation
                    # question.
                    if _is_plural_owner_request(question, "lead"):
                        return self._followup_clarification(
                            "دریافت مالک سرنخ در حال حاضر از منبع تأییدشده پشتیبانی نمی‌شود.",
                            "unsupported_domain_field", session_id, rid)
                    _dom_action, _dom_limit = self._domain_list_operation(params)
                    _ver = turn_version if turn_version is not None else self._sessions.current_version(session_id)
                    if _dom_action in ("unspecified", "invalid"):
                        return self._clarify_domain_operation(
                            "lead", _dom_action, params, session_id, rid,
                            _ver, range_start, range_end)
                    _coverage = _coverage_guard(
                        question=question, route=decision.route.value,
                        name_param=params.get("name"), statuses=params.get("statuses"),
                        status_canonicals=params.get("status_canonicals"),
                        effective_range=effective_range, session_id=session_id,
                        is_inherited_context=params.get("is_inherited_context", False),
                    )
                    if _coverage is not None:
                        return _coverage
                    _forced_scope: str | None = None
                    _forced_note = False
                    if _dom_action == "latest":
                        _lop = str(params.get("operation") or "latest_list")
                        _lname = str(params.get("name") or "").strip()
                        _lkind = str(params.get("name_kind") or "")
                        from app.services.incident_sql import _REFERRAL_RE as _REF_RE

                        if _lkind == "referential" or (not _lname and _REF_RE.search(question or "")):
                            _rname, _rres = self._resolve_referential_or_confirm(
                                session_id, "lead", _lop,
                                params.get("requested_count"), _dom_limit,
                                range_start, range_end, _ver, rid)
                            if _rres is not None:
                                return _rres
                            _forced_scope, _forced_note = (_rname or ""), False
                        elif _lname and _lkind == "candidate":
                            _o, _c = service.distinct_entity_lists()
                            _ck, _cr, _camb = disambiguate_entity(_lname, _o, _c)
                            if _ck == "none":
                                return ChatResult(
                                    answer=f"شرکتی با نام «{_lname}» پیدا نشد.\nمنبع: SQL Server / lead",
                                    kind="incident_sql", sources=[],
                                    table={"columns": [], "rows": []},
                                    meta={"source_type": "lead_sql", "query_executed": False,
                                          "topic_change": {"outcome": "customer_not_found", "attempted": _lname}},
                                    session_id=session_id,
                                )
                            if _camb and not _is_exact_entity_match(_lname, _cr):
                                return self._clarify_entity_choice(
                                    _lname, _o, _c, "domain_latest", _dom_limit,
                                    session_id, rid, _ver, range_start, range_end,
                                    domain="lead", operation=_lop)
                            _forced_scope, _forced_note = (_cr or _lname), _resolution_note(_camb)
                        elif _lname:
                            _rk, _rn, _rnote = service.resolve_entity(question)
                            if _rk == "none" or not _rn:
                                return ChatResult(
                                    answer=f"شرکتی با نام «{_lname}» پیدا نشد.\nمنبع: SQL Server / lead",
                                    kind="incident_sql", sources=[],
                                    table={"columns": [], "rows": []},
                                    meta={"source_type": "lead_sql", "query_executed": False,
                                          "topic_change": {"outcome": "customer_not_found", "attempted": _lname}},
                                    session_id=session_id,
                                )
                            _forced_scope, _forced_note = _rn, _resolution_note(_rnote)
                        else:
                            _forced_scope, _forced_note = "", False
                    kind, resolved_name, resolution = service.resolve_entity(question)
                    if _dom_action == "latest" and _forced_scope is not None:
                        kind, resolved_name, resolution = (
                            ("customer", _forced_scope, _forced_note) if _forced_scope
                            else ("none", None, False))
                    lead_extracted = service.extract_entity_candidate(question)
                    name = (
                        str(params.get("name") or "").strip()
                        or (str(lead_extracted[1]).strip() if lead_extracted and lead_extracted[1] else "")
                        or resolved_name
                        or ""
                    )
                    if _dom_action == "latest" and _forced_scope is not None:
                        name = _forced_scope
                    statuses = params.get("statuses")
                    _list_limit = _dom_limit if _dom_action == "latest" else service.extract_limit(question, default=10)
                    _domain_meta = {}
                    if _dom_action == "latest":
                        _domain_meta = {"requested_count": params.get("requested_count"),
                                        "applied_limit": _list_limit,
                                        "domain_operation": params.get("operation"),
                                        "retrieval_range": {"start": range_start, "end": range_end}}
                    if not name:
                        if has_required_customer_scope:
                            return ChatResult(
                                answer="مشتری مشخصی برای این درخواست یافت نشد. لطفاً نام مشتری را مشخص کنید.",
                                kind="clarification",
                                sources=[],
                                table={"columns": [], "rows": []},
                                meta={"source_type": "lead_sql", "query_executed": False, "reason": "missing_customer_scope", "route": decision.route.value},
                                session_id=session_id,
                            )
                        # Whole-system list with status filter, state_code, or opportunity condition
                        lead_sc = params.get("state_code")
                        lead_ho = params.get("has_qualifying_opportunity")
                        rows, meta = service.list_leads(
                            statuses, _list_limit, range_start, range_end,
                            state_code=lead_sc,
                            has_qualifying_opportunity=lead_ho,
                        )
                        meta = {**meta, **_table_status_meta(params), **_domain_meta}
                        if _dom_action == "latest":
                            meta = {**meta, "requested_count": params.get("requested_count"),
                                    "applied_limit": _list_limit,
                                    "domain_operation": params.get("operation"),
                                    "retrieval_range": {"start": range_start, "end": range_end}}
                        canonicals = list(params.get("status_canonicals") or [])
                        multi = lead_status_display(canonicals, statuses) if len(canonicals) > 1 else ""
                        if not rows:
                            if multi:
                                answer = f"سرنخی با وضعیت‌های «{multi}» پیدا نشد.\nمنبع: SQL Server / lead"
                            else:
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
                                        status_label = " (موفق به تماس نکردیم)"
                                    elif set(statuses) == {6}:
                                        status_label = " (دیگر علاقمند نیستند)"
                                    elif set(statuses) == {7}:
                                        status_label = " (لغو شده)"
                                answer = f"سرنخی{status_label} پیدا نشد.\nمنبع: SQL Server / lead"
                        else:
                            if multi:
                                answer = f"سرنخ‌ها با وضعیت‌های «{multi}» ({len(rows)} مورد):"
                            else:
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
                                        status_label = " (موفق به تماس نکردیم)"
                                    elif set(statuses) == {6}:
                                        status_label = " (دیگر علاقمند نیستند)"
                                    elif set(statuses) == {7}:
                                        status_label = " (لغو شده)"
                                answer = f"سرنخ‌ها{status_label} ({len(rows)} مورد):"
                            for index, row in enumerate(rows, start=1):
                                full_name = row.get("full_name") or "بدون نام"
                                company_name = row.get("company_name") or "نامشخص"
                                subject = row.get("subject") or "بدون موضوع"
                                status = row.get("status_label") or (_code_text(row.get("status_code")) or "نامشخص")
                                created = str(row.get("created_on") or "")[:10] if row.get("created_on") else "تاریخ نامشخص"
                                qualified = row.get("qualified_opportunity_id")
                                qualified_str = f" → فرصت: {qualified}" if qualified else ""
                                answer += f"\n{index}) {full_name} ({company_name}) — {subject} — {status} — {created}{qualified_str}"
                            answer += "\nمنبع: SQL Server / lead"
                        table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
                    else:
                        rows, meta = service.list_leads_of(name, statuses, _list_limit, range_start, range_end)
                        # Lead CompanyName is free text, not a linked Account
                        # identity: scope is stamped as company provenance, so
                        # incident/customer follow-ups never inherit it.
                        meta = {**meta, **_table_status_meta(params), "context_company": name, **_domain_meta}
                        answer = format_lead_answer(
                            name, rows, statuses, list(params.get("status_canonicals") or [])
                        ) + _resolution_note(resolution)
                        table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
            elif decision.route is QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL:
                order = "asc" if service.is_least_customers(question) else "desc"
                limit = service.extract_limit(question, default=1 if "کدام" in question else 10)
                rows, meta = service.top_customers(limit, order=order, start_date=range_start, end_date=range_end)
                # Bug G: "... و مجموع تیکت‌های همین ۱۰ تا چقدر است؟" is a second
                # intent; the sum is computed in code from the same result set.
                wants_sum = any(t in question for t in ("مجموع", "جمع", "کل این", "همین"))
                answer = (
                    format_top_customers_sum_answer(rows, order) if wants_sum
                    else format_top_customers_answer(rows, order)
                )
                table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
            elif decision.route is QuestionRoute.INCIDENT_DISTINCT_CUSTOMER_SQL:
                count, meta = service.count_distinct_customers(range_start, range_end)
                answer = format_distinct_customers_answer(count)
                table = {"columns": ["customer_count"], "rows": [{"customer_count": count}]}
            elif decision.route is QuestionRoute.INCIDENT_YEAR_COUNT_SQL:
                year = service.extract_year(question)
                if year is None:
                    return None
                count, _start, _end, meta = service.get_incident_count_by_date_range(range_start, range_end)
                resolved_year = year
                answer = format_year_count_answer(resolved_year, count)
                table = {"columns": ["total_count", "year"], "rows": [{"total_count": count, "year": resolved_year}]}
            else:
                _coverage = _coverage_guard(question=question, route=decision.route.value, effective_range=effective_range, session_id=session_id, is_inherited_context=(decision.params or {}).get("is_inherited_context", False))
                if _coverage is not None:
                    return _coverage
                if range_start and range_end:
                    count, start, end, meta = service.get_incident_count_by_date_range(
                        range_start, range_end,
                    )
                    answer = format_date_range_count_answer(start, end, count)
                    table = {
                        "columns": ["total_count", "start_date", "end_date"],
                        "rows": [{"total_count": count, "start_date": start.isoformat(), "end_date": end.isoformat()}],
                    }
                else:
                    day = service.extract_day(question)
                    if day is None:
                        return self._maybe_answer_sql_agent(
                            question, history, session_id, max_tokens=max_tokens,
                            provider_mode=provider_mode, model_override=model_override,
                            request_id=request_id,
                        )
                    count, resolved_day, meta = service.count_by_date(day)
                    answer = format_date_count_answer(resolved_day, count)
                    table = {"columns": ["total_count", "date"], "rows": [{"total_count": count, "date": resolved_day.isoformat()}]}
        except Exception as exc:  # noqa: BLE001
            logger.warning("[INCIDENT_SQL] failed request_id=%s type=%s", rid or "-", type(exc).__name__)
            attempted = ""
            try:
                attempted = str((decision.params or {}).get("name") or "")
            except Exception:  # noqa: BLE001 - best-effort marker only
                attempted = ""
            return ChatResult(
                answer="دریافت نتیجه از SQL Server در حال حاضر ممکن نشد. لطفاً دوباره تلاش کنید یا با پشتیبان سامانه تماس بگیرید.",
                kind="incident_sql_unavailable",
                sources=[],
                meta={"source_type": "incident_sql", "request_id": rid, "query_executed": False,
                      "topic_change": {"outcome": "source_unavailable", "attempted": attempted}},
                session_id=session_id,
            )

        if decision.route is not QuestionRoute.INCIDENT_TICKET_SQL and effective_range and effective_range.start:
            row_count = len((table or {}).get("rows") or [])
            zero_count = any(
                int((row or {}).get(key) or 0) == 0
                for row in (table or {}).get("rows", [])
                for key in ("total_count", "customer_count")
                if key in (row or {})
            )
            _domain_entity = "incident"
            if decision.route in (QuestionRoute.OPPORTUNITY_COUNT_SQL, QuestionRoute.OPPORTUNITY_LIST_SQL):
                _domain_entity = "opportunity"
            elif decision.route in (QuestionRoute.LEAD_COUNT_SQL, QuestionRoute.LEAD_LIST_SQL):
                _domain_entity = "lead"
            answer = self._range_result(answer, effective_range, empty=(row_count == 0 or zero_count), entity=_domain_entity)
            meta = {**(meta or {}), "effective_range": {"start_date": range_start, "end_date": range_end, "label": effective_range.label}}
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        meta = {**(meta or {}), "route": decision.route.value}
        return ChatResult(answer=answer, kind="incident_sql", sources=[], table=table, meta=meta, session_id=session_id)

    def _answer_company_360(self, question: str, decision, session_id: str, request_id: str) -> ChatResult:
        """Deterministic company 360 card (no LLM), fully catalog-driven.

        Canonical Account identity comes from the Account table only
        (exact normalized or spaceless-alias match wins; a single
        substring candidate resolves with disclosure; several candidates
        clarify instead of a silent TOP 1 pick). The card is then built by
        the verified canonical AccountId — never re-resolved by a loose
        name inside build().
        """
        from app.services.company_360 import Company360Service, format_company_360

        rid = request_id or ""
        name = str((decision.params or {}).get("name") or "").strip()
        if not name:
            # A valid 360 intent with no extractable name must surrender, never
            # invent an account.
            return self._maybe_answer_sql_agent(question, None, session_id, request_id=rid)
        try:
            service = Company360Service(self._settings)
            outcome = service.resolve_account_canonical(name)
            status = str(outcome.get("status") or "none")
            if status == "ambiguous":
                alternatives = [a for a in (outcome.get("alternatives") or []) if a][:5]
                listed = "، ".join(f"«{a}»" for a in alternatives) or "چند حساب"
                answer = (
                    f"نام «{name}» به چند حساب اشاره می‌کند ({listed}). "
                    "لطفاً نام دقیق شرکت را بگویید."
                )
                self._sessions.append(session_id, "user", question)
                self._sessions.append(session_id, "assistant", answer)
                return ChatResult(
                    answer=answer, kind="clarification", sources=[],
                    table={"columns": [], "rows": []},
                    meta={"source_type": "company_360", "request_id": rid,
                          "query_executed": False, "reason": "account_ambiguous"},
                    session_id=session_id,
                )
            account = outcome.get("account") if status == "unique" else None
            card = service.build_by_id((account or {}).get("account_id")) if account else None
            resolution = False
            if account and str(account.get("name") or "") != name:
                resolution = f"نزدیک‌ترین: {account.get('name')}."
        except Exception as exc:  # noqa: BLE001
            logger.warning("[COMPANY_360] failed request_id=%s %s", rid or "-", exc)
            return ChatResult(
                answer="دریافت اطلاعات شرکت از SQL Server در حال حاضر ممکن نشد. لطفاً دوباره تلاش کنید.",
                kind="company_360_unavailable", sources=[],
                meta={"source_type": "company_360", "request_id": rid, "query_executed": False},
                session_id=session_id,
            )
        if card is None:
            answer = f"شرکتی با نام «{name}» پیدا نشد.\nمنبع: SQL Server / Account"
            self._sessions.append(session_id, "user", question)
            self._sessions.append(session_id, "assistant", answer)
            return ChatResult(
                answer=answer, kind="company_360", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "company_360", "request_id": rid, "query_executed": True, "found": False,
                      "topic_change": {"outcome": "customer_not_found", "attempted": name}},
                session_id=session_id,
            )
        answer = format_company_360(card) + _resolution_note(resolution)
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer, kind="company_360", sources=[],
            table={"columns": [], "rows": []},
            meta={"source_type": "company_360", "request_id": rid, "query_executed": True, "found": True,
                  "route": "COMPANY_360",
                  "context_customer": str((account or {}).get("name") or name),
                  "context_account_id": str((account or {}).get("account_id") or "")},
            session_id=session_id,
        )
        if card is None:
            answer = f"شرکتی با نام «{name}» پیدا نشد.\nمنبع: SQL Server / Account"
            self._sessions.append(session_id, "user", question)
            self._sessions.append(session_id, "assistant", answer)
            return ChatResult(
                answer=answer, kind="company_360", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "company_360", "request_id": rid, "query_executed": True, "found": False,
                      "topic_change": {"outcome": "customer_not_found", "attempted": name}},
                session_id=session_id,
            )
        answer = format_company_360(card) + _resolution_note(resolution)
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer, kind="company_360", sources=[],
            table={"columns": [], "rows": []},
            meta={"source_type": "company_360", "request_id": rid, "query_executed": True, "found": True,
                  "context_customer": name},
            session_id=session_id,
        )

    def _answer_ticket_thread(self, question: str, decision, session_id: str, request_id: str) -> ChatResult:
        """Deterministic ticket reply thread (no LLM), fully catalog-driven."""
        from app.services.ticket_thread import TicketThreadService, format_ticket_thread

        rid = request_id or ""
        ticket = str((decision.params or {}).get("ticket") or "").strip()
        if not ticket:
            return self._maybe_answer_incident_sql(
                question, None, session_id, request_id=rid,
            )
        try:
            service = TicketThreadService(self._settings)
            result = service.build(ticket)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[TICKET_THREAD] failed request_id=%s %s", rid or "-", exc)
            return ChatResult(
                answer="دریافت پاسخ‌های تیکت از SQL Server در حال حاضر ممکن نشد. لطفاً دوباره تلاش کنید.",
                kind="ticket_thread_unavailable", sources=[],
                meta={"source_type": "ticket_thread", "request_id": rid, "query_executed": False},
                session_id=session_id,
            )
        if result is None:
            answer = (
                f"تیکت «{ticket}» در جدول incident پیدا نشد؛ چنین شماره‌تیکتی وجود ندارد.\n"
                "منبع: SQL Server / incident"
            )
            self._sessions.append(session_id, "user", question)
            self._sessions.append(session_id, "assistant", answer)
            return ChatResult(
                answer=answer, kind="ticket_thread", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "ticket_thread", "request_id": rid, "query_executed": True, "found": False},
                session_id=session_id,
            )
        answer = format_ticket_thread(result)
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer, kind="ticket_thread", sources=[],
            table={"columns": [], "rows": []},
            meta={"source_type": "ticket_thread", "request_id": rid, "query_executed": True, "found": True},
            session_id=session_id,
        )

    def _answer_company_compare(self, question: str, decision, session_id: str, request_id: str, effective_range=None) -> ChatResult:
        """Compare two entities by ticket count (item 3b, no LLM).

        Mirrors the existing two-owner tool but resolves each side through the
        shared owner/customer chain, so «مقایسه شرکت X و Y» no longer falls to
        CLARIFY or a bare range count.
        """
        from app.services.incident_sql import format_owner_comparison_answer

        rid = request_id or ""
        params = decision.params or {}
        first = str(params.get("first") or "").strip()
        second = str(params.get("second") or "").strip()
        if not first or not second:
            return self._maybe_answer_sql_agent(question, None, session_id, request_id=rid)
        range_start = effective_range.start_iso if effective_range else None
        range_end = effective_range.end_iso if effective_range else None
        try:
            service = self._incident_sql()
            counts: list[int] = []
            labels: list[str] = []
            for raw_name in (first, second):
                kind, resolved, note = service.resolve_entity(f"مشتری {raw_name}")
                if kind == "none" or not resolved:
                    return ChatResult(
                        answer=f"مشتری یا مالکی با نام «{raw_name}» پیدا نشد.",
                        kind="company_compare", sources=[], table={"columns": [], "rows": []},
                        meta={"source_type": "company_compare", "request_id": rid, "query_executed": False},
                        session_id=session_id,
                    )
                name = resolved or raw_name
                if kind == "customer":
                    count, _meta = service.count_by_customer(name, start_date=range_start, end_date=range_end)
                else:
                    count, _f, _p, _meta = service.count_by_owner(name, start_date=range_start, end_date=range_end)
                counts.append(int(count))
                labels.append(name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[COMPANY_COMPARE] failed request_id=%s %s", rid or "-", exc)
            return ChatResult(
                answer="مقایسه در حال حاضر ممکن نشد. لطفاً دوباره تلاش کنید.",
                kind="company_compare_unavailable", sources=[],
                meta={"source_type": "company_compare", "request_id": rid, "query_executed": False},
                session_id=session_id,
            )
        answer = format_owner_comparison_answer(labels[0], counts[0], labels[1], counts[1])
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer, kind="incident_sql", sources=[],
            table={
                "columns": ["entity", "ticket_count"],
                "rows": [
                    {"entity": labels[0], "ticket_count": counts[0]},
                    {"entity": labels[1], "ticket_count": counts[1]},
                ],
            },
            meta={"source_type": "company_compare", "request_id": rid, "query_executed": True},
            session_id=session_id,
        )

    class _SimpleDecision:
        """Minimal decision stub carrying route params for internal delegation."""
        def __init__(self, params: dict | None = None, route=None, reason: str = "delegated") -> None:
            self.params = params or {}
            self.route = route
            self.reason = reason

    @staticmethod
    def _followup_clarification(answer: str, reason: str, session_id: str, request_id: str,
                                topic_change: dict | None = None) -> ChatResult:
        """Targeted clarification for unresolvable follow-ups (zero SQL)."""
        meta: dict = {"source_type": "incident_followup", "request_id": request_id,
                      "query_executed": False, "reason": reason, "route": "INCIDENT_FOLLOWUP_SQL"}
        if topic_change:
            meta["topic_change"] = topic_change
        return ChatResult(
            answer=answer, kind="clarification", sources=[],
            table={"columns": [], "rows": []}, meta=meta,
            session_id=session_id,
        )

    def _store_pending(
        self, session_id: str, pending: dict | None, failed: dict | None, turn_version: int,
    ) -> str:
        """Write control state (pending clarification / failed-topic marker).

        Version-guarded like all structured writes. Mutates a detached
        snapshot so a stale turn cannot dirty live state before rejection.
        Returns the mutation outcome for meta stamping.
        """
        ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
        if pending is None:
            ctx.pop("pending_clarification", None)
        else:
            ctx["pending_clarification"] = pending
        if failed is None:
            ctx.pop("failed_topic_change", None)
        elif failed:
            ctx["failed_topic_change"] = failed
        ok = self._sessions.commit_context(session_id, ctx, turn_version)
        return "committed" if ok else "rejected_stale"

    def _ref_entity_name(self, question: str) -> str | None:
        """Non-residue entity named by the reply itself, or None.

        Used to guard pending-ordinal/temporal binding: «آخرین تیکت بتا»
        resolves Beta instead of binding old choices, while bare «آخرین
        تیکت» (no entity) still binds pending newest-in-scope.
        """
        from app.services.incident_sql import IncidentSqlService

        candidate = IncidentSqlService.extract_entity_candidate(question)
        if candidate is None or not (candidate[1] or "").strip():
            return None
        residue = re.sub(
            r"(?:هایشان|هاشان|شان|شان|های|ها|هاي|هایی)\b", " ",
            str(candidate[1]), flags=re.IGNORECASE,
        )
        if " ".join(residue.split()):
            return str(candidate[1]).strip()
        return None

    def _is_explicit_new_turn(self, question: str, qn: str) -> bool:
        """Conservative explicit-new detection for pending preemption.

        Only shapes that independently identify a record/customer/scope count:
        a CAS ticket id, an extractable non-residue entity, Opportunity/Lead
        subjects, latest-ticket forms, schema words, or count/list intents.
        Bare ordinals, affirmatives and pronoun fragments never qualify.
        """
        from app.services import crm_vocabulary
        from app.services.incident_sql import IncidentSqlService

        if re.search(r"CAS-\d{5}", qn or "", re.IGNORECASE):
            return True
        candidate = IncidentSqlService.extract_entity_candidate(question)
        if candidate is not None and (candidate[1] or "").strip():
            residue = re.sub(
                r"(?:هایشان|هاشان|شان|شان|های|ها|هاي|هایی)\b", " ",
                str(candidate[1]), flags=re.IGNORECASE,
            )
            if " ".join(residue.split()):
                return True
        if any(
            crm_vocabulary.contains_word(qn, w)
            for w in ("فرصت", "سرنخ", "لید", "جدول", "جداول", "تعداد", "چند",
                      "لیست", "نمایش", "نشان", "آخرین", "اخرین", "جدیدترین",
                      "مقایسه", "بین", "کارشناس", "نیرو")
        ):
            return True
        return False

    def _pending_override_operation(self, qn: str) -> str | None:
        """Explicit operation in a pending reply (overrides inherited op)."""
        from app.services.question_router import (
            _FOLLOWUP_DATE_WORDS, _FOLLOWUP_OWNER_WORDS, _FOLLOWUP_STATUS_WORDS,
            _FOLLOWUP_SUMMARY_WORDS, _FOLLOWUP_TITLE_WORDS, _date_intent,
        )

        text = qn or ""
        if any(t in text for t in _FOLLOWUP_OWNER_WORDS):
            return "owner"
        if any(t in text for t in _FOLLOWUP_STATUS_WORDS):
            return "status"
        if any(t in text for t in _FOLLOWUP_DATE_WORDS):
            return _date_intent(text)
        if any(t in text for t in _FOLLOWUP_TITLE_WORDS):
            return "title"
        if any(t in text for t in _FOLLOWUP_SUMMARY_WORDS):
            return "summary"
        return None

    def _continue_ticket_choice(
        self, session_id: str, ticket_id: str, operation: dict,
        turn_version: int, request_id: str, question: str = "",
    ) -> ChatResult:
        """Bind a validated ticket ID and continue the pending operation.

        Re-fetches the record by ID (freshness + authorization recheck):
        a vanished record yields a safe outcome, never a substitution.
        """
        from app.services.incident_sql import (
            format_ticket_datetime_answer, format_ticket_owner_answer,
            format_ticket_status_answer, format_ticket_summary_answer,
            format_ticket_title_answer, format_ticket_weekday_answer,
        )

        rid = request_id or ""
        try:
            service = self._incident_sql()
            fresh, _meta = service.get_incident_by_ticket(ticket_id)
        except Exception:  # noqa: BLE001
            logger.warning("[PENDING] refresh failed request_id=%s type=%s",
                           rid or "-", "SQL")
            return self._unavailable_result(session_id, rid)
        if not fresh:
            self._store_pending(session_id, None, None, turn_version)
            return self._followup_clarification(
                f"تیکت «{ticket_id}» دیگر در دسترس نیست؛ جایگزینی انتخاب نشد. "
                "لطفاً دوباره بپرسید.",
                "selected_record_unavailable", session_id, rid,
            )
        op = str((operation or {}).get("intent") or "summary")
        try:
            if op == "date":
                answer = format_ticket_datetime_answer(fresh)
            elif op == "weekday":
                answer = format_ticket_weekday_answer(fresh)
            elif op == "owner":
                answer = format_ticket_owner_answer(fresh)
            elif op == "title":
                answer = format_ticket_title_answer(fresh)
            elif op in ("status", "date_status"):
                labels = service.incident_status_labels(
                    {fresh.get("status")} if fresh.get("status") is not None else set())
                label = labels.get(str(fresh.get("status")), "")
                if op == "status":
                    answer = format_ticket_status_answer(fresh, label or None)
                else:
                    date_part = format_ticket_datetime_answer(fresh).split("\n")[0]
                    status_part = format_ticket_status_answer(fresh, label or None).split("\n")[0]
                    answer = f"{date_part}\n{status_part}\nمنبع: SQL Server / incident"
            else:
                labels = service.incident_status_labels(
                    {fresh.get("status")} if fresh.get("status") is not None else set())
                label = labels.get(str(fresh.get("status")), "")
                is_problem_ask = any(w in question for w in ["مشکل", "علت", "خطا"]) if question else False
                if is_problem_ask:
                    try:
                        desc_text = str(fresh.get("description") or "").strip()
                        ticket_no = str(fresh.get("ticket") or "")
                        notes, _ = service.get_ticket_annotations(ticket_no)
                        ans_lines = [f"شرح مشکل / جزئیات تیکت {ticket_no}:", f"شرح: {desc_text}" if desc_text else "شرح: ندارد"]
                        if notes:
                            ans_lines.append("یادداشت‌ها/راه‌حل‌ها:")
                            for n in notes:
                                ans_lines.append(f"- {n}")
                        ans_lines.append("منبع: SQL Server / incident + annotation")
                        answer = "\n".join(ans_lines)
                    except Exception as exc:
                        print("EXC:", exc)
                        answer = format_ticket_summary_answer(fresh, label)
                else:
                    answer = format_ticket_summary_answer(fresh, label)
        except Exception:  # noqa: BLE001
            logger.warning("[PENDING] answer failed request_id=%s", rid or "-")
            return self._unavailable_result(session_id, rid)
        # Reactivate the validated record; the pending operation is fulfilled.
        # Snapshot-guarded: a stale turn must not dirty live state.
        # An explicit selection lifts any focus supersession.
        ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
        ctx["last_record"] = _record_to_context_row(fresh)
        ctx["record_superseded_by_focus"] = False
        ctx.pop("pending_clarification", None)
        ctx.pop("failed_topic_change", None)
        self._sessions.commit_context(session_id, ctx, turn_version)
        self._sessions.append(session_id, "user", "")
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer, kind="incident_sql", sources=[],
            table={"columns": list(fresh.keys()), "rows": [fresh]},
            meta={"source_type": "incident_followup", "request_id": rid,
                  "query_executed": True, "route": "INCIDENT_FOLLOWUP_SQL",
                  "sql_calls": 2, "session_version": int(turn_version),
                  "continued_pending": True},
            session_id=session_id,
        )

    def _maybe_continue_pending(
        self, question: str, session_id: str, turn_version: int, request_id: str,
    ) -> ChatResult | str | None:
        """Pending-clarification / failed-topic pre-route hook (ask + stream).

        Returns a ``ChatResult`` to answer immediately, the string
        ``"release"`` when the turn explicitly supersedes pending state (the
        caller clears control state and routes normally), or ``None`` to
        route normally while keeping control state intact.
        """
        from app.services.question_router import _norm

        rid = request_id or ""
        qn = _norm(question or "")
        ctx = self._sessions.get_conversation_context(session_id) or {}
        pending = ctx.get("pending_clarification") if isinstance(
            ctx.get("pending_clarification"), dict) else None
        failed = ctx.get("failed_topic_change") if isinstance(
            ctx.get("failed_topic_change"), dict) else None
        if pending is not None and not _pending_is_live(pending, turn_version):
            self._store_pending(session_id, None, failed, turn_version)
            pending = None
        if failed is not None and not _pending_is_live(
                {"created_turn": failed.get("turn", turn_version)}, turn_version):
            self._store_pending(session_id, pending, None, turn_version)
            failed = None
            ctx = self._sessions.get_conversation_context(session_id) or {}
        if pending is None and failed is None:
            # No control state: only a standalone count fragment («۳ تا»)
            # can still act, via the immediately preceding retrieval.
            frag = _parse_count_fragment(qn)
            if frag is not None:
                return self._answer_count_fragment(
                    frag, session_id, turn_version, rid, None, None)
            # No pending action means bare yes/no must never replay an old
            # operation: a lone rejection is acknowledged with zero
            # execution, and a negated referential message («نه، همون قبلی
            # نه») is a rejection as well, never a confirmation or a new
            # ordinal selection.
            if _is_bare_negative(qn):
                return self._followup_clarification(
                    "باشه؛ چیزی اجرا نشد. اگر سؤال دیگری دارید بفرمایید.",
                    "no_pending_rejection", session_id, rid)
            if _has_effective_negation(qn):
                from app.services import crm_vocabulary as _vocab

                if any(_vocab.contains_word(qn, w) for w in (
                        "همون", "همین", "قبلی", "این", "آن", "اون")):
                    return self._followup_clarification(
                        "باشه؛ چیزی اجرا نشد. اگر سؤال دیگری دارید بفرمایید.",
                        "no_pending_rejection", session_id, rid)
            return None
        # A reply that names its own entity is answered on its own terms;
        # only genuinely referential replies may consume pending state.
        # («آخرین تیکت بتا» after a clarification must resolve Beta, never
        # bind the old choices. Bare «آخرین تیکت» carries no entity, so it
        # still binds pending newest-in-scope.)
        _ref_entity = self._ref_entity_name(question)

        def _refine_current() -> ChatResult | None:
            if pending is None:
                return None
            choices = pending.get("choices") or []
            tickets = [c.get("ticket") for c in choices if c.get("ticket")]
            if pending.get("type") == "which_ticket" and tickets:
                from app.services.incident_sql import format_ambiguous_ticket_clarification

                return self._followup_clarification(
                    format_ambiguous_ticket_clarification(tickets),
                    "ambiguous_ticket_reference", session_id, rid)
            return None

        # Ticket-ordinal replies bind pending choices in displayed order.
        ordinal = _parse_ticket_ordinal(qn)
        if (ordinal is not None and pending is not None
                and pending.get("type") == "which_ticket" and _ref_entity is None):
            choices = pending.get("choices") or []
            pinned_version = pending.get("result_set_version")
            current_set = ctx.get("last_result_set") if isinstance(ctx.get("last_result_set"), dict) else {}
            if pinned_version is not None and current_set.get("version") != pinned_version:
                # The underlying set changed since the clarification: never
                # silently rebind to a different list.
                refined = _refine_current()
                return refined if refined is not None else self._followup_clarification(
                    "منظورتان کدام تیکت است؟", "ambiguous_ticket_reference", session_id, rid)
            if 1 <= int(ordinal) <= len(choices):
                ticket_id = choices[int(ordinal) - 1].get("ticket")
                operation = dict(pending.get("operation") or {"intent": "status"})
                override = self._pending_override_operation(qn)
                if override:
                    operation = {"intent": override}
                if ticket_id:
                    return self._continue_ticket_choice(
                        session_id, str(ticket_id), operation, turn_version, rid, question=question)
            # Out-of-range: retain (refine) the pending clarification.
            refined = _refine_current()
            return refined if refined is not None else self._followup_clarification(
                "منظورتان کدام تیکت است؟", "ambiguous_ticket_reference", session_id, rid)
        # Temporal newest-in-scope as a pending reply.
        if (pending is not None and pending.get("type") == "which_ticket" and _ref_entity is None
                and any(t in qn for t in ("آخرین تیکت", "اخرین تیکت", "جدیدترین تیکت", "منظورم آخرین"))):
            choices = pending.get("choices") or []
            if choices and choices[0].get("ticket"):
                operation = dict(pending.get("operation") or {"intent": "status"})
                override = self._pending_override_operation(qn)
                if override:
                    operation = {"intent": override}
                return self._continue_ticket_choice(
                    session_id, str(choices[0]["ticket"]), operation, turn_version, rid, question=question)
            refined = _refine_current()
            return refined if refined is not None else self._followup_clarification(
                "منظورتان کدام تیکت است؟", "ambiguous_ticket_reference", session_id, rid)
        # Bare negative («نه») rejects any pending confirmation or
        # clarification: the old operation is cleared and never executes.
        # «نه تا» (nine) is a count fragment, not a rejection, and longer
        # negative sentences route normally.
        if _is_bare_negative(qn) and (pending is not None or failed is not None):
            self._store_pending(session_id, None, None, turn_version)
            return self._followup_clarification(
                "باشه؛ درخواست قبلی لغو شد و چیزی اجرا نشد. "
                "اگر سؤال دیگری دارید بفرمایید.",
                "confirm_rejected", session_id, rid)
        # A negated reply («نه، همون قبلی نه») to active control state is
        # also a rejection, never a confirmation — unless it is a count
        # fragment («نه تا» = nine) which keeps its numeric meaning.
        from app.services import crm_vocabulary as _crm_vocab

        if (
            (pending is not None or failed is not None)
            and _parse_count_fragment(qn) is None
            and any(_crm_vocab.contains_word(qn, w) for w in _NEGATIVE_WORDS)
        ):
            self._store_pending(session_id, None, None, turn_version)
            return self._followup_clarification(
                "باشه؛ درخواست قبلی لغو شد و چیزی اجرا نشد. "
                "اگر سؤال دیگری دارید بفرمایید.",
                "confirm_rejected", session_id, rid)
        # Bare affirmative continues only a compatible pending confirmation.
        if _is_bare_affirmative(qn):
            if pending is not None and pending.get("type") == "confirm_return":
                return self._confirm_pending_return(session_id, pending, turn_version, rid)
            if pending is not None and pending.get("type") == "domain_confirm":
                target = ((pending.get("candidates") or [None])[0] or "").strip()
                if target:
                    return self._execute_entity_choice(
                        session_id, target, pending, turn_version, rid)
                self._store_pending(session_id, None, None, turn_version)
                return self._followup_clarification(
                    "مشتری موردنظر مشخص نیست. لطفاً نام مشتری را بگویید.",
                    "confirm_without_record", session_id, rid)
            if pending is not None and pending.get("type") == "which_ticket":
                refined = _refine_current()
                return refined if refined is not None else self._followup_clarification(
                    "منظورتان کدام تیکت است؟", "ambiguous_ticket_reference", session_id, rid)
            if failed is not None:
                return self._propose_return_clarification(session_id, failed, None, turn_version, rid)
            return None
        # Standalone count fragments («۳ تا», «سه»): resolve a count
        # clarification, an entity-choice clarification, or the immediately
        # preceding retrieval — never an unrelated pending operation. Placed
        # before the failed/explicit fallthrough so a count correction is not
        # misread as an implicit return-to-old-context proposal.
        frag = _parse_count_fragment(qn)
        if frag is not None:
            return self._answer_count_fragment(
                frag, session_id, turn_version, rid, pending, failed)
        # An entity reply naming one ambiguity candidate resumes the stored
        # retrieval (route + count + filters retained). Any other explicit
        # turn below supersedes instead. A domain-transfer confirmation
        # pending behaves the same when its single candidate is named.
        if pending is not None and pending.get("type") in ("entity_choice", "domain_confirm"):
            from app.services.incident_sql import _candidate_name

            reply_names = {
                n for n in (
                    self._ref_entity_name(question),
                    _candidate_name(question or ""),
                ) if n
            }
            if any(self._match_entity_candidate(reply, pending.get("candidates") or [])
                   for reply in reply_names):
                matched = next(
                    reply for reply in reply_names
                    if self._match_entity_candidate(reply, pending.get("candidates") or []))
                return self._execute_entity_choice(
                    session_id, matched, pending, turn_version, rid)
        # Implicit-context reference while a failed topic change is active:
        # propose an explicit return instead of silently reusing old facts.
        if failed is not None and not self._is_explicit_new_turn(question, qn):
            return self._propose_return_clarification(
                session_id, failed, self._pending_override_operation(qn) or "owner",
                turn_version, rid)
        if self._is_explicit_new_turn(question, qn):
            # Explicit new request supersedes pending state (matrix 16);
            # the old operation must never execute later. Reached only when
            # no referential reply consumed pending above.
            self._store_pending(session_id, None, None, turn_version)
            return "release"
        return None

    def _propose_return_clarification(
        self, session_id: str, failed: dict, operation, turn_version: int, request_id: str,
    ) -> ChatResult:
        """Ask whether to return to the previous record; preserve the op."""
        record = (failed.get("record") or {}) if isinstance(failed, dict) else {}
        ticket = record.get("ticket") or ""
        customer = record.get("customer") or ""
        category = (failed.get("category") or "") if isinstance(failed, dict) else ""
        if category == "no_ticket":
            why = "برای مشتری جدید تیکتی پیدا نشد"
        elif category == "source_unavailable":
            why = "منبع داده در دسترس نبود"
        elif category == "owner_not_found":
            why = "مالک جدید پیدا نشد"
        else:
            why = "مشتری جدید پیدا نشد"
        where = f"تیکت «{ticket}» مشتری «{customer}»" if ticket else (
            f"آخرین تیکت مشتری «{customer}»" if customer else "تیکت قبلی")
        op_text = {"owner": "مسئول آن", "status": "وضعیت آن", "date": "تاریخ ثبت آن",
                   "summary": "خلاصه آن"}.get(str(operation) if isinstance(operation, str) else
                                              str((operation or {}).get("intent") or "owner"),
                                              "مسئول آن")
        if isinstance(operation, str):
            pending_op = {"intent": operation}
        else:
            pending_op = dict(operation or {"intent": "owner"})
        pending = {"type": "confirm_return", "operation": pending_op,
                   "record": {"ticket": ticket, "customer": customer},
                   "created_turn": int(turn_version),
                   "origin": "failed_topic_change"}
        self._store_pending(session_id, pending, failed, turn_version)
        return self._followup_clarification(
            f"{why}؛ آیا منظورتان بازگشت به {where} است؟ "
            f"در این صورت {op_text} را اعلام می‌کنم. (بله / خیر)",
            "confirm_return_proposed", session_id, request_id,
        )

    def _confirm_pending_return(
        self, session_id: str, pending: dict, turn_version: int, request_id: str,
    ) -> ChatResult:
        """Bare confirmation: re-fetch the pinned record, answer pending op."""
        rid = request_id or ""
        record = pending.get("record") or {}
        ticket_id = str(record.get("ticket") or "").strip()
        operation = dict(pending.get("operation") or {"intent": "owner"})
        question = pending.get("question") or pending.get("raw_question") or ""
        if not ticket_id:
            self._store_pending(session_id, None, None, turn_version)
            return self._followup_clarification(
                "تیکت قبلی مشخص نیست. لطفاً شماره تیکت یا نام مشتری را بگویید.",
                "confirm_without_record", session_id, rid,
            )
        return self._continue_ticket_choice(
            session_id, ticket_id, operation, turn_version, rid, question=question)

    def _answer_count_fragment(
        self, frag: int, session_id: str, turn_version: int, request_id: str,
        pending: dict | None, failed: dict | None,
    ) -> ChatResult:
        """Resolve a standalone count fragment («۳ تا») with zero guessing.

        Eligibility, in order: (a) an active ``count_choice`` clarification
        with a known customer; (b) never while a failed marker, another
        pending clarification, or an active comparison applies; (c) the
        immediately preceding successful latest-ticket retrieval for one
        validated customer (filters and ordering preserved); (d) otherwise a
        targeted clarification with zero business SQL.
        """
        from app.services.incident_sql import N_LATEST_MAX

        rid = request_id or ""
        ctx = self._sessions.get_conversation_context(session_id) or {}
        if (
            pending is not None and pending.get("type") == "count_choice"
            and str(pending.get("name") or "").strip()
        ):
            if not 1 <= frag <= N_LATEST_MAX:
                return self._followup_clarification(
                    f"«{frag}» خارج از بازه ۱ تا {N_LATEST_MAX} است. "
                    "عدد دیگری بگویید.",
                    "count_out_of_range", session_id, rid,
                )
            if str(pending.get("route") or "") == "domain_latest":
                return self._execute_domain_pending_count(
                    session_id, str(pending.get("domain") or ""),
                    str(pending.get("name") or ""),
                    frag, pending, turn_version, rid)
            return self._execute_pending_count(
                session_id, str(pending.get("kind") or "candidate"),
                str(pending.get("name") or ""),
                frag, pending, turn_version, rid)
        if pending is not None and pending.get("type") == "entity_choice":
            options = " یا ".join(
                f"«{c}»" for c in (pending.get("candidates") or [])[:3])
            return self._followup_clarification(
                f"ابتدا مشتری را مشخص کنید: {options}. "
                "سپس تعداد را می‌گویید.",
                "count_customer_ambiguous", session_id, rid,
            )
        ver = int(turn_version)
        comp = _active_comparison(ctx, ver)
        last = ctx.get("last_retrieval") if isinstance(ctx.get("last_retrieval"), dict) else {}
        last_name = str((last or {}).get("name") or "").strip()
        last_route = str((last or {}).get("route") or "")
        try:
            last_turn = int((last or {}).get("turn", -1))
        except (TypeError, ValueError):
            last_turn = -1
        if failed is not None or pending is not None or comp is not None:
            return self._followup_clarification(
                "روشن نیست «{} تا» مربوط به کدام درخواست است. "
                "لطفاً درخواست را کامل بگویید؛ مثلاً «۳ تیکت آخر آلفا».".format(frag),
                "count_no_eligible_context", session_id, rid,
            )
        if (
            last_name and last_route in ("INCIDENT_N_LATEST_SQL", "INCIDENT_LATEST_ENTITY_SQL")
            and last_turn == ver - 1
        ):
            if not 1 <= frag <= N_LATEST_MAX:
                kept = {
                    "type": "count_choice", "kind": "candidate", "name": last_name,
                    "route": "n_latest", "invalid_reason": "excessive_count",
                    "range_start": (last or {}).get("range_start"),
                    "range_end": (last or {}).get("range_end"),
                    "created_turn": ver, "origin": "count_fragment_correction",
                }
                self._store_pending(session_id, kept, None, turn_version)
                return self._followup_clarification(
                    f"«{frag}» بیشتر از حداکثر {N_LATEST_MAX} تیکت است. "
                    "عدد دیگری بگویید.",
                    "count_excessive_count", session_id, rid,
                )
            return self._execute_count_correction(
                session_id, last_name, frag, last or {}, turn_version, rid)
        # Domain retrievals (opportunity/lead) support the same short
        # correction within their own namespace; cross-domain binding never
        # applies.
        for _domain_key, _retrieval_key in (
            ("opportunity", "opp_last_retrieval"),
            ("lead", "lead_last_retrieval"),
        ):
            _dlast = ctx.get(_retrieval_key) if isinstance(ctx.get(_retrieval_key), dict) else {}
            _dname = str((_dlast or {}).get("name") or "").strip()
            try:
                _dturn = int((_dlast or {}).get("turn", -1))
            except (TypeError, ValueError):
                _dturn = -1
            if _dname and _dturn == ver - 1:
                if not 1 <= frag <= N_LATEST_MAX:
                    return self._followup_clarification(
                        f"«{frag}» خارج از بازه ۱ تا {N_LATEST_MAX} است. "
                        "عدد دیگری بگویید.",
                        "count_out_of_range", session_id, rid,
                    )
                _synthetic_pending = {
                    "range_start": (_dlast or {}).get("range_start"),
                    "range_end": (_dlast or {}).get("range_end"),
                }
                return self._execute_domain_pending_count(
                    session_id, _domain_key, _dname,
                    frag, _synthetic_pending, turn_version, rid)
        return self._followup_clarification(
            f"مشخص نیست منظورتان «{frag} تا»ی چه چیزی است. "
            "لطفاً کامل بگویید؛ مثلاً «۳ تیکت آخر آلفا».",
            "count_no_eligible_context", session_id, rid,
        )

    @staticmethod
    def _match_entity_candidate(reply_name: str | None, candidates: list) -> bool:
        """True when the reply names one of the ambiguity candidates."""
        from app.services.incident_sql import _normalize_for_match

        if not reply_name:
            return False
        try:
            want = _normalize_for_match(reply_name)
        except Exception:  # noqa: BLE001
            return False
        for candidate in candidates or []:
            try:
                if want and want == _normalize_for_match(candidate):
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    def _execute_pending_count(
        self, session_id: str, kind: str, name: str, limit: int,
        pending: dict, turn_version: int, request_id: str,
    ) -> ChatResult:
        """Execute a retained count clarification against a re-resolved name."""
        rid = request_id or ""
        service = self._incident_sql()
        resolved_kind, resolved = self._resolve_stored_customer(service, kind, name)
        if not resolved:
            self._store_pending(session_id, None, None, turn_version)
            return self._followup_clarification(
                f"مشتری یا مالکی با نام «{name}» پیدا نشد.",
                "customer_not_found", session_id, rid,
            )
        field_key = "customer" if resolved_kind == "customer" else "owner"
        result = self._run_n_latest_verified(
            service, field_key, resolved, limit,
            pending.get("range_start"), pending.get("range_end"),
            session_id, rid,
        )
        if result is None:
            return self._unavailable_result(session_id, rid)
        ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
        ctx.pop("pending_clarification", None)
        ctx.pop("failed_topic_change", None)
        self._sessions.commit_context(session_id, ctx, turn_version)
        self._sessions.append(session_id, "user", "")
        self._sessions.append(session_id, "assistant", result.answer)
        self._commit_conversation_context(session_id, result, turn_version)
        try:
            result.meta = {**(result.meta or {}), "continued_pending": True,
                           "session_version": int(turn_version)}
        except Exception:  # noqa: BLE001 - meta stamping is best-effort
            pass
        return result

    def _execute_count_correction(
        self, session_id: str, name: str, limit: int,
        last: dict, turn_version: int, request_id: str,
    ) -> ChatResult:
        """Re-run the immediately preceding retrieval with a corrected count.

        Customer identity is re-resolved (fail closed); the stored filters
        (range) and newest-first ordering are preserved.
        """
        rid = request_id or ""
        service = self._incident_sql()
        resolved_kind, resolved = self._resolve_stored_customer(service, "candidate", name)
        if not resolved:
            return self._followup_clarification(
                f"مشتری یا مالکی با نام «{name}» پیدا نشد.",
                "customer_not_found", session_id, rid,
            )
        field_key = "customer" if resolved_kind == "customer" else "owner"
        result = self._run_n_latest_verified(
            service, field_key, resolved, limit,
            last.get("range_start"), last.get("range_end"),
            session_id, rid,
        )
        if result is None:
            return self._unavailable_result(session_id, rid)
        self._sessions.append(session_id, "user", "")
        self._sessions.append(session_id, "assistant", result.answer)
        self._commit_conversation_context(session_id, result, turn_version)
        try:
            result.meta = {**(result.meta or {}), "corrected_count": True,
                           "session_version": int(turn_version)}
        except Exception:  # noqa: BLE001 - meta stamping is best-effort
            pass
        return result

    def _execute_entity_choice(
        self, session_id: str, reply_name: str,
        pending: dict, turn_version: int, request_id: str,
    ) -> ChatResult:
        """Execute a retained ambiguous-customer retrieval (count preserved)."""
        rid = request_id or ""
        service = self._incident_sql()
        domain = str(pending.get("domain") or "incident")
        if str(pending.get("operation") or "") == "count":
            return self._execute_count_confirm(
                session_id, domain, reply_name, pending, turn_version, rid)
        if domain in ("opportunity", "lead"):
            return self._execute_domain_choice(
                session_id, domain, reply_name, pending, turn_version, rid)
        resolved_kind, resolved = self._resolve_stored_customer(
            service, "candidate", reply_name)
        if not resolved:
            return self._followup_clarification(
                f"مشتری یا مالکی با نام «{reply_name}» پیدا نشد.",
                "customer_not_found", session_id, rid,
            )
        field_key = "customer" if resolved_kind == "customer" else "owner"
        route = str(pending.get("route") or "n_latest")
        if route == "latest":
            result = self._run_latest_entity_verified(
                service, field_key, resolved,
                pending.get("range_start"), pending.get("range_end"),
                session_id, rid,
            )
        else:
            try:
                limit = int(pending.get("requested_count") or 1)
            except (TypeError, ValueError):
                limit = 1
            result = self._run_n_latest_verified(
                service, field_key, resolved, max(1, limit),
                pending.get("range_start"), pending.get("range_end"),
                session_id, rid,
            )
        if result is None:
            return self._unavailable_result(session_id, rid)
        ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
        ctx.pop("pending_clarification", None)
        ctx.pop("failed_topic_change", None)
        self._sessions.commit_context(session_id, ctx, turn_version)
        self._sessions.append(session_id, "user", "")
        self._sessions.append(session_id, "assistant", result.answer)
        self._commit_conversation_context(session_id, result, turn_version)
        try:
            result.meta = {**(result.meta or {}), "continued_pending": True,
                           "session_version": int(turn_version)}
        except Exception:  # noqa: BLE001 - meta stamping is best-effort
            pass
        return result

    def _execute_count_confirm(
        self, session_id: str, domain: str, reply_name: str,
        pending: dict, turn_version: int, request_id: str,
    ) -> ChatResult:
        """Execute a retained count operation after confirmation (or naming).

        Re-validates the scope fail-closed, then runs the domain's count
        tool with the stored filters. Never falls back to a global total.
        """
        from app.services.incident_sql import (
            format_customer_count_answer, format_lead_count_answer,
            format_opportunity_count_answer, format_owner_count_answer,
        )

        rid = request_id or ""
        service = self._incident_sql()
        name = (reply_name or "").strip()
        range_start = pending.get("range_start")
        range_end = pending.get("range_end")
        try:
            if domain == "opportunity":
                kind, resolved, _note = service.resolve_entity(f"مشتری {name}")
                if kind == "none" or not resolved:
                    raise ValueError("unresolved")
                count, meta = service.count_opportunities_of(resolved, None, range_start, range_end)
                answer = format_opportunity_count_answer(resolved, count, None, [])
                table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
                meta = {**meta, "route": "OPPORTUNITY_COUNT_SQL",
                        "context_customer": resolved}
            elif domain == "lead":
                if not name:
                    raise ValueError("unresolved")
                count, meta = service.count_leads_of(name, None, range_start, range_end)
                answer = format_lead_count_answer(name, count, None, [])
                table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
                meta = {**meta, "route": "LEAD_COUNT_SQL", "context_company": name}
            else:
                resolved_kind, resolved = self._resolve_stored_customer(
                    service, "candidate", name)
                if not resolved:
                    raise ValueError("unresolved")
                if resolved_kind == "customer":
                    count, meta = service.count_by_customer(
                        resolved, start_date=range_start, end_date=range_end)
                    answer = format_customer_count_answer(resolved, count)
                else:
                    count, _field, used_mb, meta = service.count_by_owner(resolved)
                    answer = format_owner_count_answer(resolved, count, used_mb)
                table = {"columns": ["total_count"], "rows": [{"total_count": count}]}
                meta = {**meta, "route": "INCIDENT_OWNER_SQL"}
        except Exception:  # noqa: BLE001
            logger.warning("[COUNT_CONFIRM] failed request_id=%s domain=%s",
                           rid or "-", domain)
            self._store_pending(session_id, None, None, turn_version)
            return self._followup_clarification(
                f"مشتری یا مالکی با نام «{name}» پیدا نشد.",
                "customer_not_found", session_id, rid,
            )
        result = ChatResult(
            answer=answer, kind="incident_sql", sources=[],
            table=table, meta=meta, session_id=session_id,
        )
        ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
        ctx.pop("pending_clarification", None)
        ctx.pop("failed_topic_change", None)
        self._sessions.commit_context(session_id, ctx, turn_version)
        self._sessions.append(session_id, "user", "")
        self._sessions.append(session_id, "assistant", result.answer)
        self._commit_conversation_context(session_id, result, turn_version)
        try:
            result.meta = {**(result.meta or {}), "continued_pending": True,
                           "session_version": int(turn_version)}
        except Exception:  # noqa: BLE001 - meta stamping is best-effort
            pass
        return result

    def _execute_domain_choice(
        self, session_id: str, domain: str, reply_name: str,
        pending: dict, turn_version: int, request_id: str,
    ) -> ChatResult:
        """Execute a retained ambiguous domain retrieval (count preserved).

        The reply matched a canonical candidate; the scope is re-validated
        fail-closed before execution. Zero-row outcomes report honestly;
        tool failures degrade safely.
        """
        rid = request_id or ""
        service = self._incident_sql()
        try:
            limit = max(1, min(int(pending.get("requested_count") or 1), 50))
        except (TypeError, ValueError):
            limit = 1
        operation = str(pending.get("operation") or "latest_list")
        if operation == "latest_one":
            limit = 1
        name = (reply_name or "").strip()
        if not name:
            return self._followup_clarification(
                "نام مشتری مشخص نیست.",
                "customer_not_found", session_id, rid,
            )
        if domain == "opportunity":
            kind, resolved, _note = service.resolve_entity(f"مشتری {name}")
            if kind == "none" or not resolved:
                return self._followup_clarification(
                    f"مشتری با نام «{name}» پیدا نشد.",
                    "customer_not_found", session_id, rid,
                )
            name = resolved
        return self._run_domain_latest(
            service, domain, name, limit, operation,
            pending.get("range_start"), pending.get("range_end"),
            session_id, rid, turn_version, continued=True,
        )

    def _execute_domain_pending_count(
        self, session_id: str, domain: str, name: str, limit: int,
        pending: dict, turn_version: int, request_id: str,
    ) -> ChatResult:
        """Execute a retained domain count clarification («۳ تا» reply).

        The stored name is re-validated (fail closed); filters and ordering
        come from the pending record.
        """
        rid = request_id or ""
        service = self._incident_sql()
        name = (name or "").strip()
        if domain == "opportunity":
            kind, resolved, _note = service.resolve_entity(f"مشتری {name}")
            if kind == "none" or not resolved:
                self._store_pending(session_id, None, None, turn_version)
                return self._followup_clarification(
                    f"مشتری یا مالکی با نام «{name}» پیدا نشد.",
                    "customer_not_found", session_id, rid,
                )
            scope = resolved
        elif domain == "lead":
            if not name:
                self._store_pending(session_id, None, None, turn_version)
                return self._followup_clarification(
                    "نام شرکت مشخص نیست.",
                    "customer_not_found", session_id, rid,
                )
            scope = name
        else:
            return self._unavailable_result(session_id, rid)
        return self._run_domain_latest(
            service, domain, scope, limit, "latest_list",
            pending.get("range_start"), pending.get("range_end"),
            session_id, rid, turn_version, continued=True,
        )

    def _run_domain_latest(
        self, service, domain: str, name: str, limit: int, operation: str,
        range_start: str | None, range_end: str | None,
        session_id: str, request_id: str, turn_version: int,
        continued: bool = False,
    ) -> ChatResult:
        """Shared domain latest_list/latest_one execution + guarded commit."""
        from app.services.incident_sql import (
            format_lead_answer, format_opportunity_answer,
        )

        rid = request_id or ""
        try:
            limit = max(1, min(int(limit), 50))
        except (TypeError, ValueError):
            limit = 1
        try:
            if domain == "opportunity":
                rows, meta = service.list_opportunities_of(
                    name, None, limit, range_start, range_end)
                answer = format_opportunity_answer(name, rows, None, [])
                table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
                meta = {**meta, "route": "OPPORTUNITY_LIST_SQL",
                        "requested_count": limit, "applied_limit": limit,
                        "domain_operation": operation,
                        "retrieval_range": {"start": range_start, "end": range_end},
                        "context_customer": name}
            elif domain == "lead":
                rows, meta = service.list_leads_of(
                    name, None, limit, range_start, range_end)
                answer = format_lead_answer(name, rows, None, [])
                table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
                meta = {**meta, "route": "LEAD_LIST_SQL",
                        "requested_count": limit, "applied_limit": limit,
                        "domain_operation": operation,
                        "retrieval_range": {"start": range_start, "end": range_end},
                        "context_company": name}
            else:
                return self._unavailable_result(session_id, rid)
        except Exception:  # noqa: BLE001
            logger.warning("[DOMAIN_LATEST] tool failed request_id=%s domain=%s",
                           rid or "-", domain)
            return self._unavailable_result(session_id, rid)
        result = ChatResult(
            answer=answer, kind="incident_sql", sources=[],
            table=table, meta=meta, session_id=session_id,
        )
        if continued:
            ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
            ctx.pop("pending_clarification", None)
            ctx.pop("failed_topic_change", None)
            self._sessions.commit_context(session_id, ctx, turn_version)
        self._sessions.append(session_id, "user", "")
        self._sessions.append(session_id, "assistant", result.answer)
        self._commit_conversation_context(session_id, result, turn_version)
        try:
            result.meta = {**(result.meta or {}),
                           "continued_pending": bool(continued),
                           "session_version": int(turn_version)}
        except Exception:  # noqa: BLE001 - meta stamping is best-effort
            pass
        return result

    def _update_control_state(
        self, session_id: str, question: str, route_value: str,
        result: ChatResult, turn_version: int,
    ) -> str:
        """Record failed explicit topic changes; clear marker on explicit success.

        Reads only ``result.meta`` (handlers stamp ``topic_change`` with the
        failure category). A failed turn preserves old facts internally but
        marks them ineligible for implicit reuse; a later explicit success
        with an explicit entity/scope replaces the marker AND supersedes any
        incompatible pending clarification, so a stale owner/status operation
        can never leak into a later turn. Returns the mutation outcome
        (committed/rejected_stale/unchanged).
        """
        from app.services.question_router import _norm

        meta = getattr(result, "meta", None) or {}
        qn = _norm(question or "")
        ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
        dirty = False
        outcome = "unchanged"
        topic_change = meta.get("topic_change")
        if isinstance(topic_change, dict) and topic_change.get("outcome"):
            ctx["failed_topic_change"] = {
                "attempted": str(topic_change.get("attempted") or ""),
                "category": str(topic_change.get("outcome") or "source_unavailable"),
                "turn": int(turn_version),
                "record": ctx.get("last_record") if isinstance(ctx.get("last_record"), dict) else None,
            }
            ctx.pop("pending_clarification", None)
            dirty = True
        elif meta.get("query_executed") is True and self._is_explicit_new_turn(question, qn):
            if ctx.get("failed_topic_change") is not None:
                ctx.pop("failed_topic_change", None)
                dirty = True
            if ctx.get("pending_clarification") is not None:
                ctx.pop("pending_clarification", None)
                dirty = True
        if dirty:
            ok = self._sessions.commit_context(session_id, ctx, turn_version)
            outcome = "committed" if ok else "rejected_stale"
        try:
            result.meta = {**(result.meta or {}), "control_mutation": outcome}
        except Exception:  # noqa: BLE001 - meta stamping is best-effort
            pass
        return outcome

    def _verified_customer_name(self, service, name: str) -> bool:
        """True when ``name`` resolves to a real customer (DB-backed check).

        Used to distinguish a valid-but-ticketless customer (scope switch,
        no marker) from marker-kind garbage (fail closed). Never raises:
        any lookup problem means unverified.
        """
        from app.services.incident_sql import disambiguate_entity

        try:
            owners, customers = service.distinct_entity_lists()
            kind, _resolved, _note = disambiguate_entity(name, owners, customers)
            return kind == "customer"
        except Exception:  # noqa: BLE001 - unverified on any failure
            return False

    def _resolve_followup_customer(self, question: str, params: dict, session_id: str,
                                   turn_version: int | None = None) -> tuple[str | None, ChatResult | None]:
        """Resolve the customer for a customer-ordinal/current follow-up.

        Returns ``(name, None)`` on success or ``(None, clarification)`` when
        no active (unexpired) comparison (ordinals) or no current customer
        exists. Reads structured context only -- never SQL, never guessing.
        """
        ctx = self._sessions.get_conversation_context(session_id) or {}
        ordinal = params.get("ordinal")
        if params.get("scope") == "ordinal" and ordinal:
            ver = turn_version if turn_version is not None else self._sessions.current_version(session_id)
            comp = _active_comparison(ctx, ver) or {}
            sides = [comp.get("first") or {}, comp.get("second") or {}]
            try:
                index = int(ordinal) - 1
            except (TypeError, ValueError):
                index = -1
            if 0 <= index < len(sides):
                name = (sides[index].get("name") or "").strip()
                if name:
                    return name, None
            return None, self._followup_clarification(
                "منظورتان مشتری دوم در کدام مقایسه است؟ لطفاً هر دو مشتری را "
                "مشخص کنید؛ مثلاً «تفاوت وضعیت نیرو فراب با ساتین چیست؟».",
                "no_active_comparison", session_id, "",
            )
        current = ctx.get("customer") or {}
        name = (current.get("name") or "").strip()
        if name:
            return name, None
        return None, self._followup_clarification(
            "مشتری فعلی مشخص نیست. لطفاً نام مشتری را بگویید؛ مثلاً "
            "«آخرین تیکت ساتین».",
            "no_current_customer", session_id, "",
        )

    def _clarify_which_ticket(
        self, session_id: str, request_id: str, turn_version: int,
        tickets: list[str], intent: str,
    ) -> ChatResult:
        """Ambiguous singular reference: ask which ticket, store pending op.

        Pins the displayed choices (canonical IDs, presented order), the
        originating set version and the original operation so a later
        ordinal reply continues exactly what was asked. Zero SQL.
        """
        from app.services.incident_sql import format_ambiguous_ticket_clarification

        rid = request_id or ""
        ctx = self._sessions.get_conversation_context(session_id) or {}
        result_set = ctx.get("last_result_set") if isinstance(ctx.get("last_result_set"), dict) else {}
        failed = ctx.get("failed_topic_change") if isinstance(ctx.get("failed_topic_change"), dict) else None
        pending = {
            "type": "which_ticket",
            "operation": {"intent": intent if intent in ("date", "status", "owner", "summary", "title", "date_status") else "status"},
            "choices": [{"ticket": str(t)} for t in tickets[:10] if str(t).strip()],
            "scope": {"customer": ((ctx.get("customer") or {}).get("name") or "")},
            "result_set_version": result_set.get("version"),
            "created_turn": int(turn_version),
            "origin": "ambiguous_reference",
        }
        self._store_pending(session_id, pending, failed, turn_version)
        return self._followup_clarification(
            format_ambiguous_ticket_clarification(tickets),
            "ambiguous_ticket_reference", session_id, rid)

    def _domain_list_operation(
        self, params: dict | None,
    ) -> tuple[str, int | None]:
        """Classify a domain LIST request for the shared operation contract.

        Returns ``(action, limit)`` with action in ``legacy`` (existing
        count/list behavior, limit from the question), ``latest`` (bounded
        latest_one/latest_list with the validated limit), ``unspecified``
        (bare domain selection -> targeted clarification) or ``invalid``
        (bad count/qualifier/contract -> targeted clarification). Zero SQL
        in every branch; the caller executes or clarifies.
        """
        from app.services.incident_sql import DOMAIN_LATEST_DEFAULT_LIMIT, N_LATEST_MAX

        params = params or {}
        op = str(params.get("operation") or "")
        if op == "unspecified":
            return ("unspecified", None)
        if op not in ("latest_list", "latest_one"):
            return ("legacy", None)
        requested = params.get("requested_count")
        reason = str(params.get("count_reason") or "ok")
        try:
            limit = max(1, min(int(params.get("limit") or 1), N_LATEST_MAX))
        except (TypeError, ValueError):
            limit = 1
        if reason != "ok":
            return ("invalid", None)
        if requested is None:
            if op == "latest_list" and limit == DOMAIN_LATEST_DEFAULT_LIMIT:
                return ("latest", limit)
            return ("invalid", None)
        if not isinstance(requested, int) or isinstance(requested, bool):
            return ("invalid", None)
        if not 1 <= requested <= N_LATEST_MAX:
            return ("invalid", None)
        if limit != max(1, min(requested, N_LATEST_MAX)):
            return ("invalid", None)
        return ("latest", limit)

    def _clarify_domain_operation(
        self, domain: str, action: str, params: dict | None,
        session_id: str, request_id: str, turn_version: int,
        range_start: str | None, range_end: str | None,
    ) -> ChatResult:
        """Targeted clarification for bare/unsupported domain operations.

        Zero business SQL. Invalid counts store a ``count_choice`` pending
        (route ``domain_latest``) so a later «۳ تا» can execute the retained
        retrieval; bare selections stay stateless.
        """
        from app.services.incident_sql import DOMAIN_LATEST_DEFAULT_LIMIT, N_LATEST_MAX

        rid = request_id or ""
        noun = "فرصت" if domain == "opportunity" else "سرنخ"
        params = params or {}
        reason = str(params.get("count_reason") or "ok")
        if action == "unspecified":
            return self._followup_clarification(
                f"منظورتان از «{noun}‌ها» چیست؟ تعداد، آخرین‌ها، یا فهرست با "
                "شرط مشخص؟ لطفاً کامل بگویید؛ مثلاً «۳ فرصت آخر» یا "
                f"«تعداد {noun}‌ها».",
                "bare_domain_operation", session_id, rid,
            )
        requested = params.get("requested_count")
        if reason == "excessive_count":
            text = (f"«{requested}» بیشتر از حداکثر {N_LATEST_MAX} است. "
                    f"لطفاً عدد ۱ تا {N_LATEST_MAX} بگویید.")
        elif reason == "invalid_count":
            text = ("تعداد درخواستی نامعتبر است. "
                    f"لطفاً عدد ۱ تا {N_LATEST_MAX} بگویید.")
        elif reason == "conflicting_count":
            text = ("در یک درخواست دو عدد متفاوت آمده است. "
                    f"منظورتان چند {noun} آخر است؟")
        elif reason == "unsupported_qualifier":
            text = ("این درخواست فیلتری دارد که در فهرست «آخرین‌ها» اعمال "
                    "نمی‌شود. لطفاً بدون فیلتر بپرسید یا فیلتر را جداگانه "
                    "مطرح کنید.")
        else:
            text = ("نتوانستم تعداد درخواستی را به ابزار اجرا برسانم. "
                    "لطفاً دوباره با یک عدد مشخص بپرسید.")
        raw_name = str(params.get("name") or "").strip()
        if raw_name:
            text += f" مشتری: «{raw_name}»."
        pending = {
            "type": "count_choice",
            "kind": "candidate",
            "name": raw_name or None,
            "route": "domain_latest",
            "domain": domain,
            "invalid_reason": reason,
            "range_start": range_start,
            "range_end": range_end,
            "created_turn": int(turn_version),
            "origin": "count_clarification",
        }
        ctx = self._sessions.get_conversation_context(session_id) or {}
        failed = ctx.get("failed_topic_change") if isinstance(ctx.get("failed_topic_change"), dict) else None
        self._store_pending(session_id, pending, failed, turn_version)
        return self._followup_clarification(text, f"domain_count_{reason}", session_id, rid)

    def _clarify_count(
        self, entity: dict | None, requested: int | None, reason: str,
        session_id: str, request_id: str, turn_version: int,
        range_start: str | None, range_end: str | None,
    ) -> ChatResult:
        """Invalid-count clarification for N-latest asks (zero SQL).

        Stores a ``count_choice`` pending with the best-effort customer so a
        later standalone count fragment («۳ تا») can execute the retained
        retrieval. Never guesses, never queries business data.
        """
        from app.services.incident_sql import N_LATEST_MAX

        rid = request_id or ""
        entity = entity or {}
        kind = str(entity.get("kind") or "").strip()
        raw_name = str(entity.get("name") or "").strip()
        keep = kind in ("customer", "owner", "candidate") and bool(raw_name)
        if reason == "excessive_count":
            text = (
                f"«{requested}» بیشتر از حداکثر {N_LATEST_MAX} تیکت است. "
                f"لطفاً عدد ۱ تا {N_LATEST_MAX} بگویید."
            )
        elif reason == "invalid_count":
            text = (
                "تعداد درخواستی نامعتبر است. "
                f"لطفاً عدد ۱ تا {N_LATEST_MAX} بگویید؛ مثلاً «۳ تیکت آخر»."
            )
        elif reason == "conflicting_count":
            text = (
                "در یک درخواست دو عدد متفاوت آمده است. "
                "منظورتان چند تیکت آخر است؟"
            )
        elif reason == "unsupported_qualifier":
            text = (
                "این درخواست فیلتری دارد که در فهرست «N تیکت آخر» اعمال "
                "نمی‌شود. لطفاً بدون فیلتر بپرسید یا فیلتر را جداگانه مطرح کنید."
            )
        else:
            text = (
                "نتوانستم تعداد درخواستی را به ابزار اجرا برسانم. "
                "لطفاً دوباره با یک عدد مشخص بپرسید."
            )
        if keep and raw_name:
            text += f" مشتری: «{raw_name}»."
        ctx = self._sessions.get_conversation_context(session_id) or {}
        failed = ctx.get("failed_topic_change") if isinstance(ctx.get("failed_topic_change"), dict) else None
        pending = {
            "type": "count_choice",
            "kind": kind if keep else None,
            "name": raw_name if keep else None,
            "route": "n_latest",
            "invalid_reason": reason,
            "range_start": range_start,
            "range_end": range_end,
            "created_turn": int(turn_version),
            "origin": "count_clarification",
        }
        self._store_pending(session_id, pending, failed, turn_version)
        return self._followup_clarification(text, f"count_{reason}", session_id, rid)

    def _resolve_referential_or_confirm(
        self, session_id: str, domain: str, operation: str,
        requested: int | None, limit: int,
        range_start: str | None, range_end: str | None,
        turn_version: int, request_id: str,
    ) -> tuple[str | None, ChatResult | None]:
        """Resolve a marker-only referential scope («همین مشتری»).

        Returns ``(name, None)`` to proceed, or ``(None, result)`` to return:
        same-domain current scope resolves directly; cross-domain transfer
        stores a ``domain_confirm`` pending and asks (zero SQL, constraints
        retained); absent scope clarifies. Never queries globally.
        """
        rid = request_id or ""
        ctx = self._sessions.get_conversation_context(session_id) or {}
        active = str(ctx.get("active_domain") or "")
        if domain == "lead":
            scope = ((ctx.get("lead_company") or {}).get("name") or "").strip()
        else:
            scope = ((ctx.get("customer") or {}).get("name") or "").strip()
        if scope and (not active or active == domain):
            return scope, None
        if scope:
            pending = {
                "type": "domain_confirm",
                "candidates": [scope],
                "kind_hint": "candidate",
                "requested_count": int(requested) if isinstance(requested, int) else int(limit),
                "route": "domain_latest" if domain != "incident" else (
                    "n_latest" if operation == "latest_list" else "latest"),
                "domain": domain,
                "operation": operation,
                "range_start": range_start,
                "range_end": range_end,
                "created_turn": int(turn_version),
                "origin": "cross_domain_reference",
            }
            self._store_pending(session_id, pending, None, turn_version)
            noun = {"opportunity": "فرصت", "lead": "سرنخ"}.get(domain, "تیکت")
            if operation == "count":
                op_text = "تعداد %s" % ("فرصت‌ها" if domain == "opportunity" else "سرنخ‌ها" if domain == "lead" else "تیکت‌ها")
            elif operation in ("latest_list",):
                op_text = f"«{requested if isinstance(requested, int) else limit} {noun} آخر»"
            else:
                op_text = f"«آخرین {noun}»"
            return None, self._followup_clarification(
                f"منظورتان همین مشتری («{scope}») است؟ "
                f"در این صورت {op_text} همان را نمایش می‌دهم. (بله / خیر)",
                "cross_domain_confirm", session_id, rid)
        return None, self._followup_clarification(
            "مشتری فعلی مشخص نیست. لطفاً نام مشتری را بگویید؛ "
            "مثلاً «آخرین تیکت آلفا».",
            "no_current_customer", session_id, rid)

    def _clarify_entity_choice(
        self, raw_name: str, owners: list, customers: list, route: str,
        requested_count: int, session_id: str, request_id: str,
        turn_version: int, range_start: str | None, range_end: str | None,
        domain: str = "incident", operation: str | None = None,
    ) -> ChatResult:
        """Ambiguous-customer clarification for a NEW explicit request.

        Retains the operation (domain + route + count + filters) in an
        ``entity_choice`` pending so naming one candidate resumes exactly
        what was asked. Old Alpha state is never resumed here. Zero SQL.
        """
        from app.services.incident_sql import _find_entity_matches

        rid = request_id or ""
        candidates: list[str] = []
        for pool in (customers, owners):
            try:
                best, alt = _find_entity_matches(raw_name, pool)
            except Exception:  # noqa: BLE001 - fail closed on matcher errors
                best, alt = None, None
            for value in (best, alt):
                if value and value not in candidates:
                    candidates.append(value)
        candidates = candidates[:3]
        if not candidates:
            return self._followup_clarification(
                f"مشتری یا مالکی با نام «{raw_name}» پیدا نشد.",
                "customer_not_found", session_id, rid,
            )
        noun = {"opportunity": "فرصت", "lead": "سرنخ"}.get(domain, "تیکت")
        if route == "n_latest":
            op_text = f"«{requested_count} {noun} آخر»"
        elif operation in ("latest_list",):
            op_text = f"«{requested_count} {noun} آخر»"
        elif operation in ("latest_one", "latest"):
            op_text = f"«آخرین {noun}»"
        else:
            op_text = "«آخرین تیکت»"
        options = " یا ".join(f"«{c}»" for c in candidates)
        ctx = self._sessions.get_conversation_context(session_id) or {}
        failed = ctx.get("failed_topic_change") if isinstance(ctx.get("failed_topic_change"), dict) else None
        pending = {
            "type": "entity_choice",
            "candidates": list(candidates),
            "kind_hint": "candidate",
            "requested_count": int(requested_count),
            "route": route,
            "domain": domain,
            "operation": operation,
            "range_start": range_start,
            "range_end": range_end,
            "created_turn": int(turn_version),
            "origin": "ambiguous_customer",
        }
        self._store_pending(session_id, pending, failed, turn_version)
        return self._followup_clarification(
            f"منظورتان کدام است؟ {options}. "
            f"نام دقیق را بگویید تا {op_text} همان را نمایش دهم.",
            "ambiguous_customer", session_id, rid)

    def _resolve_stored_customer(
        self, service, kind: str | None, name: str | None,
    ) -> tuple[str | None, str | None]:
        """Re-resolve a stored customer name (freshness + authz recheck).

        Returns ``(kind, canonical_name)`` or ``(None, None)`` when the name
        no longer resolves. Never guesses, never falls back to another scope.
        """
        from app.services.incident_sql import _resolve_with_lists, disambiguate_entity

        name = (name or "").strip()
        if not name:
            return None, None
        try:
            owners, customers = service.distinct_entity_lists()
        except Exception:  # noqa: BLE001
            return None, None
        try:
            if (kind or "candidate") == "candidate":
                resolved_kind, resolved, _note = disambiguate_entity(name, owners, customers)
                if resolved_kind == "none" or not resolved:
                    return None, None
                return resolved_kind, resolved
            hint = "customer" if kind == "customer" else "owner"
            resolved_kind, resolved, _note = _resolve_with_lists(hint, name, owners, customers)
            if not resolved:
                return None, None
            return resolved_kind, resolved
        except Exception:  # noqa: BLE001
            return None, None

    def _run_n_latest_verified(
        self, service, field_key: str, name: str, limit: int,
        range_start: str | None, range_end: str | None,
        session_id: str, request_id: str,
    ) -> ChatResult | None:
        """Execute a bounded N-latest list for an already-resolved name.

        Shared by the routed N-latest path (via the branch above) and by
        pending-reply continuations, so both observe the same tool, limit,
        ordering, formatting and context-commit contract. Returns ``None``
        only on tool failure (caller clarifies fail-closed).
        """
        from app.services.incident_sql import format_ticket_list_answer

        rid = request_id or ""
        try:
            rows, meta = service.latest_incidents_by_entity(
                field_key, name, limit, range_start, range_end)
            labels = service.incident_status_labels(
                {r.get("status") for r in rows if r.get("status") is not None})
        except Exception:  # noqa: BLE001
            logger.warning("[N_LATEST] tool failed request_id=%s", rid or "-")
            return None
        for row in rows:
            code = _code_text(row.get("status"))
            if code:
                row["status_label"] = labels.get(code, "")
        return ChatResult(
            answer=format_ticket_list_answer(rows, name, limit),
            kind="incident_sql", sources=[],
            table={"columns": list(rows[0].keys()) if rows else [], "rows": rows},
            meta={**(meta or {}), "route": "INCIDENT_N_LATEST_SQL",
                   "requested_count": limit,
                   "retrieval_range": {"start": range_start, "end": range_end},
                   "context_customer": name,
                   "context_tickets": [r.get("ticket") for r in rows if r.get("ticket")]},
            session_id=session_id,
        )

    def _run_latest_entity_verified(
        self, service, field_key: str, name: str,
        range_start: str | None, range_end: str | None,
        session_id: str, request_id: str,
    ) -> ChatResult | None:
        """Execute a singular latest-ticket retrieval for a resolved name."""
        from app.services.incident_sql import format_latest_entity_answer

        rid = request_id or ""
        try:
            row, meta = service.latest_incident_by_entity(
                field_key, name, start_date=range_start, end_date=range_end)
        except Exception:  # noqa: BLE001
            logger.warning("[LATEST_ENTITY] tool failed request_id=%s", rid or "-")
            return None
        table = {"columns": list(row.keys()), "rows": [row]} if row else {"columns": [], "rows": []}
        if row:
            meta = {**meta, "route": "INCIDENT_LATEST_ENTITY_SQL",
                    "context_customer": row.get("customer") or name,
                    "context_record": _record_to_context_row(row),
                    "requested_count": 1,
                    "retrieval_range": {"start": range_start, "end": range_end}}
        _verified_label = ""
        if row is not None:
            _verified_code = row.get("status_code")
            if _verified_code is None:
                _verified_code = row.get("status")
            if _verified_code is not None and _code_text(_verified_code) != "":
                _verified_label = service.incident_status_labels(
                    {_verified_code}).get(_code_text(_verified_code), "")
        return ChatResult(
            answer=format_latest_entity_answer(
                "customer" if field_key == "customer" else "owner", name, row,
                _verified_label or None),
            kind="incident_sql", sources=[], table=table, meta=meta,
            session_id=session_id,
        )

    def _refresh_record_for_answer(
        self, service, ticket_id: str, session_id: str, turn_version: int,
    ) -> tuple[dict | None, int, str]:
        """Re-fetch one ticket by canonical ID (freshness + authz recheck).

        Returns ``(fresh_row_or_None, sql_calls, outcome)`` where outcome is
        ``"ok"``, ``"missing"`` or ``"error"``. Never substitutes another
        ticket. On ``"missing"`` the stale pointer is cleared best-effort.
        """
        try:
            fresh, _meta = service.get_incident_by_ticket(ticket_id)
        except Exception:  # noqa: BLE001
            return None, 0, "error"
        if not fresh:
            ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
            record = ctx.get("last_record") if isinstance(ctx.get("last_record"), dict) else None
            if record and str(record.get("ticket") or "") == str(ticket_id):
                ctx["last_record"] = None
                self._sessions.commit_context(session_id, ctx, turn_version)
            return None, 1, "missing"
        return fresh, 1, "ok"

    def _answer_temporal_reference(
        self, question: str, params: dict, session_id: str, request_id: str, turn_version: int,
    ) -> ChatResult:
        """Bind «تیکت اخیر» / «آخرین مورد» inside the active scope (no SQL yet).

        - recent: the latest-validated record, else the first displayed item
          (lists are stored newest-first).
        - last_item: the last displayed item (or the single record shown).
        The selected record is then refreshed by ID and summarized, so the
        answer is both bound and current. No scope → clarification.
        """
        from app.services.incident_sql import format_ticket_summary_answer

        rid = request_id or ""
        ctx = self._sessions.get_conversation_context(session_id) or {}
        record = ctx.get("last_record") if isinstance(ctx.get("last_record"), dict) else None
        result_set = ctx.get("last_result_set") if isinstance(ctx.get("last_result_set"), dict) else None
        tickets = [t for t in ((result_set or {}).get("tickets") or []) if t]
        scope = str(params.get("scope") or "")
        selected = ""
        if scope == "recent":
            if record and record.get("ticket"):
                selected = str(record["ticket"])
            elif tickets:
                selected = str(tickets[0])
        elif scope == "last_item":
            if tickets:
                selected = str(tickets[-1])
            elif record and record.get("ticket"):
                selected = str(record["ticket"])
        if not selected:
            return self._followup_clarification(
                "تیکت قبلی مشخص نیست. لطفاً ابتدا یک تیکت را مشخص کنید؛ مثلاً "
                "«آخرین تیکت ساتین».",
                "followup_no_context", session_id, rid,
            )
        try:
            service = self._incident_sql()
            fresh, used, outcome = self._refresh_record_for_answer(
                service, selected, session_id, turn_version)
            if outcome == "error":
                return self._unavailable_result(session_id, rid)
            if outcome == "missing" or not fresh:
                return self._followup_clarification(
                    f"تیکت «{selected}» دیگر در دسترس نیست؛ جایگزینی انتخاب نشد.",
                    "selected_record_unavailable", session_id, rid,
                )
            labels = service.incident_status_labels(
                {fresh.get("status")} if fresh.get("status") is not None else set())
            sql_calls = used + (1 if fresh.get("status") is not None else 0)
            ctx2 = _snapshot_context(self._sessions.get_conversation_context(session_id))
            ctx2["last_record"] = _record_to_context_row(fresh)
            ctx2["record_superseded_by_focus"] = False
            self._sessions.commit_context(session_id, ctx2, turn_version)
            return self._finalize_followup(
                format_ticket_summary_answer(fresh, labels.get(str(fresh.get("status")), "")),
                session_id, question, rid, sql_calls, "",
            )
        except Exception:  # noqa: BLE001
            logger.warning("[INCIDENT_FOLLOWUP] temporal failed request_id=%s", rid or "-")
            return self._unavailable_result(session_id, rid)

    def _answer_opportunity_set_owner(
        self, question: str, session_id: str, request_id: str, turn_version: int,
    ) -> ChatResult:
        """Owners of the current displayed opportunity set (bounded, evidence-only).

        Answers «مالک فرصت‌ها» from the eligible displayed set: each
        displayed canonical ID is refreshed by ID (at most the displayed
        count, already bounded) and its approved owner projection is
        reported. Missing rows are marked, never substituted; no new
        latest query ever runs. Without an eligible set, asks a targeted
        selection question instead of the generic count/latest/list
        clarification. Uses a dedicated route so the set, template and
        freshness of the underlying list are left untouched.
        """
        from app.services.incident_sql import (
            canonical_row_id as _canon_id,
            format_opportunity_set_owner_answer,
        )

        rid = request_id or ""
        ctx = self._sessions.get_conversation_context(session_id) or {}
        dom_set = ctx.get("opp_last_set") if isinstance(ctx.get("opp_last_set"), dict) else {}
        dom_ids = [t for t in (dom_set.get("ids") or []) if t]
        if dom_set.get("outcome") == "identity_failure" or not dom_ids:
            self._sessions.append(session_id, "user", question)
            answer = (
                "مالک همه فرصت‌های این فهرست را می‌خواهید یا یک مورد مشخص؟ "
                "اگر فهرستی دیده‌اید شماره مورد را بگویید، در غیر این صورت "
                "ابتدا فهرستی بخواهید؛ مثلاً «۳ فرصت آخر»."
            )
            self._sessions.append(session_id, "assistant", answer)
            return ChatResult(
                answer=answer, kind="clarification", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "opportunity_set_owner", "request_id": rid,
                      "query_executed": False, "reason": "plural_owner_no_set",
                      "route": "OPPORTUNITY_SET_OWNER_SQL"},
                session_id=session_id,
            )
        try:
            service = self._incident_sql()
            items: list[tuple[str, str | None]] = []
            for target_id in dom_ids[:50]:
                try:
                    fresh, _meta = service.get_opportunity_by_id(target_id)
                except Exception:  # noqa: BLE001 - per-item degradation
                    logger.warning("[SET_OWNER] refresh failed request_id=%s", rid or "-")
                    return self._unavailable_result(session_id, rid)
                if not fresh or _canon_id("opportunity", fresh) != str(target_id).strip():
                    label = str((fresh or {}).get("name") or target_id).strip()
                    items.append((label, None))
                    continue
                display = str(fresh.get("name") or fresh.get("opportunity_id") or target_id)
                owner = str(fresh.get("owner") or "").strip() or None
                items.append((display, owner))
        except Exception:  # noqa: BLE001
            logger.warning("[SET_OWNER] failed request_id=%s", rid or "-")
            return self._unavailable_result(session_id, rid)
        answer = format_opportunity_set_owner_answer(items)
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer, kind="incident_sql", sources=[],
            table={"columns": [], "rows": []},
            meta={"source_type": "opportunity_set_owner", "request_id": rid,
                  "query_executed": True, "route": "OPPORTUNITY_SET_OWNER_SQL",
                  "sql_calls": len(items)},
            session_id=session_id,
        )

    def _answer_domain_followup(
        self, question: str, params: dict, session_id: str, request_id: str,
        turn_version: int, intent: str, scope: str,
    ) -> ChatResult | None:
        """Opportunity/Lead ordinal and field follow-ups (or None).

        Returns ``None`` when the turn belongs to the incident path, so the
        caller falls through to ticket logic. Otherwise binds the domain's
        displayed set / stored record, or clarifies with zero SQL. Field
        support comes from the domain registry; unsupported operations
        (e.g. opportunity owner) clarify explicitly.
        """
        from app.services import domain_registry
        from app.services.incident_sql import (
            format_lead_detail_answer, format_opportunity_detail_answer,
        )

        rid = request_id or ""
        ctx = self._sessions.get_conversation_context(session_id) or {}
        text = question or ""
        from app.services import crm_vocabulary as _vocab

        # Whole-word matching only: «کیست» merely contains «کیس» and
        # «تولید» merely contains «لید» — neither names that domain.
        if any(_vocab.contains_word(text, t) for t in ("تیکت", "کیس", "case", "incident")):
            return None
        domain = str((params or {}).get("domain") or "")
        if scope == "domain_ordinal" and domain not in ("opportunity", "lead"):
            return None
        # Bidirectional pre-execution validation (§13): an explicit noun of
        # the OTHER table domain never binds this domain's displayed set.
        # A lead noun under the opportunity domain (and vice versa) belongs
        # to that domain's path, never to this one.
        if domain == "opportunity" and any(_vocab.contains_word(text, t) for t in ("سرنخ", "لید")):
            return None
        if domain == "lead" and _vocab.contains_word(text, "فرصت"):
            return None
        if scope != "domain_ordinal":
            # Live comparisons stay with the existing comparison logic.
            comp = _active_comparison(ctx, turn_version) or {}
            if ((comp.get("first") or {}).get("name")
                    and (comp.get("second") or {}).get("name")):
                return None
            domain = str(ctx.get("active_domain") or "")
            if domain not in ("opportunity", "lead"):
                return None
        spec = domain_registry.get_domain(domain)
        if spec is None:
            return None
        set_key = "opp_last_set" if domain == "opportunity" else "lead_last_set"
        record_key = "opp_last_record" if domain == "opportunity" else "lead_last_record"
        noun = "فرصت" if domain == "opportunity" else "سرنخ"
        dom_set = ctx.get(set_key) if isinstance(ctx.get(set_key), dict) else {}
        dom_ids = [t for t in (dom_set.get("ids") or []) if t]
        dom_record = ctx.get(record_key) if isinstance(ctx.get(record_key), dict) else None

        def _clarify(answer: str, reason: str) -> ChatResult:
            return self._followup_clarification(answer, reason, session_id, rid)

        # Identity-contract failure: rows were displayed but no selectable
        # IDs were committed. Never invent an ID and never rerun latest.
        if dom_set.get("outcome") == "identity_failure":
            return _clarify(
                f"فهرست نمایش‌داده‌شده شناسه قابل انتخاب ندارد؛ "
                f"لطفاً شناسه {noun} را مشخص کنید.",
                "domain_identity_failure",
            )

        op_map = {
            "date": "field_date", "status": "field_status",
            "owner": "field_owner", "summary": "field_summary",
            "date_status": "field_date",
        }
        wanted = op_map.get(intent, "field_summary")
        if intent == "date_status":
            wanted_ops = ("field_date", "field_status")
        else:
            wanted_ops = (wanted,)
        if any(op not in spec.supported_operations for op in wanted_ops):
            return _clarify(
                f"فیلد درخواستی برای {noun} پشتیبانی نمی‌شود. "
                f"موارد پشتیبانی‌شده: وضعیت، تاریخ ثبت و خلاصه.",
                "unsupported_domain_field",
            )
        ordinal = None
        if scope in ("domain_ordinal", "bare_ordinal"):
            try:
                ordinal = int((params or {}).get("ordinal") or 0)
            except (TypeError, ValueError):
                ordinal = None
        ver = int(turn_version)

        def _set_version(key: str) -> int:
            entry = ctx.get(key) if isinstance(ctx.get(key), dict) else {}
            try:
                return int(entry.get("version", -1))
            except (TypeError, ValueError):
                return -1

        def _incident_fresh() -> bool:
            if _set_version("last_result_set") == ver - 1:
                return True
            pending = ctx.get("pending_clarification")
            if isinstance(pending, dict) and _pending_is_live(pending, ver):
                if pending.get("type") == "which_ticket":
                    return True
            last = ctx.get("last_retrieval")
            if isinstance(last, dict):
                try:
                    if int(last.get("turn", -1)) == ver - 1:
                        return True
                except (TypeError, ValueError):
                    pass
            return False

        if ordinal is not None:
            if scope != "domain_ordinal":
                # Bare ordinals bind the domain set as long as this domain is active
                # or the set is fresh, and no fresh competing incident exists.
                _active = str(ctx.get("active_domain") or "")
                _domain_active = (_active == domain and bool(dom_ids))
                if _incident_fresh() and not _domain_active:
                    return _clarify(
                        "منظورتان تیکت است یا %s؟ لطفاً مشخص کنید." % noun,
                        "ambiguous_bare_ordinal",
                    )
                if _set_version(set_key) != ver - 1 and not _domain_active:
                    return None
            # Resolve special ordinal -1 (آخریش / آخرینش) to the last item.
            if ordinal == -1 and dom_ids:
                ordinal = len(dom_ids)
            if not dom_ids or not 1 <= ordinal <= len(dom_ids):
                return _clarify(
                    f"شماره {ordinal} در فهرست نمایش‌داده‌شده نیست. "
                    "لطفاً یکی از موارد نمایش‌داده‌شده را بگویید.",
                    "domain_ordinal_out_of_range",
                )
            # Cross-customer guard: the set belongs to the customer scope it
            # was displayed for. A later turn about another customer must
            # clarify (same rule for opportunity `customer` and lead
            # `company` scopes); unknown scope on either side still binds.
            if domain == "opportunity":
                _set_scope = str(dom_set.get("customer") or "")
                _current_scope = _session_customer_name(ctx)
            else:
                _set_scope = str(dom_set.get("company") or "")
                _lead_focus = ctx.get("lead_company") or {}
                _current_scope = str(_lead_focus.get("name") or "")
            if not _snapshot_scope_compatible(_set_scope, _current_scope):
                return _clarify(
                    f"شماره {ordinal} مربوط به فهرست «{_set_scope}» است؛ "
                    f"برای ادامه درباره «{_current_scope}» لطفاً همان فهرست را دوباره بخواهید.",
                    "stale_customer_scope",
                )
            target_id = str(dom_ids[ordinal - 1])
        else:
            # Bare field fragment binds the eligible active focus; it never
            # falls back to an older Incident simply because its state
            # exists. A successful explicit singular latest (selected
            # record) binds directly. A multi-row displayed set clarifies
            # WITHIN its domain (which opportunity/lead, ordinals), never
            # asks for a ticket.
            _active = str(ctx.get("active_domain") or "")
            _set_fresh = (_set_version(set_key) == ver - 1)
            _op = str((dom_set.get("operation") or ""))
            if dom_record is not None and dom_record.get("id"):
                # Selected record wins regardless of incident freshness when
                # this domain is the active focus; otherwise preserve the
                # previous ambiguity guard.
                if _active == domain or not _incident_fresh():
                    target_id = str(dom_record["id"])
                else:
                    if _set_fresh:
                        return _clarify(
                            "منظورتان تیکت است یا %s؟ لطفاً مشخص کنید." % noun,
                            "ambiguous_bare_ordinal",
                        )
                    return None
            elif _set_fresh and len(dom_ids) == 1 and _op == "latest_one":
                # Single-row latest_one without a committed record yet
                # (e.g. legacy sessions): bind the displayed ID directly.
                target_id = str(dom_ids[0])
            elif _set_fresh and len(dom_ids) > 1:
                # Multi-row set: clarify within the domain, never ticket.
                return _clarify(
                    f"کدام {noun} را می‌خواهید؟ لطفاً شماره آن را بگویید؛ "
                    f"مثلاً «{noun} اول».",
                    "domain_which_one",
                )
            else:
                if _incident_fresh():
                    if _set_fresh:
                        return _clarify(
                            "منظورتان تیکت است یا %s؟ لطفاً مشخص کنید." % noun,
                            "ambiguous_bare_ordinal",
                        )
                    return None
                if _set_version(set_key) != ver - 1 and dom_record is None:
                    return None
                if dom_record is not None and dom_record.get("id"):
                    target_id = str(dom_record["id"])
                else:
                    return _clarify(
                        f"رکورد {noun} مشخص نیست. ابتدا فهرستی بخواهید؛ "
                        f"مثلاً «۳ {noun} آخر».",
                        "domain_no_record",
                    )
        try:
            service = self._incident_sql()
            if domain == "opportunity":
                fresh, _meta = service.get_opportunity_by_id(target_id)
            else:
                fresh, _meta = service.get_lead_by_id(target_id)
        except Exception:  # noqa: BLE001
            logger.warning("[DOMAIN_FOLLOWUP] fetch failed request_id=%s", rid or "-")
            return self._unavailable_result(session_id, rid)
        if not fresh:
            return _clarify(
                f"رکورد «{target_id}» دیگر در دسترس نیست؛ جایگزینی انتخاب نشد.",
                "selected_record_unavailable",
            )
        # Fixed-record refresh preserves the selected canonical ID: a row
        # whose identity differs from the displayed selection is never
        # substituted (fail closed, no cross-domain leakage).
        from app.services.incident_sql import canonical_row_id as _canon_id

        if _canon_id(domain, fresh) != str(target_id).strip():
            return _clarify(
                f"رکورد «{target_id}» دیگر در دسترس نیست؛ جایگزینی انتخاب نشد.",
                "selected_record_unavailable",
            )
        # Copied-row evidence is validated against the bound record only:
        # agreement binds, contradiction clarifies. Evidence never becomes
        # a new filter and never triggers a fresh latest query.
        _reference = str((params or {}).get("reference_text") or "").strip()
        if _reference:
            _ref_ok, _ref_msg = _validate_copied_reference(_reference, fresh, domain)
            if not _ref_ok:
                return _clarify(_ref_msg, "copied_reference_mismatch")
        if intent == "notes" or any(w in question for w in ["یادداشت", "نوت", "note"]):
            otc = 3 if domain == "opportunity" else 4
            latest_note, _ = service.get_latest_annotation_for_record(target_id, otc)
            if latest_note and latest_note.get("NoteText"):
                subj = latest_note.get("Subject") or "بدون عنوان"
                txt = latest_note.get("NoteText")
                answer = f"آخرین یادداشت ثبت‌شده برای این {noun}:\nعنوان: {subj}\nمتن: {txt}\nمنبع: SQL Server / annotation"
            else:
                answer = f"برای این {noun} یادداشتی در سامانه ثبت نشده است.\nمنبع: SQL Server / annotation"
            return self._finalize_followup(answer, session_id, question, rid, 1, "")

        if domain == "opportunity":
            if intent == "title":
                return _clarify(
                    "دریافت عنوان فرصت در حال حاضر از منبع تأییدشده پشتیبانی نمی‌شود.",
                    "unsupported_domain_field",
                )
            if intent == "weekday":
                return _clarify(
                    "دریافت روز هفته برای فرصت در حال حاضر از منبع تأییدشده پشتیبانی نمی‌شود.",
                    "unsupported_domain_field",
                )
            answer = format_opportunity_detail_answer(fresh, intent if intent in (
                "date", "status", "owner", "summary", "date_status") else "summary")
        else:
            if intent == "owner":
                # Lead exposes no verified owner relationship: explicit
                # unsupported, never another domain's owner.
                return _clarify(
                    "دریافت مالک سرنخ در حال حاضر از منبع تأییدشده پشتیبانی نمی‌شود.",
                    "unsupported_domain_field",
                )
            if intent == "title":
                return _clarify(
                    "دریافت عنوان سرنخ در حال حاضر از منبع تأییدشده پشتیبانی نمی‌شود.",
                    "unsupported_domain_field",
                )
            if intent == "weekday":
                return _clarify(
                    "دریافت روز هفته برای سرنخ در حال حاضر از منبع تأییدشده پشتیبانی نمی‌شود.",
                    "unsupported_domain_field",
                )
            answer = format_lead_detail_answer(fresh, intent if intent in (
                "date", "status", "summary", "date_status") else "summary")
        stored = _snapshot_context(self._sessions.get_conversation_context(session_id))
        stored[record_key] = {"id": target_id}
        self._sessions.commit_context(session_id, stored, turn_version)
        return self._finalize_followup(answer, session_id, question, rid, 1, "")

    def _answer_account_focus_latest(
        self, question: str, session_id: str, request_id: str, turn_version: int,
    ) -> ChatResult:
        """Latest incident inside the 360 customer focus (possessive latest).

        Resolves the focus to its canonical AccountId (established by the
        latest successful 360 profile with provenance) and runs the
        approved latest-Incident operation in that scope. Zero matching
        tickets is a scoped successful-empty outcome, never a global or
        foreign-customer fallback. A missing/expired/unauthorized focus
        clarifies with zero business SQL. A successful selection becomes
        the current record (lifting any focus supersession).
        """
        from app.services.company_360 import Company360Service

        rid = request_id or ""
        ctx = self._sessions.get_conversation_context(session_id) or {}
        focus = ctx.get("account_focus") if isinstance(ctx.get("account_focus"), dict) else {}
        account_id = str((focus or {}).get("account_id") or "").strip()
        focus_name = str((focus or {}).get("name") or "").strip()
        try:
            focus_version = int((focus or {}).get("version", -1))
        except (TypeError, ValueError):
            focus_version = -1
        live = bool(account_id) and 0 <= int(turn_version) - focus_version <= _ACCOUNT_FOCUS_TTL_TURNS
        if not live:
            self._sessions.append(session_id, "user", question)
            answer = (
                "مشتری مشخص نیست. لطفاً ابتدا یک مشتری را مشخص کنید؛ "
                "مثلاً «اطلاعات شرکت ساتین»."
            )
            self._sessions.append(session_id, "assistant", answer)
            return ChatResult(
                answer=answer, kind="clarification", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "incident_followup", "request_id": rid,
                      "query_executed": False, "reason": "focus_missing",
                      "route": "INCIDENT_FOLLOWUP_SQL"},
                session_id=session_id,
            )
        try:
            rows = Company360Service(self._settings).latest_tickets(account_id, 1)
        except Exception:  # noqa: BLE001
            logger.warning("[FOCUS_LATEST] failed request_id=%s", rid or "-")
            return self._unavailable_result(session_id, rid)
        if not rows:
            self._sessions.append(session_id, "user", question)
            answer = (
                f"برای مشتری «{focus_name or 'موردنظر'}» تیکتی پیدا نشد.\n"
                "منبع: SQL Server / incident"
            )
            self._sessions.append(session_id, "assistant", answer)
            return ChatResult(
                answer=answer, kind="incident_sql", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "incident_followup", "request_id": rid,
                      "query_executed": True, "route": "INCIDENT_FOLLOWUP_SQL",
                      "sql_calls": 1, "focused_customer": focus_name},
                session_id=session_id,
            )
        row = rows[0]
        try:
            service = self._incident_sql()
            fresh, used, outcome = self._refresh_record_for_answer(
                service, str(row.get("ticket") or ""), session_id, turn_version)
            if outcome == "error":
                return self._unavailable_result(session_id, rid)
            if outcome == "missing" or not fresh:
                self._sessions.append(session_id, "user", question)
                answer = (
                    f"برای مشتری «{focus_name or 'موردنظر'}» تیکتی پیدا نشد.\n"
                    "منبع: SQL Server / incident"
                )
                self._sessions.append(session_id, "assistant", answer)
                return ChatResult(
                    answer=answer, kind="incident_sql", sources=[],
                    table={"columns": [], "rows": []},
                    meta={"source_type": "incident_followup", "request_id": rid,
                          "query_executed": True, "route": "INCIDENT_FOLLOWUP_SQL",
                          "sql_calls": 1, "focused_customer": focus_name},
                    session_id=session_id,
                )
            codes = {str(fresh.get("status"))} if fresh.get("status") is not None else set()
            labels = service.incident_status_labels(codes) if codes else {}
        except Exception:  # noqa: BLE001
            logger.warning("[FOCUS_LATEST] label failed request_id=%s", rid or "-")
            return self._unavailable_result(session_id, rid)
        from app.services.incident_sql import format_latest_entity_answer

        label = labels.get(str(fresh.get("status")), "")
        answer = format_latest_entity_answer("customer", focus_name or "مشتری", fresh, label or None)
        stored = _snapshot_context(self._sessions.get_conversation_context(session_id))
        stored["last_record"] = _record_to_context_row(fresh)
        stored["record_superseded_by_focus"] = False
        _push_recent_customer(stored, focus_name)
        self._sessions.commit_context(session_id, stored, turn_version)
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer, kind="incident_sql", sources=[],
            table={"columns": list(fresh.keys()), "rows": [fresh]},
            meta={"source_type": "incident_followup", "request_id": rid,
                  "query_executed": True, "route": "INCIDENT_FOLLOWUP_SQL",
                  "sql_calls": 2 + used, "focused_customer": focus_name},
            session_id=session_id,
        )

    def _answer_owner_focus_latest(
        self, question: str, owner_name: str,
        session_id: str, request_id: str, turn_version: int,
    ) -> ChatResult:
        """Latest incident for a live owner focus (possessive latest).

        Activated when the session has an owner scope (from a prior
        owner-count turn) but no account_focus.  Uses the deterministic
        incident SQL service to fetch the latest ticket filtered by owner.
        """
        rid = request_id or ""
        try:
            service = self._incident_sql()
            row, meta = service.latest_incident_by_entity(
                "owner", owner_name, start_date=None, end_date=None)
        except Exception:  # noqa: BLE001
            logger.warning("[OWNER_FOCUS_LATEST] failed request_id=%s", rid)
            return self._unavailable_result(session_id, rid)
        if not row:
            self._sessions.append(session_id, "user", question)
            answer = (
                f"برای مالک «{owner_name}» تیکتی پیدا نشد.\n"
                "منبع: SQL Server / incident"
            )
            self._sessions.append(session_id, "assistant", answer)
            return ChatResult(
                answer=answer, kind="incident_sql", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "incident_followup", "request_id": rid,
                      "query_executed": True, "route": "INCIDENT_FOLLOWUP_SQL",
                      "sql_calls": 1, "focused_owner": owner_name},
                session_id=session_id,
            )
        from app.services.incident_sql import format_latest_entity_answer

        label = ""
        _code = row.get("status_code") if row.get("status_code") is not None else row.get("status")
        if _code is not None and _code_text(_code) != "":
            labels = service.incident_status_labels({_code})
            label = labels.get(_code_text(_code), "")
        answer = format_latest_entity_answer("owner", owner_name, row, label or None)
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        stored = _snapshot_context(self._sessions.get_conversation_context(session_id))
        stored["last_record"] = _record_to_context_row(row)
        stored["record_superseded_by_focus"] = False
        self._sessions.commit_context(session_id, stored, turn_version)
        return ChatResult(
            answer=answer, kind="incident_sql", sources=[],
            table={"columns": list(row.keys()), "rows": [row]},
            meta={**meta, "source_type": "incident_followup", "request_id": rid,
                  "query_executed": True, "route": "INCIDENT_FOLLOWUP_SQL",
                  "sql_calls": 1, "focused_owner": owner_name,
                  "context_owner": owner_name},
            session_id=session_id,
        )

    def _answer_customer_focus_latest(
        self, question: str, customer_name: str,
        session_id: str, request_id: str, turn_version: int,
    ) -> ChatResult:
        """Latest incident for a live customer focus (possessive latest).

        Activated when the session has a customer scope but no account_focus.
        Uses the deterministic incident SQL service to fetch the latest ticket
        filtered by customer name.
        """
        rid = request_id or ""
        try:
            service = self._incident_sql()
            ctx = self._sessions.get_conversation_context(session_id) or {}
            cust_id = _session_customer_id(ctx)
            cust_type = _session_customer_type(ctx) or 1
            if not cust_id and customer_name:
                ok, cid, cname, ctype, terminal = self._resolve_customer_canonical_strict(
                    customer_name, session_id=session_id, route_val="INCIDENT_FOLLOWUP_SQL"
                )
                if not ok:
                    return terminal or self._unavailable_result(session_id, rid)
                cust_id = cid
                customer_name = cname or customer_name
                cust_type = ctype or 1
            row, meta = service.latest_incident_by_entity(
                "customer", customer_name, start_date=None, end_date=None,
                customer_id=cust_id, customer_type=cust_type,
            )
        except Exception:  # noqa: BLE001
            logger.warning("[CUSTOMER_FOCUS_LATEST] failed request_id=%s", rid)
            return self._unavailable_result(session_id, rid)
        if not row:
            self._sessions.append(session_id, "user", question)
            answer = (
                f"برای مشتری «{customer_name}» تیکتی پیدا نشد.\n"
                "منبع: SQL Server / incident"
            )
            self._sessions.append(session_id, "assistant", answer)
            return ChatResult(
                answer=answer, kind="incident_sql", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "incident_followup", "request_id": rid,
                      "query_executed": True, "route": "INCIDENT_FOLLOWUP_SQL",
                      "sql_calls": 1, "focused_customer": customer_name},
                session_id=session_id,
            )
        from app.services.incident_sql import format_latest_entity_answer

        label = ""
        _code = row.get("status_code") if row.get("status_code") is not None else row.get("status")
        if _code is not None and _code_text(_code) != "":
            labels = service.incident_status_labels({_code})
            label = labels.get(_code_text(_code), "")
        answer = format_latest_entity_answer("customer", customer_name, row, label or None)
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        stored = _snapshot_context(self._sessions.get_conversation_context(session_id))
        stored["last_record"] = _record_to_context_row(row)
        stored["record_superseded_by_focus"] = False
        _push_recent_customer(stored, customer_name, customer_id=cust_id, customer_type=cust_type)
        self._sessions.commit_context(session_id, stored, turn_version)
        return ChatResult(
            answer=answer, kind="incident_sql", sources=[],
            table={"columns": list(row.keys()), "rows": [row]},
            meta={**meta, "source_type": "incident_followup", "request_id": rid,
                  "query_executed": True, "route": "INCIDENT_FOLLOWUP_SQL",
                  "sql_calls": 1, "focused_customer": customer_name,
                  "context_customer": customer_name,
                  "context_customer_id": cust_id,
                  "context_customer_type": cust_type},
            session_id=session_id,
        )

    def _answer_incident_followup(self, question: str, decision, session_id: str, request_id: str, turn_version: int) -> ChatResult:
        """Deterministic incident follow-up against structured session context.

        Answers date/status/owner/summary and customer-ordinal questions from
        the cached last record / result set / comparison. Issues at most one
        targeted prepared query (status-label decode or latest activity);
        anything unresolvable becomes a targeted clarification with zero SQL.
        """
        from app.services.incident_sql import (
            format_ambiguous_ticket_clarification,
            format_ticket_datetime_answer,
            format_ticket_owner_answer,
            format_ticket_set_summary_answer,
            format_ticket_status_answer,
            format_ticket_summary_answer,
            format_ticket_title_answer,
            format_ticket_weekday_answer,
        )

        rid = request_id or ""
        params = decision.params or {}
        intent = str(params.get("intent") or "")
        scope = str(params.get("scope") or "single")
        sql_calls = 0

        def _clarify(answer: str, reason: str) -> ChatResult:
            return self._followup_clarification(answer, reason, session_id, rid)

        def _status_label_for(service, record: dict) -> tuple[str | None, int]:
            # Raw incident rows carry the status under the "status" alias
            # (the context projection uses "status_code"): accept both with
            # None-aware extraction so a valid code 0 is never lost and a
            # retrieved code is never reported as unresolvable.
            code = record.get("status_code")
            if code is None:
                code = record.get("status")
            if code is None or _code_text(code) == "":
                return None, 0
            labels = service.incident_status_labels({code})
            return labels.get(_code_text(code)) or None, 1

        # ---- possessive/customer-referent latest (owner or 360 focus) --------
        # «آخرین تیکتش» resolves first against a live owner scope (set by a
        # prior owner-count/latest turn), then against the canonical Account
        # focus (360 profile).  Without either it clarifies.  The independent
        # «آخرین تیکت» keeps its global policy.
        if intent == "latest_scoped":
            ctx_snap = self._sessions.get_conversation_context(session_id) or {}
            _owner_name = _session_owner_name(ctx_snap)
            if _owner_name:
                return self._answer_owner_focus_latest(
                    question, _owner_name, session_id, rid, turn_version)
            _cust_name = _session_customer_name(ctx_snap)
            if _cust_name:
                return self._answer_customer_focus_latest(
                    question, _cust_name, session_id, rid, turn_version)
            return self._answer_account_focus_latest(
                question, session_id, rid, turn_version)

        # ---- customer ordinals / current-customer references ----------------
        if intent == "customer":
            name, problem = self._resolve_followup_customer(question, params, session_id, turn_version)
            if problem is not None or not name:
                return problem if problem is not None else _clarify(
                    "مشتری مشخص نیست.", "no_current_customer")
            if "فعالیت" in (question or ""):
                try:
                    from app.services.company_360 import Company360Service

                    service360 = Company360Service(self._settings)
                    account = service360.resolve_account(name)
                    if not account:
                        return _clarify(
                            f"برای مشتری «{name}» حسابی پیدا نشد.\nمنبع: SQL Server / Account",
                            "account_not_found",
                        )
                    activities = service360.latest_activities(account["account_id"], 1)
                    sql_calls += 2
                    if not activities:
                        return self._finalize_followup(
                            f"برای مشتری «{name}» فعالیتی ثبت نشده است.\n"
                            "منبع: SQL Server / activitypointer",
                            session_id, question, rid, sql_calls, name,
                        )
                    latest = activities[0]
                    return self._finalize_followup(
                        f"آخرین فعالیت مشتری «{name}»: {latest.get('created') or 'تاریخ نامشخص'} — "
                        f"{(latest.get('subject') or '').strip()[:200]}\n"
                        "منبع: SQL Server / activitypointer",
                        session_id, question, rid, sql_calls, name,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[INCIDENT_FOLLOWUP] activity failed request_id=%s type=%s",
                                   rid or "-", type(exc).__name__)
                    return self._unavailable_result(session_id, rid)
            delegated = self._answer_company_360(
                question, self._SimpleDecision({"name": name}), session_id, rid)
            if (delegated.meta or {}).get("query_executed") is True and (delegated.meta or {}).get("found"):
                self._store_customer_context(session_id, name, turn_version)
            return delegated

        # ---- comparison-context follow-ups ----------------------------------
        if intent in ("compare_more", "compare_repeat"):
            ctx = self._sessions.get_conversation_context(session_id) or {}
            comp = _active_comparison(ctx, turn_version) or {}
            first = (comp.get("first") or {}).get("name") or ""
            second = (comp.get("second") or {}).get("name") or ""
            if not first or not second:
                return _clarify(
                    "مقایسه فعالی وجود ندارد. لطفاً هر دو مشتری را مشخص کنید؛ "
                    "مثلاً «تفاوت وضعیت نیرو فراب با ساتین چیست؟».",
                    "no_active_comparison",
                )
            try:
                service = self._incident_sql()
                facts_a, n_a = self._compare_customer_facts(service, first, aspect=params.get("aspect") or "all")
                facts_b, n_b = self._compare_customer_facts(service, second, aspect=params.get("aspect") or "all")
                sql_calls += n_a + n_b
            except Exception as exc:  # noqa: BLE001
                logger.warning("[INCIDENT_FOLLOWUP] compare facts failed request_id=%s type=%s",
                               rid or "-", type(exc).__name__)
                return self._unavailable_result(session_id, rid)
            if intent == "compare_more":
                return self._finalize_followup(
                    self._render_compare_more(question, facts_a, facts_b),
                    session_id, question, rid, sql_calls, "",
                )
            from app.services.incident_sql import format_customer_compare_answer

            return self._finalize_followup(
                format_customer_compare_answer(facts_a, facts_b, params.get("aspect") or "all"),
                session_id, question, rid, sql_calls, "",
            )

        # ---- temporal record references -------------------------------------
        if intent == "temporal":
            return self._answer_temporal_reference(
                question, params, session_id, rid, turn_version)

        # ---- domain (opportunity/lead) follow-ups ---------------------------
        # Explicit domain ordinals bind the domain's displayed set; bare
        # ordinals/fields bind it only as the single unambiguous referent.
        # Ticket ordinals, live comparisons and incident-owned shapes stay
        # with the ticket logic below: this branch returns None for them.
        # Whole-word matching only: substring checks misread «کیست» as the
        # ticket noun «کیس» and would steal opportunity ordinals.
        from app.services import crm_vocabulary as _vocab

        if scope == "domain_ordinal" or (
            scope in ("bare_ordinal", "single", "bare", "unknown", "set")
            and intent in ("date", "status", "owner", "summary", "title", "date_status", "unknown")
            and not any(
                _vocab.contains_word(question or "", t)
                for t in ("تیکت", "کیس", "case", "incident")
            )
        ):
            _domain_result = self._answer_domain_followup(
                question, params, session_id, rid, turn_version, intent, scope)
            if _domain_result is not None:
                return _domain_result
            # None = incident-owned shape; fall through to ticket logic below.

        # ---- ordinal ticket references --------------------------------------
        # Explicit («تیکت دوم») or bare («اولی») ordinals bind the displayed
        # ticket set; a bare ordinal additionally requires no competing
        # customer comparison (matrix 20), else clarification.
        if scope in ("ticket_ordinal", "bare_ordinal"):
            ordinal = params.get("ordinal")
            try:
                index = int(ordinal) - 1
            except (TypeError, ValueError):
                index = -1
            ctx_o = self._sessions.get_conversation_context(session_id) or {}
            set_o = ctx_o.get("last_result_set") if isinstance(ctx_o.get("last_result_set"), dict) else {}
            tickets_o = [t for t in (set_o.get("tickets") or []) if t]
            comp_o = _active_comparison(ctx_o, turn_version) or {}
            comp_active = bool((comp_o.get("first") or {}).get("name") and (comp_o.get("second") or {}).get("name"))
            if scope == "bare_ordinal" and comp_active and tickets_o:
                return self._followup_clarification(
                    "منظورتان تیکت است یا مشتری؟ لطفاً مشخص کنید؛ مثلاً "
                    "«تیکت اول» یا «مشتری دوم».",
                    "ambiguous_bare_ordinal", session_id, rid,
                )
            if scope == "bare_ordinal" and comp_active and not tickets_o:
                # Only the comparison applies: resolve the customer ordinal.
                sides = [comp_o.get("first") or {}, comp_o.get("second") or {}]
                if 0 <= index < len(sides):
                    name = (sides[index].get("name") or "").strip()
                    if name:
                        delegated = self._answer_company_360(
                            question, self._SimpleDecision({"name": name}), session_id, rid)
                        if ((delegated.meta or {}).get("query_executed") is True
                                and (delegated.meta or {}).get("found")):
                            self._store_customer_context(session_id, name, turn_version)
                        return delegated
                return self._followup_clarification(
                    "منظورتان مشتری دوم در کدام مقایسه است؟",
                    "no_active_comparison", session_id, rid,
                )
            if tickets_o and 0 <= index < len(tickets_o):
                # Cross-customer guard: the set belongs to the customer scope
                # it was displayed for (see commit sites). Unknown scope on
                # either side still binds; both known and different clarifies.
                if not _snapshot_scope_compatible(
                        str(set_o.get("customer") or ""),
                        _session_customer_name(ctx_o)):
                    return self._followup_clarification(
                        f"شماره {ordinal} مربوط به فهرست «{set_o.get('customer')}» است؛ "
                        f"برای ادامه درباره «{_session_customer_name(ctx_o)}» "
                        "لطفاً همان فهرست را دوباره بخواهید.",
                        "stale_customer_scope", session_id, rid,
                    )
                operation = {"intent": intent if intent in (
                    "date", "status", "owner", "summary", "title", "date_status") else "summary"}
                return self._continue_ticket_choice(
                    session_id, str(tickets_o[index]), operation, turn_version, rid, question=question)
            record_o = ctx_o.get("last_record") if isinstance(ctx_o.get("last_record"), dict) else None
            if record_o and record_o.get("ticket") and index == 0:
                # Same guard for the selected-record fallback: it carries its
                # own customer (see _record_to_context_row).
                if not _snapshot_scope_compatible(
                        str(record_o.get("customer") or ""),
                        _session_customer_name(ctx_o)):
                    return self._followup_clarification(
                        "رکورد انتخاب‌شده مربوط به مشتری دیگری است؛ "
                        "لطفاً همان فهرست را دوباره بخواهید.",
                        "stale_customer_scope", session_id, rid,
                    )
                operation = {"intent": intent if intent in (
                    "date", "status", "owner", "summary", "title", "date_status") else "summary"}
                return self._continue_ticket_choice(
                    session_id, str(record_o["ticket"]), operation, turn_version, rid, question=question)
            return self._followup_clarification(
                "منظورتان کدام تیکت است؟",
                "ambiguous_ticket_reference", session_id, rid,
            )

        # ---- record / result-set follow-ups ---------------------------------
        ctx = self._sessions.get_conversation_context(session_id) or {}
        record = ctx.get("last_record") if isinstance(ctx.get("last_record"), dict) else None
        result_set = ctx.get("last_result_set") if isinstance(ctx.get("last_result_set"), dict) else None
        set_rows = []
        if result_set:
            tickets = [t for t in (result_set.get("tickets") or []) if t]
            if tickets:
                set_rows = tickets

        if intent == "summary" and (scope in ("set", "bare")) and set_rows and not record:
            try:
                service = self._incident_sql()
                rows = self._fetch_records_by_tickets(service, set_rows)
                sql_calls += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("[INCIDENT_FOLLOWUP] set fetch failed request_id=%s type=%s",
                               rid or "-", type(exc).__name__)
                return self._unavailable_result(session_id, rid)
            if not rows:
                return _clarify(
                    "تیکت‌های قبلی دیگر در دسترس نیستند. لطفاً دوباره بپرسید.",
                    "stale_result_set",
                )
            return self._finalize_followup(
                format_ticket_set_summary_answer(rows),
                session_id, question, rid, sql_calls, "",
            )
        if record is None:
            # A newer customer focus wins over an older ticket set: pinning
            # stale tickets would silently answer from the wrong customer.
            _focus = ctx.get("account_focus") if isinstance(ctx.get("account_focus"), dict) else {}
            _set_version = result_set.get("version", -1) if isinstance(result_set, dict) else -1
            try:
                _set_version = int(_set_version)
            except (TypeError, ValueError):
                _set_version = -1
            try:
                _focus_version = int((_focus or {}).get("version", -1))
            except (TypeError, ValueError):
                _focus_version = -1
            if (_focus.get("account_id") and _focus_version >= 0
                    and set_rows and _set_version < _focus_version):
                return _clarify(
                    f"برای مشتری «{(_focus.get('name') or '').strip()}» کدام تیکت را "
                    "می‌خواهید؟ لطفاً شماره تیکت یا ترتیب آن را بگویید.",
                    "focus_supersedes_set",
                )
            if set_rows:
                return self._clarify_which_ticket(
                    session_id, rid, turn_version, set_rows, intent)
            return _clarify(
                "تیکت قبلی مشخص نیست. لطفاً ابتدا یک تیکت را مشخص کنید؛ مثلاً "
                "«آخرین تیکت ساتین».",
                "followup_no_context",
            )
        # A customer profile established after this record was selected
        # supersedes it for bare field asks: answering silently would use
        # a stale record from another customer.
        if ctx.get("record_superseded_by_focus") and scope in ("single", "bare", "unknown"):
            _focus = ctx.get("account_focus") if isinstance(ctx.get("account_focus"), dict) else {}
            _focus_name = str((_focus or {}).get("name") or "").strip()
            return _clarify(
                f"منظور تیکت «{record.get('ticket') or ''}» است یا مشتری"
                + (f" «{_focus_name}»؟ لطفاً مشخص کنید." if _focus_name else " فعلی؟ لطفاً مشخص کنید."),
                "focus_ambiguity",
            )
        if scope == "set" and intent != "summary":
            return self._clarify_which_ticket(
                session_id, rid, turn_version,
                [record.get("ticket")] if record.get("ticket") else [], intent)
        # Freshness policy: re-fetch the selected record by canonical ID so
        # "current" answers (especially status) never come from a stale cache.
        # Identity never changes here; a vanished record is never substituted.
        try:
            service = self._incident_sql()
            fresh, used, outcome = self._refresh_record_for_answer(
                service, str(record.get("ticket") or ""), session_id, turn_version)
            sql_calls += used
            if outcome == "error":
                return self._unavailable_result(session_id, rid)
            if outcome == "missing" or not fresh:
                return self._followup_clarification(
                    f"تیکت «{record.get('ticket') or ''}» دیگر در دسترس نیست؛ "
                    "جایگزینی انتخاب نشد.",
                    "selected_record_unavailable", session_id, rid,
                )
            record = _record_to_context_row(fresh) or record
            ctx2 = _snapshot_context(self._sessions.get_conversation_context(session_id))
            ctx2["last_record"] = _record_to_context_row(fresh)
            ctx2["record_superseded_by_focus"] = False
            self._sessions.commit_context(session_id, ctx2, turn_version)
            if intent == "date":
                return self._finalize_followup(
                    format_ticket_datetime_answer(fresh),
                    session_id, question, rid, sql_calls, "",
                )
            if intent == "weekday":
                return self._finalize_followup(
                    format_ticket_weekday_answer(fresh),
                    session_id, question, rid, sql_calls, "",
                )
            if intent == "owner":
                return self._finalize_followup(
                    format_ticket_owner_answer(fresh),
                    session_id, question, rid, sql_calls, "",
                )
            if intent == "title":
                return self._finalize_followup(
                    format_ticket_title_answer(fresh),
                    session_id, question, rid, sql_calls, "",
                )
            label, used = _status_label_for(service, fresh)
            sql_calls += used
            if intent == "notes" or any(w in question for w in ["یادداشت", "نوت", "note"]):
                ticket_no = str(fresh.get("ticket") or "")
                ticket_id = fresh.get("incident_id") or fresh.get("id")
                latest_note, _ = (
                    service.get_latest_annotation_for_record(ticket_id, 112)
                    if ticket_id
                    else (None, {})
                )
                if not latest_note:
                    notes, _ = service.get_ticket_annotations(ticket_no)
                    note_text = notes[0] if notes else None
                else:
                    note_text = latest_note.get("NoteText")

                if note_text:
                    answer = f"آخرین یادداشت تیکت {ticket_no}:\n- {note_text}\nمنبع: SQL Server / annotation"
                else:
                    answer = f"برای تیکت {ticket_no} یادداشتی ثبت نشده است.\nمنبع: SQL Server / annotation"
                return self._finalize_followup(answer, session_id, question, rid, sql_calls + 1, "")

            if intent == "status":
                return self._finalize_followup(
                    format_ticket_status_answer(fresh, label),
                    session_id, question, rid, sql_calls, "",
                )
            if intent == "date_status":
                date_part = format_ticket_datetime_answer(fresh).split("\n")[0]
                status_part = format_ticket_status_answer(fresh, label).split("\n")[0]
                return self._finalize_followup(
                    f"{date_part}\n{status_part}\nمنبع: SQL Server / incident",
                    session_id, question, rid, sql_calls, "",
                )
            return self._finalize_followup(
                format_ticket_summary_answer(fresh, label),
                session_id, question, rid, sql_calls, "",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[INCIDENT_FOLLOWUP] failed request_id=%s type=%s",
                           rid or "-", type(exc).__name__)
            return self._unavailable_result(session_id, rid)

    def _finalize_followup(self, answer: str, session_id: str, question: str,
                           request_id: str, sql_calls: int, customer: str) -> ChatResult:
        """Wrap a follow-up answer with sessions + metadata (no state change)."""
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        meta: dict = {"source_type": "incident_followup", "request_id": request_id,
                      "query_executed": True, "route": "INCIDENT_FOLLOWUP_SQL",
                      "sql_calls": int(sql_calls)}
        if customer:
            meta["context_customer"] = customer
        return ChatResult(answer=answer, kind="incident_sql", sources=[],
                          table={"columns": [], "rows": []}, meta=meta,
                          session_id=session_id)

    @staticmethod
    def _unavailable_result(session_id: str, request_id: str) -> ChatResult:
        """Safe SQL-error result: no raw exception, no state mutation."""
        return ChatResult(
            answer="دریافت نتیجه از SQL Server در حال حاضر ممکن نشد. لطفاً دوباره تلاش کنید.",
            kind="incident_sql_unavailable", sources=[],
            table={"columns": [], "rows": []},
            meta={"source_type": "incident_followup", "request_id": request_id,
                  "query_executed": False},
            session_id=session_id,
        )

    def _store_customer_context(self, session_id: str, name: str, expected_version: int) -> str:
        """Record a successfully resolved follow-up customer (no SQL).

        Preserves any active comparison (ordinal navigation must not erase
        it); only updates current/recent customer. Version-guarded on a
        detached snapshot.
        """
        ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
        _push_recent_customer(ctx, name)
        ok = self._sessions.commit_context(session_id, ctx, expected_version)
        return "committed" if ok else "rejected_stale"

    def _fetch_records_by_tickets(self, service, ticket_numbers: list[str]) -> list[dict]:
        """Re-fetch cached-set tickets in one parameterized IN query."""
        numbers = [str(t).strip() for t in (ticket_numbers or []) if str(t).strip()][:50]
        if not numbers:
            return []
        _t, qualified, columns = service._mapping("incident")
        if "ticket" not in columns:
            raise ValueError("ستون تیکت در schema جدول incident پیدا نشد.")
        selected = [key for key in ("ticket", "title", "description", "created", "owner", "customer", "status", "state") if key in columns]
        select = ", ".join(f"{service._qi(columns[key])} AS [{key}]" for key in selected)
        placeholders = ", ".join(["?"] * len(numbers))
        order = f" ORDER BY {service._qi(columns['created'])} DESC" if "created" in columns else ""
        sql = f"SELECT {select} FROM {qualified} WHERE {service._qi(columns['ticket'])} IN ({placeholders}){order}"
        rows, _meta = service._execute(sql, numbers, _t, max_rows=len(numbers))
        if rows and "status" in (rows[0] or {}):
            labels = service.incident_status_labels({r.get("status") for r in rows if r.get("status") is not None})
            for row in rows:
                code = _code_text(row.get("status"))
                if code:
                    row["status_label"] = labels.get(code, "")
        # Bind displayed ordinals to the original ordered canonical IDs: the
        # database may return a different row order, but "ticket two" must
        # always mean the second ticket that was shown.
        position = {str(t): i for i, t in enumerate(numbers)}
        rows.sort(key=lambda r: position.get(str(r.get("ticket") or ""), len(numbers)))
        return rows

    def _compare_customer_facts(self, service, name: str, aspect: str = "all") -> tuple[dict, int]:
        """Verified per-customer facts for a deterministic comparison.

        Uses only approved parameterized tools; every section degrades to an
        explicit unavailable marker instead of a guessed value. Returns
        ``(facts, sql_call_count)``.
        """
        from app.services.company_360 import Company360Service

        calls = 0
        facts: dict = {"name": name}
        count, _m = service.count_by_customer(name)
        calls += 1
        facts["ticket_count"] = int(count)
        try:
            breakdown, _m2 = service.tickets_by_status_counts(name)
            calls += 2
            facts["tickets_by_status"] = [(label or "نامشخص", n) for label, n in breakdown]
            facts["status_breakdown_available"] = True
        except Exception:  # noqa: BLE001 - per-section degradation, not fatal
            facts["tickets_by_status"] = []
            facts["status_breakdown_available"] = False
        latest, _m3 = service.latest_by("incident", "customer", name)
        calls += 1
        if latest:
            labels = service.incident_status_labels({latest.get("status")} if latest.get("status") is not None else set())
            calls += 1 if latest.get("status") is not None else 0
            code = _code_text(latest.get("status"))
            created = str(latest.get("created") or "")[:10]
            facts["latest_ticket"] = {
                "ticket": latest.get("ticket") or "",
                "created": created or "نامشخص",
                "status": labels.get(code, "") if code else "",
                "days_ago": _days_since(created),
            }
        else:
            facts["latest_ticket"] = {}
        try:
            service360 = Company360Service(self._settings)
            account = service360.resolve_account(name)
            calls += 1
            if account is None:
                raise LookupError("no account")
            facts["opportunity_count"] = service360.opportunity_count(account["account_id"])
            calls += 1
            opps = service360.latest_opportunities(account["account_id"], 1)
            calls += 2
            facts["latest_opportunity"] = (
                {"name": opps[0].get("name") or "",
                 "created": str(opps[0].get("created_on") or "")[:10] or "نامشخص"}
                if opps else {}
            )
            activities = service360.latest_activities(account["account_id"], 1)
            calls += 1
            created = str((activities[0].get("created") if activities else "") or "")[:10]
            facts["latest_activity"] = created or ""
            facts["activity_days_ago"] = _days_since(created)
        except Exception:  # noqa: BLE001 - account-scoped sections unavailable
            facts["opportunity_count"] = None
            facts["latest_opportunity"] = {}
            facts["latest_activity"] = ""
            facts["activity_days_ago"] = None
        return facts, calls

    @staticmethod
    def _render_compare_more(question: str, first: dict, second: dict) -> str:
        """«Which one has more …» verdict from verified totals + breakdown."""
        from app.services.incident_sql import format_customer_compare_answer

        names = [(first.get("name") or "؟"), (second.get("name") or "؟")]
        if "باز" not in (question or ""):
            return format_customer_compare_answer(first, second, "tickets")
        open_counts: dict[str, int] = {}
        has_open_label = False
        for facts in (first, second):
            total = 0
            for label, count in (facts.get("tickets_by_status") or []):
                if "باز" in str(label):
                    has_open_label = True
                    total += int(count or 0)
            open_counts[facts.get("name") or "؟"] = total
        if not has_open_label:
            base = format_customer_compare_answer(first, second, "tickets")
            return base + "\nیادداشت: نگاشت وضعیت «باز» در دسترس نیست؛ مقایسه بر اساس مجموع تیکت انجام شد."
        ordered = sorted(open_counts.items(), key=lambda kv: kv[1], reverse=True)
        lines = [f"مقایسه تیکت باز «{names[0]}» با «{names[1]}»:"]
        for name, count in ordered:
            lines.append(f"  - «{name}»: {count} تیکت باز")
        if ordered[0][1] == ordered[1][1]:
            lines.append("هر دو تعداد تیکت باز برابری دارند.")
        else:
            lines.append(f"«{ordered[0][0]}» تیکت باز بیشتری دارد.")
        lines.append("منبع: SQL Server / incident")
        return "\n".join(lines)

    def _answer_customer_compare(self, question: str, decision, session_id: str, request_id: str, effective_range=None) -> ChatResult:
        """Deterministic two-customer comparison over equivalent metrics.

        Both sides are validated customers; pronoun sides resolve from the
        structured session context. Any unresolvable side becomes a targeted
        clarification -- never a one-sided profile.
        """
        rid = request_id or ""
        params = decision.params or {}
        aspect = "tickets"
        if "فرصت" in (question or ""):
            aspect = "opportunities"
        elif "فعالیت" in (question or ""):
            aspect = "activities"
        try:
            service = self._incident_sql()
            sides: list[str] = []
            for key in ("first", "second"):
                side = str(params.get(key) or "").strip()
                if side == "@current":
                    ctx = self._sessions.get_conversation_context(session_id) or {}
                    current = (ctx.get("customer") or {}).get("name") or ""
                    if not current:
                        return self._followup_clarification(
                            "مشتری فعلی مشخص نیست. لطفاً ابتدا یک مشتری را مشخص "
                            "کنید؛ مثلاً «آخرین تیکت نیرو فراب».",
                            "no_current_customer", session_id, rid,
                        )
                    sides.append(current)
                elif side:
                    kind, resolved, _note = service.resolve_entity(f"مشتری {side}")
                    if kind != "customer" or not resolved:
                        return self._followup_clarification(
                            f"مشتری‌ای با نام «{side}» پیدا نشد. لطفاً نام هر دو "
                            "مشتری را دقیق مشخص کنید.",
                            "comparison_side_not_found", session_id, rid,
                            topic_change={"outcome": "customer_not_found", "attempted": side},
                        )
                    sides.append(resolved)
                else:
                    return self._followup_clarification(
                        "برای مقایسه به دو مشتری نیاز است. مثلاً «تفاوت وضعیت "
                        "نیرو فراب با ساتین چیست؟».",
                        "comparison_side_missing", session_id, rid,
                    )
            from app.services.incident_sql import format_customer_compare_answer

            facts_a, n_a = self._compare_customer_facts(service, sides[0], aspect=aspect)
            facts_b, n_b = self._compare_customer_facts(service, sides[1], aspect=aspect)
            answer = format_customer_compare_answer(facts_a, facts_b, aspect)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[CUSTOMER_COMPARE] failed request_id=%s type=%s", rid or "-", type(exc).__name__)
            return ChatResult(
                answer="مقایسه در حال حاضر ممکن نشد. لطفاً دوباره تلاش کنید.",
                kind="customer_compare_unavailable", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "customer_compare", "request_id": rid, "query_executed": False},
                session_id=session_id,
            )
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer, kind="incident_sql", sources=[],
            table={
                "columns": ["customer", "ticket_count", "opportunity_count", "latest_activity"],
                "rows": [
                    {"customer": facts_a.get("name"), "ticket_count": facts_a.get("ticket_count"),
                     "opportunity_count": facts_a.get("opportunity_count"),
                     "latest_activity": facts_a.get("latest_activity")},
                    {"customer": facts_b.get("name"), "ticket_count": facts_b.get("ticket_count"),
                     "opportunity_count": facts_b.get("opportunity_count"),
                     "latest_activity": facts_b.get("latest_activity")},
                ],
            },
            meta={"source_type": "customer_compare", "request_id": rid, "query_executed": True,
                  "route": "CUSTOMER_COMPARE_SQL", "compared_customers": sides,
                  "sql_calls": int(n_a + n_b)},
            session_id=session_id,
        )

    def _commit_conversation_context(self, session_id: str, result: ChatResult, expected_version: int, *, source_snapshot=None) -> str:
        """Store structured follow-up context from a successful result.

        Runs for every deterministic direct result in ask AND stream_ask.
        Reads only the result's meta/table -- never issues SQL and never
        touches CRM rows beyond the already-returned projection. Anything
        without ``query_executed is True`` or without context keys leaves the
        previous valid context intact.

        The write is version-guarded: returns ``"committed"``,
        ``"rejected_stale"`` or ``"unchanged"`` for meta stamping. All
        mutations apply to a detached snapshot, so a stale turn cannot dirty
        live state before its rejection.
        """
        meta = getattr(result, "meta", None) or {}
        if meta.get("query_executed") is not True:
            return "unchanged"
        if source_snapshot is not None:
            # Reuse this store's guarded commit, not the agent's text history.
            if (meta.get('status') != 'done' or meta.get('intent') != 'DATA'
                    or type(expected_version) is not int):
                return 'unchanged'
            from app.services.incident_sql import normalize_canonical_guid
            domain = meta.get('entity')
            spec = source_snapshot.sources.get(domain, {})
            rows = (getattr(result,'table',None) or {}).get('rows') or []
            ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
            ctx['active_domain'], ctx['last_record'], ctx['last_result_set'] = domain, None, None
            # Count=1 is a scalar, not a record reference. Only IDs actually
            # present in this returned projection and active snapshot qualify.
            if spec.get('id_column') in spec.get('columns',()) and meta.get('answer_type') not in ('count','single_value'):
                aliases = {'incident':'incident_id','opportunity':'opportunity_id','lead':'lead_id'}
                output_key = spec['id_column'] if rows and spec['id_column'] in rows[0] else aliases.get(domain,'')
                projections = dict(meta.get('context_projection') or {}) if meta.get('source_type')=='prepared_sql' else {}
                if meta.get('source_type') == 'sql_agent':
                    # A model-chosen alias is not identity provenance. Admit
                    # only a direct, single-source projection of the real PK.
                    from sqlglot import parse_one, exp
                    output_key = ''
                    sqls = meta.get('generated_sqls') or []
                    tree = parse_one(sqls[0],read='tsql') if len(sqls)==1 else None
                    origin = tree.args.get('from_').this if isinstance(tree,exp.Select) and tree.args.get('from_') else None
                    if isinstance(origin,exp.Table) and origin.name.lower()==spec['physical_name'].lower():
                        output_names = [p.alias_or_name.lower() for p in tree.expressions]
                        for projection in tree.expressions:
                            field = projection.this if isinstance(projection,exp.Alias) else projection
                            if (isinstance(field,exp.Column) and field.name.lower()==spec['id_column'].lower()
                                    and output_names.count(projection.alias_or_name.lower())==1
                                    and field.table.lower() in ('',origin.alias_or_name.lower())):
                                output_key = projection.alias_or_name
                            if (isinstance(field,exp.Column) and output_names.count(projection.alias_or_name.lower())==1
                                    and field.table.lower() in ('',origin.alias_or_name.lower())):
                                canonical = next((c for c in spec['columns'] if c.lower()==field.name.lower()),None)
                                if canonical: projections[projection.alias_or_name] = canonical
                ids = [normalize_canonical_guid(row.get(output_key)) for row in rows] if output_key else []
                if ids and all(ids):
                    ctx['last_result_set'] = {'entity':domain,'ids':ids,'count':len(ids),
                        'source_request_id':meta.get('request_id'),'version':expected_version}
                    if len(ids)==1:
                        from datetime import datetime, timezone
                        from copy import deepcopy
                        ctx['last_record'] = {'entity':domain,'id':ids[0],
                            'source_request_id':meta.get('request_id'),'version':expected_version,
                            'catalog_version':source_snapshot.catalog_version,
                            'observed_at':datetime.now(timezone.utc).isoformat(),
                            'fields':{column:deepcopy(rows[0][alias]) for alias,column in projections.items()
                                      if column in spec['columns'] and alias in rows[0]}}
            ok = self._sessions.commit_context(session_id,ctx,expected_version)
            return 'committed' if ok else 'rejected_stale'
        route = str(meta.get("route") or "")
        table = getattr(result, "table", None) or {}
        rows = table.get("rows") or []
        customer = meta.get("context_customer")
        customer = customer.strip() if isinstance(customer, str) else ""
        cust_id = meta.get("context_customer_id")
        cust_type = meta.get("context_customer_type")
        ctx = _snapshot_context(self._sessions.get_conversation_context(session_id))
        dirty = False
        if customer:
            prev_cust = _session_customer_name(ctx)
            if prev_cust and prev_cust != customer:
                ctx["last_record"] = None
                ctx["last_result_set"] = None
                ctx["account_focus"] = None
                dirty = True
            _push_recent_customer(ctx, customer, customer_id=cust_id, customer_type=cust_type)
            dirty = True
        # last_retrieval eligibility for short count corrections («۳ تا»):
        # only a directly returned row-bearing latest retrieval qualifies,
        # with its filters (range) pinned. Anything else leaves it untouched.
        retrieval_range = meta.get("retrieval_range") if isinstance(meta.get("retrieval_range"), dict) else {}
        # A successful single-record turn replaces record pointers, but an
        # active comparison coexists (matrix 20): ticket ordinals bind the
        # record/set while customer ordinals bind the comparison.
        if route in ("INCIDENT_LATEST_ENTITY_SQL", "INCIDENT_TICKET_SQL"):
            record = _record_to_context_row(meta.get("context_record") or (rows[0] if rows else None))
            if record and record.get("ticket"):
                if customer:
                    _push_recent_customer(ctx, customer)
                ctx["last_record"] = record
                ctx["record_superseded_by_focus"] = False
                ctx["last_result_set"] = None
                dirty = True
                if route == "INCIDENT_LATEST_ENTITY_SQL" and customer:
                    ctx["last_retrieval"] = {
                        "route": route, "name": customer,
                        "turn": int(expected_version),
                        "range_start": retrieval_range.get("start"),
                        "range_end": retrieval_range.get("end"),
                    }
            elif customer:
                # Explicit customer switch (possibly zero-row): replace scope,
                # invalidate stale record/set pointers. Comparison coexists.
                # The customer scope travels with the set so a later ordinal
                # binds only in a compatible context (never cross-customer).
                _push_recent_customer(ctx, customer)
                ctx["last_record"] = None
                ctx["last_result_set"] = {"tickets": [], "count": 0,
                                          "customer": customer,
                                          "version": int(expected_version)}
                dirty = True
            elif meta.get("context_clear_record"):
                ctx["last_record"] = None
                dirty = True
        elif route in ("INCIDENT_N_LATEST_SQL", "INCIDENT_CUSTOMER_SQL"):
            tickets = [t for t in (meta.get("context_tickets") or []) if t]
            if customer or tickets:
                if customer:
                    _push_recent_customer(ctx, customer)
                ctx["last_record"] = None
                # The customer scope travels with the set so a later ordinal
                # binds only in a compatible context (never cross-customer).
                ctx["last_result_set"] = {"tickets": tickets, "count": len(tickets),
                                          "customer": customer,
                                          "version": int(expected_version)}
                dirty = True
                if route == "INCIDENT_N_LATEST_SQL" and customer and tickets:
                    ctx["last_retrieval"] = {
                        "route": route, "name": customer,
                        "turn": int(expected_version),
                        "range_start": retrieval_range.get("start"),
                        "range_end": retrieval_range.get("end"),
                    }
        elif route == "COMPANY_360" and meta.get("found") and customer:
            _push_recent_customer(ctx, customer)
            # Canonical customer focus (§15): the verified Account behind
            # this profile. Possessive-latest requests («آخرین تیکتش»)
            # resolve against it; it never replays as an independent
            # global request. A previously selected record is marked
            # superseded so bare field asks clarify instead of silently
            # answering from the stale record.
            _account_id = meta.get("context_account_id")
            _account_id = _account_id.strip() if isinstance(_account_id, str) else ""
            if _account_id:
                ctx["account_focus"] = {
                    "account_id": _account_id, "name": customer,
                    "version": int(expected_version),
                }
                if isinstance(ctx.get("last_record"), dict) and ctx["last_record"].get("ticket"):
                    ctx["record_superseded_by_focus"] = True
            dirty = True
        elif route == "CUSTOMER_COMPARE_SQL":
            pair = meta.get("compared_customers") or []
            if len(pair) == 2 and all(isinstance(n, str) and n.strip() for n in pair):
                ctx["comparison"] = {"first": {"name": pair[0]}, "second": {"name": pair[1]},
                                     "created_turn": int(expected_version)}
                _push_recent_customer(ctx, pair[0])
                _push_recent_customer(ctx, pair[1])
                ctx["last_record"] = None
                ctx["last_result_set"] = None
                dirty = True
        elif route in ("OPPORTUNITY_COUNT_SQL", "OPPORTUNITY_LIST_SQL"):
            if customer:
                _push_recent_customer(ctx, customer, customer_id=cust_id, customer_type=cust_type)
                ctx["active_domain"] = "opportunity"
                dirty = True
            if route == "OPPORTUNITY_LIST_SQL":
                # Rendered/committed ID invariant (§3): EVERY successful
                # displayed list commits the approved opportunity_id values
                # of the rows actually rendered, in order — regardless of
                # which list grammar (latest, filtered, legacy) produced
                # them. Rows without a usable identity are never silently
                # dropped while claiming list success: they record an
                # explicit identity-contract failure instead.
                from app.services import domain_registry as _reg
                from app.services.incident_sql import canonical_row_id as _canon_id

                _spec = _reg.get_domain("opportunity")
                ids = [_canon_id("opportunity", r) for r in rows
                       if isinstance(r, dict)]
                ids = [t for t in ids if t]
                if rows and not ids:
                    _outcome = "identity_failure"
                elif not ids:
                    _outcome = "empty"
                else:
                    _outcome = "ok"
                ctx["opp_last_set"] = {
                    "ids": ids, "count": len(ids), "version": int(expected_version),
                    "operation": str(meta.get("domain_operation") or "list"),
                    "customer": customer,
                    "ordering": _spec.ordering if _spec else "",
                    "requested": len(ids),
                    "outcome": _outcome,
                }
                # latest_one lifecycle: a successful explicit singular latest
                # returning one record establishes its canonical selected
                # record and makes its domain the active focus. A
                # multi-record list must NOT implicitly select its first
                # record (stays None, ordinal/clarification path owns it).
                _op = str(meta.get("domain_operation") or "")
                if _op == "latest_one" and _outcome == "ok" and len(ids) == 1:
                    ctx["opp_last_record"] = {"id": ids[0]}
                else:
                    ctx["opp_last_record"] = None
                ctx["active_domain"] = "opportunity"
                dirty = True
                if customer:
                    ctx["opp_last_retrieval"] = {
                        "name": customer, "turn": int(expected_version),
                        "operation": str(meta.get("domain_operation") or "list"),
                        "range_start": retrieval_range.get("start"),
                        "range_end": retrieval_range.get("end"),
                    }
        elif route in ("LEAD_COUNT_SQL", "LEAD_LIST_SQL"):
            # Lead CompanyName is free-text provenance: recorded separately,
            # never promoted to the linked customer scope.
            company = meta.get("context_company")
            company = company.strip() if isinstance(company, str) else ""
            if company:
                ctx["lead_company"] = {"name": company}
                ctx["active_domain"] = "lead"
                dirty = True
            if route == "LEAD_LIST_SQL":
                from app.services import domain_registry as _reg
                from app.services.incident_sql import canonical_row_id as _canon_id

                _spec = _reg.get_domain("lead")
                ids = [_canon_id("lead", r) for r in rows
                       if isinstance(r, dict)]
                ids = [t for t in ids if t]
                if rows and not ids:
                    _lead_outcome = "identity_failure"
                elif not ids:
                    _lead_outcome = "empty"
                else:
                    _lead_outcome = "ok"
                ctx["lead_last_set"] = {
                    "ids": ids, "count": len(ids), "version": int(expected_version),
                    "operation": str(meta.get("domain_operation") or "list"),
                    "company": company,
                    "ordering": _spec.ordering if _spec else "",
                    "requested": len(ids),
                    "outcome": _lead_outcome,
                }
                _lop2 = str(meta.get("domain_operation") or "")
                if _lop2 == "latest_one" and _lead_outcome == "ok" and len(ids) == 1:
                    ctx["lead_last_record"] = {"id": ids[0]}
                else:
                    ctx["lead_last_record"] = None
                ctx["active_domain"] = "lead"
                dirty = True
                if company:
                    ctx["lead_last_retrieval"] = {
                        "name": company, "turn": int(expected_version),
                        "operation": str(meta.get("domain_operation") or "list"),
                        "range_start": retrieval_range.get("start"),
                        "range_end": retrieval_range.get("end"),
                    }
        if dirty and route in (
            "INCIDENT_TICKET_SQL", "INCIDENT_LATEST_ENTITY_SQL",
            "INCIDENT_N_LATEST_SQL", "INCIDENT_CUSTOMER_SQL",
            "COMPANY_360", "CUSTOMER_COMPARE_SQL",
        ):
            ctx["active_domain"] = "incident"
        # Count-to-list continuation: preserve the continuable query spec
        # (domain, scope, date boundaries, status) so «نمایش بده» after an
        # explicit count becomes a bounded matching list, not a fresh
        # unrelated query. Midnight recomputation is avoided: the stored
        # interval is reused verbatim for the reference to that result.
        if route in (
            "INCIDENT_COUNT_SQL", "INCIDENT_DATE_COUNT_SQL",
            "INCIDENT_CUSTOMER_SQL", "INCIDENT_YEAR_COUNT_SQL",
            "INCIDENT_OWNER_SQL",
        ):
            try:
                _rr = retrieval_range or {}
                _eff = meta.get("effective_range") if isinstance(meta.get("effective_range"), dict) else {}
                _rs = _rr.get("start") or _eff.get("start_date")
                _re = _rr.get("end") or _eff.get("end_date")
                ctx["last_count"] = {
                    "route": route,
                    "version": int(expected_version),
                    "range_start": _rs,
                    "range_end": _re,
                    "customer": customer,
                    "customer_id": cust_id or _session_customer_id(ctx),
                    "customer_type": cust_type or _session_customer_type(ctx),
                    "retrieval_range": {"start": _rs, "end": _re},
                }
                dirty = True
            except Exception:
                pass
        if not dirty:
            # Customer-focus tracking for turns that resolved a customer but
            # committed no set/record of their own (e.g. incident count/owner
            # turns): the session focus must follow the latest resolved
            # customer, otherwise a later ordinal binds a stale set from
            # another customer. No-op when focus already matches (list/record
            # turns push it themselves above) or when no customer resolved.
            if customer and _session_customer_name(ctx) != customer:
                _push_recent_customer(ctx, customer)
                dirty = True
        # Owner-focus tracking: persist the resolved owner name so possessive
        # follow-ups («آخرین تیکتش» after «تیکتهای خانم خراسانی») can resolve
        # against it.  Mirrors customer tracking above.
        owner = meta.get("context_owner")
        owner = owner.strip() if isinstance(owner, str) else ""
        if owner and _session_owner_name(ctx) != owner:
            _push_recent_owner(ctx, owner)
            dirty = True
        if not dirty:
            return "unchanged"
        ok = self._sessions.commit_context(session_id, ctx, expected_version)
        return "committed" if ok else "rejected_stale"

    def _continue_count_to_list(self, session_id: str, turn_version: int, request_id: str, decision=None) -> ChatResult | None:
        """Bounded count-to-list continuation («نمایش بده» after a count).

        Preserves domain, authorized scope, resolved date boundaries and
        status/filters; only the operation changes from count to list.
        Returns None when no fresh continuable count exists (caller keeps
        its existing route). UI-filter changes between turns follow the
        documented precedence elsewhere; this never silently ignores them
        because the stored interval is reused verbatim.
        """
        try:
            ctx = self._sessions.get_conversation_context(session_id) or {}
            spec = ctx.get("last_count") if isinstance(ctx.get("last_count"), dict) else None
            if not spec:
                return None
            try:
                ver = int(turn_version)
                spec_ver = int(spec.get("version", -1))
            except (TypeError, ValueError):
                return None
            if spec_ver != ver - 1:
                return None
            _route = spec.get("route")
            if _route in ("OPPORTUNITY_COUNT_SQL", "LEAD_COUNT_SQL") and decision is not None:
                from app.services.question_router import QuestionRoute
                decision.route = QuestionRoute.OPPORTUNITY_LIST_SQL if _route == "OPPORTUNITY_COUNT_SQL" else QuestionRoute.LEAD_LIST_SQL
                if decision.params is None:
                    decision.params = {}
                decision.params["name"] = spec.get("customer")
                decision.params["statuses"] = spec.get("statuses")
                decision.params["status_canonicals"] = spec.get("status_canonicals")
                decision.params["is_inherited_context"] = True
                return None
            rs = spec.get("range_start")
            re_ = spec.get("range_end")
            customer = str(spec.get("customer") or "").strip()
            cust_id = spec.get("customer_id") or _session_customer_id(ctx)
            cust_type = spec.get("customer_type") or _session_customer_type(ctx)
            service = self._incident_sql()
            from app.services.incident_sql import format_latest_answer, format_customer_answer

            if customer:
                rows, meta = service.list_by_customer(customer, 10, customer_id=cust_id, customer_type=cust_type, start_date=rs, end_date=re_)
                answer = format_customer_answer(customer, rows)
            else:
                rows, meta = service.latest_incidents(10, start_date=rs, end_date=re_)
                answer = format_latest_answer(rows)
            if rs and re_:
                answer += f"\nبازه مؤثر: {str(rs)[:10]} تا {str(re_)[:10]}"
            if "منبع: SQL Server" not in answer:
                answer += "\nمنبع: SQL Server / incident"
            table = {"columns": list(rows[0].keys()) if rows else [], "rows": rows}
            meta = {**(meta or {}), "route": "INCIDENT_DATE_LIST_SQL",
                    "retrieval_range": {"start": rs, "end": re_},
                    "context_customer": customer or None,
                    "context_customer_id": cust_id or None,
                    "context_customer_type": cust_type if cust_type is not None else None,
                    "continued_from_count": True}
            self._sessions.append(session_id, "نمایش بده", answer)
            result = ChatResult(answer=answer, kind="incident_sql", sources=[],
                                table=table, meta=meta, session_id=session_id)
            self._commit_conversation_context(session_id, result, int(turn_version))
            return result
        except Exception:
            return None

    def _answer_company_list(self, question: str, decision, session_id: str, request_id: str, effective_range=None) -> ChatResult:
        """Deterministic distinct-company list in a period (Bug 3, no LLM)."""
        from app.services.incident_sql import format_company_list_answer

        rid = request_id or ""
        start_date = effective_range.start_iso if effective_range else None
        end_date = effective_range.end_iso if effective_range else None
        try:
            service = self._incident_sql()
            rows, meta = service.list_distinct_customers_in_range(start_date, end_date)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[COMPANY_LIST] failed request_id=%s %s", rid or "-", exc)
            return ChatResult(
                answer="دریافت فهرست شرکت‌ها از SQL Server در حال حاضر ممکن نشد. لطفاً دوباره تلاش کنید.",
                kind="company_list_unavailable", sources=[],
                meta={"source_type": "company_list", "request_id": rid, "query_executed": False},
                session_id=session_id,
            )
        start = start_date or ""
        end = end_date or ""
        answer = format_company_list_answer(rows, start, end)
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer, kind="incident_sql", sources=[],
            table={"columns": list(rows[0].keys()) if rows else [], "rows": rows},
            meta={**meta, "route": "COMPANY_LIST_SQL"},
            session_id=session_id,
        )

    def _answer_latest_thread(self, question: str, decision, session_id: str, request_id: str) -> ChatResult:
        """Latest ticket of an entity + its reply thread in one answer (Bug 4)."""
        from app.services import incident_sql as _inc
        from app.services.ticket_thread import TicketThreadService, format_ticket_thread

        rid = request_id or ""
        kind = str((decision.params or {}).get("kind") or "candidate").strip()
        name = str((decision.params or {}).get("name") or "").strip()
        if not name:
            return self._maybe_answer_sql_agent(question, None, session_id, request_id=rid)
        try:
            service = self._incident_sql()
            owners, customers = service.distinct_entity_lists()
            field_key = "customer" if kind == "customer" else "owner"
            field_key, resolved_name, resolution = _inc._resolve_with_lists(
                "customer" if kind == "customer" else ("owner" if kind == "owner" else None),
                name, owners, customers,
            )
            row, _meta = service.latest_incident_by_entity(field_key, resolved_name or name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[LATEST_THREAD] failed request_id=%s %s", rid or "-", exc)
            return ChatResult(
                answer="دریافت آخرین تیکت و پاسخ‌های آن در حال حاضر ممکن نشد. لطفاً دوباره تلاش کنید.",
                kind="latest_thread_unavailable", sources=[],
                meta={"source_type": "latest_thread", "request_id": rid, "query_executed": False},
                session_id=session_id,
            )
        if not row:
            label = "مالک" if field_key == "owner" else "مشتری"
            answer = f"{label}ی با نام «{name}» پیدا نشد.\nمنبع: SQL Server / incident"
            self._sessions.append(session_id, "user", question)
            self._sessions.append(session_id, "assistant", answer)
            return ChatResult(
                answer=answer, kind="latest_thread", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "latest_thread", "request_id": rid, "query_executed": True, "found": False},
                session_id=session_id,
            )
        ticket_number = row.get("ticket")
        try:
            thread_service = TicketThreadService(self._settings)
            thread_result = thread_service.build(str(ticket_number)) if ticket_number else None
        except Exception as exc:  # noqa: BLE001
            logger.warning("[LATEST_THREAD] thread build failed %s", exc)
            thread_result = None
        if thread_result:
            answer = format_ticket_thread(thread_result) + _resolution_note(resolution)
        else:
            answer = _inc.format_single_latest_answer(row) + _resolution_note(resolution)
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer, kind="latest_thread", sources=[],
            table={"columns": list(row.keys()) if row else [], "rows": [row] if row else []},
            meta={"source_type": "latest_thread", "request_id": rid, "query_executed": True, "found": True},
            session_id=session_id,
        )

    @staticmethod
    def _sql_required_result(session_id: str, request_id: str) -> ChatResult:
        return ChatResult(
            answer="این سؤال به آمار کل پایگاه‌داده نیاز دارد، اما پرس‌وجوی SQL واقعی در دسترس نیست یا با اعتبارسنجی ایمن اجرا نشد؛ بنابراین از نمونه‌های RAG پاسخ داده نشد.",
            kind="sql_global_unavailable",
            sources=[],
            meta={"source_type": "sql_global", "request_id": request_id, "query_executed": False},
            session_id=session_id,
        )

    def _combine_hybrid_evidence(self, question, payload, history, session_id, max_tokens, provider_mode, model_override, request_id, effective_range=None):
        """Add retrieved narrative evidence only after the SQL fact is real."""
        rag_start, rag_end = self._rag_dates(effective_range) if effective_range else (None, None)
        sql_sources = self._retrieve_sql(question, rag_start, rag_end, top_k=self._settings.rag_sql_top_k, request_id=request_id)
        if not sql_sources:
            payload["kind"] = "hybrid"
            payload["meta"] = {**(payload.get("meta") or {}), "route": "HYBRID", "rag_evidence_count": 0}
            return payload
        provider = self._router.get_selected_provider(
            provider_mode, TaskCategory.DEFAULT, model_override=model_override, question=question, file_count=0,
        )
        table = payload.get("table") or {"columns": [], "rows": []}
        evidence = "\n\n---\n\n".join(s["text"] for s in sql_sources[:3])
        prompt = (
            f"SQL results (authoritative database-wide facts): {table}\n\n"
            f"Retrieved narrative evidence (not the complete database):\n{evidence}\n\n"
            f"Question: {question}"
        )
        try:
            with provider_call("hybrid-narrative"):
                response = provider.chat(
                    history + [{"role": "user", "content": prompt}],
                    system="به فارسی پاسخ بده. رتبه‌بندی و تعدادها فقط از SQL results هستند. شواهد بازیابی‌شده فقط برای توضیح مشکلات‌اند و هرگز کل دیتابیس نیستند.",
                    max_tokens=max_tokens,
                )
            if (response.content or "").strip():
                valid_tickets = {str(s.get("record_id") or "") for s in sql_sources}
                payload["answer"] = _validated_ticket_answer(response.content.strip(), valid_tickets)
                payload["usage"] = response.usage
        except (ProviderBusy, ProviderWaitTimeout):
            # Capacity rejection is never degraded into a partial answer.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("[HYBRID] narrative synthesis skipped request_id=%s %s", request_id or "-", exc)
        payload["kind"] = "hybrid"
        payload["sources"] = sql_sources
        payload["retrieved_count"] = len(sql_sources)
        payload["meta"] = {**(payload.get("meta") or {}), "route": "HYBRID", "rag_evidence_count": len(sql_sources)}
        return payload

    @staticmethod
    def _collect_provider_buffer(provider, messages, system, max_tokens,
                                 cancel_event, request_id,
                                 max_chars: int, timeout_seconds: float | None,
                                 lease=None, pump_exited=None):
        """Collect one provider stream into a bounded raw buffer (no emission).

        Ownership: the caller acquires a provider lease and transfers it
        here; the pump thread releases it in its own finally block, after
        provider work and provider cleanup are done. If the pump thread
        never starts, the caller (setup path) keeps release duty. The
        collector returning is NOT proof the pump exited; ``pump_exited``
        (when given) is set by the pump itself.

        Deadline: an absolute monotonic deadline computed here, checked on
        EVERY loop iteration, with queue waits capped at the remaining time
        — continuous chunks cannot starve it. The clock starts at provider
        acquisition (before production work); gate waiting has its own
        separate cap and never consumes this deadline. ``timeout_seconds``
        may be None to disable the deadline: this is used ONLY for local
        Ollama when the explicit dev-only ``ollama_dev_unlimited_wait``
        setting is enabled (default off); None removes just the deadline —
        queue polling stays bounded (1s slices) so cancellation and pump
        status are still observed. Never pass None for cloud providers.

        Memory (UTF-8 bytes for text, never RSS): per-chunk raw cap,
        running queued-payload total, and the collected-chars cap; over-cap
        is explicit overflow, never truncation. Transport/parser buffering
        outside the application (httpx line framing, proxies) is not
        covered by these caps.

        Cancellation: a linked internal event is handed to the provider
        instead of the caller's event, and is set on caller-cancel AND on
        timeout/overflow decisions, so a cooperative provider aborts
        promptly in all three cases. The caller's event is never set here.

        Returns ``(outcome, text, usage, token_count)`` with outcome in
        ``{"completed", "cancelled", "timeout", "overflow"}``. ``text`` is
        RAW and populated only for ``"completed"``.
        """
        import queue as _queue
        import threading as _threading
        import time as _time

        settings = get_settings()
        chunk_cap = max(1, int(getattr(settings, "read_chunk_max_bytes", 16384) or 16384))
        queued_cap = max(1, int(getattr(settings, "queued_payload_max_bytes", 262144) or 262144))

        _END = object()
        pending: _queue.Queue = _queue.Queue(maxsize=64)
        stop = {"on": False}
        started = {"on": False}
        internal_cancel = _threading.Event()
        queued_bytes = {"n": 0}
        queued_lock = _threading.Lock()
        # Ownership handoff coordination: the pump's stop-check + claim and
        # the setup path's stop-set + conditional release below are mutually
        # exclusive under this lock, so exactly one side owns the lease.
        # (`stop` itself stays a monotonic flag readable without the lock.)
        handoff_lock = _threading.Lock()
        claimed = {"on": False}

        def _pump():
            owned = False
            try:
                _hook = _test_pump_hook
                if _hook is not None:
                    try:
                        _hook(request_id)
                    except Exception:  # noqa: BLE001 - a test seam must never break the pump
                        logger.warning("[STREAM] pump hook failed request_id=%s", request_id or "-")
                started["on"] = True
                with handoff_lock:
                    if stop["on"]:
                        # Consumer already gave up (e.g. thread start was too
                        # slow) and setup reclaimed: never begin provider work
                        # without accounting, and never claim a reclaimed lease.
                        return
                    if lease is not None and not getattr(lease, "released", True):
                        owned = True
                        claimed["on"] = True
                        try:
                            # P3-L1 explicit ownership: the pump is the designated
                            # owner after handoff (collector acquired, pump
                            # releases exactly once in its finally).
                            lease.transfer_to()
                        except Exception:  # noqa: BLE001 - observability only
                            pass
                if internal_cancel.is_set():
                    # Collector already gave up (cancel/timeout/overflow)
                    # before provider work began: never start a new provider
                    # operation now. The pump still owns release duty below,
                    # so the unit is freed exactly once at real pump exit.
                    return
                for chunk in provider.stream_chat(
                    messages, system=system, max_tokens=max_tokens,
                    cancel_event=internal_cancel, request_id=request_id,
                ):
                    if stop["on"] or internal_cancel.is_set():
                        return
                    text = getattr(chunk, "content", "") or ""
                    raw_len = len(text.encode("utf-8")) if text else 0
                    if raw_len > chunk_cap:
                        try:
                            pending.put(("overflow-chunk", None), timeout=2.0)
                        except _queue.Full:
                            pass
                        return
                    with queued_lock:
                        queued_bytes["n"] += raw_len
                        over = queued_bytes["n"] > queued_cap
                    if over:
                        try:
                            pending.put(("overflow-queue", None), timeout=2.0)
                        except _queue.Full:
                            pass
                        return
                    try:
                        pending.put(("chunk", chunk), timeout=2.0)
                    except _queue.Full:
                        return  # consumer gone; abandon (daemon, never force-killed)
                try:
                    pending.put(_END, timeout=5.0)
                except _queue.Full:
                    pass
            except Exception as exc:  # noqa: BLE001 - re-raised on the consumer side
                try:
                    pending.put(exc, timeout=5.0)
                except _queue.Full:
                    pass
            finally:
                if pump_exited is not None:
                    pump_exited.set()
                if owned and lease is not None:
                    lease.release()

        try:
            worker = _threading.Thread(
                target=_pump, name=f"provider-collect-{request_id or '-'}", daemon=True)
            worker.start()
        except Exception:
            # The pump thread never started (Thread() or start() raised):
            # no handoff happened, so the setup path keeps release duty.
            # Without this the acquired unit leaks (active +1 forever).
            # Coordinated with the pump's claim under handoff_lock (a pump
            # that never ran cannot have claimed).
            with handoff_lock:
                stop["on"] = True
                if not claimed["on"] and lease is not None and not getattr(lease, "released", True):
                    lease.release()
            raise
        if not started["on"]:
            # The pump thread never ran: setup keeps release duty and the
            # failure surfaces (never silently relabeled as cancelled).
            pump_started = False
            for _ in range(100):
                if started["on"]:
                    pump_started = True
                    break
                _time.sleep(0.01)
            if not pump_started:
                # Coordinated reclaim (contract b): only when the pump has
                # not claimed. A late pump is barred via `stop` (checked
                # under the same lock before claiming), so it neither starts
                # provider work nor double-releases. Poll expiry alone,
                # without this lock, would not authorize the release.
                with handoff_lock:
                    stop["on"] = True
                    if not claimed["on"] and lease is not None and not getattr(lease, "released", True):
                        lease.release()
                raise RuntimeError("provider collection thread failed to start")
        parts: list[str] = []
        total = 0
        usage = None
        tokens = 0
        outcome = "completed"
        collect_started = _time.monotonic()
        first_output_at: float | None = None
        deadline = None if timeout_seconds is None else _time.monotonic() + max(1.0, float(timeout_seconds))
        cancel_logged = False
        while True:
            if cancel_event is not None and cancel_event.is_set():
                internal_cancel.set()
                outcome = "cancelled"
                if not cancel_logged:
                    cancel_logged = True
                    logger.info(
                        "[STREAM] cancel_requested request_id=%s stage=collect outcome=cancel_requested elapsed_ms=%d",
                        request_id or "-",
                        int((_time.monotonic() - collect_started) * 1000),
                    )
                break
            if deadline is not None:
                remaining = deadline - _time.monotonic()
                if remaining <= 0:
                    internal_cancel.set()
                    outcome = "timeout"
                    break
                wait = min(1.0, remaining)
            else:
                # Dev-unlimited (local Ollama only): no deadline, but polling
                # stays bounded so cancellation is still observed promptly.
                # Never an unbounded queue.get/join here.
                wait = 1.0
            try:
                item = pending.get(timeout=wait)
            except _queue.Empty:
                continue
            if item is _END:
                break
            if isinstance(item, Exception):
                from app.providers.ollama import LineTooLongError as _LineTooLong

                if isinstance(item, _LineTooLong):
                    # Output-limit exceedance from bounded line framing:
                    # explicit overflow, never truncation or partial success.
                    stop["on"] = True
                    internal_cancel.set()
                    outcome = "overflow"
                    break
                stop["on"] = True
                raise item
            kind, chunk = item
            if kind != "chunk":
                stop["on"] = True
                internal_cancel.set()
                outcome = "overflow"
                break
            text = getattr(chunk, "content", "") or ""
            with queued_lock:
                queued_bytes["n"] = max(0, queued_bytes["n"] - len(text.encode("utf-8")))
            if text:
                if first_output_at is None:
                    first_output_at = _time.monotonic()
                    # Timing/count only: raw provider text never logged here.
                    logger.info(
                        "[STREAM] provider_first_output request_id=%s elapsed_ms=%d",
                        request_id or "-",
                        int((first_output_at - collect_started) * 1000),
                    )
                tokens += 1
                parts.append(text)
                total += len(text)
                if total > max(1, int(max_chars)):
                    stop["on"] = True
                    internal_cancel.set()
                    outcome = "overflow"
                    break
            item_usage = getattr(chunk, "usage", None)
            if isinstance(item_usage, dict) and (
                    item_usage.get("output_tokens") or item_usage.get("eval_count")):
                usage = item_usage
        stop["on"] = True
        # Bounded, measurable worker shutdown WITHOUT any thread join here
        # (the collector never blocks on the pump; T9 guards this): the
        # lease stays with the pump until its finally block runs (after
        # real worker exit) -- it is never released here for a passing
        # test. Exit is observed via the pump-owned ``pump_exited`` event
        # and the lease's ``released`` flag only. Cross-thread close of the
        # httpx response is deliberately NOT attempted (not guaranteed
        # thread-safe on the pinned httpx 0.28.1 sync transport -- a
        # blocked provider read stays bounded by the configured
        # read/connect timeouts, reported in D).
        elapsed_ms = int((_time.monotonic() - collect_started) * 1000)
        exited = bool(pump_exited is not None and pump_exited.is_set())
        if exited:
            logger.info(
                "[STREAM] worker_exited request_id=%s outcome=%s elapsed_ms=%d",
                request_id or "-", outcome, elapsed_ms,
            )
        else:
            logger.warning(
                "[STREAM] worker_pending request_id=%s outcome=%s elapsed_ms=%d "
                "lease_held_by_worker=%s",
                request_id or "-", outcome, elapsed_ms,
                str(worker.is_alive()).lower(),
            )
        if lease is not None and getattr(lease, "released", False):
            logger.info(
                "[STREAM] lease_released request_id=%s outcome=%s elapsed_ms=%d",
                request_id or "-", outcome, elapsed_ms,
            )
        return outcome, ("".join(parts) if outcome == "completed" else ""), usage, tokens

    def stream_ask(
        self,
        question: str,
        file_ids: list[str] | None = None,
        all_files: bool = False,
        max_tokens: int | None = None,
        session_id: str | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        cancel_event=None,
        request_id: str = "",
        date_filter: str | None = None,
        history: list[dict[str, str]] | None = None,
        principal=None,
        time_filter=None,
        connection_profile=None,
        owner_turn_plan=None,
        candidate_id=None,
    ) -> Iterator[dict]:
        """Stream a response token-by-token without buffering it in the API.

        Model selection is authoritative and fast (no Ollama discovery on the
        hot path). For selected text files, retrieval runs before generation,
        then its context is placed in the prompt; chunks begin flowing to the
        caller as soon as Ollama yields them. Completion timing/statistics are
        computed from the real backend data and logged per request.
        """
        rid = request_id or ""
        request_started = time.perf_counter()
        from app.services.session_ids import resolve_service_session_id as _resolve_sid

        session_id = _resolve_sid(session_id)
        if provider_mode == 'gemini' and getattr(principal,'sql_grant',None) is None:
            result=self._free_cloud_answer(question,session_id,rid,principal,model_override,cancel_event,
                                           file_ids,all_files)
            yield {'type':'meta','provider':result.provider,'model':result.model,'kind':result.kind,
                   'sources':[],'table':None,'session_id':session_id,'meta':result.meta}
            yield {'type':'chunk','content':result.answer}
            yield {'type':'done','usage':result.usage,'cancelled':False,'status':'done','generation':None}
            return
        # A pre-cancelled stream commits nothing: emit done(cancelled) with
        # zero state mutation.
        if cancel_event is not None and cancel_event.is_set():
            yield {"type": "meta", "provider": "", "model": "", "kind": "clarification",
                   "sources": [], "session_id": session_id,
                   "meta": {"query_executed": False, "reason": "cancelled_before_start"}}
            yield {"type": "done", "usage": None, "cancelled": True,
                   "generation": None}
            return
        turn_version = self._sessions.begin_turn(session_id)
        selected_ids = list(dict.fromkeys(file_ids or []))
        if all_files:
            selected_ids = [record.id for record in self._repo.list()]
        # Server-side SessionStore is authoritative; client-provided history is ignored to prevent spoofing:
        history = self._message_budget(session_id)
        if getattr(principal, "sql_grant", None) is not None:
            # Only public model text is emitted while generating. SQL and
            # interpretation stay buffered until validation/finalization.
            from queue import Queue,Empty,Full
            from threading import Event,Thread
            channel=Queue(maxsize=32);finished=Event();outcome={};streamed=False
            stop_event=cancel_event if cancel_event is not None else Event()
            def emit(text):
                from app.services.gates import ProviderCancelled
                while not stop_event.is_set():
                    try:channel.put(text,timeout=.1);return
                    except Full:continue
                raise ProviderCancelled()
            def run_owner():
                try:
                    if getattr(principal, 'auth_source', '') == 'local_owner_session':
                        from app.sql_agent.trace import register_owner_request, set_owner_interactive
                        register_owner_request(rid)
                        set_owner_interactive(True)
                    outcome['result']=self._personal_sql_answer(question,session_id,rid,principal,history,
                        provider_mode,model_override,stop_event,date_filter,time_filter,max_tokens=max_tokens,
                        turn_version=turn_version,connection_profile=connection_profile,owner_turn_plan=owner_turn_plan,emit_chunk=emit,candidate_id=candidate_id)
                except Exception as exc:outcome['error']=exc
                finally:finished.set()
            worker=Thread(target=run_owner,name='owner-response-'+rid,daemon=True);worker.start()
            try:
                while not finished.is_set() or not channel.empty():
                    if stop_event.is_set():break
                    try:text=channel.get(timeout=.05)
                    except Empty:continue
                    streamed=True
                    yield {'type':'chunk','content':text}
                if stop_event.is_set():result=self._cancelled_result(session_id,rid)
                elif 'error' in outcome:raise outcome['error']
                else:result=outcome['result']
                yield {"type": "meta", "provider": result.provider, "model": result.model,
                       "kind": result.kind, "sources": result.sources, "session_id": session_id,
                       "table": result.table, "meta": result.meta}
                if result.answer and not streamed:
                    yield {"type": "chunk", "content": result.answer}
                yield {"type": "done", "usage": result.usage,
                       "cancelled": stop_event.is_set(), "generation": None,
                       "status": (result.meta or {}).get('status')}
            finally:
                if not finished.is_set():stop_event.set()
                worker.join(timeout=.2)
            return
        _pending_result = self._maybe_continue_pending(
            question, session_id, turn_version, request_id or "")
        if _pending_result is not None and _pending_result != "release":
            yield {"type": "meta", "provider": "", "model": "",
                   "kind": _pending_result.kind, "sources": _pending_result.sources or [],
                   "session_id": session_id, "table": _pending_result.table,
                   "meta": _pending_result.meta}
            if _pending_result.answer:
                yield {"type": "chunk", "content": _pending_result.answer}
            yield {"type": "done", "usage": _pending_result.usage, "cancelled": False,
                   "generation": None}
            return
        budget = self._max_tokens_for_question(question, max_tokens)
        effective_range = self._resolve_range(question, date_filter, session_id, turn_version, time_filter=time_filter)
        start_date, end_date = self._rag_dates(effective_range)
        logger.info("[STREAM] time filter resolved start=%s end_exclusive=%s label=%s", effective_range.start_iso or "-", effective_range.end_iso or "-", effective_range.label or "-")
        if effective_range.needs_clarification:
            yield {"type": "meta", "provider": "", "model": "", "kind": "clarification", "sources": [], "session_id": session_id}
            yield {"type": "chunk", "content": "بازه را مشخص کنید"}
            yield {"type": "done", "usage": None, "cancelled": False, "generation": None}
            return
        sources: list[dict] = []
        kind = "general"
        prompt = question
        from app.services.question_router import QuestionRoute, get_question_router

        simple_chat = _is_simple_chat(question)
        route = None
        if simple_chat:
            intent = "simple_chat"
        else:
            # Classify exactly once: the same decision drives both dispatch and
            # the retrieval gate below (Bug B). History reaches the router so a
            # follow-up phrase is recognised as a continuation, not a new ask.
            _ctx_active = self._sessions.get_conversation_context(session_id) or {}
            _active_dom = _ctx_active.get("active_domain")

            is_task_intent = (
                any(w in question for w in ("تسک", "تسک‌ها", "تسکها", "وظیفه", "وظایف", "فعالیت", "فعالیت‌ها", "task", "tasks"))
                or (_active_dom == "task" and not any(w in question for w in ("تیکت", "اینسیدنت", "فرصت", "سرنخ")))
            )

            # Task / Activity domain handling (Directive: Dedicated vertical slice)
            if is_task_intent:
                _task_res = self._answer_task(
                    question=question,
                    session_id=session_id,
                    request_id=rid,
                    turn_version=turn_version,
                    provider_mode=provider_mode,
                    model_override=model_override,
                    principal=principal,
                    effective_range=effective_range,
                    time_filter=time_filter,
                )
                if _task_res is not None:
                    yield {
                        "type": "meta",
                        "provider": _task_res.provider or "",
                        "model": _task_res.model or "",
                        "kind": _task_res.kind,
                        "sources": _task_res.sources or [],
                        "session_id": session_id,
                        "table": _task_res.table,
                        "meta": _task_res.meta,
                    }
                    if _task_res.answer:
                        yield {"type": "chunk", "content": _task_res.answer}
                    yield {
                        "type": "done",
                        "usage": _task_res.usage,
                        "cancelled": False,
                        "generation": None,
                    }
                    return

            route = get_question_router().classify(question, history=history).route

            if route is QuestionRoute.COMPANY_360:
                _compat_rebuilt = compatible_scope_rebuild(
                    self._sessions.get_template(session_id), question)
                if _compat_rebuilt:
                    question = _compat_rebuilt
                    route = get_question_router().classify(question, history=history).route
                    effective_range = self._resolve_range(question, date_filter, session_id, turn_version, time_filter=time_filter)
                    start_date, end_date = self._rag_dates(effective_range)
                    logger.info("[STREAM] compatible rebuilt_len=%d route=%s", len(question), route.value)
            if (
                route in (QuestionRoute.SQL_AGENT, QuestionRoute.CLARIFY)
                and get_question_router().is_slot_fragment(question)
            ):
                rebuilt = fill_slots(self._sessions.get_template(session_id), question)
                if rebuilt:
                    question = rebuilt
                    route = get_question_router().classify(question, history=history).route
                    effective_range = self._resolve_range(question, date_filter, session_id, turn_version, time_filter=time_filter)
                    start_date, end_date = self._rag_dates(effective_range)
                    logger.info("[STREAM] slot-fill rebuilt_len=%d route=%s", len(question), route.value)
                else:
                    yield {"type": "meta", "provider": "", "model": "", "kind": "clarification", "sources": [], "session_id": session_id, "meta": {"query_executed": False, "reason": "orphan_slot_fragment"}}
                    yield {"type": "chunk", "content": "لطفاً سؤال را کامل‌تر مطرح کنید."}
                    yield {"type": "done", "usage": None, "cancelled": False, "generation": None}
                    return

            decision = get_question_router().classify(question, history=history)

            _ctx = self._sessions.get_conversation_context(session_id) or {}
            _apply_context_scope_inheritance(question, decision, _ctx)

            route = decision.route

            # Table-aware ellipsis: an opportunity/lead follow-up keeps the
            # previous company; a missing template leaves the direct answer.
            # Phase 3 parity with ask(): the CURRENT turn's explicit filters
            # are validated BEFORE any inherited context, and an explicit
            # global scope never inherits a customer.
            if route in (
                QuestionRoute.OPPORTUNITY_COUNT_SQL, QuestionRoute.OPPORTUNITY_LIST_SQL,
                QuestionRoute.LEAD_COUNT_SQL, QuestionRoute.LEAD_LIST_SQL,
            ):
                _orig_decision = decision
                _orig_params = _orig_decision.params or {}
                if not _orig_params.get("unknown_status") and _orig_params.get("kind") != "domain_compound_ordinal":
                    _pre = _coverage_guard(
                        question=question, route=_orig_decision.route.value,
                        name_param=_orig_params.get("name"),
                        statuses=_orig_params.get("statuses"),
                        status_canonicals=_orig_params.get("status_canonicals"),
                        effective_range=effective_range, session_id=session_id,
                        is_inherited_context=_orig_params.get("is_inherited_context", False)
                    )
                    if _pre is not None:
                        yield {"type": "meta", "provider": "", "model": "", "kind": "clarification", "sources": [], "session_id": session_id, "meta": _pre.meta}
                        if _pre.answer:
                            yield {"type": "chunk", "content": _pre.answer}
                        yield {"type": "done", "usage": None, "cancelled": False, "generation": None}
                        return
                if _has_global_scope(question):
                    logger.info("[STREAM] table slot-fill skipped (explicit global scope)")
                else:
                    rebuilt = fill_slots(self._sessions.get_template(session_id), question)
                    if rebuilt:
                        question = rebuilt
                        decision = get_question_router().classify(question, history=history)
                        route = decision.route
                        effective_range = self._resolve_range(question, date_filter, session_id, turn_version)
                        start_date, end_date = self._rag_dates(effective_range)
                        logger.info("[STREAM] table slot-fill rebuilt_len=%d route=%s", len(question), route.value)
            # Snapshot for the result-kind guard (same contract as ask()).
            _stream_template_snapshot = self._sessions.get_template(session_id)
            if route not in (QuestionRoute.GENERAL, QuestionRoute.CLARIFY) and route not in (
                QuestionRoute.OPPORTUNITY_COUNT_SQL, QuestionRoute.OPPORTUNITY_LIST_SQL,
                QuestionRoute.LEAD_COUNT_SQL, QuestionRoute.LEAD_LIST_SQL,
                QuestionRoute.INCIDENT_FOLLOWUP_SQL, QuestionRoute.INCIDENT_N_LATEST_SQL,
                QuestionRoute.CUSTOMER_COMPARE_SQL,
            ):
                self._sessions.set_template_guarded(
                    session_id, {"route": route.value, "raw_question": question}, turn_version)
            intent = route.value
            if _is_count_to_list_fragment(question):
                _cont = self._continue_count_to_list(session_id, turn_version, rid, decision)
                if _cont is not None:
                    yield {"type": "meta", "provider": "", "model": "",
                           "kind": _cont.kind, "sources": _cont.sources or [],
                           "session_id": session_id, "table": _cont.table,
                           "meta": _cont.meta}
                    if _cont.answer:
                        yield {"type": "chunk", "content": _cont.answer}
                    yield {"type": "done", "usage": _cont.usage, "cancelled": False,
                           "generation": None}
                    return
                # If there is no continuable count/context in session, clarify without retrieval or SQL Agent
                yield {"type": "meta", "provider": "", "model": "", "kind": "clarification", "sources": [], "session_id": session_id, "meta": {"query_executed": False, "reason": "empty_context_list_ask"}}
                yield {"type": "chunk", "content": "فهرست چه موردی را می‌خواهید؟ لطفاً موضوع یا نام مشتری را مشخص کنید؛ مثلاً «تیکت‌های شرکت ساتین» یا «فرصت‌های باز»."}
                yield {"type": "done", "usage": None, "cancelled": False, "generation": None}
                return

            # Check for domain-sticky status refinement (e.g. «فقط بازها» after opportunity/lead turns)
            _ctx_active = self._sessions.get_conversation_context(session_id) or {}
            _active_dom = _ctx_active.get("active_domain")
            if _active_dom in ("opportunity", "lead") and route is QuestionRoute.CLARIFY and any(w in question for w in ("فقط", "لیست", "نمایش", "نشان", "همه", "تعداد", "چند")):
                from app.services import crm_vocabulary
                if _active_dom == "opportunity":
                    _res_statuses = crm_vocabulary.resolve_statuses(
                        question,
                        crm_vocabulary.OPPORTUNITY_STATUS_ALIASES.items(),
                        crm_vocabulary.OPPORTUNITY_PRECEDENCE,
                    )
                    if _res_statuses:
                        _opp_plan = crm_vocabulary.build_opportunity_status_plan(_res_statuses)
                        if _opp_plan.status_codes:
                            _cust = _session_customer_name(_ctx_active)
                            _cust_id = _session_customer_id(_ctx_active)
                            _cust_type = _session_customer_type(_ctx_active)
                            decision = self._SimpleDecision({
                                "name": _cust,
                                "customer_id": _cust_id,
                                "customer_type": _cust_type,
                                "statuses": list(_opp_plan.status_codes),
                                "status_canonicals": list(_opp_plan.canonical_statuses),
                                "is_inherited_context": bool(_cust),
                                "required_customer_scope": bool(_cust),
                            })
                            decision.route = QuestionRoute.OPPORTUNITY_LIST_SQL
                            route = QuestionRoute.OPPORTUNITY_LIST_SQL
                elif _active_dom == "lead":
                    _res_statuses = crm_vocabulary.resolve_statuses(
                        question,
                        crm_vocabulary.LEAD_STATUS_ALIASES.items(),
                        crm_vocabulary.LEAD_PRECEDENCE,
                    )
                    if _res_statuses:
                        _lead_plan = crm_vocabulary.build_lead_status_plan(_res_statuses)
                        if _lead_plan.status_codes:
                            _cust = _session_customer_name(_ctx_active)
                            decision = self._SimpleDecision({
                                "name": _cust,
                                "statuses": list(_lead_plan.status_codes),
                                "status_canonicals": list(_lead_plan.canonical_statuses),
                                "is_inherited_context": bool(_cust),
                                "required_customer_scope": bool(_cust),
                            })
                            decision.route = QuestionRoute.LEAD_LIST_SQL
                            route = QuestionRoute.LEAD_LIST_SQL

            if route is QuestionRoute.CLARIFY:
                yield {"type": "meta", "provider": "", "model": "", "kind": "clarification", "sources": [], "session_id": session_id, "meta": {"query_executed": False, "reason": "unrecognized_input"}}
                yield {"type": "chunk", "content": "متوجه منظورتان نشدم. لطفاً سؤال را واضح‌تر و کامل‌تر مطرح کنید."}
                yield {"type": "done", "usage": None, "cancelled": False, "generation": None}
                return
            if route is QuestionRoute.GENERAL:
                _is_explain = any(w in question for w in ("توضیح بده", "توضیحش بده", "بیشتر بگو", "شرح بده", "خلاصش کن", "خلاصه کن"))
                if _is_explain:
                    _fp_dec = self._SimpleDecision({"intent": "summary", "scope": "bare", "ordinal": None})
                    _fp_res = self._answer_incident_followup(question, _fp_dec, session_id, rid, turn_version)
                    if _fp_res is not None and _fp_res.kind != "clarification":
                        yield {"type": "meta", "provider": "", "model": "", "kind": _fp_res.kind, "sources": _fp_res.sources or [], "session_id": session_id, "table": _fp_res.table, "meta": _fp_res.meta}
                        if _fp_res.answer:
                            yield {"type": "chunk", "content": _fp_res.answer}
                        yield {"type": "done", "usage": _fp_res.usage, "cancelled": False, "generation": None}
                        return
                if _is_capability_question(question, decision):
                    ans = _format_capabilities_answer()
                    self._sessions.append(session_id, "user", question)
                    self._sessions.append(session_id, "assistant", ans)
                    yield {
                        "type": "meta",
                        "provider": "system",
                        "model": "catalog",
                        "kind": "general",
                        "sources": [],
                        "session_id": session_id,
                        "table": None,
                        "meta": {
                            "source_type": "capability",
                            "query_executed": False,
                            "category": "capabilities",
                            "request_id": rid,
                        },
                    }
                    yield {"type": "chunk", "content": ans}
                    yield {"type": "done", "usage": None, "cancelled": False, "generation": None}
                    return

                ans = "من یک دستیار تخصصی CRM هستم. این سوال در دامنه اطلاعات من قرار ندارد."
                self._sessions.append(session_id, "user", question)
                self._sessions.append(session_id, "assistant", ans)
                yield {
                    "type": "meta",
                    "provider": "system",
                    "model": "rule-based",
                    "kind": "general",
                    "sources": [],
                    "session_id": session_id,
                    "table": None,
                    "meta": {
                        "source_type": "general",
                        "query_executed": False,
                        "request_id": rid,
                    },
                }
                yield {"type": "chunk", "content": ans}
                yield {"type": "done", "usage": None, "cancelled": False, "generation": None}
                return

        logger.info(
            "[STREAM] intent_detection_completed request_id=%s elapsed_ms=%d intent=%s",
            rid or "-", int((time.perf_counter() - request_started) * 1000),
            intent,
        )

        if not simple_chat:
            # Bracket the SQL-generation stage (LLM call for Text-to-SQL, the
            # formerly blind multi-minute window) with the same log style as
            # the other [STREAM] stages.
            sql_gen_started = time.perf_counter()
            logger.info(
                "[STREAM] sql_gen_started request_id=%s route=%s history_turns=%d",
                rid or "-", route.value, len(history),
            )
            if self._cancel_requested(cancel_event):
                logger.info("[STREAM] cancel_requested request_id=%s stage=sql_gen outcome=cancelled", rid or "-")
                yield {"type": "done", "usage": None, "cancelled": True, "generation": None}
                return
            if route is QuestionRoute.SQL_AGENT:
                snapshot, guard_result = self._sql_agent_sources(session_id, rid)
                if guard_result is None:
                    guard_result = self._guard_sql_agent_dispatch(question, session_id, rid, snapshot=snapshot)
                if guard_result is not None:
                    direct_result = guard_result
                else:
                    direct_result = self._maybe_answer_sql_agent(
                        question, history, session_id, max_tokens=budget,
                        provider_mode=provider_mode, model_override=model_override,
                        request_id=rid, effective_range=effective_range,
                        cancel_event=cancel_event, snapshot=snapshot,
                    )
            else:
                try:
                    direct_result = self._maybe_answer_incident_sql(
                        question, history, session_id, max_tokens=budget,
                        provider_mode=provider_mode, model_override=model_override,
                        request_id=rid, effective_range=effective_range,
                        turn_version=turn_version,
                        decision=decision,
                    )
                except ProviderBusy as exc:
                    # Capacity rejection keeps its own user text/code (same
                    # envelope as the provider-collect path below), never a
                    # generic stream failure. (ask() maps the raised form to
                    # HTTP 503 at the API boundary instead.)
                    logger.error("[STREAM] provider_busy request_id=%s", rid or "-")
                    yield {"type": "error", "message": exc.message, "code": exc.code,
                           "request_id": rid}
                    return
                except ProviderWaitTimeout as exc:
                    logger.error("[STREAM] provider_wait_timeout request_id=%s", rid or "-")
                    yield {"type": "error", "message": exc.message, "code": exc.code,
                           "request_id": rid}
                    return
            if self._cancel_requested(cancel_event):
                # No RAG/fallback/provider work starts after cancellation, and
                # no second model call follows a cancelled SQL stage.
                logger.info("[STREAM] cancel_requested request_id=%s stage=sql_gen outcome=cancelled", rid or "-")
                yield {"type": "done", "usage": None, "cancelled": True, "generation": None}
                return
            logger.info(
                "[STREAM] sql_gen_completed request_id=%s elapsed_ms=%d route=%s handled=%s",
                rid or "-", int((time.perf_counter() - sql_gen_started) * 1000),
                route.value, "true" if direct_result is not None else "false",
            )
            if direct_result is not None:
                # Record-bound follow-ups answer from a selected record or
                # displayed ordinal: dates inside the question (e.g. copied
                # row evidence) are never range filters, and their empty
                # table payload must never read as an empty result.
                if effective_range.start and route not in (
                        QuestionRoute.INCIDENT_TICKET_SQL,
                        QuestionRoute.INCIDENT_FOLLOWUP_SQL,
                ) and (direct_result.meta or {}).get("source_type") != "sql_agent" and route is not QuestionRoute.SQL_AGENT and not direct_result.answer.endswith(effective_range.display()):
                    direct_result.answer = self._range_result(
                        direct_result.answer,
                        effective_range,
                        empty=self._direct_result_is_empty(direct_result),
                    )
                if _committable_table_result(route, direct_result):
                    self._sessions.set_template_guarded(
                        session_id, {"route": route.value, "raw_question": question}, turn_version)
                _stream_mismatch = _check_result_kind(
                    question, route.value if route else "", direct_result)
                if _stream_mismatch is not None:
                    if _stream_template_snapshot is not None:
                        self._sessions.set_template_guarded(
                            session_id, _stream_template_snapshot, turn_version)
                    else:
                        self._sessions.clear_template_guarded(session_id, turn_version)
                    yield {"type": "meta", "provider": "", "model": "",
                           "kind": "clarification", "sources": [], "session_id": session_id,
                           "table": {"columns": [], "rows": []}, "meta": _stream_mismatch.meta}
                    if _stream_mismatch.answer:
                        yield {"type": "chunk", "content": _stream_mismatch.answer}
                    yield {"type": "done", "usage": None, "cancelled": False,
                           "generation": None}
                    return
                _mutation = self._commit_conversation_context(session_id, direct_result, turn_version)
                self._update_control_state(
                    session_id, question, route.value if route else "", direct_result, turn_version)
                try:
                    direct_result.meta = {**(direct_result.meta or {}),
                                          "session_version": int(turn_version),
                                          "context_mutation": _mutation}
                except Exception:  # noqa: BLE001 - meta stamping is best-effort
                    pass
                yield {"type": "meta", "provider": direct_result.provider, "model": direct_result.model,
                       "kind": direct_result.kind, "sources": direct_result.sources, "session_id": session_id,
                       "table": direct_result.table, "meta": direct_result.meta}
                if direct_result.answer:
                    yield {"type": "chunk", "content": direct_result.answer}
                yield {"type": "done", "usage": direct_result.usage, "cancelled": False,
                       "generation": None}
                return

        if self._cancel_requested(cancel_event):
            logger.info("[STREAM] cancel_requested request_id=%s stage=retrieval outcome=cancelled", rid or "-")
            yield {"type": "done", "usage": None, "cancelled": True, "generation": None}
            return
        if not selected_ids and not simple_chat:
            # The UI sends ordinary text through this SSE endpoint.  Global SQL
            # must be handled here too; otherwise it would incorrectly drop to
            # top-K SQL RAG while the non-stream endpoint is correct.
            # No file selected -> answer from the SQL knowledge base when
            # relevant chunks exist, otherwise a plain general answer.
            sql_sources = self._retrieve_sql(question, start_date, end_date, top_k=self._settings.rag_sql_top_k, request_id=rid)
            if sql_sources:
                context = "\n\n---\n\n".join(f"[SQL {s.get('table')} {s.get('record_id')}]\n{s['text']}" for s in sql_sources)
                prompt = f"منابع پایگاه‌داده SQL:\n{context}\n\nسؤال کاربر:\n{question}"
                sources = sql_sources
                kind = "rag"

        if self._cancel_requested(cancel_event):
            logger.info("[STREAM] cancel_requested request_id=%s stage=retrieval outcome=cancelled", rid or "-")
            yield {"type": "done", "usage": None, "cancelled": True, "generation": None}
            return
        if selected_ids and not simple_chat:
            records = []
            for file_id in selected_ids:
                record = self._repo.get(file_id)
                if not record:
                    # Fixed: the old message read record.filename on a None
                    # record (AttributeError instead of the intended safe
                    # ValueError). The id is client-supplied; filenames of
                    # other records are never interpolated here.
                    raise ValueError(f"فایل «{file_id}» یافت نشد.")
                if not is_ready(record.status):
                    raise ValueError(f"فایل «{record.filename}» آماده نیست (وضعیت: {record.status}).")
                if record.kind != "text":
                    raise ValueError("Streaming محلی فعلاً فقط برای فایل‌های متنی پشتیبانی می‌شود.")
                records.append(record)
            rag_started = time.perf_counter()
            logger.info("[STREAM] rag_started request_id=%s", rid or "-")
            rag = self._rag_pipeline_factory(self._router, provider_mode, model_override=model_override, question=question, file_count=len(records))
            retrieved = rag.retrieve(question, [record.id for record in records])
            logger.info("[STREAM] rag_completed request_id=%s elapsed_ms=%d chunks=%d", rid or "-", int((time.perf_counter() - rag_started) * 1000), len(retrieved))
            if not retrieved:
                raise ValueError(
                    f"برای فایل «{records[0].filename}» هیچ محتوای ایندکس‌شده‌ای یافت نشد. "
                    "وضعیت ایندکس فایل را بررسی یا فایل را دوباره آپلود کنید."
                )
            context = "\n\n---\n\n".join(item["text"] for item in retrieved[:3])
            file_sources = [{"text": mask_secrets(s["text"]), "preview": mask_secrets(s["text"][:500]), "metadata": mask_meta(dict(s.get("metadata") or {})), "filename": s["metadata"].get("filename", ""), "file_id": s["metadata"].get("file_id", ""), "page": s["metadata"].get("page"), "score": s.get("score"), "distance": s.get("distance"), "type": "file"} for s in retrieved]
            sources = list(file_sources)
            # Merge time-filtered SQL knowledge alongside the selected files so
            # the model can draw on both sources at once.
            sql_sources = self._retrieve_sql(question, start_date, end_date, top_k=self._settings.rag_sql_top_k, request_id=rid)
            if sql_sources:
                sources += sql_sources
                sql_context = "\n\n---\n\n".join(f"[SQL {s.get('table')} {s.get('record_id')}]\n{s['text']}" for s in sql_sources[:3])
                prompt = f"اسناد انتخاب‌شده: {', '.join(r.filename for r in records)}\n\nمتن‌های بازیابی‌شده از فایل‌ها:\n{context}\n\nمنابع پایگاه‌داده SQL:\n{sql_context}\n\nسؤال کاربر:\n{question}"
            else:
                prompt = f"اسناد انتخاب‌شده: {', '.join(r.filename for r in records)}\n\nمتن‌های بازیابی‌شده:\n{context}\n\nسؤال کاربر:\n{question}"
            kind = "rag"

        provider = self._router.get_selected_provider(
            provider_mode, TaskCategory.DEFAULT, model_override=model_override,
            question=question, file_count=len(selected_ids),
        )
        resolved_model = _guess_model_name(provider)
        is_local = provider.name == "local"
        logger.info(
            "[STREAM] provider_selected request_id=%s provider=%s model=%s mode=%s",
            rid or "-", provider.name, resolved_model, provider_mode,
        )
        logger.info("[STREAM] provider selected: %s", "LOCAL" if is_local else "CLOUD")
        meta = {"provider": provider.name, "model": resolved_model, "kind": kind, "sources": mask_meta(sources), "session_id": session_id}
        yield {"type": "meta", **meta}

        gen_started = time.perf_counter()
        token_count = 0
        usage = None
        cancelled = False

        if self._cancel_requested(cancel_event):
            logger.info("[STREAM] cancel_requested request_id=%s stage=provider_acquire outcome=cancelled", rid or "-")
            yield {"type": "done", "usage": None, "cancelled": True, "generation": None}
            return
        logger.info("[STREAM] provider_request_started request_id=%s", rid or "-")
        # Bounded-buffer sanitized delivery (token streaming was removed
        # here): raw provider text is collected into a bounded buffer and
        # ONLY the whole-buffer-masked answer is delivered as one chunk.
        # Nothing raw reaches the wire, history, meta, sources or logs;
        # cancel/timeout/overflow discard the buffer and commit nothing.
        # Provider capacity is held for the whole collection: the lease is
        # acquired here but owned (and released) by the pump thread; if the
        # pump never starts, this setup path keeps release duty.
        # The lease is NEVER released early for a passing test: release
        # happens in the pump's finally (after real worker exit), observed
        # via pump_exited + lease_released logs below.
        # (Module-level gates imports cover this function; no local re-import
        # here: a function-local import would shadow those names for the whole
        # scope and break the capacity mapping in the SQL stage above.)
        _buf_max = max(1, int(getattr(self._settings, "stream_buffer_max_chars", 20000) or 20000))
        # Dev-only unlimited wait: ONLY when explicitly enabled AND the
        # selected provider is local Ollama. Cloud providers and the
        # default path always keep the global deadline. Connect timeout,
        # output caps, queue/concurrency bounds, masking and cancellation
        # are untouched in every mode.
        _dev_unlimited = bool(getattr(self._settings, "ollama_dev_unlimited_wait", False)) and is_local
        if _dev_unlimited:
            _buf_timeout = None
        else:
            _buf_timeout = float(getattr(self._settings, "stream_buffer_timeout_seconds", 60.0) or 60.0)
        _pump_exited = threading.Event()
        try:
            _provider_lease, _provider_outcome = acquire_provider(
                "stream-collect", cancel_event=cancel_event)
            if _provider_outcome == "busy":
                raise ProviderBusy()
            if _provider_outcome == "timeout":
                raise ProviderWaitTimeout()
            if _provider_outcome == "cancelled":
                cancelled = True
                _outcome, _raw, _usage = "cancelled", "", None
            else:
                try:
                    _outcome, _raw, _usage, token_count = self._collect_provider_buffer(
                        provider,
                        history + [{"role": "user", "content": prompt}],
                        system=self._general_system_prompt(question, is_local=is_local),
                        max_tokens=budget,
                        cancel_event=cancel_event,
                        request_id=rid,
                        max_chars=_buf_max,
                        timeout_seconds=_buf_timeout,
                        lease=_provider_lease,
                        pump_exited=_pump_exited,
                    )
                except Exception as exc:  # noqa: BLE001 - non-httpx provider failure only here
                    if isinstance(exc, (httpx.HTTPStatusError, httpx.ConnectError,
                                        httpx.ReadTimeout, httpx.RemoteProtocolError)):
                        raise
                    logger.error("[STREAM] provider_error request_id=%s type=%s",
                                 rid or "-", type(exc).__name__)
                    yield {"type": "error", "message": "خطا در تولید پاسخ مدل.",
                           "code": "provider_error", "request_id": rid}
                    return
            if _usage:
                usage = _usage
            if _outcome == "cancelled" or (cancel_event is not None and cancel_event.is_set()):
                cancelled = True
            if cancelled:
                logger.info("[STREAM] generation_cancelled request_id=%s", rid or "-")
            elif _outcome == "timeout":
                logger.error("[STREAM] generation_timeout request_id=%s", rid or "-")
                yield {"type": "error", "message": "مهلت دریافت پاسخ سرویس model تمام شد.",
                       "code": "generation_timeout", "request_id": rid}
                return
            elif _outcome == "overflow":
                logger.error("[STREAM] output_limit_exceeded request_id=%s", rid or "-")
                yield {"type": "error", "message": "حجم پاسخ سرویس model بیش از سقف مجاز است.",
                       "code": "output_limit_exceeded", "request_id": rid}
                return
            else:
                answer = mask_secrets((_raw or "").strip())
                if answer:
                    self._sessions.append(session_id, "user", question)
                    self._sessions.append(session_id, "assistant", answer)
                    logger.info("[STREAM] sanitized_chunk_sent request_id=%s", rid or "-")
                    yield {"type": "chunk", "content": answer}
                logger.info("[STREAM] provider_stream_completed request_id=%s", rid or "-")
        except ProviderBusy as exc:
            logger.error("[STREAM] provider_busy request_id=%s", rid or "-")
            yield {"type": "error", "message": exc.message, "code": exc.code,
                   "request_id": rid}
            return
        except ProviderWaitTimeout as exc:
            logger.error("[STREAM] provider_wait_timeout request_id=%s", rid or "-")
            yield {"type": "error", "message": exc.message, "code": exc.code,
                   "request_id": rid}
            return
        except GeneratorExit:
            # Client disconnected (browser abort / Stop) -> stop asking Ollama.
            logger.info("[STREAM] client disconnected id=%s", rid or "-")
            if cancel_event and not cancel_event.is_set():
                cancel_event.set()
            raise
        except httpx.HTTPStatusError as exc:
            code = getattr(exc.response, "status_code", None)
            if is_local and code == 404:
                detail = f"مدل «{resolved_model}» در Ollama نصب نیست. ابتدا آن را pull کنید."
                err_code = "model_not_installed"
            else:
                detail = "خطای سرویس model. لطفاً دوباره تلاش کنید."
                err_code = "model_http_error"
            logger.error("[STREAM] error id=%s type=%s", rid or "-", type(exc).__name__)
            yield {"type": "error", "message": detail, "code": err_code, "request_id": rid}
            return
        except httpx.ConnectError as exc:
            logger.error("[STREAM] error id=%s type=%s", rid or "-", type(exc).__name__)
            yield {"type": "error", "message": "اتصال به سرویس model برقرار نشد. مطمئن شوید سرویس روشن است.",
                   "code": "model_connect_error", "request_id": rid}
            return
        except httpx.ReadTimeout as exc:
            logger.error("[STREAM] error id=%s type=%s", rid or "-", type(exc).__name__)
            yield {"type": "error", "message": "مهلت خواندن پاسخ سرویس model تمام شد.",
                   "code": "model_timeout", "request_id": rid}
            return
        except httpx.RemoteProtocolError as exc:
            logger.error("[STREAM] error id=%s type=%s", rid or "-", type(exc).__name__)
            yield {"type": "error", "message": "سرویس model اتصال را ناگهانی قطع کرد.",
                   "code": "model_disconnect", "request_id": rid}
            return

        gen_duration = time.perf_counter() - gen_started
        tokens_per_sec = (token_count / gen_duration) if gen_duration > 0 and token_count else 0.0
        logger.info(
            "[STREAM] generation_completed request_id=%s tokens=%d duration=%.2fs tokens/sec=%.2f %s",
            rid or "-", token_count, gen_duration, tokens_per_sec,
            "cancelled" if cancelled else "completed",
        )
        # Generation stats contract: unavailable stats are null/omitted, never
        # fake zeros. Frontend renders `generation` only when present and not
        # cancelled, so null here is safe.
        generation = None
        if not cancelled and token_count > 0:
            generation = {
                "tokens": token_count,
                "tokens_per_sec": round(tokens_per_sec, 2),
                "duration_s": round(gen_duration, 2),
            }
        yield {
            "type": "done",
            "usage": usage,
            "cancelled": cancelled,
            "generation": generation,
        }

    @staticmethod
    def _chat_with_image(provider: ModelProvider, messages: list[dict], image_b64: str | None, max_tokens: int | None, system: str = "خروجی فارسی و دقیق بده."):
        """Call provider.chat with image attachment handled gracefully."""
        plain = [
            {"role": m["role"], "content": f"[image attached]\n{m['content']}" if m.get("image_b64") else m["content"]}
            for m in messages
        ]
        kwargs: dict = {}
        if image_b64:
            kwargs["image_b64"] = image_b64
        with provider_call("answer-image"):
            return provider.chat(plain, system=system, max_tokens=max_tokens, **kwargs)

    def _answer_text(self, records: list, question: str, history: list[dict[str, str]], session_id: str, max_tokens: int | None = None, provider_mode: str = "auto", model_override: str | None = None,
                     start_date: str | None = None, end_date: str | None = None) -> ChatResult:
        # 1) Retrieve from the selected document file(s).
        rag = self._rag_pipeline_factory(self._router, provider_mode, model_override=model_override, question=question, file_count=len(records))
        retrieved = rag.retrieve(question, [record.id for record in records])
        file_sources = [
            {"text": mask_secrets(s["text"]), "preview": mask_secrets(s["text"][:500]), "metadata": mask_meta(dict(s.get("metadata") or {})),
             "filename": s["metadata"].get("filename", ""), "file_id": s["metadata"].get("file_id", ""),
             "page": s["metadata"].get("page"), "score": s.get("score"), "distance": s.get("distance"),
             "type": "file"}
            for s in retrieved
        ]
        # 2) Merge time-filtered SQL knowledge so the model can use both at once.
        sql_sources = self._retrieve_sql(question, start_date, end_date, top_k=self._settings.rag_sql_top_k)

        combined_sources = [*file_sources, *sql_sources]
        if not combined_sources:
            return ChatResult(
                answer="برای فایل‌های انتخاب‌شده هیچ محتوای ایندکس‌شده‌ای پیدا نشد. لطفاً وضعیت ایندکس فایل را بررسی یا فایل را دوباره آپلود کنید.",
                kind="rag", sources=[], retrieved_count=0, session_id=session_id,
            )

        # 3) Build a single prompt from all retrieved context and answer once.
        provider = self._router.get_selected_provider(provider_mode, TaskCategory.DEFAULT, model_override=model_override, question=question, file_count=len(records))
        parts = []
        if file_sources:
            file_text = "\n\n---\n\n".join(s["text"] for s in file_sources[:3])
            parts.append(f"متن‌های بازیابی‌شده از فایل ({', '.join(r.filename for r in records)}):\n{file_text}")
        if sql_sources:
            sql_text = "\n\n---\n\n".join(f"[SQL {s.get('table')} {s.get('record_id')}]\n{s['text']}" for s in sql_sources[:3])
            parts.append(f"منابع پایگاه‌داده SQL:\n{sql_text}")
        messages = list(self._message_budget(session_id))
        messages.append({"role": "user", "content": "\n\n".join(parts) + f"\n\nسؤال کاربر:\n{question}"})
        system = "دقیق و مستند به منابع پاسخ بده. منابع بازیابی‌شده شواهد جزئی هستند، نه کل دیتابیس و نه لزوماً جدیدترین رکوردها. در صورت استفاده از یک رکورد SQL، شناسه و جدول آن را هم ذکر کن. عددها را تا حد امکان دقیق بازگو کن."
        with provider_call("answer-mixed"):
            response = provider.chat(messages, system=system, max_tokens=max_tokens)
        answer = (response.content or "").strip()
        if not answer:
            raise ValueError("مدل پاسخ متنی برنگرداند. تنظیمات provider و مدل را بررسی کنید.")
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)
        return ChatResult(
            answer=answer,
            kind="rag",
            sources=combined_sources,
            retrieved_count=len(combined_sources),
            scores=[s.get("score") for s in combined_sources if s.get("score") is not None],
            usage=response.usage,
            provider=response.provider or provider.name,
            model=response.model or _guess_model_name(provider),
            session_id=session_id,
        )

    def _answer_tabular(self, file_id: str, filename: str, question: str, history: list[dict[str, str]], session_id: str, max_tokens: int | None = None, provider_mode: str = "auto", model_override: str | None = None) -> ChatResult:
        from app.api.dashboard import is_dashboard_request

        parsed = self._file_service.parse_for_analytics(file_id)
        if parsed is None:
            return ChatResult(answer="داده‌های جدولی برای تحلیل در دسترس نیست.", kind="analytics", sources=[])

        if is_dashboard_request(question):
            try:
                from app.services import dashboard as dash_service

                dash_name = dash_service.build_dashboard(filename, parsed.columns, parsed.rows)
                link = f"/api/dashboard/{dash_name}"
                answer = f"داشبورد تعاملی تولید شد، برای مشاهده روی لینک کلیک کنید: {link}"
                return ChatResult(answer=answer, kind="dashboard", sources=[], table={"columns": parsed.columns, "rows": parsed.rows[:5]}, session_id=session_id)
            except Exception as exc:
                return ChatResult(answer=f"خطا در تولید داشبورد: {exc}", kind="analytics", sources=[])

        engine = self._analytics_factory(self._router, provider_mode, model_override=model_override, question=question, file_count=1)
        result: AnalyticsResult = engine.analyze(question, parsed.columns, parsed.rows, filename)
        if not (result.answer or "").strip():
            raise ValueError("پاسخ تحلیل داده خالی است.")
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", result.answer)
        provider = self._router.get_selected_provider(provider_mode, TaskCategory.DEFAULT, model_override=model_override, question=question, file_count=1)
        return ChatResult(answer=result.answer, kind="analytics", sources=[], table=result.table, provider=provider.name, model=_guess_model_name(provider), session_id=session_id)

    def _answer_multi_tabular(self, records: list, question: str, history: list[dict[str, str]], session_id: str, max_tokens: int | None = None, provider_mode: str = "auto", model_override: str | None = None) -> ChatResult:
        contexts = []
        for record in records:
            parsed = self._file_service.parse_for_analytics(record.id)
            if parsed is None:
                raise ValueError(f"داده‌های فایل «{record.filename}» برای تحلیل در دسترس نیست.")
            contexts.append({"filename": record.filename, "columns": parsed.columns, "rows": parsed.rows[:10]})
        provider = self._router.get_selected_provider(provider_mode, TaskCategory.DEFAULT, model_override=model_override, question=question, file_count=len(records))
        with provider_call("answer-multi-tabular"):
            response = provider.chat(
                self._message_budget(session_id) + [{
                    "role": "user",
                    "content": f"فایل‌های جدولی انتخاب‌شده: {contexts}\n\nسؤال: {question}",
                }],
                system="پاسخ فارسی و دقیق بده.",
                max_tokens=max_tokens,
            )
        if not (response.content or "").strip():
            raise ValueError("مدل پاسخ متنی برنگرداند. تنظیمات provider و مدل را بررسی کنید.")
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", response.content)
        return ChatResult(answer=response.content, kind="multi_tabular", sources=[], usage=response.usage, provider=response.provider or provider.name, model=response.model or _guess_model_name(provider), session_id=session_id)

    def _answer_mixed(self, text_records: list, tabular_records: list, question: str, history: list[dict[str, str]], session_id: str, max_tokens: int | None = None, provider_mode: str = "auto", model_override: str | None = None) -> ChatResult:
        rag = self._rag_pipeline_factory(self._router, provider_mode, model_override=model_override, question=question, file_count=len(text_records))
        sources = rag.retrieve(question, [record.id for record in text_records])
        tabular_contexts = []
        for record in tabular_records:
            parsed = self._file_service.parse_for_analytics(record.id)
            if parsed:
                tabular_contexts.append({"filename": record.filename, "columns": parsed.columns, "rows": parsed.rows[:5]})
        provider = self._router.get_selected_provider(provider_mode, TaskCategory.DEFAULT, model_override=model_override, question=question, file_count=len(text_records))
        compact_sources = [
            {
                "filename": source["metadata"].get("filename", ""),
                "page": source["metadata"].get("page"),
                "text": mask_secrets(source["text"][:800]),
            }
            for source in sources[:3]
        ]
        with provider_call("answer-mixed-tabular"):
            response = provider.chat(
                self._message_budget(session_id) + [{
                    "role": "user",
                    "content": f"اسناد: {compact_sources}\nداده‌های جدولی: {tabular_contexts}\nسؤال: {question}",
                }],
                system="پاسخ فارسی و مستند بده.",
                max_tokens=max_tokens,
            )
        if not (response.content or "").strip():
            raise ValueError("مدل پاسخ متنی برنگرداند. تنظیمات provider و مدل را بررسی کنید.")
        citations = [{"text": mask_secrets(s["text"]), "preview": mask_secrets(s["text"][:500]), "metadata": mask_meta(dict(s.get("metadata") or {})), "filename": s["metadata"].get("filename", ""), "file_id": s["metadata"].get("file_id", ""), "page": s["metadata"].get("page"), "score": s.get("score"), "distance": s.get("distance")} for s in sources]
        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", response.content)
        return ChatResult(answer=response.content, kind="mixed", sources=citations, retrieved_count=len(sources), scores=[s["score"] for s in sources if s["score"] is not None], usage=response.usage, provider=response.provider or provider.name, model=response.model or _guess_model_name(provider), session_id=session_id)
