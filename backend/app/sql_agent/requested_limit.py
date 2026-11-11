"""Explicit list bounds derived from the question."""
import re

from app.core.text_normalization import normalize_text


LATEST_TICKETS = re.compile(
    r"(\d+)\s*(?:تا\s+)?تیکت(?:\s*ها(?:ی)?)?\s+(?:آخر|اخیر|جدیدتر)"
    r"(?:\s+(?:را|رو))?(?:\s+(?:نشان بده|نشون بده|نمایش بده|لیست کن|بیار))?"
)
RANKED_ROWS = re.compile(r"\b(\d+)\s+(?:مشتری(?:\s*ها(?:ی)?)?|شرکت|مالک|کارشناس)\s+(?:برتر|با بیشترین|با کمترین)\b")


def requested_limit(question, ceiling):
    text = normalize_text(question).strip(" ؟?!.،,")
    latest = LATEST_TICKETS.fullmatch(text)
    match = latest or RANKED_ROWS.search(text)
    if not match:
        return None
    digits = match[1].lstrip("0۰٠")
    if not digits:
        return None
    if len(digits) > len(str(ceiling)):
        return ceiling, True, bool(latest)
    requested = int(digits)
    return min(requested, ceiling), requested > ceiling, bool(latest)


def latest_ticket_slots(limit):
    return dict(route="SQL", entity="incident", operation="list", status="preserve",
                priority="preserve", sort="created_desc", reference=None, mode="detail",
                limit=limit, relationships=[], name="", role="none", topic_action="switch",
                clarification="none", requested_field="default", date_period="none",
                pending_action="clear")
