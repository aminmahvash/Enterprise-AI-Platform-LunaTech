"""Resolve a named CRM subject against the active Reader catalog."""
from dataclasses import dataclass, replace
import re
from uuid import UUID

from app.core.text_normalization import normalize_text
from app.sql_agent.company_resolution import CANDIDATE_LIMIT, CHOICE_LIMIT, normalized_substring_pattern
from app.text2sql.reader import LOOKUP_TIMEOUT, ReadError
from app.text2sql.validation import Query


PERSON_TITLES = {"آقای", "اقای", "خانم", "مهندس", "دکتر", "کارشناس"}
PREFIX = re.compile(r"^(?:(?:شرکت|مشتری|آقای|اقای|خانم|مهندس|دکتر|کارشناس|مالک|مسئول)\s+)+")
LIST_SUFFIX = re.compile(r"\s+(?:(?:را|رو)\s+)?(?:نشان بده|نشون بده|نمایش بده|لیست کن|فهرست کن|بیار|بده)$")
ENTITY_WORDS = r"تیکت|فاکتور"
DOMAIN = {"تیکت": "incident", "فاکتور": "invoice"}
AFTER_DOMAIN = re.compile(rf"^(?P<metric>تعداد|جمع|مجموع|فهرست|لیست)?\s*(?P<domain>{ENTITY_WORDS})(?:\s*ها(?:ی)?)?\s+(.+)$")
BEFORE_DOMAIN = re.compile(rf"^(.+?)\s+چند(?:\s+تا)?\s+({ENTITY_WORDS})(?:\s+(باز|بسته))?\s*(?:دارد|داره|زده|ثبت کرده|ثبت کرده است)?$")
FOLLOWUP = re.compile(r"^(.+?)\s+(?:چی|چطور|چطوره)$")
CHOICE = re.compile(r"^گزینه\s+([1-5۱-۵١-٥])$")
QUALIFIER = re.compile(r"\s+(?:در|از|تا|با|بدون|براساس|بر اساس|به تفکیک|بیش از|کمتر از|و چند|و فاکتور|و فرصت|و سرنخ)\s+")
NON_NAMES = frozenset({
    "باز", "بسته", "فعال", "جدید", "آخر", "آخرین", "همه", "کل", "این", "همین", "همان", "آن",
    "چند", "چندتا", "چندتاست", "شماره", "نشان", "نشون", "نمایش", "بیشترین", "کمترین",
    "مشتریان", "مشتریانی", "مالکان", "هر", "بدون", "بر", "به", "در", "از", "تا", "رو", "را",
    "تیکت", "فاکتور", "فرصت", "سرنخ", "کدام", "کی", "چرا", "چطور", "چند", "مالکش",
    "ثبت", "تعداد", "جمع", "مجموع", "میانگین", "ترتیب", "اولویت", "شماره‌های", "عنوان",
})


@dataclass(frozen=True)
class NamedRequest:
    name: str
    source: str | None
    operation: str
    opened: bool = False
    simple: bool = False
    closed: bool = False


@dataclass(frozen=True)
class Identity:
    role: str
    source: str
    id: str
    name: str
    customer_type: int | None = None

    @property
    def label(self):
        role = {"account": "مشتری حقوقی", "contact": "مشتری (مخاطب)", "incident": "کارشناس"}[self.source]
        return f"{role} — {self.name}"


def normalize_name(name):
    return PREFIX.sub("", normalize_text(name)).replace(" ", "")


def person_name(hint, question):
    """An honorific limits the lookup domain and never authorizes a guessed first name."""
    literal = normalize_text(hint.literal).strip(" «»؟?،,.!")
    parts = literal.split()
    if not parts:
        return None
    title = parts[0] if parts[0] in PERSON_TITLES else next((
        item for item in PERSON_TITLES if f" {item} {literal} " in f" {normalize_text(question)} "
    ), None)
    if title is None:
        return None
    surname = " ".join(parts[1:]) if parts[0] == title else literal
    sources = ("incident",) if title == "کارشناس" else ("incident", "contact")
    return surname, sources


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
            return NamedRequest(name, DOMAIN[before[2]], "count", before[3] == "باز", True, before[3] == "بسته")
    if after := AFTER_DOMAIN.fullmatch(text):
        metric, domain, subject = after.groups()
        opened = subject.startswith("باز ")
        closed = subject.startswith("بسته ")
        if opened or closed:
            subject = subject.split(" ", 1)[1]
        if domain == "فاکتور" and metric in ("جمع", "مجموع"):
            subject = re.sub(r"^ثبت\s+شده(?:\s+ی)?\s+", "", subject)
        split = QUALIFIER.split(subject, maxsplit=1)
        candidate = re.sub(r"\s+(?:چند\s*تاست|چند\s*تا\s*است|چقدر(?:\s+است)?|چنده)$", "", split[0])
        if name := _name(candidate):
            operation = "count" if metric == "تعداد" or "چند" in subject[len(candidate):] else (
                "sum" if metric in ("جمع", "مجموع") else "list")
            return NamedRequest(name, DOMAIN[domain], operation, opened, len(split) == 1, closed)
    if PREFIX.match(text) and (name := _name(text)):
        return NamedRequest(name, None, "list")
    return None


def choice_index(question):
    match = CHOICE.fullmatch(normalize_text(question))
    return int(match[1]) - 1 if match else None


def _one_edit(left, right):
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right)) <= 1
    short, long = sorted((left, right), key=len)
    return len(long) == len(short) + 1 and any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def candidates(request, installation, customer_types, execute, *, exact_first=False, fuzzy=False, sources=None):
    """Search both roles before deciding uniqueness, with a bounded row set."""
    key = normalize_name(request.name)
    patterns = (normalized_substring_pattern(key),)
    result, incomplete = _find_candidates(key, patterns, installation, customer_types, execute, allowed=sources)
    if incomplete:
        return result[:CHOICE_LIMIT], True
    if exact_first:
        exact = tuple(item for item in result if normalize_name(item.name) == key)
        if exact:
            return exact[:CHOICE_LIMIT], False
    if not result and fuzzy and 4 <= len(key) <= 12:
        patterns = tuple(dict.fromkeys(normalized_substring_pattern(key[:i] + key[i + 1:]) for i in range(len(key))))
        result, incomplete = _find_candidates(key, patterns, installation, customer_types, execute,
                                              allowed=sources, fuzzy=True)
    return result[:CHOICE_LIMIT], incomplete


def _find_candidates(key, patterns, installation, customer_types, execute, *, allowed=None, fuzzy=False):
    result = {}
    sources = (
        ("account", "AccountId", "Name"),
        ("contact", "ContactId", "FullName"),
        ("incident", "OwnerId", "OwnerIdName"),
    )
    statements, admitted = [], []
    for source, id_column, name_column in sources:
        if allowed is not None and source not in allowed:
            continue
        spec = installation.sources.get(source, {})
        if (not {id_column, name_column} <= set(spec.get("columns", ()))
                or source != "incident" and source not in customer_types):
            continue
        table = f"[{spec['schema']}].[{spec['table']}]"
        predicates = " OR ".join(f"[{name_column}] LIKE ?" for _ in patterns)
        statements.append(
            f"SELECT N'{source}' AS [Source], [CandidateId], [CandidateName] FROM ("
            f"SELECT DISTINCT TOP {CANDIDATE_LIMIT} [{id_column}] AS [CandidateId], [{name_column}] AS [CandidateName] "
            f"FROM {table} WHERE [{id_column}] IS NOT NULL AND ({predicates}) "
            "ORDER BY [CandidateName], [CandidateId]) AS [matches]"
        )
        admitted.append(source)
    if not statements:
        return (), False
    values = patterns * len(statements)
    query = Query(" UNION ALL ".join(statements), values, ("name_pattern",) * len(values))
    rows = execute(query, tuple(admitted), LOOKUP_TIMEOUT, CANDIDATE_LIMIT * len(statements))
    seen = dict.fromkeys(admitted, 0)
    for source, identity, label in rows.rows:
        if source not in seen:
            raise ReadError("company_lookup_error")
        seen[source] += 1
        if not isinstance(label, str):
            continue
        normalized = normalize_name(label)
        if not (_one_edit(key, normalized) if fuzzy else key in normalized):
            continue
        try:
            canonical = str(UUID(str(identity)))
        except ValueError:
            raise ReadError("company_lookup_error") from None
        role = "owner" if source == "incident" else "customer"
        result.setdefault((source, canonical), Identity(role, source, canonical, label, customer_types.get(source)))
    incomplete = rows.capped or any(count >= CANDIDATE_LIMIT for count in seen.values())
    return tuple(result.values()), incomplete
