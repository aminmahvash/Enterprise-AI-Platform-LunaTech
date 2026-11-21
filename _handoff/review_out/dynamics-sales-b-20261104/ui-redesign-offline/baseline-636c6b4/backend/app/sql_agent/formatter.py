"""Build a Persian answer from SQL result rows -- no LLM involved.

Used for every non-analytical (numeric / count / average / sum / list /
table) question once the SQL has executed successfully. This keeps the
"one LLM call, one SQL execution" acceptance criterion true: nothing here
ever calls a model.
"""

from __future__ import annotations

import datetime
import re
from typing import Any

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _format_number(value: Any) -> str:
    """Thousands-separated Persian-friendly number rendering."""
    if isinstance(value, bool):
        return "درست" if value else "نادرست"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        if value.is_integer():
            return f"{int(value):,}"
        return f"{value:,.2f}"
    return str(value)


def _format_value(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _format_number(value)
    if isinstance(value, str) and _ISO_DATE_RE.match(value):
        return _format_date_string(value)
    if isinstance(value, datetime.datetime):
        from app.sql_agent.temporal_contract import format_temporal_display
        return format_temporal_display(value, is_date_only=False)
    if isinstance(value, datetime.date):
        return value.isoformat()
    return str(value)


def _format_date_string(value: str) -> str:
    """Render an ISO datetime/date string in a compact, readable form."""
    try:
        cleaned = value.strip()
        if "T" in cleaned or (" " in cleaned and ":" in cleaned):
            from app.sql_agent.temporal_contract import format_temporal_display
            return format_temporal_display(cleaned, is_date_only=False)
        return datetime.date.fromisoformat(cleaned).isoformat()
    except ValueError:
        return value


def _assumptions_line(assumptions: str | None) -> str:
    text = (assumptions or "").strip()
    return f"\nفرض: {text}" if text else ""


def _truncated_line(truncated: bool, total_hint: int | None, shown: int) -> str:
    if not truncated:
        return ""
    if total_hint and total_hint > shown:
        return f"\nنمایش {shown:,} مورد اول از {total_hint:,}."
    return f"\nنمایش {shown:,} مورد اول (نتیجه محدود شد)."


def format_answer(
    columns: list[str],
    rows: list[dict[str, Any]],
    truncated: bool = False,
    assumptions: str | None = None,
    total_hint: int | None = None,
) -> str:
    """Render rows/columns into a Persian answer string.

    - a single row with a single value  -> "نتیجه: X"
    - a single column, many rows        -> numbered Persian list
    - multiple columns                  -> Markdown table
    """
    if not rows:
        return "یافت نشد." + _assumptions_line(assumptions)

    if len(rows) == 1 and len(columns) == 1:
        value = rows[0].get(columns[0])
        return f"نتیجه: {_format_value(value)}" + _assumptions_line(assumptions)

    if len(columns) == 1:
        col = columns[0]
        lines = [f"{i}) {_format_value(r.get(col))}" for i, r in enumerate(rows, start=1)]
        text = "\n".join(lines)
        text += _truncated_line(truncated, total_hint, len(rows))
        text += _assumptions_line(assumptions)
        return text

    header = "| " + " | ".join(columns) + " |"
    separator = "| " + " | ".join("---" for _ in columns) + " |"
    body = [
        "| " + " | ".join(_format_value(r.get(c)) for c in columns) + " |"
        for r in rows
    ]
    text = "\n".join([header, separator, *body])
    text += _truncated_line(truncated, total_hint, len(rows))
    text += _assumptions_line(assumptions)
    return text


# ---------------------------------------------------------------------------
# answer_type-aware rendering (SQL-Agent JSON contract)
# ---------------------------------------------------------------------------
# Persian labels for the well-known CRM display fields; anything else keeps
# its own column name as the label.
_FIELD_LABELS: dict[str, str] = {
    "ticketnumber": "شماره تیکت",
    "title": "عنوان",
    "description": "شرح",
    "createdon": "تاریخ ثبت",
    "modifiedon": "آخرین تغییر",
    "createdbyname": "ثبت‌کننده",
    "createdby": "شناسه ثبت‌کننده",
    "ownerid": "شناسه مالک",
    "estimatedvalue": "مبلغ تخمینی (ریال)",
    "owneridname": "مالک",
    "customeridname": "مشتری",
    "customeridtype": "نوع مشتری",
    "subjectidname": "موضوع",
    "statecode": "وضعیت کلی",
    "statuscode": "جزئیات وضعیت",
    "accountid": "شناسه مشتری حقوقی",
    "contactid": "شناسه شخص",
    "incidentid": "شناسه تیکت",
    "opportunityid": "شناسه فرصت",
    "leadid": "شناسه سرنخ",
    "systemuserid": "شناسه کاربر CRM",
    "accountnumber": "کد مشتری",
    "name": "نام",
    "fullname": "نام کامل",
    "firstname": "نام",
    "lastname": "نام خانوادگی",
    "companyname": "نام شرکت",
    "subject": "عنوان",
    "prioritycode": "کد اولویت",
    "isdisabled": "غیرفعال بودن حساب",
    "invoicenumber": "شماره فاکتور",
    "totalamount": "مبلغ کل",
    "customername": "نام مشتری",
    "currencyname": "ارز",
    "ordernumber": "شماره سفارش",
    "quotenumber": "شماره پیش‌فاکتور",
    "isocurrencycode": "کد ارز",
    "priceperunit": "قیمت واحد",
    "quantity": "تعداد",
    "extendedamount": "مبلغ ردیف",
    "ticket_count": "تعداد تیکت",
}


def field_label(column: str) -> str:
    return _FIELD_LABELS.get(column.casefold(), column)


def approved_option_labels(spec, column):
    """One metadata contract for table cells and the filter-basis sentence."""
    info = spec.get('option_values', {}).get(column, {})
    labels, conflicts = {}, set()
    if (info.get('status') == 'observed_metadata_unambiguous'
            and type(info.get('language_id')) is int and info['language_id'] > 0):
        for item in info.get('values', ()):
            code, label = item.get('value'), item.get('label')
            if type(code) is not int or not isinstance(label, str) or not label.strip():
                continue
            if code in labels and labels[code] != label:
                conflicts.add(code)
            labels[code] = label
    return {code: label for code, label in labels.items() if code not in conflicts}


def prepared_display(columns, rows, spec, projection, option_labels=None):
    """Labels for a trusted prepared builder's existing projection mapping.

    Keep raw aliases, codes and values untouched. Never infer lineage from an
    arbitrary output alias or borrow another entity's option-set labels.
    """
    headings,values,notes={},{},[]
    for alias in columns:
        physical=projection.get(alias)
        if physical not in spec['columns']:continue
        headings[alias]=field_label(physical)
        if physical in ('CreatedOn','ModifiedOn'):
            verified=(physical=='CreatedOn' and spec.get('crm_semantics',{}).get('timezone')=='UTC' or
                physical=='ModifiedOn' and spec.get('semantic',{}).get('date_fields',{}).get('ModifiedOn',{}).get('storage_basis')=='UTC')
            if not verified:headings[alias]+=' (مبنای زمان تأیید نشده)'
        if physical=='CreatedOn' and spec.get('crm_semantics',{}).get('timezone')=='UTC':
            from app.sql_agent.temporal_contract import display_created
            headings[alias]='تاریخ ثبت (تهران)'
            values[alias]={str(row[alias]):display_created(row[alias],spec) for row in rows if row.get(alias)}
        if physical=='CreatedOn' and spec.get('temporary_raw_day',{}).get('enabled'):
            headings[alias]=spec['temporary_raw_day']['label']
            values.pop(alias,None)
        labels=(option_labels or {}).get(physical,approved_option_labels(spec,physical))
        if physical in ('StateCode','StatusCode','PriorityCode'):
            mapped={str(row[alias]):labels[row[alias]]+' (کد '+str(row[alias])+')'
                    for row in rows if type(row.get(alias)) is int and row[alias] in labels}
            if mapped:values[alias]=mapped
            if any(row.get(alias) is not None and row[alias] not in labels for row in rows):
                headings[alias]+=' (کد)'
                notes.append('برچسب معتبر برخی کدهای '+field_label(physical)+' در این پاسخ موجود نیست؛ کد اصلی نمایش داده می‌شود.')
    return dict(column_labels=headings,value_labels=values,display_notes=notes)


def result_display(sql: str, columns: list[str], rows: list[dict], snapshot) -> dict:
    """Supplement raw results using validated projection lineage, never aliases.

    No metadata query, source admission or status meaning is introduced here.
    Only one actual catalog source is mapped; expressions/ambiguous projections
    retain their original headings. Conflicting/unverified option labels stay
    numeric and are explicitly described as unavailable.
    """
    from sqlglot import parse_one, exp
    tree = parse_one(sql, read='tsql')
    if not isinstance(tree, exp.Select) or len(tree.expressions) != len(columns):
        return {}
    tables = list(tree.find_all(exp.Table))
    if len(tables) != 1:
        return {}
    table = tables[0]
    specs = [s for s in snapshot.sources.values() if s['physical_name'].casefold() == table.name.casefold()]
    if len(specs) != 1:
        return {}
    spec = specs[0]
    physical = {c.casefold(): c for c in spec['columns']}
    headings, values = {}, {}
    missing_status = False
    for output, projection in zip(columns, tree.expressions):
        value = projection.this if isinstance(projection, exp.Alias) else projection
        if isinstance(value, exp.Count):
            headings[output] = 'تعداد'
            continue
        if (not isinstance(value, exp.Column) or value.name.casefold() not in physical
                or value.table.casefold() not in ('', table.alias_or_name.casefold())):
            continue
        source_column = physical[value.name.casefold()]
        headings[output] = field_label(source_column)
        if source_column=='CreatedOn' and spec.get('crm_semantics',{}).get('timezone')=='UTC':
            from app.sql_agent.temporal_contract import display_created
            headings[output]='تاریخ ثبت (تهران)'
            values[output]={str(row[output]):display_created(row[output],spec) for row in rows if row.get(output)}
        if source_column.casefold() not in ('statecode', 'statuscode'):
            continue
        labels = approved_option_labels(spec, source_column)
        mapped = {}
        for row in rows:
            code = row.get(output)
            if code is None:
                continue
            if type(code) is int and code in labels:
                mapped[str(code)] = labels[code] + ' (کد ' + str(code) + ')'
            else:
                missing_status = True
        if mapped:
            values[output] = mapped
    display = {'column_labels': headings, 'value_labels': values}
    if missing_status:
        display['display_notes'] = ['برای برخی کدهای وضعیت، برچسب معتبر موجود نیست؛ کد اصلی نمایش داده شد.']
    return display


def _display_value(column, value, value_labels):
    if type(value) in (int,str):
        label = (value_labels or {}).get(column, {}).get(str(value))
        if isinstance(label, str):
            return label
    return _format_value(value)


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def format_value_answer(columns: list[str], rows: list[dict[str, Any]], entity: str | None = None, unit: str = "") -> str:
    """count / single_value: one scalar from the first result.

    When an entity is known, render «نام: مقدار واحد» instead of a bare
    «نتیجه: X» so the answer stays grounded.
    """
    if rows and columns:
        value = rows[0].get(columns[0])
        if value is not None:
            formatted = _format_value(value)
            if entity:
                return f"{entity}: {formatted} {unit}".rstrip()
            return f"نتیجه: {formatted}"
    return format_answer(columns, rows)


def format_record_answer(columns: list[str], rows: list[dict[str, Any]], column_labels=None, value_labels=None) -> str:
    """single_record: the first row rendered as labeled lines."""
    if not rows:
        return "یافت نشد."
    row = rows[0]
    lines = []
    for col in columns:
        label = (column_labels or {}).get(col, field_label(col))
        lines.append(f"{label}: {_display_value(col, row.get(col), value_labels)}")
    return "\n".join(lines)


def _table(columns: list[str], rows: list[dict[str, Any]], truncated: bool, column_labels=None, value_labels=None) -> str:
    if len(columns) == 1:
        col = columns[0]
        lines = [f"{i}) {_display_value(col, r.get(col), value_labels)}" for i, r in enumerate(rows, start=1)]
        return "\n".join(lines) + _truncated_line(truncated, None, len(rows))
    header = "| " + " | ".join((column_labels or {}).get(c, c) for c in columns) + " |"
    separator = "| " + " | ".join("---" for _ in columns) + " |"
    body = [
        "| " + " | ".join(_display_value(c, r.get(c), value_labels) for c in columns) + " |"
        for r in rows
    ]
    return "\n".join([header, separator, *body]) + _truncated_line(truncated, None, len(rows))


def format_results(answer_type: str, results: list[dict[str, Any]], entity: str | None = None, unit: str = "", *, allow_comparison: bool = True) -> str:
    """Render every query result of the batch according to ``answer_type``.

    ``results`` items: {"columns": [...], "rows": [...], "truncated": bool}.
    ``entity``/``unit`` label a single scalar answer («مائده خراسانی: ۷۵۶ تیکت»).
    Special case (rule R9): a single one-row, two-numeric-column result is
    rendered as a comparison with the difference computed here.
    """
    non_empty = [r for r in results if r.get("rows")]
    if not non_empty:
        return "یافت نشد."

    answer_type = (answer_type or "general").strip().lower()

    # R9 comparison: one result, one row, exactly two numeric columns.
    if allow_comparison and len(non_empty) == 1 and answer_type in ("list", "general"):
        columns = non_empty[0].get("columns") or []
        rows = non_empty[0].get("rows") or []
        if len(columns) == 2 and len(rows) == 1:
            a, b = rows[0].get(columns[0]), rows[0].get(columns[1])
            na, nb = _numeric(a), _numeric(b)
            if na is not None and nb is not None:
                left = _FIELD_LABELS.get(columns[0].lower(), columns[0])
                right = _FIELD_LABELS.get(columns[1].lower(), columns[1])
                diff = abs(na - nb)
                winner = left if na > nb else (right if nb > na else "هیچ‌کدام (مساوی)")
                return (
                    f"{left}: {_format_value(a)}\n"
                    f"{right}: {_format_value(b)}\n"
                    f"اختلاف: {_format_value(diff)}\n"
                    f"برتری با: {winner}"
                ) + _truncated_line(bool(non_empty[0].get("truncated")), None, len(rows))

    parts: list[str] = []
    for result in results:
        columns = result.get("columns") or []
        rows = result.get("rows") or []
        truncated = bool(result.get("truncated"))
        labels = result.get('column_labels')
        value_labels = result.get('value_labels')
        if not rows:
            continue
        if answer_type in ("count", "single_value"):
            if len(columns)==1 and len(rows)==1:
                parts.append(format_value_answer(columns, rows, entity=entity, unit=unit)
                             + _truncated_line(truncated, None, 1))
            else:
                # GROUP BY / multiple outputs are a table, not the first
                # value of the first row (which can itself be a status code).
                parts.append(_table(columns, rows, truncated, labels, value_labels))
        elif answer_type == "single_record":
            # The model's answer_type cannot shrink the actual result. Render
            # every returned row rather than describing the first as the whole.
            parts.append((format_record_answer(columns, rows, labels, value_labels) if len(rows)==1 else _table(columns, rows, False, labels, value_labels))
                         + _truncated_line(truncated, None, len(rows)))
        else:  # list / general
            parts.append(_table(columns, rows, truncated, labels, value_labels))
    return "\n\n".join(parts) if parts else "یافت نشد."
