"""Read-only aggregate statistics for the sales demo scope (no PII).

Entities: Quote / QuoteDetail, SalesOrder / SalesOrderDetail,
Invoice / InvoiceDetail.

Contract:
  * Only aggregate SELECTs through the project's allowed read path
    (``SqlClient.exec_readonly`` -> ``validate_select`` + ApplicationIntent=ReadOnly).
  * Load limits: statement timeout, small row caps, sequential queries with
    short pauses; GROUP BY outputs are bounded by statecode/value cardinality.
  * Output contains counts, dates and status labels ONLY. No customer names,
    no GUIDs, no document descriptions, no per-document amounts, no
    connection details or credentials.
  * Anything not extractable is reported as «نامشخص» with the reason.

Run from the repository root:
    backend\\.venv\\Scripts\\python.exe scripts/sales_demo_stats.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.sql.client import SqlClient  # noqa: E402

# Load limits for this environment (agent.md: unbounded queries are forbidden).
STMT_TIMEOUT = 25          # seconds per statement
ROW_CAP = 200              # rows per result set
PAUSE_SECONDS = 0.4        # pause between statements
LABEL_LANGS = (1033, 1065) # English (platform default) then Persian

HEADERS = ("Quote", "SalesOrder", "Invoice")
DETAILS = ("QuoteDetail", "SalesOrderDetail", "InvoiceDetail")
ALL6 = HEADERS + DETAILS
KEY_COLS = {  # header PK (also the FK on its detail table)
    "Quote": "QuoteId",
    "SalesOrder": "SalesOrderId",
    "Invoice": "InvoiceId",
}

UNKNOWN = "نامشخص"

_settings = get_settings()
CLIENT = SqlClient(_settings)
DATABASE = (_settings.sql_default_database or _settings.sql_database or "").strip() or None

report: dict = {"entities": {}, "meta": {}}
_query_errors: list[str] = []


def qualified(physical: str) -> str:
    return CLIENT.qualified_table(physical, database=DATABASE)


def q(label: str, sql: str, *, timeout: int = STMT_TIMEOUT, rows: int = ROW_CAP):
    """Run one bounded read-only aggregate; list[dict] or None on error."""
    time.sleep(PAUSE_SECONDS)
    try:
        result = CLIENT.exec_readonly(sql, max_rows=rows, timeout=timeout)
        return list(result.get("rows") or [])
    except Exception as exc:  # noqa: BLE001 - record reason, never fail the run
        _query_errors.append(f"{label}: {type(exc).__name__}")
        return None


# ---------------------------------------------------------------- 1) discovery
def discover() -> dict[str, str]:
    """Physical table names for the six entities (catalog has no sales tables)."""
    rows = q(
        "discover_tables",
        "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
        "WHERE TABLE_TYPE = 'BASE TABLE' AND ("
        "TABLE_NAME LIKE 'Quote%' OR TABLE_NAME LIKE 'SalesOrder%' "
        "OR TABLE_NAME LIKE 'Invoice%')",
    )
    found = {r["TABLE_NAME"] for r in rows} if rows else set()
    out: dict[str, str] = {}
    for logical in ALL6:
        for candidate in (f"{logical}Base", logical):
            if candidate in found:
                out[logical] = candidate
                break
        else:
            out[logical] = ""
    return out


physical = discover()

for logical in ALL6:
    entry = {"logical_name": logical, "physical_name": physical.get(logical) or UNKNOWN}
    if not entry["physical_name"]:
        entry["reason"] = "جدول در INFORMATION_SCHEMA پیدا نشد (محدودیت دسترسی login یا نام دیگر)"
    report["entities"][logical] = entry

# ObjectTypeCode per entity from EntityView (metadata, no PII).
_otc_rows = q(
    "entityview_otc",
    "SELECT Name, ObjectTypeCode FROM EntityView "
    "WHERE Name IN ('Quote','QuoteDetail','SalesOrder','SalesOrderDetail',"
    "'Invoice','InvoiceDetail')",
) or []
OTC = {r["Name"]: int(r["ObjectTypeCode"]) for r in _otc_rows
       if r.get("Name") and r.get("ObjectTypeCode") is not None}

# --------------------------------------------------- 2) counts / createdon span
for logical in ALL6:
    entry = report["entities"][logical]
    phys = physical.get(logical)
    if not phys:
        entry.update(record_count=UNKNOWN, createdon_min=UNKNOWN, createdon_max=UNKNOWN)
        continue
    tbl = qualified(phys)
    cols = q(f"columns_{logical}",
             f"SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
             f"WHERE TABLE_NAME = '{phys}'")
    colnames = {c["COLUMN_NAME"].lower() for c in cols} if cols else set()
    entry["_columns"] = sorted(colnames)
    if "createdon" in colnames:
        row = (q(f"span_{logical}",
                 f"SELECT COUNT(*) AS record_count, MIN(CreatedOn) AS createdon_min, "
                 f"MAX(CreatedOn) AS createdon_max FROM {tbl}") or [{}])[0]
        entry["record_count"] = row.get("record_count", UNKNOWN)
        entry["createdon_min"] = str(row.get("createdon_min") or UNKNOWN)
        entry["createdon_max"] = str(row.get("createdon_max") or UNKNOWN)
    else:
        row = (q(f"count_{logical}",
                 f"SELECT COUNT(*) AS record_count FROM {tbl}") or [{}])[0]
        entry["record_count"] = row.get("record_count", UNKNOWN)
        entry["createdon_min"] = UNKNOWN
        entry["createdon_max"] = UNKNOWN
        entry["createdon_note"] = "فیلد CreatedOn روی این جدول وجود ندارد"

# ------------------------------------------- 3) header-only statecode breakdown
sm_tbl = qualified("StringMapBase")


def statecode_labels(entity: str) -> dict[int, str]:
    """statecode -> label from StringMap via ObjectTypeCode (this install's own
    labels; StringMapBase has no EntityName/ObjectTypeName columns here)."""
    otc = OTC.get(entity)
    if otc is None:
        return {}
    rows = q(f"labels_{entity}",
             f"SELECT AttributeValue AS statecode, Value AS label, LangId FROM {sm_tbl} "
             f"WHERE ObjectTypeCode = {int(otc)} AND AttributeName = 'statecode' "
             f"AND LangId IN ({', '.join(str(l) for l in LABEL_LANGS)})")
    if rows is None:
        return {}
    labels: dict[int, str] = {}
    for r in sorted(rows, key=lambda x: LABEL_LANGS.index(int(x.get("LangId")))
                    if x.get("LangId") in LABEL_LANGS else 999):
        if r.get("statecode") is None:
            continue
        labels.setdefault(int(r["statecode"]), str(r["label"] or ""))
    return labels


for logical in HEADERS:
    entry = report["entities"][logical]
    phys = physical.get(logical)
    if not phys:
        entry["statecode_counts"] = UNKNOWN
        continue
    tbl = qualified(phys)
    cols = set(entry.get("_columns") or [])

    if "statecode" in cols:
        rows = q(f"state_{logical}",
                 f"SELECT statecode, COUNT(*) AS n FROM {tbl} GROUP BY statecode")
        labels = statecode_labels(logical)
        if rows is None:
            entry["statecode_counts"] = UNKNOWN
        else:
            entry["statecode_counts"] = [
                {"statecode": r.get("statecode"),
                 "label": labels.get(int(r.get("statecode")), UNKNOWN),
                 "count": r.get("n")}
                for r in rows
            ]
        if labels:
            entry["statecode_label_source"] = "StringMapBase (LangId 1033/1065)"
        else:
            entry["statecode_label_note"] = (
                "عنوان statecode در StringMapBase برای این موجودیت پیدا نشد"
            )
    else:
        entry["statecode_counts"] = UNKNOWN
        entry["statecode_note"] = "فیلد statecode وجود ندارد"

    if "transactioncurrencyid" in cols:
        row = (q(f"cur_{logical}",
                 f"SELECT COUNT(DISTINCT TransactionCurrencyId) AS distinct_currencies, "
                 f"SUM(CASE WHEN TransactionCurrencyId IS NULL THEN 1 ELSE 0 END) AS missing_currency "
                 f"FROM {tbl}") or [{}])[0]
        entry["distinct_currencies"] = row.get("distinct_currencies", UNKNOWN)
        entry["missing_currency"] = row.get("missing_currency", UNKNOWN)
    else:
        entry["distinct_currencies"] = UNKNOWN
        entry["missing_currency"] = UNKNOWN
        entry["currency_note"] = "فیلد TransactionCurrencyId وجود ندارد"

    if "customerid" in cols:
        row = (q(f"cust_{logical}",
                 f"SELECT SUM(CASE WHEN CustomerId IS NULL THEN 1 ELSE 0 END) AS missing_customer "
                 f"FROM {tbl}") or [{}])[0]
        entry["missing_customer"] = row.get("missing_customer") or 0
    else:
        entry["missing_customer"] = UNKNOWN
        entry["customer_note"] = "فیلد CustomerId وجود ندارد"

# ------------------------------------- 4) header documents without any detail
for h, d in zip(HEADERS, DETAILS):
    entry = report["entities"][h]
    hp, dp = physical.get(h), physical.get(d)
    id_col = KEY_COLS[h]
    if not hp or not dp:
        entry["documents_without_details"] = UNKNOWN
        entry["no_detail_note"] = "جدول سربرگ یا قلم پیدا نشد"
        continue
    hcols = {c.lower() for c in (entry.get("_columns") or [])}
    dcols = {c.lower() for c in (report["entities"][d].get("_columns") or [])}
    # Join key: the header PK doubles as the FK column on the detail table.
    if id_col.lower() not in hcols or id_col.lower() not in dcols:
        entry["documents_without_details"] = UNKNOWN
        entry["no_detail_note"] = "ستون کلید سربرگ/قلم پیدا نشد"
        continue
    row = (q(f"orphans_{h}",
             f"SELECT COUNT(*) AS n FROM {qualified(h)} h "
             f"WHERE h.[{id_col}] IS NOT NULL AND NOT EXISTS ("
             f"SELECT 1 FROM {qualified(dp)} d WHERE d.[{id_col}] = h.[{id_col}])")
           or [{}])[0]
    entry["documents_without_details"] = row.get("n", UNKNOWN)


# ------------------------------------------------------------ 5) meta questions
# 5a) Dynamics version (BuildVersion holds Major/Minor/Revision/BuildNumber,
#     there is no single "Version" column in this install)
version = None
rows = q("ver_BuildVersion",
         "SELECT TOP 1 MajorVersion, MinorVersion, Revision, BuildNumber "
         "FROM [dbo].[BuildVersion]", timeout=10, rows=1)
if rows and rows[0].get("MajorVersion") is not None:
    r0 = rows[0]
    version = "{}.{}.{}.{}".format(
        r0.get("MajorVersion"), r0.get("MinorVersion"),
        r0.get("Revision"), r0.get("BuildNumber"))
if version:
    report["meta"]["dynamics_version"] = version
    report["meta"]["dynamics_version_source"] = "جدول BuildVersion همین دیتابیس"
else:
    report["meta"]["dynamics_version"] = UNKNOWN
    report["meta"]["dynamics_version_reason"] = (
        "خواندن MajorVersion/MinorVersion از BuildVersion ممکن نشد "
        "(ستون وجود ندارد یا login دسترسی ندارد)"
    )

# 5b) CRM-native vs ERP-synced: evidence = integration columns on the headers
evidence = {}
for logical in HEADERS:
    cols = report["entities"].get(logical, {}).get("_columns") or []
    markers = sorted(c for c in cols if any(
        m in c.lower() for m in ("erp", "external", "integration", "sync", "msdyn_", "sfc_")))
    evidence[logical] = markers
if any(evidence.values()):
    report["meta"]["document_origin"] = (
        "نشانهٔ همگام‌سازی خارجی (ERP/یکپارچگی) پیدا شد — ستون‌های نشانه: "
        + ", ".join(sorted({m for v in evidence.values() for m in v})[:8])
    )
    report["meta"]["origin_confidence"] = (
        "محتمل همگام‌شده؛ تأیید قطعی نیازمند بررسی رکوردهای PluginType/حلقه‌های "
        "یکپارچگی در خود CRM است"
    )
else:
    report["meta"]["document_origin"] = (
        "هیچ ستون نشانهٔ یکپارچگی/ERP روی سه جدول سربرگ پیدا نشد — این سه موجودیت "
        "جزو موجودیت‌های استاندارد خود Dynamics هستند و احتمال تولید داخلی CRM بالاست"
    )
    report["meta"]["origin_confidence"] = (
        "محتمل تولید داخلی CRM؛ تأیید قطعی نیازمند بررسی رکوردهای PluginType/"
        "Integration Solution در خود CRM است (خارج از دامنهٔ این login فقط‌خواندنی)"
    )
report["meta"]["origin_evidence_columns"] = evidence

# 5c) scope: org-wide or executor-scoped?
report["meta"]["scope"] = (
    "کل سازمان در سطح همین دیتابیس: کوئری‌ها روی جدول‌های Base مستقیم و بدون هیچ "
    "فیلتر مالکیت/کاربر اجرا شده‌اند، پس آمار به دسترسی حساب اجراکننده محدود نیست — "
    "مگر اینکه خود login دید سطح‌ردیفی (RLS/دید شخصی‌سازی‌شده) داشته باشد که "
    "تأیید آن خارج از دامنهٔ این بررسی فقط‌خواندنی است"
)
report["meta"]["read_path"] = (
    "SqlClient.exec_readonly (validate_select فقط SELECT + ApplicationIntent=ReadOnly؛ "
    f"timeout={STMT_TIMEOUT}s؛ row-cap={ROW_CAP}؛ فاصلهٔ {PAUSE_SECONDS}s بین کوئری‌ها)"
)
report["meta"]["catalog_note"] = (
    "نام منطقی = نام استاندارد موجودیت Dynamics (quote، salesorder، invoice و …)؛ "
    "نام‌های فیزیکی از INFORMATION_SCHEMA همین نصب استخراج شد "
    "(کاتالوگ schema_catalog.json شش موجودیت فروش را ندارد)"
)
report["meta"]["object_type_codes"] = {k: OTC.get(k, UNKNOWN) for k in ALL6}

# --------------------------------------------------------------- 6) sanitizing
for logical in ALL6:
    report["entities"][logical].pop("_columns", None)
if _query_errors:
    report["meta"]["query_errors"] = _query_errors


# ------------------------------------------------------------------ 7) output
def fmt(v):
    return str(v) if v not in (None, "") else UNKNOWN


out_json = ROOT / "artifacts" / "sales_demo_stats.json"
out_json.parent.mkdir(parents=True, exist_ok=True)
out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

lines = ["# آمار تجمیعی دموی فروش (فقط‌خواندنی، بدون PII)", ""]
lines.append("## ۱) تعداد رکورد و بازهٔ CreatedOn — شش موجودیت")
for logical in ALL6:
    e = report["entities"][logical]
    lines.append(
        f"- **{logical}** (فیزیکی: `{fmt(e['physical_name'])}`): "
        f"تعداد={fmt(e.get('record_count'))}؛ "
        f"قدیمی‌ترین CreatedOn={fmt(e.get('createdon_min'))}؛ "
        f"جدیدترین CreatedOn={fmt(e.get('createdon_max'))}"
        + (f" — {e['createdon_note']}" if e.get("createdon_note") else "")
    )

lines += ["", "## ۲) سه موجودیت سربرگ"]
for logical in HEADERS:
    e = report["entities"][logical]
    lines.append(f"### {logical}")
    sc = e.get("statecode_counts")
    if isinstance(sc, list):
        if not sc:
            lines.append("- statecode: (هیچ ردیفی وجود ندارد)")
        for item in sc:
            lines.append(f"  - statecode={item['statecode']} "
                         f"عنوان={item['label']} → تعداد={item['count']}")
        if e.get("statecode_label_note"):
            lines.append(f"  - ({e['statecode_label_note']})")
    else:
        lines.append(f"- statecode: {fmt(sc)}"
                     + (f" — {e['statecode_note']}" if e.get("statecode_note") else ""))
    lines.append(f"- ارز متمایز={fmt(e.get('distinct_currencies'))}؛ "
                 f"بدون ارز={fmt(e.get('missing_currency'))}"
                 + (f" — {e['currency_note']}" if e.get("currency_note") else ""))
    lines.append(f"- بدون مشتری={fmt(e.get('missing_customer'))}"
                 + (f" — {e['customer_note']}" if e.get("customer_note") else ""))
    lines.append(f"- سند بدون قلم={fmt(e.get('documents_without_details'))}"
                 + (f" — {e['no_detail_note']}" if e.get("no_detail_note") else ""))

lines += ["", "## ۳) پرسش‌های جانبی"]
m = report["meta"]
lines.append(f"- نسخهٔ Dynamics: {fmt(m.get('dynamics_version'))}"
             + (f" — {m['dynamics_version_source']}" if m.get("dynamics_version_source") else "")
             + (f" — دلیل: {m['dynamics_version_reason']}"
                if m.get("dynamics_version_reason") else ""))
lines.append(f"- خاستگی اسناد: {m.get('document_origin')}")
lines.append(f"- اطمینان استنتاج: {m.get('origin_confidence')}")
lines.append(f"- دامنهٔ آمار: {m.get('scope')}")
lines.append(f"- مسیر خواندن: {m.get('read_path')}")
lines.append(f"- نام‌های موجودیت: {m.get('catalog_note')}")
otc_line = ", ".join(f"{k}={v}" for k, v in (m.get("object_type_codes") or {}).items())
lines.append(f"- ObjectTypeCode (از EntityView): {otc_line}")
if m.get("query_errors"):
    lines.append(f"- خطاهای کوئری: {', '.join(m['query_errors'])}")

text = "\n".join(lines)
out_md = ROOT / "artifacts" / "sales_demo_stats.md"
out_md.write_text(text, encoding="utf-8")
print(text)
print(f"\n[saved] {out_json}")
print(f"[saved] {out_md}")

