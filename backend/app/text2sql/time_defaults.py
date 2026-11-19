"""The approved creation-time rule changes a turn projection, never stored schema."""
from dataclasses import replace


def creation_time_projection(installation):
    sources = {}
    for key, spec in installation.sources.items():
        columns = dict(spec["columns"])
        created = columns.get("CreatedOn")
        other_approved = any(name != "CreatedOn" and info.get("timezone") == "UTC"
                             for name, info in columns.items())
        if created and not other_approved and created.get("type", "").lower().split("(")[0] in {
                "datetime", "datetime2", "smalldatetime", "datetimeoffset", "date"}:
            columns["CreatedOn"] = {**created, "timezone": "UTC"}
        sources[key] = {**spec, "columns": columns}
    return replace(installation, sources=sources)
