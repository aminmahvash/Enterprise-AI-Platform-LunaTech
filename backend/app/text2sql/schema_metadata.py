"""Read metadata with the already approved Reader. No customer rows are read here."""
from app.text2sql.metadata import COLUMNS, KEYS
from app.sql_agent.sql_budget import sql_category
from app.text2sql.reader import ReadError
from app.text2sql.validation import Query

UNAVAILABLE = "منبع متادیتا در دسترس نیست"
SOURCE_COLUMNS = "MetadataSchema.Attribute"
SOURCE_ENTITY = "MetadataSchema.Entity"
SOURCE_RELATIONSHIP = "MetadataSchema.Relationship"
EXCLUDED = ("Annotation", "AnnotationBase")
PERM = "SELECT HAS_PERMS_BY_NAME(?, 'OBJECT', 'SELECT') AS permitted"
# sys.columns may list denied columns too. Ask SQL Server about each
# subentity in one statement under the Reader's existing identity.
COLUMN_SELECT = """HAS_PERMS_BY_NAME(QUOTENAME(s.name) + '.' + QUOTENAME(o.name),
    'OBJECT', 'SELECT', c.name, 'COLUMN') = 1"""
OBJECT_SELECT = "HAS_PERMS_BY_NAME(QUOTENAME(s.name) + '.' + QUOTENAME(o.name), 'OBJECT', 'SELECT')"
READABLE = f"""{OBJECT_SELECT} = 1 OR EXISTS (
    SELECT 1 FROM sys.columns c WHERE c.object_id = o.object_id AND {COLUMN_SELECT}
)"""
READABLE_COLUMNS = COLUMNS.replace(
    "    ORDER BY c.column_id",
    f"    AND o.is_ms_shipped = 0 AND s.name <> 'MetadataSchema' AND o.name NOT IN (?, ?)\n"
    f"    AND {COLUMN_SELECT}\n    ORDER BY c.column_id",
)
INVENTORY = f"""SELECT s.name AS [schema], o.name AS [name], RTRIM(o.type) AS [kind],
CASE WHEN {OBJECT_SELECT} = 1 THEN 'object' ELSE 'column' END AS access
FROM sys.objects AS o JOIN sys.schemas AS s ON o.schema_id = s.schema_id
WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0
AND s.name <> 'MetadataSchema' AND o.name NOT IN (?, ?)
AND (CHARINDEX(?, o.name) > 0 OR ? = '')
AND ({READABLE})
ORDER BY s.name, o.name OFFSET ? ROWS FETCH NEXT ? ROWS ONLY"""


class SchemaError(ValueError):
    pass


def quote(name):
    return "[" + name.replace("]", "]]") + "]"


def qualified(schema, table):
    return quote(schema) + "." + quote(table)


class SchemaMetadata:
    def __init__(self, reader):
        self.reader = reader

    def rows(self, statement, args, request_id, limit=2048):
        with sql_category("metadata"):
            result = self.reader.execute(Query(statement, tuple(args), ()), request_id, stage="schema_metadata",
                                         limit=limit + 1)
        if result.capped or len(result.rows) > limit:
            raise SchemaError("تعداد ردیف‌های متادیتا از سقف درخواست عبور کرد.")
        return [dict(zip(result.columns, row)) for row in result.rows]

    def discover(self, search, offset, limit, request_id):
        items = self.rows(INVENTORY, (*EXCLUDED, search, search, offset, limit + 1), request_id, limit + 1)
        return {"items": items[:limit], "next_offset": offset + limit if len(items) > limit else None}

    def object(self, schema, table, rid):
        columns = self.rows(READABLE_COLUMNS, (schema, table, *EXCLUDED), rid)
        if not columns:
            raise PermissionError("هیچ ستون خوانایی برای این شیء تأیید نشد.")
        return columns

    def verify_projection(self, schema, table, names, rid):
        source = qualified(schema, table)
        if schema.casefold() != "dbo" or table.casefold().endswith("base") or table.casefold() in {"annotation", "annotationbase"}:
            raise SchemaError(f"{source} · فعال‌سازی این شیء مجاز نیست.")
        readable = {row["name"] for row in self.object(schema, table, rid) if row["Kind"].strip() == "V"}
        missing = set(names) - readable
        if missing:
            raise SchemaError(f"{source} · ستون‌های بدون دسترسی یا خارج از نما: {', '.join(sorted(missing))}")

        def probe(fields):
            projection = ", ".join(quote(name) for name in fields)
            self.rows(f"SELECT TOP (1) {projection} FROM {source}", (), rid, 1)

        try:
            probe(names)
        except ReadError as error:
            if error.code not in {"permission", "execution"}:
                raise
            for name in names:
                try:
                    probe([name])
                except ReadError:
                    raise SchemaError(f"{source} · خواندن ستون {name} با Reader تأیید نشد.") from None
            raise SchemaError(f"{source} · خواندن ستون‌های منتخب در یک SELECT تأیید نشد.") from None

    def available(self, source, rid):
        result = self.rows(PERM, (source,), rid, 1)
        return bool(result and result[0]["permitted"] == 1)

    def optional(self, source, required, query, params, rid):
        if not self.available(source, rid):
            return None
        schema, table = source.split(".")
        columns = {item["name"] for item in self.rows(COLUMNS, (schema, table), rid)}
        if not set(required) <= columns:
            return None
        try:
            return self.rows(query, params, rid)
        except ReadError as error:
            if error.code in {"permission", "execution"}:
                return None
            raise

    def attributes(self, table, rid):
        if not self.available(SOURCE_ENTITY, rid):
            return None
        return self.optional(SOURCE_COLUMNS, ("EntityId", "PhysicalName", "Name", "IsCustomField", "IsLogical", "IsPrimaryKey"),
            """SELECT a.PhysicalName, a.Name, a.IsCustomField, a.IsLogical, a.IsPrimaryKey
            FROM MetadataSchema.Attribute AS a JOIN MetadataSchema.Entity AS e ON e.EntityId = a.EntityId
            WHERE e.Name = ? OR e.PhysicalName = ?""", (table, table), rid)

    def columns(self, schema, table, rid, *, raw=None):
        if raw is None:
            raw = self.object(schema, table, rid)
        attributes = self.attributes(table, rid)
        attribute_by_name = {item["PhysicalName"].casefold(): item for item in (attributes or [])
                             if isinstance(item["PhysicalName"], str)}
        columns = {}
        for item in raw:
            data_type, length = item["DataType"].casefold(), item["max_length"]
            attribute = attribute_by_name.get(item["name"].casefold())
            system = bool(attribute and (attribute["IsCustomField"] == 0 and attribute["IsLogical"] == 1))
            columns[item["name"]] = dict(
                type=data_type, length=length, precision=item["precision"], scale=item["scale"],
                nullable=bool(item["is_nullable"]), system=system, selected=not system,
                long_text=data_type in {"text", "ntext"} or data_type in {"varchar", "nvarchar"}
                and (length == -1 or length > (2000 if data_type == "varchar" else 4000)),
                primary=bool(attribute and attribute["IsPrimaryKey"] == 1),
            )
        return columns, attributes

    def relationships(self, table, rid):
        if not self.available(SOURCE_ENTITY, rid) or not self.available(SOURCE_COLUMNS, rid):
            return None
        return self.optional(SOURCE_RELATIONSHIP,
            ("Name", "ReferencingEntityId", "ReferencedEntityId", "ReferencingAttributeId", "ReferencedAttributeId"),
            """SELECT r.Name AS [name], a.PhysicalName AS source_column, te.PhysicalName AS target_table,
                      ta.PhysicalName AS target_column, te.ObjectTypeCode AS target_type
            FROM MetadataSchema.Relationship AS r
            JOIN MetadataSchema.Entity AS se ON se.EntityId = r.ReferencingEntityId
            JOIN MetadataSchema.Entity AS te ON te.EntityId = r.ReferencedEntityId
            JOIN MetadataSchema.Attribute AS a ON a.AttributeId = r.ReferencingAttributeId
            JOIN MetadataSchema.Attribute AS ta ON ta.AttributeId = r.ReferencedAttributeId
            WHERE (se.Name = ? OR se.PhysicalName = ?) AND te.PhysicalName NOT IN (?, ?)""",
            (table, table, *EXCLUDED), rid)

    def option_labels(self, table, columns, attributes, rid):
        if attributes is None or not self.available(SOURCE_ENTITY, rid):
            return None
        entities = self.optional(SOURCE_ENTITY, ("ObjectTypeCode", "Name", "PhysicalName"),
            "SELECT ObjectTypeCode FROM MetadataSchema.Entity WHERE Name = ? OR PhysicalName = ?", (table, table), rid)
        if not entities or len(entities) != 1:
            return None
        names = {item["Name"].casefold(): column for item in attributes for column in columns
                 if isinstance(item["Name"], str) and isinstance(item["PhysicalName"], str)
                 and item["PhysicalName"].casefold() == column.casefold()}
        for source in ("dbo.StringMap", "dbo.StringMapBase"):
            records = self.optional(source, ("ObjectTypeCode", "AttributeName", "AttributeValue", "Value", "LangId"),
                f"""SELECT AttributeName, AttributeValue, Value, LangId FROM {source}
                WHERE ObjectTypeCode = ? AND LangId IN (1065,1033)""",
                (entities[0]["ObjectTypeCode"],), rid)
            if records is not None:
                break
        else:
            return None
        grouped = {}
        for item in records:
            field = names.get(item["AttributeName"].casefold())
            if field:
                key = (field, item["AttributeValue"])
                grouped.setdefault(key, {}).setdefault(item["LangId"], set()).add(item["Value"])
        options = {}
        for field, code in sorted(grouped):
            labels = grouped[field, code]
            language = 1065 if 1065 in labels else 1033
            choices = labels[language]
            if len(choices) == 1:
                options.setdefault(field, []).append({"code": code, "label": next(iter(choices)),
                                                      "language": "فارسی" if language == 1065 else "انگلیسی"})
        return options

    def draft(self, schema, table, selected, rid):
        raw = self.object(schema, table, rid)
        available, attributes = self.columns(schema, table, rid, raw=raw)
        if not selected or not set(selected) <= available.keys():
            raise SchemaError("ستون‌های منتخب در متادیتای فعلی وجود ندارند.")
        columns = {name: available[name] for name in selected}
        keys = [key for key in self.rows(KEYS, (schema, table), rid) if key["name"] in columns]
        relations = self.relationships(table, rid)
        if relations is not None:
            relations = sorted((rel for rel in relations if rel["source_column"] in columns),
                               key=lambda rel: (rel["name"], rel["target_table"], rel["target_column"]))
        options = self.option_labels(table, columns, attributes, rid)
        regarding = None
        if {"RegardingObjectId", "RegardingObjectTypeCode"} <= columns.keys():
            regarding = {"lookup": "RegardingObjectId", "discriminator": "RegardingObjectTypeCode"}
        currency = next((rel["source_column"] for rel in (relations or [])
                         if rel["target_table"].casefold() in {"transactioncurrency", "transactioncurrencybase"}), None)
        return {"schema": schema, "table": table, "columns": columns, "readable_columns": sorted(available),
                "keys": {"indexes": keys, "primary_attributes": [name for name, col in columns.items() if col["primary"]]},
                "relationships": relations, "regarding": regarding, "option_labels": options,
                "money": {name: currency for name, col in columns.items() if col["type"] in {"money", "smallmoney"}},
                "unavailable": [source for source, data in ((SOURCE_COLUMNS, attributes), (SOURCE_RELATIONSHIP, relations),
                                ("dbo.StringMap / dbo.StringMapBase", options)) if data is None]}
