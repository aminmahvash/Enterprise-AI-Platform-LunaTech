"""Generate the schema card consumed by the Text-to-SQL agent.

Reads the *real* column names/types for Incident, Account, SystemUser (and any
other table already referenced by the deterministic tools) from
``INFORMATION_SCHEMA`` through the project's existing read-only
:class:`app.sql.client.SqlClient`, then writes a compact Persian-annotated
Markdown schema card to ``backend/app/sql_agent/schema.md``.

This script performs read-only ``SELECT`` queries only (via ``SqlClient``);
it never writes to the database. Run it whenever the CRM schema changes.

Usage (from the project root):
    backend\\.venv\\Scripts\\python.exe scripts\\generate_schema.py
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND = str(PROJECT_ROOT / "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

OUTPUT_PATH = PROJECT_ROOT / "backend" / "app" / "sql_agent" / "schema.md"

# Tables the deterministic tools already depend on (see
# app/services/incident_sql.py, app/services/sql_analytics.py) plus the two
# entities explicitly requested for the free-form SQL agent (Account,
# SystemUser). Kept in a fixed, human-reviewed order for a stable diff.
TARGET_TABLES = ("incident", "account", "systemuser")

# Persian descriptions for the columns the agent needs to reason about most.
# Keyed per-table because the SAME column name (Title, CreatedOn, StateCode,
# OwnerId, ...) means something different on Incident vs Account vs
# SystemUser; a single flat dict would silently overwrite the wrong meaning.
# Inner key = lower-cased column name (case-insensitive match against the
# live INFORMATION_SCHEMA result).
_COLUMN_NOTES: dict[str, dict[str, str]] = {
    "incident": {
        "ticketnumber": "شماره تیکت/کیس (شناسه قابل‌مشاهده برای کاربر، مثل CAS-00001-X1Y2Z3)",
        "title": "عنوان تیکت",
        "description": "شرح/متن تیکت",
        "createdon": "تاریخ و زمان ایجاد رکورد (UTC)",
        "modifiedon": "تاریخ و زمان آخرین تغییر رکورد (UTC)",
        "statecode": "وضعیت کلی رکورد (کد عددی؛ Dynamics: 0=Active, 1=Resolved, 2=Cancelled)",
        "statuscode": "وضعیت تفصیلی رکورد (کد عددی زیرمجموعه‌ی statecode)",
        "prioritycode": "اولویت تیکت (کد عددی؛ معمولاً 1=High, 2=Normal, 3=Low)",
        "customerid": "شناسهٔ GUID مشتری (Account) مرتبط با تیکت",
        "customeridname": "نام نمایشی مشتری (Account) مرتبط با تیکت",
        "ownerid": "شناسهٔ GUID کاربر/تیم مالک تیکت",
        "owneridname": "نام نمایشی مالک تیکت (کارشناس یا تیم پاسخ‌گو)",
        "resolveby": "مهلت تعیین‌شده برای حل تیکت (SLA)",
        "resolvebyslastatus": "وضعیت رعایت SLA حل تیکت",
        "new_resolvedate": "تاریخ حل واقعی تیکت (فیلد سفارشی new_)",
        "new_resolved": "پرچم بولی نشان‌دهندهٔ اینکه تیکت حل شده است یا نه (فیلد سفارشی)",
        "casetypecode": "نوع کیس (کد عددی)",
        "caseorigincode": "کانال ثبت تیکت (تلفن، ایمیل، وب و ...)",
        "primarycontactid": "شناسهٔ GUID تماس اصلی مرتبط با تیکت",
    },
    "account": {
        "accountid": "شناسهٔ GUID یکتای مشتری (Account)",
        "name": "نام مشتری/شرکت",
        "accountnumber": "شماره حساب/کد مشتری",
        "telephone1": "تلفن اصلی مشتری",
        "emailaddress1": "ایمیل اصلی مشتری",
        "statecode": "وضعیت مشتری (0=Active, 1=Inactive)",
        "statuscode": "وضعیت تفصیلی مشتری",
        "revenue": "درآمد سالانه مشتری (در صورت ثبت)",
        "numberofemployees": "تعداد کارمندان مشتری (در صورت ثبت)",
        "ownerid": "شناسهٔ GUID مالک رکورد مشتری",
        "owneridname": "نام نمایشی مالک رکورد مشتری",
        "createdon": "تاریخ ایجاد رکورد مشتری (UTC)",
        "modifiedon": "تاریخ آخرین تغییر رکورد مشتری (UTC)",
    },
    "systemuser": {
        "systemuserid": "شناسهٔ GUID یکتای کاربر سیستم (کارشناس/مالک)",
        "fullname": "نام کامل کاربر سیستم",
        "domainname": "نام کاربری دومین (ورود به سیستم)",
        "internalemailaddress": "ایمیل داخلی کاربر سیستم",
        "isdisabled": "پرچم بولی نشان‌دهندهٔ غیرفعال بودن کاربر",
        "businessunitid": "شناسهٔ GUID واحد سازمانی کاربر",
        "title": "عنوان شغلی کاربر",
    },
}

_TABLE_DESCRIPTIONS: dict[str, str] = {
    "incident": "تیکت/کیس CRM (Dynamics 365 Case). جدول اصلی برای سؤالات آماری/تحلیلی.",
    "account": "مشتری/شرکت (Dynamics 365 Account). برای نگاشت CustomerId/CustomerIdName استفاده می‌شود.",
    "systemuser": "کاربر سیستم / کارشناس (Dynamics 365 SystemUser). برای نگاشت OwnerId/OwnerIdName استفاده می‌شود.",
}

# Columns considered "key" for each table -- rendered first, with their
# Persian note, before the remaining (unannotated) columns of that table.
_KEY_COLUMNS: dict[str, tuple[str, ...]] = {
    "incident": (
        "TicketNumber", "Title", "Description", "CreatedOn", "ModifiedOn",
        "StateCode", "StatusCode", "PriorityCode", "CustomerId", "CustomerIdName",
        "OwnerId", "OwnerIdName", "ResolveBy", "new_Resolvedate", "new_Resolved",
        "CaseTypeCode", "CaseOriginCode", "PrimaryContactId",
    ),
    "account": (
        "AccountId", "Name", "AccountNumber", "Telephone1", "EMailAddress1",
        "StateCode", "StatusCode", "Revenue", "NumberOfEmployees",
        "OwnerId", "OwnerIdName", "CreatedOn", "ModifiedOn",
    ),
    "systemuser": (
        "SystemUserId", "FullName", "DomainName", "InternalEMailAddress",
        "IsDisabled", "BusinessUnitId", "Title",
    ),
}


def _fetch_table(client, database: str | None, requested: str) -> dict | None:
    real = client.resolve_table(requested, database=database)
    info = client.schema(real, database=database)
    if not info or not info.columns:
        print(f"[generate_schema] WARNING: table '{requested}' not found or has no columns; skipped.")
        return None
    return {
        "requested": requested,
        "real_name": real,
        "columns": info.columns,  # list of {"name", "type", "max_length", "nullable"}
    }


def _render_table(table_info: dict) -> str:
    name = table_info["real_name"]
    columns = table_info["columns"]
    by_lower = {c["name"].lower(): c for c in columns if c.get("name")}

    table_key = table_info["requested"].lower()
    key_names = _KEY_COLUMNS.get(table_key, ())
    key_lower = {k.lower() for k in key_names}
    notes = _COLUMN_NOTES.get(table_key, {})

    lines: list[str] = []
    lines.append(f"## dbo.{name}")
    desc = _TABLE_DESCRIPTIONS.get(table_key)
    if desc:
        lines.append(f"\n{desc}\n")
    lines.append(f"تعداد کل ستون‌ها: {len(columns)}\n")

    lines.append("### ستون‌های کلیدی\n")
    lines.append("| ستون | نوع داده | توضیح فارسی |")
    lines.append("|---|---|---|")
    ordered_key = [k for k in key_names if k.lower() in by_lower]
    for key_name in ordered_key:
        col = by_lower[key_name.lower()]
        note = notes.get(key_name.lower(), "")
        lines.append(f"| {col['name']} | {col.get('type') or ''} | {note} |")

    remaining = [c for c in columns if c.get("name") and c["name"].lower() not in key_lower]
    if remaining:
        lines.append("\n### سایر ستون‌ها (بدون توضیح تفصیلی)\n")
        lines.append("| ستون | نوع داده |")
        lines.append("|---|---|")
        for col in remaining:
            lines.append(f"| {col['name']} | {col.get('type') or ''} |")

    return "\n".join(lines)


def build_schema_markdown() -> str:
    from app.core.config import get_settings
    from app.sql.client import SqlClient

    settings = get_settings()
    client = SqlClient(settings)
    database = (settings.sql_default_database or settings.sql_database or "").strip() or None

    ping = client.ping()
    if ping.get("status") != "ok":
        raise RuntimeError(f"SQL Server unreachable: {ping.get('detail', ping.get('status'))}")

    parts: list[str] = []
    parts.append("# اسکیمای دیتابیس CRM برای عامل Text-to-SQL\n")
    parts.append(
        "این فایل به‌صورت خودکار توسط `scripts/generate_schema.py` از "
        f"`INFORMATION_SCHEMA` دیتابیس `{database or settings.sql_database}` "
        "تولید شده است. **دستی ویرایش نکنید** -- اسکریپت را دوباره اجرا کنید.\n"
    )
    parts.append(
        "این اسکیما فقط شامل جداولی است که ابزارهای قطعی فعلی پروژه از آن‌ها "
        "استفاده می‌کنند (Incident) به‌همراه دو جدول مرجع Account و SystemUser "
        "که برای نگاشت CustomerId/OwnerId لازم‌اند.\n"
    )

    for requested in TARGET_TABLES:
        info = _fetch_table(client, database, requested)
        if info is None:
            continue
        parts.append(_render_table(info))
        parts.append("")

    return "\n".join(parts).rstrip() + "\n"


def main() -> int:
    try:
        markdown = build_schema_markdown()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL generate_schema: {exc}")
        return 1

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(markdown, encoding="utf-8")
    print(f"PASS schema written to {OUTPUT_PATH} ({len(markdown)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
