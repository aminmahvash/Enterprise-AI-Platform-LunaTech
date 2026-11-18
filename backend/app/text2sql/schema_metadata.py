"""Read metadata with the already approved Reader. No customer rows are read here."""
from app.text2sql.metadata import COLUMNS, KEYS
from app.sql_agent.sql_budget import sql_category
from app.text2sql.reader import ReadError
from app.text2sql.validation import Query
from app.sql_agent.temporal_contract import format_temporal_display

UNAVAILABLE = "منبع متادیتا در دسترس نیست"
SOURCE_COLUMNS = "MetadataSchema.Attribute"
SOURCE_ENTITY = "MetadataSchema.Entity"
SOURCE_RELATIONSHIP = "MetadataSchema.Relationship"
EXCLUDED = ("Annotation", "AnnotationBase")
STANDARD_VIEWS = ("ActivityPointer", "PhoneCall", "Email", "Appointment", "Task", "Lead", "Quote", "SalesOrder",
                  "Invoice", "Product", "Contract", "Campaign", "BusinessUnit", "Team", "StringMap")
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
VISIBLE_VIEWS = f"""SELECT s.name AS [schema], o.name AS [name], RTRIM(o.type) AS [kind],
CASE WHEN {OBJECT_SELECT} = 1 THEN 'object' WHEN {READABLE} THEN 'column' ELSE 'none' END AS access
FROM sys.objects AS o JOIN sys.schemas AS s ON o.schema_id = s.schema_id
WHERE o.type = 'V' AND o.is_ms_shipped = 0
AND s.name = 'dbo' AND o.name NOT IN (?, ?) AND o.name <> 'FilteredAnnotation' AND RIGHT(o.name, 4) <> 'Base'"""


class SchemaError(ValueError):
    def __init__(self, message, *, reason_code="schema_validation", field="schema", conflicting_table=None):
        super().__init__(message)
        self.reason_code = reason_code
        self.field = field
        self.conflicting_table = conflicting_table

    def detail(self):
        return dict(message=str(self), reason_code=self.reason_code, field=self.field,
                    conflicting_table=self.conflicting_table)

    def at_source(self, source):
        message = str(self) if str(self).startswith(source) else f"{source} · {self}"
        return SchemaError(message, reason_code=self.reason_code, field=self.field,
                           conflicting_table=self.conflicting_table)


def quote(name):
    return "[" + name.replace("]", "]]") + "]"


def qualified(schema, table):
    return quote(schema) + "." + quote(table)


class SchemaMetadata:
    def __init__(self, reader, *, catalog=None, entity_codes=None):
        self.reader = reader
        self.catalog = catalog or {}
        self.entity_codes = dict(entity_codes or {})
        self.labels = {}
        self.observed_attributes = {}
        self.known_views = {name.casefold(): name for name in STANDARD_VIEWS}
        for key, info in self.catalog.get("metadata_only_entities", {}).items():
            codes = {entry.get("ObjectTypeCode") for entry in info.get("entity_metadata", ())
                     if type(entry.get("ObjectTypeCode")) is int}
            if len(codes) == 1:
                self.entity_codes.setdefault(key, codes.pop())
            attributes = {a["PhysicalName"].casefold(): a for a in info.get("attributes", ())
                          if isinstance(a.get("PhysicalName"), str)}
            self.observed_attributes[key] = attributes
            for physical, variant in info.get("variants", {}).items():
                schema, _, name = physical.partition(".")
                if schema == "dbo" and name.casefold() not in {"annotation", "filteredannotation"} and not name.casefold().endswith("base") and variant.get("sql_object_kind") == "VIEW":
                    self.known_views.setdefault(name.casefold(), name)
                    if title := info.get("description_fa"):
                        self.labels[name.casefold()] = title

    def rows(self, statement, args, request_id, limit=2048):
        with sql_category("metadata"):
            result = self.reader.execute(Query(statement, tuple(args), ()), request_id, stage="schema_metadata",
                                         limit=limit + 1)
        if result.capped or len(result.rows) > limit:
            raise SchemaError("تعداد ردیف‌های متادیتا از سقف درخواست عبور کرد.", reason_code="metadata_limit", field="metadata")
        return [dict(zip(result.columns, row)) for row in result.rows]

    def discover(self, search, offset, limit, request_id):
        names = tuple(self.known_views.values())
        marks = ", ".join("(CAST(? AS nvarchar(128)))" for _ in names)
        sql = f"""SELECT views.[schema], views.[name], views.[kind], views.access FROM (
            {VISIBLE_VIEWS}
            UNION ALL
            SELECT 'dbo', standard.[name], 'V',
                CASE WHEN HAS_PERMS_BY_NAME('[dbo].' + QUOTENAME(standard.[name]), 'OBJECT', 'SELECT') = 1
                     THEN 'object' ELSE 'none' END
            FROM (VALUES {marks}) AS standard([name])
            WHERE NOT EXISTS (
                SELECT 1 FROM sys.objects AS o JOIN sys.schemas AS s ON o.schema_id = s.schema_id
                WHERE s.name = 'dbo' AND o.name = standard.[name]
            )
        ) AS views
        WHERE CHARINDEX(?, views.[name]) > 0 OR ? = ''
        ORDER BY views.[schema], views.[name] OFFSET ? ROWS FETCH NEXT ? ROWS ONLY"""
        items = self.rows(sql, (*EXCLUDED, *names, search, search, offset, limit + 1), request_id, limit + 1)
        for item in items:
            item["title"] = self.labels.get(item["name"].casefold(), "")
        return {"items": items[:limit], "next_offset": offset + limit if len(items) > limit else None}

    def object(self, schema, table, rid):
        columns = self.rows(READABLE_COLUMNS, (schema, table, *EXCLUDED), rid)
        if not columns:
            raise PermissionError("هیچ ستون خوانایی برای این شیء تأیید نشد.")
        return columns

    def verify_projection(self, schema, table, names, rid):
        source = qualified(schema, table)
        if schema.casefold() != "dbo" or table.casefold().endswith("base") or table.casefold() in {"annotation", "filteredannotation"}:
            raise SchemaError(f"{source} · فعال‌سازی این شیء مجاز نیست.", reason_code="source_kind_forbidden", field="source")
        readable = {row["name"] for row in self.object(schema, table, rid) if row["Kind"].strip() == "V"}
        missing = set(names) - readable
        if missing:
            raise SchemaError(f"{source} · ستون‌های بدون دسترسی یا خارج از نما: {', '.join(sorted(missing))}", reason_code="column_permission", field=sorted(missing)[0])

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
                    raise SchemaError(f"{source} · خواندن ستون {name} با Reader تأیید نشد.", reason_code="column_permission", field=name) from None
            raise SchemaError(f"{source} · خواندن ستون‌های منتخب در یک SELECT تأیید نشد.", reason_code="projection_permission", field="columns") from None

    def available(self, source, rid):
        result = self.rows(PERM, (source,), rid, 1)
        return bool(result and result[0]["permitted"] == 1)

    def optional(self, source, required, query, params, rid):
        schema, table = source.split(".")
        statement = COLUMNS.replace("    ORDER BY c.column_id", f"    AND {COLUMN_SELECT}\n    ORDER BY c.column_id")
        columns = {item["name"] for item in self.rows(statement, (schema, table), rid)}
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
        primary = self.primary_key(schema, table, raw, rid, attributes=attributes)
        titles = self.attribute_labels(table, rid) if attributes is not None else {}
        attribute_by_name = {item["PhysicalName"].casefold(): item for item in (attributes or [])
                             if isinstance(item["PhysicalName"], str)}
        columns = {}
        for item in raw:
            data_type, length = item["DataType"].casefold(), item["max_length"]
            attribute = attribute_by_name.get(item["name"].casefold())
            system = bool(attribute and (attribute["IsCustomField"] == 0 and attribute["IsLogical"] == 1))
            name = item["name"]
            observed = self.observed_attributes.get(table.casefold(), {}).get(name.casefold(), {})
            sensitive = (observed.get("IsDataSourceSecret") in (True, 1) or observed.get("IsEncrypted") in (True, 1)
                         or any(fragment in name.casefold() for fragment in ("description", "notetext", "password", "secret", "token", "passwd", "credential")))
            title = titles.get(name.casefold())
            is_primary = name == primary["column"]
            columns[name] = dict(
                type=data_type, length=length, precision=item["precision"], scale=item["scale"],
                nullable=bool(item["is_nullable"]), system=system, selected=not system and not sensitive,
                sensitive=sensitive, title=title or name, title_verified=bool(title),
                long_text=data_type in {"text", "ntext"} or data_type in {"varchar", "nvarchar"}
                and (length == -1 or length > (2000 if data_type == "varchar" else 4000)),
                primary=is_primary, key_source=primary["source"] if is_primary else None,
            )
        return columns, attributes

    def primary_key(self, schema, table, raw, rid, *, attributes=None):
        readable = {item["name"].casefold(): item["name"] for item in raw}
        # Prefer the CRM entity definition when the Reader can see that field.
        entities = self.optional(SOURCE_ENTITY, ("Name", "PhysicalName", "PrimaryIdAttribute"),
            "SELECT PrimaryIdAttribute FROM MetadataSchema.Entity WHERE Name=? OR PhysicalName=?",
            (table, table), rid)
        candidates = {item["PrimaryIdAttribute"] for item in (entities or []) if item.get("PrimaryIdAttribute")}
        if not candidates:
            candidates = {item["PhysicalName"] for item in (attributes or [])
                          if item.get("IsPrimaryKey") == 1}
        evidence = "CRM PrimaryIdAttribute"
        if not candidates:
            keys = self.rows(KEYS, (schema, table if table.casefold().endswith("base") else table + "Base"), rid)
            candidates = {item["name"] for item in keys if item["is_primary_key"]}
            evidence = "Base primary key"
        if not candidates:
            candidates = {table + "Id"}
            evidence = "TableId convention"
        if len(candidates) != 1:
            raise SchemaError("کلید تک‌ستونی از متادیتا مشخص نشد.", reason_code="key_ambiguous", field="key")
        candidate = next(iter(candidates))
        name = readable.get(str(candidate).casefold())
        if name is None:
            # Tables without an observable key can still be inspected. Building
            # their projection reports the missing key with the exact candidate.
            return {"column": None, "source": evidence}
        return {"column": name, "source": evidence}

    def attribute_labels(self, table, rid):
        if not self.available("MetadataSchema.LocalizedLabel", rid):
            return {}
        rows = self.optional("MetadataSchema.LocalizedLabel", ("ObjectId", "ObjectColumnName", "LanguageId", "Label"),
            """SELECT a.PhysicalName, l.Label FROM MetadataSchema.LocalizedLabel AS l
            JOIN MetadataSchema.Attribute AS a ON a.AttributeId = l.ObjectId
            JOIN MetadataSchema.Entity AS e ON e.EntityId = a.EntityId
            WHERE l.LanguageId = 1065 AND l.ObjectColumnName = 'DisplayName' AND (e.Name = ? OR e.PhysicalName = ?)""",
            (table, table), rid)
        grouped = {}
        for row in rows or ():
            if isinstance(row["PhysicalName"], str) and isinstance(row["Label"], str) and row["Label"].strip():
                grouped.setdefault(row["PhysicalName"].casefold(), set()).add(row["Label"].strip())
        return {col: next(iter(values)) for col, values in grouped.items() if len(values) == 1}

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
        entity_code = self.entity_codes.get(table.casefold())
        if entity_code is None:
            entities = self.optional(SOURCE_ENTITY, ("ObjectTypeCode", "Name", "PhysicalName"),
                "SELECT ObjectTypeCode FROM MetadataSchema.Entity WHERE Name = ? OR PhysicalName = ?", (table, table), rid)
            if not entities or len(entities) != 1:
                return None
            entity_code = entities[0]["ObjectTypeCode"]
        names = {name.casefold(): name for name, info in columns.items()
                 if info["type"] in {"tinyint", "smallint", "int", "bigint", "bit"}}
        names.update({item["Name"].casefold(): column for item in (attributes or ()) for column in columns
                 if isinstance(item["Name"], str) and isinstance(item["PhysicalName"], str)
                 and item["PhysicalName"].casefold() == column.casefold()})
        for source in ("dbo.StringMapBase", "dbo.StringMap"):
            records = self.optional(source, ("ObjectTypeCode", "AttributeName", "AttributeValue", "Value", "LangId"),
                f"""SELECT AttributeName, AttributeValue, Value, LangId FROM {source}
                WHERE ObjectTypeCode = ? AND LangId IN (1065,1033)""",
                (entity_code,), rid)
            if records is not None:
                break
        else:
            return None
        grouped = {}
        for item in records:
            if not isinstance(item["AttributeName"], str) or not isinstance(item["Value"], str):
                continue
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

    def preview(self, schema, table, names, rid):
        self.verify_projection(schema, table, names, rid)
        columns, _ = self.columns(schema, table, rid)
        projection = ", ".join(quote(name) for name in names)
        rows = self.rows(f"SELECT TOP (5) {projection} FROM {qualified(schema, table)}", (), rid, 5)
        for row in rows:
            for name in names:
                if row[name] is None:
                    continue
                if columns[name]["type"] in {"money", "smallmoney"}:
                    row[name] = format(row[name], ",")
                elif name in {"CreatedOn", "ModifiedOn"} and columns[name]["type"] in {"datetime", "datetime2"}:
                    row[name] = format_temporal_display(row[name])
        return {"columns": names, "rows": rows}

    def entity_labels(self, rid):
        rows = self.optional(SOURCE_ENTITY, ("EntityId", "ObjectTypeCode"),
            """SELECT e.ObjectTypeCode, l.Label, l.LanguageId FROM MetadataSchema.Entity e
            JOIN MetadataSchema.LocalizedLabel l ON l.ObjectId=e.EntityId
            WHERE l.ObjectColumnName IN ('LocalizedName','DisplayName') AND l.LanguageId IN (1065,1033)""", (), rid)
        grouped = {}
        for row in rows or ():
            grouped.setdefault(str(row["ObjectTypeCode"]), {}).setdefault(row["LanguageId"], set()).add(row["Label"])
        result = {}
        for code, labels in grouped.items():
            choices = labels.get(1065) or labels.get(1033) or set()
            if len(choices) == 1:
                result[code] = next(iter(choices))
        return result

    def draft(self, schema, table, selected, rid):
        raw = self.object(schema, table, rid)
        available, attributes = self.columns(schema, table, rid, raw=raw)
        if not selected or not set(selected) <= available.keys():
            raise SchemaError("ستون‌های منتخب در متادیتای فعلی وجود ندارند.", reason_code="selection_invalid", field="columns")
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
                "keys": {"indexes": keys, "primary_attributes": [name for name, col in columns.items() if col["primary"]],
                         "primary_column": next((name for name, col in available.items() if col["primary"]), None),
                         "primary_source": next((col["key_source"] for col in available.values() if col["primary"]), None)},
                "relationships": relations, "regarding": regarding, "option_labels": options,
                "entity_labels": self.entity_labels(rid) if "RegardingObjectTypeCode" in columns else {},
                "money": {name: currency for name, col in columns.items() if col["type"] in {"money", "smallmoney"}},
                "unavailable": [source for source, data in ((SOURCE_COLUMNS, attributes), (SOURCE_RELATIONSHIP, relations),
                                ("dbo.StringMap / dbo.StringMapBase", options)) if data is None]}
