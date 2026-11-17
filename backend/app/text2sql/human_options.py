"""Build executable clarification choices from the active server catalog."""
from dataclasses import dataclass
from uuid import uuid4

from app.core.text_normalization import normalize_text
from app.text2sql.entity_display import _state_labels
from app.text2sql.understanding import DataRequest


@dataclass(frozen=True)
class HumanOption:
    label: str
    question: str
    request: DataRequest
    purpose: str


@dataclass(frozen=True)
class HumanPending:
    original: str
    free_id: str
    choices: tuple[str, ...]


INSTRUCTION = (
    "For genuinely ambiguous questions you may use kind=clarify, requests=[], action=none, "
    "clarify_question as one short Persian sentence and clarify_options as 2 to 4 flat objects. "
    "Each object copies label and option_id exactly from clarification_catalog below. "
    "Return only these server option identifiers. Never invent an option, name, intent, date, column or SQL. "
    "Use clarification only for ambiguous names, metric or source, vague time such as اخیراً or اخیر, "
    "or a pronoun with no preceding result. Clear source counts, explicit status or date requests, "
    "rankings and list/ordinal follow-ups must answer directly without clarification. "
    "For ambiguous sales, offer the available count of won opportunities and invoice sum by currency. "
    "If their date basis is unverified, say the requested month is unavailable and explicitly offer "
    "whole-period alternatives. Never silently drop the requested time. "
    "For recent tickets, offer exactly defined date-range list options. A bare pronoun with no history "
    "may offer counts of the user's possible active sources. The server adds 'چیز دیگری…'. "
    "Company or person-name ambiguity is handled by the existing actual-candidate lookup. "
    "For tickets of a named company, return data/source=incident with a verbatim customer name hint "
    "and related_sources=[] so the server can find the real matching customers. Do not replace a "
    "company-name ambiguity with a generic population menu and do not refuse a named ticket query "
    "when incident and account are present. "
    "Unsupported source requests must still use unsupported_concept, never substitute a source silently."
)


def build_options(installation, source_labels, limit):
    options = {}

    def add(label, key, *, period="", operation="count", state="", metric="none", group="none", purpose="population"):
        spec = installation.sources[key]
        required = {spec["key"]}
        if period:
            required.add("CreatedOn")
        if group == "currency":
            required.update(("TotalAmount", "TransactionCurrencyId"))
        if not required <= spec["columns"].keys():
            return
        if period and spec["columns"]["CreatedOn"].get("timezone") != "UTC":
            return
        question = label
        request = DataRequest(question=question, source=key, operation=operation, intent="free_sql",
            names=[], entity_scope="all", state=state, period=period, date_field="created", limit=limit if operation=="list" else None,
            order="newest" if operation=="list" else "default", metric=metric, group=group)
        options[str(uuid4())] = HumanOption(label[:100], question, request, purpose)

    for key, spec in installation.sources.items():
        if key == "activitypointer" or not spec.get("key") or spec.get("parent_required"):
            continue
        noun = source_labels.get(key, spec["table"])
        add(f"تعداد {noun} · کل دوره", key)
    spec = installation.sources.get("incident")
    if spec:
        for period in ("امروز", "این هفته"):
            add(f"فهرست تیکت‌ها · {period}", "incident", period=period, operation="list", purpose="period")
        states = _state_labels(spec.get("codes", {}).get("StateCode", {}))
        if sum(normalize_text(label) == "باز" for label in states.values()) == 1:
            add("تعداد تیکت‌های باز · کل دوره", "incident", state="باز", purpose="population")
    spec = installation.sources.get("opportunity")
    if spec and "StateCode" not in spec["columns"] and "StatusCode" in spec["columns"]:
        labels = spec.get("codes", {}).get("StatusCode", {})
        for label in dict.fromkeys(labels.values()):
            if sum(normalize_text(value) == normalize_text(label) for value in labels.values()) == 1:
                add(f"تعداد فرصت‌ها با وضعیت {label} · کل دوره", "opportunity", state=label, purpose="metric")
    if "invoice" in installation.sources:
        add("مجموع مبلغ فاکتورها به تفکیک ارز · کل دوره", "invoice", operation="aggregate",
            metric="sum", group="currency", purpose="metric")
    return options
