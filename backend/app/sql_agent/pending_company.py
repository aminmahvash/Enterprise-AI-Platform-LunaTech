"""The next message can fill a company slot, or start a new question."""
import re

from app.core.text_normalization import normalize_text
from app.sql_agent.company_resolution import PREFIX, normalize_company


REASONS = frozenset({
    "company_context", "company_choose", "company_missing", "company_name", "company_many",
    "customer_not_found", "customer_ambiguous", "customer_unresolved", "missing_company_name",
})
RETRYABLE = frozenset({"gemini_timeout", "gemini_unavailable", "gemini_quota",
                       "gemini_service_error", "provider_temporary"})
COMPANY_REFERENCE = re.compile(r"\b(?:این|همین|همان|آن|اون)\s+(?:شرکت|مشتری)\b")
NAME_WORDS = re.compile(r"[^\W\d_]+(?:[\s\u200c\u200d]+[^\W\d_]+)*", re.UNICODE)
NEW_QUESTION = re.compile(
    r"\b(?:چند|چنده|چقدر|کدام|کدوم|چیست|چیه|کیست|بده|بگو|بیار|نشان|نمایش|"
    r"جمع|تعداد|فهرست|بیشترین|کمترین|تیکت|فاکتور|فرصت|تلفن|آخرین)\b"
)


def reply_name(message, options=()):
    text = normalize_text(message).strip()
    selected = re.fullmatch(r"(?:گزینه(?:ٔ|‌)?\s*)?([1-5۱-۵١-٥])", text)
    if selected:
        index = int(selected[1]) - 1
        return options[index] if index < len(options) else None
    for label in options:
        if normalize_company(text) == normalize_company(label):
            return label
    if (2 <= len(text) <= 100 and len(text.split()) <= 12 and NAME_WORDS.fullmatch(text)
            and not NEW_QUESTION.search(text)):
        return text
    return None


def replace_company(question, name, previous_name=None):
    if previous_name:
        rewritten, count = re.subn(re.escape(previous_name), lambda _: name, question, count=1)
        if count:
            return rewritten
    named_company = name if PREFIX.match(name) else "شرکت " + name
    rewritten, count = COMPANY_REFERENCE.subn(lambda _: named_company, question, count=1)
    return rewritten if count else question.rstrip(" ؟?") + " برای " + named_company


def consume(pending, turn, message):
    if pending and pending["turn"] + 1 == turn:
        retry_message = pending.get("retry_message")
        if retry_message and normalize_text(retry_message) != normalize_text(message):
            return None
        name = reply_name(message, pending["options"])
        if name:
            return replace_company(pending["question"], name)
    return None
