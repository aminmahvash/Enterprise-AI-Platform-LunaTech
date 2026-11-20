"""Shared presentation for prepared and model-generated CRM result tables."""
from decimal import Decimal
import re

from sqlglot import exp, parse_one

from app.core.text_normalization import normalize_text
from app.sql_agent.formatter import field_label
from app.sql_agent.incident_states import LABELS
from app.sql_agent.temporal_contract import format_temporal_display
from app.text2sql.display_labels import guid


HIDE = {"incidentid", "accountid", "contactid", "invoiceid", "opportunityid", "leadid", "customeridtype"}
HEADINGS = {
    "ownerid": "نام مالک", "owneridname": "نام مالک", "مالک": "نام مالک", "نام مالک": "نام مالک",
    "customerid": "نام مشتری", "customeridname": "نام مشتری", "نام مشتری": "نام مشتری",
    "statecode": "وضعیت", "statuscode": "دلیل وضعیت",
    "telephone1": "تلفن اصلی", "telephone2": "تلفن دوم", "emailaddress1": "رایانامه",
    "address1_city": "شهر", "accountnumber": "شماره حساب",
    "ticketnumber": "شماره تیکت", "title": "عنوان", "createdon": "تاریخ ثبت",
    "invoicenumber": "شماره فاکتور", "totalamount": "مبلغ کل",
    "transactioncurrencyid": "ارز", "currencyname": "ارز", "isocurrencycode": "کد ارز",
    "name": "نام شرکت", "نام شرکت": "نام شرکت", "customername": "نام مشتری",
    "count": "تعداد", "totalcount": "تعداد", "ticketcount": "تعداد تیکت",
    "opencount": "تعداد باز", "closedcount": "تعداد بسته", "averageamount": "میانگین مبلغ",
}
UNAVAILABLE = (None, "", "نام در دسترس نیست")
DECIMAL_TEXT = re.compile(r"[-+]?\d+(?:\.\d+)?\Z")
DETAIL_FIELDS = {
    "opportunity": ("Name", "CustomerIdName", "EstimatedValue", "TransactionCurrencyId",
                    "StateCode", "CreatedOn"),
    "account": ("Name", "Telephone1", "Telephone2", "EMailAddress1", "Address1_City", "AccountNumber"),
    "incident": ("TicketNumber", "Title", "CustomerIdName", "CustomerId", "CustomerIdType",
                 "OwnerIdName", "StateCode", "CreatedOn"),
    "invoice": ("InvoiceNumber", "CustomerIdName", "CustomerId", "CustomerIdType",
                "TotalAmount", "TransactionCurrencyId", "CreatedOn"),
}


def detail_fields(source, columns):
    return tuple(field for field in DETAIL_FIELDS.get(source, ()) if field in columns)


def detail_projection(sql, source, spec):
    """Add approved display fields to a validated, one-table record list."""
    if source not in DETAIL_FIELDS:
        return sql
    tree = parse_one(sql, read="tsql")
    if not isinstance(tree, exp.Select) or any(tree.args.get(key) for key in
            ("with_", "joins", "group", "having", "distinct")):
        return sql
    origin = tree.args.get("from_")
    table = origin.this if origin else None
    if not isinstance(table, exp.Table) or (table.db.casefold(), table.name.casefold()) != (
            spec["schema"].casefold(), spec["table"].casefold()):
        return sql
    if not all(isinstance(item.unalias(), exp.Column) for item in tree.expressions):
        return sql
    physical = {item.unalias().name.casefold() for item in tree.expressions}
    output = {item.alias_or_name.casefold() for item in tree.expressions}
    for field in detail_fields(source, spec["columns"]):
        if field.casefold() not in physical | output:
            tree.append("expressions", exp.column(field, table=table.alias_or_name, quoted=True))
    return tree.sql(dialect="tsql")


def _state_labels(codes):
    aliases = {name: "باز" for name in LABELS["open"]}
    aliases.update({name: "بسته" for name in LABELS["closed"]})
    return {str(code): aliases.get(normalize_text(label), label) for code, label in (codes or {}).items()}


def presentation(table, *, codes=None, identity=None, title=None, spec=None, source=None, sql=None, whole_amounts=False):
    columns = table["columns"]
    rows = table["rows"]
    mappings = {}
    raw = [list(row) if not isinstance(row, dict) else [row.get(column) for column in columns] for row in rows]
    as_dict = bool(rows and isinstance(rows[0], dict))
    spec = spec or {}
    options = spec.get("codes", {})
    states = _state_labels(codes or options.get("StateCode")) if source in (None, "incident") else {
        str(code): label for code, label in options.get("StateCode", {}).items()}
    statuses = {str(code): label for code, label in options.get("StatusCode", {}).items()}
    fields = [column.casefold() for column in columns]
    measures = {}
    if sql:
        tree = parse_one(sql, read="tsql")
        if isinstance(tree, exp.Select) and len(tree.expressions) == len(columns):
            for index, item in enumerate(tree.expressions):
                part = item.unalias()
                if isinstance(part, exp.Column):
                    fields[index] = part.name.casefold()
                elif len(columns) == 1 and isinstance(part, exp.Count):
                    fields[index] = "count"
                elif (isinstance(part, (exp.Sum, exp.Avg)) and isinstance(part.this, exp.Column)
                      and part.this.name.casefold() == "totalamount"):
                    fields[index] = "totalamount" if isinstance(part, exp.Sum) else "averageamount"
                if isinstance(part, (exp.Sum, exp.Avg, exp.Min, exp.Max)) and isinstance(part.this, exp.Column):
                    physical = part.this
                    # The unit belongs to the physical measure, not to an alias devised by the model.
                    origin = tree.args.get("from_")
                    anchor = origin.this if origin else None
                    if isinstance(anchor, exp.Table) and (not physical.table and not tree.args.get("joins")
                            or physical.table.casefold() == anchor.alias_or_name.casefold()):
                        measures[index] = physical.name.casefold()
    source_to_heading = {}
    panel_labels = {name.casefold(): value for name, value in spec.get("panel_labels", {}).items()}
    column_info = {name.casefold(): info for name, info in spec.get("columns", {}).items()}
    decimal_columns, minute_columns, minute_aggregates = set(), set(), set()
    for index, (column, key) in enumerate(zip(columns, fields)):
        # A display lookup has already replaced the physical identifier with a name.
        if column in ("نام مشتری", "نام مالک", "نام شرکت", "نام مخاطب", "ارز"):
            key = column
        if key in HIDE or key == "شناسه" and all(row[index] in UNAVAILABLE for row in raw):
            continue
        if key not in ("customerid", "ownerid", "transactioncurrencyid") and any(guid(row[index]) for row in raw):
            continue
        heading = panel_labels.get(key) or HEADINGS.get(key, field_label(key) if key != column.casefold() else field_label(column))
        if source == "opportunity":
            heading = {"name": "نام فرصت", "estimatedvalue": "مبلغ تخمینی"}.get(key, heading)
        if key == "createdon" and spec:
            timezone = spec.get("columns", {}).get("CreatedOn", {}).get("timezone")
            heading += (" (تهران)" if timezone == "UTC" else " (شمسی، تاریخ ثبت‌شده)"
                        if source == "invoice" and whole_amounts else " (مبنای زمان تأیید نشده)")
        measure = measures.get(index, key)
        info = column_info.get(measure, {})
        if index in measures or info.get("type") in {"decimal", "numeric", "float", "real", "money", "smallmoney"}:
            decimal_columns.add(heading)
            if (normalize_text(str(info.get("unit", ""))) in {"minute", "minutes", "دقیقه"}
                    or "دقیقه" in re.findall(r"[^\W\d_]+", panel_labels.get(measure, ""))):
                minute_columns.add(heading)
                if index in measures:
                    minute_aggregates.add(heading)
        source_to_heading[column] = heading
        mappings.setdefault(heading, []).append((key, index))
    display = []
    for row in raw:
        values = {}
        for heading, members in mappings.items():
            value = None
            # Prefer an already approved display-name column over a resolved ID.
            for key, index in sorted(members, key=lambda item: item[0] in ("ownerid", "customerid")):
                cell = row[index]
                if identity and key in ("ownerid", "customerid") and str(cell).casefold() == identity.id.casefold():
                    cell = identity.name
                if guid(cell):
                    cell = "نام در دسترس نیست"
                if (isinstance(cell, str) and cell in spec.get("system_users", ())
                        and key in {name.casefold() for name in spec.get("person_columns", ())}):
                    cell += " (کاربر سیستمی)"
                if key in ("statecode", "statuscode") and type(cell) is int and not spec.get("panel_columns"):
                    labels = states if key == "statecode" else statuses
                    existing = table.get("value_labels", {}).get(columns[index], {}).get(str(cell))
                    label = labels.get(str(cell))
                    if label:
                        cell = f"{label} (کد {cell})"
                    elif isinstance(existing, str) and existing.endswith(f"(کد {cell})"):
                        cell = existing
                    else:
                        cell = f"کد {cell} (معادل تأیید نشده)"
                if spec.get("panel_columns") and type(cell) in (bool, int):
                    option_field = next((name for name in options if name.casefold() == key), None)
                    label = (options.get(option_field) or {}).get(str(int(cell)))
                    if label:
                        cell = label
                    elif option_field or key in {"statecode", "statuscode", "regardingobjecttypecode", "activitytypecode"}:
                        cell = "سایر" if key == "regardingobjecttypecode" else "نامشخص"
                time_info = next((info for name, info in spec.get("columns", {}).items() if name.casefold() == key), {})
                if cell and time_info.get("timezone") == "UTC" and time_info.get("type") in {"datetime", "datetime2", "smalldatetime", "datetimeoffset"}:
                    cell = format_temporal_display(cell)
                elif key == "createdon" and cell and source == "invoice" and whole_amounts:
                    cell = format_temporal_display(cell, is_date_only=True)
                if key in ("totalamount", "averageamount") and DECIMAL_TEXT.fullmatch(str(cell)):
                    cell = format(Decimal(str(cell)), ",.0f" if whole_amounts else ",f")
                    if "." in cell:
                        cell = cell.rstrip("0").rstrip(".")
                elif spec.get("panel_columns"):
                    field = next((name for name in spec.get("panel_columns", ()) if name.casefold() == key), None)
                    info = spec["columns"].get(field, {})
                    if info.get("type") in {"money", "smallmoney"} and DECIMAL_TEXT.fullmatch(str(cell)):
                        cell = format(Decimal(str(cell)), ",f")
                if cell not in UNAVAILABLE:
                    value = cell
                    break
                if value is None:
                    value = cell
            values[heading] = "ثبت نشده" if source == "account" and value in (None, "") else value
        display.append(values if as_dict else list(values.values()))
    result = {**table, "columns": list(mappings), "rows": display}
    for metadata in ("column_labels", "value_labels"):
        if metadata in table:
            result[metadata] = {source_to_heading[key]: value for key, value in table[metadata].items()
                                if key in source_to_heading and key.casefold() not in HEADINGS}
    if decimal_columns:
        result["decimal_columns"] = [name for name in mappings if name in decimal_columns]
    if minute_columns:
        result["minute_columns"] = [name for name in mappings if name in minute_columns]
    if minute_aggregates:
        result["minute_aggregates"] = [name for name in mappings if name in minute_aggregates]
    if title:
        result["title"] = title
    return result


def count_answer(source, value, *, identity=None, state=None):
    noun = {"incident": "تیکت", "invoice": "فاکتور", "account": "شرکت",
            "contact": "مخاطب", "opportunity": "فرصت", "lead": "سرنخ"}.get(source, "مورد")
    status = f" {state}" if state else ""
    subject = f" برای {identity.name}" if identity else ""
    return f"{value:,} {noun}{status}{subject} ثبت شده است."


def filtered_title(request, identity, visible, total):
    subject = "کارشناس" if identity.role == "owner" else "مشتری"
    domain = "تیکت‌های" if request.source == "incident" else "فاکتورهای"
    if request.opened:
        domain += " باز"
    elif request.closed:
        domain += " بسته"
    heading = f"{domain} {subject} {identity.name}"
    if request.operation == "count":
        return "تعداد " + heading
    if request.operation == "sum":
        return "جمع مبلغ " + heading
    suffix = f"{visible} از {total}" if total is not None else f"{visible} مورد"
    return f"{heading} (نمایش {suffix})"
