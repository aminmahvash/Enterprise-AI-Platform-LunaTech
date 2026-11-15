"""Compile the release scenarios with the selected model and synthetic Reader results."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from uuid import uuid4

from sqlglot import exp, parse_one

from app.core.request_lifetime import active_lifetime
from app.text2sql.entity_display import _state_labels
from app.text2sql.reader import ReadError, Result
from app.text2sql.schema_metadata import SchemaError
from app.text2sql.understood_engine import UnderstoodEngine, opportunity_open_codes
from app.text2sql.understood_sql import marked_query

# Owner acceptance utterances. The response rows below never come from CRM.
CASES = (
    ("open_count", "تیکت‌های باز چند تاست؟"),
    ("open_list", "لیست کن"),
    ("third_ticket", "سومی رو توضیح بده"),
    ("customer_rank", "۵ مشتری برتر از نظر تیکت"),
    ("open_opportunities", "فرصت‌های باز چند تاست؟"),
    ("primary_phone", "شماره تلفن شرکت نیرو فراب"),
)


class CompilationReader:
    live = True

    def __init__(self, installation):
        self.ids = [str(uuid4()) for _ in range(5)]
        self.tickets = [f"TEST-{uuid4().hex[:10]}" for _ in self.ids]
        self.business_type = installation.sources["incident"]["company"]["value"]
        self.open_codes = opportunity_open_codes(installation.sources["opportunity"])
        incident_codes = installation.sources["incident"].get("codes", {}).get("StateCode", {})
        self.open_incident_codes = {int(code) for code, label in _state_labels(incident_codes).items() if label == "باز"}
        self.calls = []

    def execute(self, query, request_id, *, stage="query", timeout=15, limit=200):
        tree, _ = marked_query(query)
        self.calls.append((stage, tree, query.params))
        if stage == "entity_lookup":
            source = next((node.this for node in tree.find_all(exp.Literal)
                           if node.is_string and node.this == "account"), None)
            if source is None:
                return Result(["Source", "CandidateId", "CandidateName"], [])
            name = "".join(query.params[0].split("%"))
            return Result(["Source", "CandidateId", "CandidateName"], [["account", self.ids[0], name]])
        if stage == "opportunity_status_distribution":
            return Result(["StatusCode", "TotalCount"], [[code, 1] for code in self.open_codes])
        if not isinstance(tree, exp.Select):
            raise ReadError("execution")
        columns = [part.alias_or_name for part in tree.expressions]
        if stage == "ticket_detail":
            if query.params != (self.tickets[2],):
                raise ReadError("execution")
            return Result(columns, [[self._field(name, 2) for name in columns]])
        if stage == "query_total" or len(columns) == 1 and any(tree.expressions[0].find_all(exp.Count)):
            return Result(columns, [[len(self.tickets)]])
        if tree.args.get("group"):
            return Result(columns, [[self._field(name, index) if isinstance(part.unalias(), exp.Column) else index + 1
                                     for part, name in zip(tree.expressions, columns)] for index in range(len(self.ids))])
        anchor = tree.args.get("from_")
        size = len(self.tickets) if anchor and anchor.this.name.casefold() == "incident" else 1
        return Result(columns, [[self._field(name, index) for name in columns] for index in range(min(limit, size))])

    def _field(self, column, index):
        name = column.casefold()
        if name == "ticketnumber":
            return self.tickets[index]
        if name == "customeridtype":
            return self.business_type
        if name.endswith("id"):
            return self.ids[index]
        if name in {"statecode", "statuscode"}:
            return 0
        return "نمونهٔ کامپایل"


def _valid(case, reader, calls, reply):
    if reply["code"] != "done" or not reply.get("table"):
        return False
    if case == "third_ticket":
        return any(stage == "ticket_detail" for stage, _, _ in calls) and bool(reply.get("record_detail"))
    if case == "open_opportunities":
        return any(stage == "opportunity_status_distribution" and tree.args.get("group")
                   for stage, tree, _ in calls)
    statements = [(tree, params) for stage, tree, params in calls if stage == "query"]
    if len(statements) != 1:
        return False
    tree, params = statements[0]
    anchor = tree.args.get("from_")
    if anchor is None:
        return False
    physical = anchor.this.name.casefold()
    predicate = tree.args.get("where")
    filters = {node.name.casefold() for node in predicate.find_all(exp.Column)} if predicate else set()
    if case in {"open_count", "open_list"}:
        if physical != "incident" or filters != {"statecode"} or set(params) != reader.open_incident_codes:
            return False
        return bool(tree.find(exp.Count) if case == "open_count" else tree.args.get("order"))
    if case == "customer_rank":
        grouping = tree.args.get("group")
        limit = tree.args.get("limit")
        return (physical == "incident" and grouping is not None and bool(tree.find(exp.Count))
                and {field.name.casefold() for field in grouping.expressions if isinstance(field, exp.Column)}
                == {"customerid", "customeridtype"}
                and limit is not None and str(len(reader.ids)) == limit.expression.this)
    columns = {item.unalias().name.casefold() for item in tree.expressions if isinstance(item.unalias(), exp.Column)}
    return physical == "account" and filters == {"accountid"} and "telephone1" in columns and len(params) == 1


class StagedCatalog:
    def __init__(self, hints):
        self._hints = hints

    def installation_for(self, installation, request_id):
        return installation

    def hints(self, installation):
        return self._hints


class CompileModel:
    def __init__(self, selected):
        self.selected = selected

    def generate(self, document, stage, request_id):
        if stage == "record_guidance":
            raise ReadError("execution")
        return self.selected.generate(document, stage, request_id)


def validate_activation(service, principal, installation, hints, selection, select_model):
    reader = CompilationReader(installation)
    with TemporaryDirectory(prefix="lunatech-schema-compile-") as folder:
        probe = UnderstoodEngine(
            installation, None, reader, service.ledger, Path(folder) / "compile.jsonl",
            authorization_check=service.authorization_check,
            select_model=lambda selection: CompileModel(select_model(selection)),
            labels=None, entity_codes=service.entity_codes, list_limit=service.list_limit,
        )
        probe.schema_manager = StagedCatalog(hints)
        # Match the production ordinal path, while skipping the explanation request.
        probe.fluent_answers = getattr(service, "fluent_answers", None)
        session_id = None
        checks = []
        for case, question in CASES:
            for attempt in range(4):
                offset = len(reader.calls)
                with active_lifetime(None):
                    reply = probe.turn(principal, question, session_id if case in {"open_list", "third_ticket"} else None,
                                       None, selection=selection)
                if reply["code"] != "provider_temporary" or attempt == 3:
                    break
                sleep(60)
            if reply["code"] == "provider_temporary":
                raise SchemaError(f"بررسی فعال‌سازی برای «{question}» به علت سهمیه یا دسترسی مدل ناتمام ماند.")
            if not _valid(case, reader, reader.calls[offset:], reply):
                raise SchemaError(f"فعال‌سازی متوقف شد. کامپایل یا دامنهٔ SQL برای «{question}» تأیید نشد.")
            session_id = reply["session_id"]
            checks.append({"case": case, "request_id": reply["request_id"]})
        return checks
