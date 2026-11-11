"""Shared presentation for prepared and model-generated CRM result tables."""
from app.core.text_normalization import normalize_text
from app.sql_agent.incident_states import LABELS


HIDE = {"incidentid", "customeridtype"}
HEADINGS = {
    "ownerid": "نام مالک", "owneridname": "نام مالک", "مالک": "نام مالک", "نام مالک": "نام مالک",
    "customerid": "نام مشتری", "customeridname": "نام مشتری", "نام مشتری": "نام مشتری",
    "statecode": "وضعیت",
}
UNAVAILABLE = (None, "", "نام در دسترس نیست")


def _state_labels(codes):
    aliases = {name: "باز" for name in LABELS["open"]}
    aliases.update({name: "بسته" for name in LABELS["closed"]})
    return {str(code): aliases.get(normalize_text(label), label) for code, label in (codes or {}).items()}


def presentation(table, *, codes=None, identity=None, title=None):
    columns = table["columns"]
    rows = table["rows"]
    mappings = {}
    raw = [list(row) if not isinstance(row, dict) else [row.get(column) for column in columns] for row in rows]
    as_dict = bool(rows and isinstance(rows[0], dict))
    states = _state_labels(codes)
    source_to_heading = {}
    for index, column in enumerate(columns):
        key = column.casefold()
        if key in HIDE or key == "شناسه" and all(row[index] in UNAVAILABLE for row in raw):
            continue
        heading = HEADINGS.get(key, column)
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
                if key == "statecode" and str(cell) in states:
                    cell = states[str(cell)]
                if cell not in UNAVAILABLE:
                    value = cell
                    break
                if value is None:
                    value = cell
            values[heading] = value
        display.append(values if as_dict else list(values.values()))
    result = {**table, "columns": list(mappings), "rows": display}
    for metadata in ("column_labels", "value_labels"):
        if metadata in table:
            result[metadata] = {source_to_heading[key]: value for key, value in table[metadata].items()
                                if key in source_to_heading and key.casefold() not in HEADINGS}
    if title:
        result["title"] = title
    return result


def filtered_title(request, identity, visible, total):
    subject = "کارشناس" if identity.role == "owner" else "مشتری"
    domain = "تیکت‌های" if request.source == "incident" else "فاکتورهای"
    if request.opened:
        domain += " باز"
    heading = f"{domain} {subject} {identity.name}"
    if request.operation == "count":
        return "تعداد " + heading
    if request.operation == "sum":
        return "جمع مبلغ " + heading
    suffix = f"{visible} از {total}" if total is not None else f"{visible} مورد"
    return f"{heading} (نمایش {suffix})"
