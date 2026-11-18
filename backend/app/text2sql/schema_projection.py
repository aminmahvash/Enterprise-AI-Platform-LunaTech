"""Compile owner-selected Reader columns without rewriting the reviewed installation."""
from dataclasses import replace

from app.text2sql.catalog import ident
from app.text2sql.schema_metadata import SchemaError, qualified
from app.text2sql.validation import InvalidQuery, compile_query

# Relationships explicitly reviewed for the owner schema panel. They become
# usable only with both physical sources and both keys in the active projection.
OWNER_LOOKUPS = (
    ("incident", "OwnerId", "systemuser", "SystemUserId"),
    ("contact", "ParentCustomerId", "account", "AccountId"),
)


def _source(key, baseline, approved, structure, proposal):
    fields = structure["columns"]
    allowed = set(approved["columns"])
    if denied := fields.keys() - allowed:
        raise SchemaError("ستون‌های خارج از مجوز ثبت‌شدهٔ مالک: " + "، ".join(sorted(denied)), reason_code="column_outside_scope", field=sorted(denied)[0])
    names = dict(baseline.get("columns", {}))
    options = dict(baseline.get("codes", {}))
    labels = proposal.get("columns", {})
    for name, info in fields.items():
        title = labels.get(name, info.get("title", name))
        if not title.strip():
            raise SchemaError(f"عنوان ستون {name} خالی است.", reason_code="column_title_empty", field=name)
        if name not in names:
            try:
                ident(name)
            except ValueError:
                raise SchemaError(f"ستون {name} در کاتالوگ پرس‌وجو قابل ثبت نیست.", reason_code="column_identifier_invalid", field=name) from None
            names[name] = {"meaning": title, "type": info["type"]}
            if info["type"] in {"datetime", "datetime2", "smalldatetime", "datetimeoffset"}:
                names[name]["timezone"] = "UTC"
        rows = (structure.get("option_labels") or {}).get(name, ())
        if name not in options and rows:
            options[name] = {str(row["code"]): row["label"] for row in rows}
    for name, values in proposal.get("value_labels", {}).items():
        if name in baseline.get("codes", {}) and any(baseline["codes"][name].get(code) != label for code, label in values.items()):
            raise SchemaError("برچسب قواعد کاتالوگ پایه بازنویسی نمی‌شود.", reason_code="base_protected", field=name)
        options[name] = {**options.get(name, {}), **values}
    if "RegardingObjectTypeCode" in fields:
        options["RegardingObjectTypeCode"] = structure.get("entity_labels", {})
    resolved_key = structure.get("keys", {}).get("primary_column")
    if baseline.get("key") and resolved_key and baseline["key"] != resolved_key:
        raise SchemaError("کلید متادیتا با کلید کاتالوگ پایه سازگار نیست.", reason_code="key_conflict",
                          field=resolved_key, conflicting_table=baseline.get("table"))
    key_column = baseline.get("key") or resolved_key or approved["id_column"]
    if not key_column:
        raise SchemaError("ستون کلید از متادیتای خوانا مشخص نشد.", reason_code="key_unresolved", field="key")
    if key_column not in names:
        raise SchemaError(f"ستون کلید {key_column} باید انتخاب شود.", reason_code="key_not_selected", field=key_column)
    if key == "systemuser" and names.get("IsDisabled", {}).get("type") == "bit":
        options.setdefault("IsDisabled", {"0": "فعال", "1": "غیرفعال"})
    return {**baseline, "schema": structure["schema"], "table": structure["table"],
            "key": key_column, "meaning": baseline.get("meaning") or proposal.get("table_title") or structure["table"],
            "object_kind": "view", "columns": names, "codes": options,
            "panel_columns": tuple(fields), "panel_labels": labels,
            "panel_title": proposal.get("table_title", ""),
            "panel_synonyms": tuple(proposal.get("synonyms", ())),
            "panel_guidance": proposal.get("guidance", ""),
            "system_users": tuple(proposal.get("system_users", ())),
            "person_columns": tuple(proposal.get("person_columns", ()))}


def compile_installation(base, snapshot, overlays):
    if not overlays:
        return base
    sources = dict(base.sources)
    approved = {qualified(spec["schema"], spec["physical_name"]): (key, spec)
                for key, spec in snapshot.sources.items()}
    changed = {}
    for physical, value in overlays.items():
        structure, proposal = value["structure"], value["proposal"]
        if physical not in approved:
            raise SchemaError(f"{physical} · این نما در محدودهٔ ثبت‌شدهٔ مالک نیست.", reason_code="source_outside_scope", field="source")
        key, grant = approved[physical]
        name = structure["table"]
        try:
            ident(key)
            ident(structure["table"])
            spec = _source(key, sources.get(key, {}), grant, structure, proposal)
            for name in structure["columns"]:
                compile_query(f"SELECT TOP (1) [{name}] FROM {physical}", {},
                              replace(base, sources={key: spec}, relationships=()), (key,))
        except (InvalidQuery, ValueError) as error:
            if isinstance(error, SchemaError):
                raise error.at_source(physical) from None
            raise SchemaError(f"{physical} · کامپایل ساختار یا ستون {name} تأیید نشد.", reason_code="column_compile_rejected", field=name) from None
        sources[key] = spec
        changed[key] = structure

    edges = list(base.relationships)
    physical_keys = {spec["table"].casefold(): key for key, spec in sources.items()}

    def add(source, field, target, target_field, evidence, polymorphic=None):
        if (source == target or field not in sources.get(source, {}).get("columns", {})
                or target_field != sources.get(target, {}).get("key")):
            return
        if any((edge["from"], edge["from_column"], edge["to"], edge["to_column"]) ==
               (source, field, target, target_field) for edge in edges):
            return
        edges.append({"name": f"{source}_{field}_{target}", "from": source, "from_column": field,
                      "to": target, "to_column": target_field, "pilot_enabled": True,
                      "evidence": evidence, **({"polymorphic": polymorphic} if polymorphic else {})})

    for key, structure in changed.items():
        grouped = {}
        for rel in structure.get("relationships") or ():
            grouped.setdefault(rel["source_column"], []).append(rel)
        for field, relations in grouped.items():
            for rel in relations:
                target = physical_keys.get(rel["target_table"].casefold().removesuffix("base"))
                if not target:
                    continue
                polymorphic = None
                if len(relations) > 1:
                    discriminator = field + "Type"
                    if discriminator not in sources[key]["columns"] or type(rel.get("target_type")) is not int:
                        continue
                    polymorphic = {"from_type_column": discriminator, "to_type_value": rel["target_type"]}
                add(key, field, target, rel["target_column"], "CRM Relationship metadata", polymorphic)
    for source, field, target, target_field in OWNER_LOOKUPS:
        if source in changed or target in changed:
            add(source, field, target, target_field, "Owner-reviewed schema panel relationship")
    return replace(base, sources=sources, relationships=tuple(edges))
