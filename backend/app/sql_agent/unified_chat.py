"""Bridge only an unsupported prepared intent to the authorized SQL engine."""
import re

from app.core.text_normalization import normalize_text
from app.sql_agent.pending_company import COMPANY_REFERENCE, reply_name
from app.sql_agent.readonly_policy import policy_reason


UNSUPPORTED = "unsupported_intent"
INVOICE_TOTAL = re.compile(
    r"^جمع\s+(?:مبلغ\s+)?فاکتور(?:\s*ها(?:ی)?)?\s+"
    r"(?:ثبت\s*شده(?:\s*ی)?\s+)?(.+?)"
    r"(?:\s+(?:چند\s*(?:می\s*شود|میشود|است)|چنده|چقدر(?:\s+است)?|چند\s*تاست))?$"
)
GLOBAL_INVOICE_TOTAL = re.compile(
    r"^(?:جمع|مجموع)\s+(?:مبلغ\s+)?(?:(?:همه(?:\s*ی)?|کل|تمام)\s+)?"
    r"فاکتور(?:\s*ها(?:ی)?)?(?:\s+(?:چقدر(?:\s+است)?|چنده|چند\s+است))?$"
)
PHONE = re.compile(r"\b(?:شماره(?:\s*ها(?:ی)?)?|تلفن(?:\s*ها(?:ی)?)?|فکس)\b")
INVOICE_QUALIFIER = re.compile(r"\b(?:باز|بسته|لغو|فعال|ریالی|امروز|دیروز|ماه|سال|بعد|قبل|بین|از|تا|همه)\b")
OWNER_RANK = re.compile(r"^(?:کدام|کدوم)\s+(?:مالک|کارشناس|مسئول)\s+بیشترین\s+تیکت(?:\s*ها(?:ی)?)?\s+باز\s+(?:را|رو)\s+دارد$")
INVOICE_RANK = re.compile(r"^(\d+)\s+(?:مشتری|شرکت)\s+برتر\s+(?:بر اساس|براساس)\s+(?:جمع|مجموع)\s+(?:مبلغ\s+)?فاکتور(?:\s*ها(?:ی)?)?$")
LATEST_OWNER = re.compile(r"^مالک\s+آخرین\s+تیکت\s+(.+?)\s+(?:کیست|کیه)$")
COUNT_COMPOUND = re.compile(r"^(.+?)\s+چند\s+((?:تیکت|فاکتور|فرصت|سرنخ)(?:(?:،\s*|\s+و\s+)چند\s+(?:تیکت|فاکتور|فرصت|سرنخ)){1,2})\s+دارد$")
SUM_COMPOUND = re.compile(r"^(?:جمع|مجموع)\s+(?:مبلغ\s+)?(فاکتور)\s+و\s+(فرصت)\s+(.+)$")
METRIC_ENTITIES = {"تیکت": "incident", "فاکتور": "invoice", "فرصت": "opportunity", "سرنخ": "lead"}
UNVERIFIED_MEANING = re.compile(r"\b(?:تیکت(?:\s*ها(?:ی)?)?\s+بدون\s+پاسخ|بیش\s+از\s+\d+\s+روز\s+باز\s+مانده)\b")
MISSING_ROWS = re.compile(
    r"^مشتری(?:ان(?:ی)?|\s*ها(?:ی)?)?\s+که\s+فاکتور\s+دارند\s+(?:ولی|اما)\s+"
    r"هیچ\s+تیکت(?:ی)?\s+ندارند(?:\s+(?:را|رو)\s+(?:نشان بده|فهرست کن))?$"
)
NEW_LEAD = re.compile(r"\bسرنخ(?:\s*ها(?:ی)?)?\s+جدید\b")
TICKETS = r"تیکت(?:\s*ها(?:ی)?)?"
LIST_VERB = r"(?:(?:را|رو)\s+)?(?:نشان بده|نشون بده|نمایش بده|لیست کن|فهرست کن|بیار)"
TICKET_COUNT = re.compile(
    rf"^(?:تعداد\s+{TICKETS}(?:\s+(?P<prefix>باز|بسته))?|"
    rf"{TICKETS}(?:\s+(?P<suffix>باز|بسته))?\s+چند\s*تا(?:ست|\s+است)?)$")
TICKET_LIST = re.compile(
    rf"^(?P<operation>لیست|فهرست)?\s*{TICKETS}(?:\s+(?P<state>باز|بسته))?(?:\s+(?P<verb>{LIST_VERB}))?$")
QUERY_DOMAIN = re.compile(r"\b(?:تیکت|فاکتور|فرصت|سرنخ|مشتری|شرکت|کارشناس|مالک)(?:\s*ها(?:ی)?)?\b")
DATA_OPERATION = re.compile(
    r"\b(?:میانگین|جمع|مجموع|بیشترین|کمترین|تعداد|فهرست|لیست|نمایش|بده|دارد|"
    r"چند(?:تا(?:ست)?)?|رتبه(?:\s*بندی)?|هر|برتر|روند|مقایسه|تفکیک|چقدر|کدام|کدوم|درصد|مبلغ|"
    r"امروز|دیروز|ماه|سال|گذشته|ثبت\s+شده)\b")
EXACT_LEGACY = re.compile(
    r"^(?:بیشترین\s+(?:مبلغ\s+)?فاکتور(?:\s+چقدر(?:\s+است)?)?|"
    r"(?:تعداد\s+)?(?:فرصت(?:\s*ها(?:ی)?)?(?:\s+فروش)?|سرنخ(?:\s*ها(?:ی)?)?)\s+(?:باز|جدید|بسته)(?:\s+چند\s*تاست)?)$")


def basic_ticket_request(question):
    text = normalize_text(question).strip(" ؟?!.،,")
    if count := TICKET_COUNT.fullmatch(text):
        return "count", count["prefix"] or count["suffix"]
    if (listing := TICKET_LIST.fullmatch(text)) and (listing["operation"] or listing["verb"] or listing["state"]):
        return "list", listing["state"]
    return None


def lead_new_state(question, snapshot):
    if not NEW_LEAD.search(normalize_text(question)):
        return False, None
    lead = snapshot.sources.get("lead", {})
    metadata = lead.get("option_values", {}).get("StateCode", {})
    if "StateCode" not in lead.get("columns", ()) or metadata.get("status") != "observed_metadata_unambiguous":
        return True, None
    codes = {item["value"] for item in metadata.get("values", ())
             if normalize_text(item.get("label", "")) in {"جدید", "new"} and type(item.get("value")) is int}
    return True, next(iter(codes)) if len(codes) == 1 else None


def invoice_total_slots(question, snapshot, company=None):
    text = normalize_text(question).strip(" ؟?!.،,")
    match = INVOICE_TOTAL.fullmatch(text)
    global_total = GLOBAL_INVOICE_TOTAL.fullmatch(text)
    if not (match or global_total) or not snapshot.owner_decisions.get("sales_read_v1"):
        return None
    required = {"CustomerId", "CustomerIdType", "TotalAmount", "TransactionCurrencyId", "InvoiceId"}
    if (not required <= set(snapshot.sources.get("invoice", {}).get("columns", ()))
            or not {"AccountId", "Name"} <= set(snapshot.sources.get("account", {}).get("columns", ()))):
        return None
    subject = match[1].strip() if match else ""
    if global_total:
        name = ""
    elif COMPANY_REFERENCE.fullmatch(subject):
        name = company or ""
    else:
        name = reply_name(subject)
        if not name or INVOICE_QUALIFIER.search(name):
            return None
    return dict(route="SQL", entity="invoice", operation="sum", status="preserve", priority="preserve",
                sort="none", reference=None, mode="detail", limit=None, relationships=[], name=name,
                role="none" if global_total else "customer", topic_action="switch", clarification="none", requested_field="amount",
                date_period="none", pending_action="clear", date_start="", date_end="")


def prepared_intent_gap(question, snapshot):
    from app.text2sql.engine import CUSTOMER_RANK, OPEN_TICKET, OWNER_GROUP

    text = normalize_text(question).strip(" ؟?!.،,")
    if PHONE.search(text) or EXACT_LEGACY.fullmatch(text):
        return False
    columns = set(snapshot.sources.get("incident", {}).get("columns", ()))
    if OWNER_GROUP.search(text) and OPEN_TICKET.search(text) or OWNER_RANK.fullmatch(text):
        return {"OwnerId", "StateCode"} <= columns
    if (INVOICE_RANK.fullmatch(text) or LATEST_OWNER.fullmatch(text)
            or compound_metrics(question) or MISSING_ROWS.search(text)):
        return True
    if CUSTOMER_RANK.search(text) and re.search(r"\b\d+\s+مشتری\b", text):
        return {"CustomerId", "CustomerIdType"} <= columns
    from app.sql_agent.requested_limit import requested_limit

    limit = requested_limit(question, 1)
    return bool(not basic_ticket_request(question) and not invoice_total_slots(question, snapshot)
                and not (limit and limit[2]) and QUERY_DOMAIN.search(text) and DATA_OPERATION.search(text))


def compound_metrics(question):
    text = normalize_text(question).strip(" ؟?!.،,")
    count = COUNT_COMPOUND.fullmatch(text)
    if count and (name := reply_name(count[1])):
        fields = re.split(r"(?:،\s*|\s+و\s+)چند\s+", count[2])
        return [(field, METRIC_ENTITIES[field], "count", name) for field in fields]
    total = SUM_COMPOUND.fullmatch(text)
    if total and (name := reply_name(total[3])):
        return [(field, METRIC_ENTITIES[field], "sum", name) for field in total.groups()[:2]]
    return ()


def analytics_request(question, ceiling):
    text = normalize_text(question).strip(" ؟?!.،,")
    if OWNER_RANK.fullmatch(text):
        return "owner_rank", None, 1
    if ranking := INVOICE_RANK.fullmatch(text):
        digits = ranking[1].lstrip("0۰٠")
        if not digits:
            return None
        limit = ceiling if len(digits) > len(str(ceiling)) else min(int(digits), ceiling)
        return "invoice_rank", None, limit
    if MISSING_ROWS.search(text):
        return "invoice_without_incident", None, ceiling
    latest = LATEST_OWNER.fullmatch(text)
    if latest and (name := reply_name(latest[1])):
        return "latest_owner", name, 1
    return None


def can_dispatch(meta, question):
    return (meta.get("status") == "unsupported" and meta.get("reason") == UNSUPPORTED
            and meta.get("query_executed") is False and not policy_reason(question)
            and not PHONE.search(normalize_text(question)))


def ordinary_table(reply):
    table = reply.get("display_table") or reply.get("table")
    if not table:
        return None
    columns = table["columns"]
    return {**table, "columns": columns, "rows": [dict(zip(columns, row)) for row in table["rows"]]}


def engine_response(reply):
    status = reply["status"]
    code = reply["code"]
    if code in {"ambiguity", "validation"}:
        return "لطفاً معیار یا شکل پاسخ را مشخص کنید.", "clarify", ["تعداد", "فهرست", "رتبه‌بندی"]
    return reply["answer"], {"done": "done", "clarification": "clarify"}.get(status, "execution_failed"), [
        option["label"] for option in reply.get("choices", ())
    ]


def compound_display(reply):
    tables, answers = [], []
    for part in reply.get("queries", ()):
        label = part["label"]
        table = ordinary_table(part)
        if table:
            tables.append({"title": label, **table})
        answer = part["answer"]
        if scope := part.get("scope_label"):
            answer = f"{scope}\n{label} — {answer.removeprefix(scope).lstrip()}"
        else:
            answer = f"{label} — {answer}"
        answers.append(answer)
    return "\n".join(answers), tables
