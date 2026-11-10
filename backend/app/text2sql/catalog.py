"""Reviewed installation catalog. Technical discovery never edits this file."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from app.sql_agent.catalog import ActiveSourcesSnapshot

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,79}\Z")
BLOCKED = {"annotation", "annotationbase", "documentbody", "description", "notetext"}


def ident(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value) or value.lower() in BLOCKED:
        raise ValueError("Invalid or excluded catalog identifier")
    return value


@dataclass(frozen=True)
class Installation:
    name: str
    database: str
    environment: str
    sources: dict
    relationships: tuple
    excluded: dict

    def index(self):
        return {
            "active": {key: spec["meaning"] for key, spec in self.sources.items()},
            "pending": list(self.excluded.get("sources", {})),
        }

    def snapshot(self, names):
        sources = {}
        for key in names:
            spec = self.sources[key]
            sources[key] = dict(schema=spec["schema"], physical_name=spec["table"],
                                columns=tuple(spec["columns"]), id_column=spec["key"])
        return ActiveSourcesSnapshot(sources, self.edges(names), self.name)

    def edges(self, names):
        return tuple(edge for edge in self.relationships
                     if edge["from"] in names and edge["to"] in names)

    def prompt_card(self, names):
        return {
            "sources": {key: self.sources[key] for key in names},
            "joins": self.edges(names),
            "company_phones": (
                "تمام تلفن‌های مصوب شرکت و فکس آن و تلفن‌های مصوب مخاطب مرتبط"
                if self.company_phones_enabled else "تأییدنشده"
            ),
        }

    @property
    def company_phones_enabled(self):
        account = self.sources.get("account", {}).get("columns", {})
        contact = self.sources.get("contact", {}).get("columns", {})
        return ({"Telephone1", "Telephone2", "Telephone3", "Fax"} <= account.keys()
                and {"Telephone1", "Telephone2", "Telephone3", "MobilePhone"} <= contact.keys()
                and bool(self.edges(("account", "contact"))))


def load_installation(path: Path, *, environment: str) -> Installation:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["environment"] != environment or not data["installation"] or not data["database"]:
        raise ValueError("Catalog installation or environment mismatch")
    sources = {}
    physical_names = set()
    for key, spec in data["sources"].items():
        ident(key)
        ident(spec["schema"])
        ident(spec["table"])
        columns = spec["columns"]
        physical = spec["table"].lower()
        if physical in physical_names or len({name.lower() for name in columns}) != len(columns):
            raise ValueError("Ambiguous catalog identifier")
        physical_names.add(physical)
        if environment == "live" and (spec.get("object_kind") not in ("table", "view")
                                      or not spec.get("evidence")):
            raise ValueError("Live source requires reviewed object kind and evidence")
        if not spec["meaning"] or not columns or spec["key"] not in columns:
            raise ValueError("Missing source meaning or key")
        for name, column in columns.items():
            ident(name)
            if not column["meaning"] or not column["type"]:
                raise ValueError("Missing approved column meaning or type")
            if column.get("timezone") not in (None, "unconfirmed", "UTC", "Asia/Tehran", "date_only"):
                raise ValueError("Invalid timezone confirmation")
        for field, codes in spec.get("codes", {}).items():
            if field not in columns or not isinstance(codes, dict):
                raise ValueError("Invalid option set")
        scope = spec.get("company")
        if scope:
            if scope["id"] not in columns or not scope["evidence"]:
                raise ValueError("Company scope must have review evidence")
            if "type" in scope and (scope["type"] not in columns or type(scope.get("value")) is not int):
                raise ValueError("Invalid company discriminator")
        sources[key] = spec
    for edge in data["relationships"]:
        source, target = sources[edge["from"]], sources[edge["to"]]
        if (edge["from_column"] not in source["columns"] or edge["to_column"] not in target["columns"]
                or edge["pilot_enabled"] is not True or not edge["evidence"]):
            raise ValueError("Invalid approved relationship")
        poly = edge.get("polymorphic")
        if poly and (poly["from_type_column"] not in source["columns"] or type(poly["to_type_value"]) is not int):
            raise ValueError("Invalid relationship discriminator")
    account = sources.get("account")
    if account and not {"AccountId", "Name"} <= account["columns"].keys():
        raise ValueError("Company lookup requires approved account identity columns")
    return Installation(data["installation"], data["database"], environment, sources,
                        tuple(data["relationships"]), data["excluded"])
