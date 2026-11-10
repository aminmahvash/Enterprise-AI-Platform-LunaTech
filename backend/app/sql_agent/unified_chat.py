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
PHONE = re.compile(r"\b(?:شماره(?:\s*ها(?:ی)?)?|تلفن(?:\s*ها(?:ی)?)?|فکس)\b")
INVOICE_QUALIFIER = re.compile(r"\b(?:باز|بسته|لغو|فعال|ریالی|امروز|دیروز|ماه|سال|بعد|قبل|بین|از|تا|همه)\b")


def invoice_total_slots(question, snapshot, company=None):
    match = INVOICE_TOTAL.fullmatch(normalize_text(question).strip(" ؟?!.،,"))
    if not match or not snapshot.owner_decisions.get("sales_read_v1"):
        return None
    required = {"CustomerId", "CustomerIdType", "TotalAmount", "TransactionCurrencyId", "InvoiceId"}
    if (not required <= set(snapshot.sources.get("invoice", {}).get("columns", ()))
            or not {"AccountId", "Name"} <= set(snapshot.sources.get("account", {}).get("columns", ()))):
        return None
    subject = match[1].strip()
    if COMPANY_REFERENCE.fullmatch(subject):
        name = company or ""
    else:
        name = reply_name(subject)
        if not name or INVOICE_QUALIFIER.search(name):
            return None
    return dict(route="SQL", entity="invoice", operation="sum", status="preserve", priority="preserve",
                sort="none", reference=None, mode="detail", limit=None, relationships=[], name=name,
                role="customer", topic_action="switch", clarification="none", requested_field="amount",
                date_period="none", pending_action="clear", date_start="", date_end="")


def prepared_intent_gap(question, snapshot):
    from app.text2sql.engine import CUSTOMER_RANK, OPEN_TICKET, OWNER_GROUP

    text = normalize_text(question)
    if PHONE.search(text):
        return False
    columns = set(snapshot.sources.get("incident", {}).get("columns", ()))
    if OWNER_GROUP.search(text) and OPEN_TICKET.search(text):
        return {"OwnerId", "StateCode"} <= columns
    return bool(CUSTOMER_RANK.search(text) and re.search(r"\b\d+\s+مشتری\b", text)
                and {"CustomerId", "CustomerIdType"} <= columns)


def can_dispatch(meta, question):
    return (meta.get("status") == "unsupported" and meta.get("reason") == UNSUPPORTED
            and meta.get("query_executed") is False and not policy_reason(question)
            and not PHONE.search(normalize_text(question)))


def ordinary_table(reply):
    table = reply.get("display_table") or reply.get("table")
    if not table:
        return None
    columns = table["columns"]
    return dict(columns=columns, rows=[dict(zip(columns, row)) for row in table["rows"]])


def engine_response(reply):
    status = reply["status"]
    code = reply["code"]
    if code in {"ambiguity", "validation"}:
        return "لطفاً معیار یا شکل پاسخ را مشخص کنید.", "clarify", ["تعداد", "فهرست", "رتبه‌بندی"]
    return reply["answer"], {"done": "done", "clarification": "clarify"}.get(status, "execution_failed"), [
        option["label"] for option in reply.get("choices", ())
    ]
