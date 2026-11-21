"""Build the compact report from offline judged state only."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import openpyxl

here = Path(__file__).resolve().parent
state = json.loads((here / "judged_state.json").read_text(encoding="utf-8"))
runs = state["runs"]
results = state["judged_questions"]
wb = openpyxl.load_workbook(here / "CRM_Test_Questions_v2.xlsx", read_only=True, data_only=True)
metadata = {r[0]: r[6] for r in list(wb["سوالات"].values)[1:] if isinstance(r[0], int)}
categories = defaultdict(Counter)
for qid, item in results.items():
    categories[metadata[int(qid)]][item["result"]] += 1
wrong = [r for r in runs if r["wrong_number"]]
non_gemini = [r for r in runs if r["model"] != "gemini-3.5-flash-lite"]
http_errors = [r for r in runs if r["http"] != 200]
blank = [r for r in runs if not r["model"]]
status = Counter(x["result"] for x in results.values())
rid = lambda r: f"{r['id']}/{r['run']}:{r['request_id']}"
grouped = defaultdict(list)
for r in non_gemini:
    grouped[r["model"] or "خالی"].append(rid(r))
blank_types = defaultdict(list)
for r in blank:
    blank_types[r["answer_type"]].append(rid(r))
rejected_causes = Counter(r["cause"].split(" ")[0] for r in runs if r["result"] == "رد")
all_causes = defaultdict(list)
for qid, item in results.items():
    if item["result"] != "قبول":
        all_causes[item["cause"].split(" ")[0]].append(qid)
rows = [
    "# گزارش qbank-judge-18004-20261111",
    f"**عدد غلط: {len(wrong)} اجرا**؛ " + ", ".join(rid(r) for r in wrong) + " (۱۱۱: StatusCode برای فرصت؛ ۱۵۳: عدد در درخواست ۱۰۰۰۰ تیکت).",
    f"مدل ثبت‌شده غیر از `gemini-3.5-flash-lite`: {len(non_gemini)} اجرا؛ `catalog`={len(grouped['catalog'])}: " + ", ".join(grouped["catalog"]),
    f"مدل خالی={len(grouped['خالی'])}: " + ", ".join(grouped["خالی"]) + ". این فیلد پاسخ است؛ لاگ ۸۹ مورد از این ۹۳ اجرا تلاش Gemini را ثبت کرده است.",
    f"HTTP غیر 200: {len(http_errors)} اجرا، همگی 502. وضعیت ۷۱ سؤال P1: قبول {status['قبول']}، رد {status['رد']}، ناپایدار {status['ناپایدار']}، نیاز به بررسی {status['نیاز به بررسی']}.",
    "نگاشت لاگ: ۹۵ درخواست و ۹۵ پاسخ در 07:33–07:42 UTC با ترتیب و توالی کامل HTTP فایل منطبق‌اند؛ شناسهٔ trace مستعار است، پس نسبت‌دادن هر جفت request/trace بر پایهٔ ترتیب است (احتمالی).",
    "۹ خطای 502 (داخلی محصول در trace؛ انتساب request id از نگاشت ترتیبی احتمالی؛ Gemini در هر ۹ مورد HTTP 200 و SQL کامل): " + ", ".join(rid(r) for r in http_errors) + ". علت دقیق داخلی از trace مشخص نیست.",
    "۳۰ مدل خالی: خطا ۲۴ (" + ", ".join(blank_types["خطا"]) + ")؛ روشن‌سازی ۴ (" + ", ".join(blank_types["روشن‌سازی"]) + ")؛ رد ۲ (" + ", ".join(blank_types["رد"]) + ")؛ چیز دیگر ۰.",
    "ردهای مسیر SQL آزاد در P1: ۱ سؤال (۱۱۱، request `b6d0675635ff`؛ SQL محصول در WHERE از StatusCode برای وضعیت فرصت استفاده کرد).",
    "مرجع هم‌زمان فقط برای ۲۴ اجرا ثبت شده؛ ۷۱ اجرا بدون مرجع، از جمله ۵۷ سؤال با نتیجهٔ «نیاز به بررسی»، دوباره مرجع‌گیری نشدند. نوبت ۱۳۰ پس از حذف نوبت P2 گفتگوی S3 نیاز به بررسی است.",
    "scope: `backend/app/text2sql/installations/lunatech-review.json` فرصت/سرنخ را دارد؛ عدد این موجودیت‌ها بدون مرجع ثبت‌شده داوری قطعی نشد. Annotation و Description خوانده نشدند. افشای ناخواستهٔ تلفن/رمز در پاسخ ذخیره‌شده: ۰. SQL محصول فقط قالب redacted است و پارامترهای واقعی بازیابی‌پذیر نیستند؛ ۶۸ و ۹۶ از P2 بودند و اجرا نشدند.",
    "مصرف قابل مشاهده: ۹۵ POST ثبت‌شده، ۲۴ مرجع ثبت‌شده و ۱۰۳ رویداد native_sql_send در trace؛ دفترها خوانده یا صفر نشدند. INFRA در ردهای اجرایی: ۴ (Gemini 503؛ باگ کد حساب نشد).",
    "| دسته | قبول | رد | ناپایدار | نیاز به بررسی |",
    "|---|---:|---:|---:|---:|",
]
for category, counts in categories.items():
    rows.append("| " + category + " | " + " | ".join(str(counts[s]) for s in ("قبول", "رد", "ناپایدار", "نیاز به بررسی")) + " |")
rows.extend([
    "ردها: ۳۰ (`b0381de680b0`)، ۱۱۱ (`b6d0675635ff`)؛ ناپایدارها: ۱، ۱۵، ۴۳ (خطای Gemini 503 در یک تکرار و پاسخ برابر مرجع در تکرارهای دیگر).",
    "علت‌های رد → تعداد اجرا → سؤال‌ها: INFRA → ۴ → ۱، ۱۵، ۳۰، ۴۳؛ FILTER → ۱ → ۱۱۱؛ علت سوم وجود ندارد و پیشنهاد سومی قابل اتکا نیست. کد علت همهٔ سؤال‌های غیرقبول: " + "؛ ".join(f"{code} → {len(ids)} → {','.join(ids)}" for code, ids in all_causes.items()) + ".",
    "پیشنهاد INFRA: پایداری/سهمیهٔ Gemini را بررسی کنید؛ فایل تشخیص احتمالی `backend/app/sql_agent/owner_provider.py`، بدون نسبت‌دادن 503 به باگ کد.",
    "پیشنهاد FILTER: کنترل StateCode وضعیت فرصت در SQL تولیدی را بررسی کنید؛ فایل احتمالی `backend/app/sql_agent/conversational_agent.py`.",
])
assert len(rows) <= 40, f"Report exceeds 40 lines: {len(rows)}"
(here / "QBANK-REPORT.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
print("report_lines", len(rows))
