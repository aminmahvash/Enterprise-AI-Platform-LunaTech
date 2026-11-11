"""Display-only name lookups from the already registered owner grant."""
from dataclasses import replace
from uuid import UUID

from sqlglot import exp, parse_one

from app.text2sql.reader import ReadError
from app.text2sql.service import _approved, _record_sql
from app.text2sql.validation import MAX_ROWS, InvalidQuery, compile_query

MISSING = "نام در دسترس نیست"
TARGETS = {
    "account": ("AccountId", "Name"),
    "contact": ("ContactId", "FullName"),
    "incident": ("OwnerId", "OwnerIdName"),
    "transactioncurrency": ("TransactionCurrencyId", "CurrencyName", "ISOCurrencyCode"),
}


def display_catalog(installation, snapshot):
    sources = {}
    for key, candidates in TARGETS.items():
        spec = snapshot.sources.get(key, {})
        fields = spec.get("columns", ())
        available = tuple(name for name in candidates if name in fields)
        if len(available) >= 2 and available[0] == candidates[0]:
            sources[key] = dict(schema=spec["schema"], table=spec["physical_name"],
                                key=available[0], columns=dict.fromkeys(available))
    return replace(installation, sources=sources, relationships=())


def guid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


def display_table(query, result, catalog, principal, reader, trace, types, *, identity=None):
    tree = parse_one(query.sql, read="tsql")
    semantic = [part.unalias() for part in tree.expressions]
    fields = [(part.name if isinstance(part, exp.Column) else name).casefold()
              for name, part in zip(result.columns, semantic)]
    if len(fields) != len(result.columns):
        fields = [name.casefold() for name in result.columns]
    types_index = fields.index("customeridtype") if "customeridtype" in fields else None
    wanted = {}
    untyped = {}
    columns = list(result.columns)
    rows = [list(row) for row in result.rows]
    labels = {"customerid": "نام مشتری", "ownerid": "نام مالک",
              "transactioncurrencyid": "ارز", "accountid": "نام شرکت", "contactid": "نام مخاطب"}
    for j, field in enumerate(fields):
        if field in labels:
            columns[j] = labels[field]
        for row in rows:
            ident = guid(row[j])
            if not ident:
                continue
            if (identity is not None and ident == identity.id.casefold()
                    and field == ("ownerid" if identity.role == "owner" else "customerid")
                    and (field == "ownerid" or types_index is not None
                         and row[types_index] == identity.customer_type)):
                row[j] = identity.name
                continue
            key = {"ownerid": "incident", "transactioncurrencyid": "transactioncurrency",
                   "accountid": "account", "contactid": "contact"}.get(field)
            if field == "customerid" and types_index is not None:
                key = types.get(str(row[types_index]))
            if field == "customerid" and types_index is None:
                untyped.setdefault(ident, []).append((row, j))
            if key:
                wanted.setdefault(key, {}).setdefault(ident, []).append((row, j))
            if field not in labels:
                columns[j] = "شناسه"
            row[j] = MISSING
    for key in TARGETS:
        targets = {ident: list(cells) for ident, cells in wanted.get(key, {}).items()}
        if key in ("account", "contact"):
            for ident, cells in untyped.items():
                unresolved = [(row, j) for row, j in cells if row[j] == MISSING]
                if unresolved:
                    targets.setdefault(ident, []).extend(unresolved)
        if not targets:
            continue
        if key not in catalog.sources or not _approved(catalog, principal, (key,)):
            continue
        spec = catalog.sources[key]
        fields = tuple(spec["columns"])
        names = list(targets)[:MAX_ROWS]
        chunks = [names[i:i + 99] for i in range(0, len(names), 99)]
        resolved = {}
        try:
            for chunk in chunks:
                params = {f"p{i}": value for i, value in enumerate(chunk, 1)}
                marks = ", ".join(f":{name}" for name in params)
                fields_sql = ", ".join(f"[{name}]" for name in fields)
                statement = (f"SELECT DISTINCT TOP ({MAX_ROWS}) {fields_sql} FROM [{spec['schema']}].[{spec['table']}] "
                             f"WHERE [{spec['key']}] IN ({marks})")
                lookup = compile_query(statement, params, catalog, (key,))
                _record_sql(trace, "display_label", lookup)
                found = reader.execute(lookup, trace["request_id"], stage="display_label", limit=MAX_ROWS)
                if found.capped:
                    continue
                for row in found.rows:
                    if len(row) == len(fields) and (ident := guid(row[0])) in targets:
                        label = next((value for value in row[1:] if isinstance(value, str) and value.strip()), None)
                        if label:
                            resolved.setdefault(ident, set()).add(label)
        except (ReadError, InvalidQuery):
            continue
        for ident, choices in resolved.items():
            if len(choices) == 1:
                for row, j in targets[ident]:
                    row[j] = next(iter(choices))
    return {"columns": columns, "rows": rows}
