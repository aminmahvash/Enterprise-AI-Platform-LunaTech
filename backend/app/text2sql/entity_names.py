"""Resolve a named CRM subject against the active Reader catalog."""
from dataclasses import dataclass, replace
import re
from uuid import UUID

from app.core.text_normalization import normalize_text
from app.sql_agent.company_resolution import CANDIDATE_LIMIT, CHOICE_LIMIT, normalized_substring_pattern
from app.text2sql.reader import LOOKUP_TIMEOUT, ReadError
from app.text2sql.validation import Query


PREFIX = re.compile(r"^(?:(?:شرکت|مشتری|آقای|اقای|خانم|کارشناس|مالک|مسئول)\s+)+")
LIST_SUFFIX = re.compile(r"\s+(?:(?:را|رو)\s+)?(?:نشان بده|نشون بده|نمایش بده|لیست کن|فهرست کن|بیار|بده)$")
ENTITY_WORDS = r"تیکت|فاکتور"
DOMAIN = {"تیکت": "incident", "فاکتور": "invoice"}
AFTER_DOMAIN = re.compile(rf"^(?P<metric>تعداد|جمع|مجموع|فهرست|لیست)?\s*(?P<domain>{ENTITY_WORDS})(?:\s*ها(?:ی)?)?\s+(.+)$")
BEFORE_DOMAIN = re.compile(rf"^(.+?)\s+چند(?:\s+تا)?\s+({ENTITY_WORDS})(?:\s+باز)?\s*(?:دارد|داره|زده|ثبت کرده|ثبت کرده است)?$")
FOLLOWUP = re.compile(r"^(.+?)\s+(?:چی|چطور|چطوره)$")
CHOICE = re.compile(r"^گزینه\s+([1-5۱-۵١-٥])$")
QUALIFIER = re.compile(r"\s+(?:در|از|تا|با|بدون|براساس|بر اساس|به تفکیک|بیش از|کمتر از|و چند|و فاکتور|و فرصت|و سرنخ)\s+")
NON_NAMES = frozenset({
    "باز", "بسته", "فعال", "جدید", "آخر", "آخرین", "همه", "کل", "این", "همین", "همان", "آن",
    "چند", "چندتا", "چندتاست", "شماره", "نشان", "نشون", "نمایش", "بیشترین", "کمترین",
    "مشتریان", "مشتریانی", "مالکان", "هر", "بدون", "بر", "به", "در", "از", "تا", "رو", "را",
    "تیکت", "فاکتور", "فرصت", "سرنخ", "کدام", "کی", "چرا", "چطور", "چند", "مالکش",
})


@dataclass(frozen=True)
class NamedRequest:
    name: str
    source: str | None
    operation: str
    opened: bool = False
    simple: bool = False


@dataclass(frozen=True)
class Identity:
    role: str
    source: str
    id: str
    name: str
    customer_type: int | None = None

    @property
    def label(self):
        role = {"account": "مشتری حقوقی", "contact": "مخاطب", "incident": "کارشناس"}[self.source]
        return f"{role} — {self.name}"


def normalize_name(name):
    return PREFIX.sub("", normalize_text(name)).replace(" ", "")


def _name(value):
    text = value.strip(" «»\"'،,")
    core = PREFIX.sub("", text)
    if (not 2 <= len(core) <= 100 or core.split()[0] in NON_NAMES
            or not re.fullmatch(r"[^\W\d_]+(?:[\s\-]+[^\W\d_]+){0,11}", core)):
        return None
    return text


def named_request(question, previous=None):
    text = normalize_text(question).strip(" ؟?!.،,")
    if followup := FOLLOWUP.fullmatch(text):
        name = _name(followup[1])
        if name:
            return replace(previous, name=name) if previous else NamedRequest(name, None, "list")
    text = LIST_SUFFIX.sub("", text)
    if before := BEFORE_DOMAIN.fullmatch(text):
        if name := _name(before[1]):
            return NamedRequest(name, DOMAIN[before[2]], "count", "باز" in text.split(), True)
    if after := AFTER_DOMAIN.fullmatch(text):
        metric, domain, subject = after.groups()
        opened = subject.startswith("باز ")
        if opened:
            subject = subject[len("باز "):]
        if domain == "فاکتور" and metric in ("جمع", "مجموع"):
            subject = re.sub(r"^ثبت\s+شده(?:\s+ی)?\s+", "", subject)
        split = QUALIFIER.split(subject, maxsplit=1)
        candidate = re.sub(r"\s+(?:چند\s*تاست|چند\s*تا\s*است|چقدر(?:\s+است)?|چنده)$", "", split[0])
        if name := _name(candidate):
            operation = "count" if metric == "تعداد" or "چند" in subject[len(candidate):] else (
                "sum" if metric in ("جمع", "مجموع") else "list")
            return NamedRequest(name, DOMAIN[domain], operation, opened, len(split) == 1)
    if PREFIX.match(text) and (name := _name(text)):
        return NamedRequest(name, None, "list")
    return None


def choice_index(question):
    match = CHOICE.fullmatch(normalize_text(question))
    return int(match[1]) - 1 if match else None


def candidates(request, installation, customer_types, execute):
    """Search both roles before deciding uniqueness, with a bounded row set."""
    key = normalize_name(request.name)
    result = {}
    incomplete = False
    sources = (
        ("account", "AccountId", "Name"),
        ("contact", "ContactId", "FullName"),
        ("incident", "OwnerId", "OwnerIdName"),
    )
    for source, id_column, name_column in sources:
        spec = installation.sources.get(source, {})
        customer_type = customer_types.get(source)
        if not {id_column, name_column} <= set(spec.get("columns", ())) or (source != "incident" and customer_type is None):
            continue
        table = f"[{spec['schema']}].[{spec['table']}]"
        sql = (f"SELECT DISTINCT TOP {CANDIDATE_LIMIT} [{id_column}], [{name_column}] FROM {table} "
               f"WHERE [{id_column}] IS NOT NULL AND [{name_column}] LIKE ? ORDER BY [{name_column}], [{id_column}]")
        rows = execute(Query(sql, (normalized_substring_pattern(key),), ("name_pattern",)), source, LOOKUP_TIMEOUT)
        incomplete |= rows.capped or len(rows.rows) >= CANDIDATE_LIMIT
        for identity, label in rows.rows:
            if not isinstance(label, str) or key not in normalize_name(label):
                continue
            try:
                canonical = str(UUID(str(identity)))
            except ValueError:
                raise ReadError("company_lookup_error") from None
            role = "owner" if source == "incident" else "customer"
            result.setdefault((source, canonical), Identity(role, source, canonical, label, customer_type))
    matches = tuple(result.values())
    return matches[:CHOICE_LIMIT], incomplete
