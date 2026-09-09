"""Single source of truth for CRM entity/catalog constants.

Loads :file:`app/schema_catalog.json` once and exposes typed helpers. Every
code path that needs an entity ObjectTypeCode, the polymorphic Incident
customer mapping, or the relationship graph between tables reads it from here
-- no code number is hard-coded in any other file (the golden rule of the
schema catalog).

The JSON is a static, human-reviewed description of the *real* Dynamics 365
surface; :mod:`app.sql_agent.validator` turns it into a fail-closed allowlist
(each physical table/column referenced by generated SQL must exist here, and
each JOIN must follow an entry in :data:`relationships`).
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_CATALOG_PATH = Path(__file__).resolve().parent.parent / "schema_catalog.json"


@lru_cache
def load_catalog() -> dict[str, Any]:
    with _CATALOG_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def object_type_code(entity: str) -> int:
    """Return the Dynamics ObjectTypeCode for an entity name.

    Raises ``KeyError`` (fail-closed) for an unknown entity, so a typo can
    never silently map to a wrong entity.
    """
    codes = load_catalog().get("object_type_codes", {})
    return int(codes[entity.lower()])


def object_type_codes() -> dict[str, int]:
    return dict(load_catalog().get("object_type_codes", {}))


def incident_customer_config() -> dict[str, Any]:
    return dict(load_catalog().get("incident_customer", {}))


def is_incident_customer_polymorphic() -> bool:
    return bool(incident_customer_config().get("polymorphic"))


def incident_customer_type_column() -> str:
    return str(incident_customer_config().get("type_column") or "")


def incident_customer_targets() -> dict[str, str]:
    return dict(incident_customer_config().get("targets", {}))


def tables() -> dict[str, Any]:
    return dict(load_catalog().get("tables", {}))


def table(name: str) -> dict[str, Any] | None:
    spec = tables().get(name.lower())
    return dict(spec) if spec else None


def table_names() -> list[str]:
    return list(tables().keys())


def table_columns(table_name: str) -> list[str]:
    spec = table(table_name)
    if not spec:
        return []
    return [str(c) for c in spec.get("columns", [])]


def physical_name(name: str) -> str:
    """Resolve a catalog key (or physical name) to the physical table name.

    The catalog keys are lower-case logical names (``incident``, ``annotation``
    ...); the physical names are the real SQL Server object names (``Incident``,
    ``AnnotationBase`` ...). A query may reference either spelling; this helper
    normalises both to the canonical physical name.
    """
    if not name:
        return name
    spec = table(name)
    if spec:
        return str(spec.get("physical_name") or name)
    return name


def table_note(name: str) -> str:
    spec = table(name)
    return str(spec.get("note") or "") if spec else ""


def id_column(name: str) -> str:
    spec = table(name)
    return str(spec.get("id_column") or "") if spec else ""


def requires_parent(table_name: str) -> bool:
    spec = table(table_name)
    return bool(spec and spec.get("parent_required"))


def relationships() -> list[dict[str, Any]]:
    return list(load_catalog().get("relationships", []))


def relationships_for(from_table: str, to_table: str) -> list[dict[str, Any]]:
    """All catalog relationships linking ``from_table`` to ``to_table``.

    Direction-independent: a relationship entry ``from -> to`` is also a valid
    ``to -> from`` join for the validator (the entity key is shared either
    way).
    """
    out: list[dict[str, Any]] = []
    for rel in relationships():
        f = str(rel.get("from") or "").lower()
        t = str(rel.get("to") or "").lower()
        pair = {f, t}
        if pair == {from_table.lower(), to_table.lower()}:
            out.append(rel)
    return out


def database_name() -> str:
    return str(load_catalog().get("database") or "")


def reply_activity_type_codes() -> list[int]:
    """ActivityTypeCode values (ActivityPointerBase) that count as a reply.

    Noisy/system activity codes are excluded. The include-list is verified
    against live data and lives here in the catalog, not in code.
    """
    return [int(c) for c in load_catalog().get("reply_activity_type_codes", [])]


def optionset(name: str) -> dict[str, Any]:
    """Configuration for a single OptionSet decode (object/attribute + StringMap)."""
    return dict(load_catalog().get("optionset", {}).get(name, {}))


def stringmap_id_column(name: str) -> str:
    return str(optionset(name).get("id_column") or "AttributeValue")


def stringmap_label_column(name: str) -> str:
    return str(optionset(name).get("label_column") or "Value")
