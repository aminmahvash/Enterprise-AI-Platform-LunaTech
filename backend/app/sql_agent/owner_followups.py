"""Resolve short owner-chat follow-ups against the server session."""
import re
import time

from app.core.text_normalization import normalize_text
from app.sql_agent.pending_company import reply_name


OWNER_REFERENCE = re.compile(r"^(?:مالک\s*ش|مالک\s+(?:این|همین)\s+(?:تیکت|رکورد))\s+(?:کیه|کیست|چه کسی است)$")
TICKET_STATUS_COUNT = re.compile(
    r"^(?:(?:برگرد\s+به\s+)?تیکت(?:\s*ها)?[؛،,]?\s+)?"
    r"(بسته(?:\s*ها)?|باز(?:\s*ها)?)\s+چند\s*تا(?:ست|\s+است)?$"
)


def owner_reference(question, context, snapshot, visible_result_id=None):
    if not OWNER_REFERENCE.fullmatch(normalize_text(question).strip(" ؟?!.،,")):
        return False, None, None
    state = context.get("dialogue_v1") or {}
    reference = state.get("row_reference") or {}
    current = state.get("current_record") or {}
    index = current.get("index")
    if (reference and reference.get("entity") in snapshot.sources
            and reference.get("result_id") == current.get("result_id")
            and (visible_result_id is None or visible_result_id == reference.get("result_id"))
            and type(index) is int and 0 <= index < len(reference.get("row_ids", ()))):
        return True, reference, index
    return True, None, None


def ticket_followup(question, context, snapshot):
    from app.sql_agent.incident_states import requested, resolve

    text = normalize_text(question).strip(" ؟?!.،,")
    if "incident" not in snapshot.sources:
        return None, ()
    base = dict(route="SQL", entity="incident", status="preserve", priority="preserve", reference=None,
                mode="detail", relationships=[], name="", role="none", topic_action="switch",
                clarification="none", requested_field="default", date_period="none", pending_action="clear")
    if status := TICKET_STATUS_COUNT.fullmatch(text):
        states = resolve(snapshot.sources["incident"], requested(status[1]))
        if len(states) == 1:
            return {**base, "operation": "count", "sort": "none", "limit": None,
                    "status": "StateCode:" + str(states[0])}, ()
    previous = (context.get("dialogue_v1") or {}).get("sql") or {}
    name = customer_switch_name(question)
    if not (name and previous.get("entity") == "incident" and previous.get("bound_customer")
            and time.time() - previous.get("created_at", 0) < 900
            and previous.get("catalog_version") == snapshot.catalog_version
            and previous.get("semantic_version") == snapshot.semantic_version):
        return None, ()
    interpreted = previous.get("interpreted") or {}
    if not name or previous.get("operation") not in ("count", "list"):
        return None, ()
    status = interpreted.get("status", "preserve")
    if previous.get("state_codes"):
        if tuple(previous["state_codes"]) == resolve(snapshot.sources["incident"], {"open"}):
            status = "open"
        else:
            return None, ()
    slots = dict(base, limit=previous.get("limit"), operation=previous["operation"],
                 name=name, role="customer", status=status,
                 sort=previous.get("sort_by", "created_desc"), priority=interpreted.get("priority", "preserve"))
    return slots, previous.get("bounds") or ()


def customer_switch_name(question):
    text = normalize_text(question).strip(" ؟?!.،,")
    match = re.fullmatch(r"(.+?)\s+(?:چی|چطور|چطوره)", text)
    return reply_name(match[1]) if match else None
