"""Reviewed installation catalog. Technical discovery never edits this file."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

from app.sql_agent.catalog import ActiveSourcesSnapshot, CatalogConfigError, require_pilot_data_access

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
            "active": {key: {"meaning": spec["meaning"], "codes": spec.get("codes", {})}
                       for key, spec in self.sources.items()},
            "pending": [name for name in self.excluded.get("sources", {})
                        if name.rsplit(".", 1)[-1].lower() not in BLOCKED],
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

    def engine_context(self, question, names=None):
        from app.core.text_normalization import normalize_text, quote_aware_detection

        def tokens(text):
            words = re.findall(r"[^\W\d_]+", normalize_text(text))
            return {re.sub(r"(?<=\w{3})(?:های|ها)$", "", word) for word in words}

        words = tokens(quote_aware_detection(question))
        index = {}
        scores = {}
        for key, spec in self.sources.items():
            physical = f"{spec['schema']}.{spec['table']}"
            index[key] = f"{physical}: {spec['meaning']}"
            labels = [key, spec["table"], spec["meaning"], *spec.get("synonyms", ())]
            labels.extend(column["meaning"] for column in spec["columns"].values())
            scores[key] = len(words & tokens(" ".join(labels)))
        if names is None:
            names = sorted(scores, key=lambda key: -scores[key])[:4]
        columns = {}
        for key in names:
            spec = self.sources[key]
            fields = []
            for name, column in spec["columns"].items():
                codes = spec.get("codes", {}).get(name, {})
                values = ", ".join(f"{value}={label}" for value, label in codes.items())
                suffix = f"; {values}" if values else ""
                fields.append(f"{name} [{column['type']}: {column['meaning']}{suffix}]")
            columns[key] = f"{spec['schema']}.{spec['table']}({', '.join(fields)})"
        return {
            "index": index,
            "columns": columns,
            "joins": [
                {field: edge[field] for field in
                 ("from", "from_column", "to", "to_column", "polymorphic") if field in edge}
                for edge in self.edges(names)
            ],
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
            masked_description = (environment == "live" and key == "account" and spec["schema"] == "dbo"
                                  and spec["table"] == "Account" and name == "Description"
                                  and column.get("display_only") == "mask_secrets")
            incident_description = (environment == "live" and key == "incident" and spec["schema"] == "dbo"
                                    and spec["table"] == "Incident" and name == "Description")
            if not (masked_description or incident_description):
                ident(name)
                if "display_only" in column:
                    raise ValueError("Unsupported masked projection")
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


def _edge_identity(edge):
    poly = edge.get("polymorphic") or {}
    return (edge.get("name"), edge["from"], edge["from_column"], edge["to"], edge["to_column"],
            poly.get("from_type_column"), str(poly.get("to_type_value")))


def bind_owner_installation(installation, snapshot, grant):
    """Narrow the reviewed projection to the existing immutable owner grant."""
    from app.sql_agent.formatter import approved_option_labels

    if installation.environment != "live":
        raise ValueError("Owner runtime requires a live catalog")
    require_pilot_data_access(replace(snapshot, access_grant=grant))
    approved_edges = {_edge_identity(edge) for edge in snapshot.relationships}
    sources = {}
    for name, spec in installation.sources.items():
        approved = snapshot.sources.get(name, {})
        if (spec["schema"], spec["table"]) != (approved.get("schema"), approved.get("physical_name")):
            continue
        columns = {k: v for k, v in spec["columns"].items() if k in approved["columns"]}
        # The owner verified the storage basis for this exact field in UI and SSMS.
        incident_created_utc = (name, spec["schema"], spec["table"]) == ("incident", "dbo", "Incident")
        if "CreatedOn" in columns and (incident_created_utc or approved.get("crm_semantics", {}).get("timezone") == "UTC"):
            columns["CreatedOn"] = {**columns["CreatedOn"], "timezone": "UTC"}
        if spec["key"] not in columns or name == "account" and "Name" not in columns:
            continue
        codes = {k: v for k, v in spec.get("codes", {}).items() if k in columns}
        for field in ("StateCode", "StatusCode"):
            if field in columns:
                observed = approved_option_labels(approved, field)
                if observed:
                    codes[field] = {str(code): label for code, label in observed.items()}
        sources[name] = {**spec, "columns": columns, "codes": codes,
                         "parent_required": bool(approved.get("parent_required"))}

    for spec in sources.values():
        if "CustomerIdType" in spec["columns"]:
            values = snapshot.entity_codes or {}
            codes = {str(values[key]): label for key, label in (("account", "شرکت"), ("contact", "مخاطب"))
                     if type(values.get(key)) is int}
            if len(codes) == 2:
                spec["codes"]["CustomerIdType"] = codes

    incident = sources.get("incident", {})
    if "StateCode" in incident.get("columns", ()):
        from app.sql_agent.pilot_contracts import incident_open_code

        try:
            open_code = incident_open_code(snapshot)
        except CatalogConfigError:
            pass
        else:
            incident["codes"]["StateCode"] = {**incident["codes"].get("StateCode", {}), str(open_code): "باز"}

    edges = tuple(edge for edge in installation.relationships
                  if _edge_identity(edge) in approved_edges
                  and edge["from_column"] in sources.get(edge["from"], {}).get("columns", {})
                  and edge["to_column"] in sources.get(edge["to"], {}).get("columns", {})
                  and (not edge.get("polymorphic") or edge["polymorphic"]["from_type_column"]
                       in sources[edge["from"]]["columns"]))
    for name, spec in sources.items():
        scope = spec.get("company")
        if not scope or name == "account":
            continue
        if not any(edge["from"] == name and edge["to"] == "account"
                   and edge["from_column"] == scope["id"]
                   and edge.get("polymorphic", {}).get("from_type_column") == scope.get("type")
                   and edge.get("polymorphic", {}).get("to_type_value") == scope.get("value") for edge in edges):
            spec.pop("company")
    return replace(installation, name=snapshot.catalog_version, sources=sources, relationships=edges)
