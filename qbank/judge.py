"""Offline qbank adjudication: reads saved run state and 18004 trace only."""
import ast
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import re
import openpyxl

HERE = Path(__file__).resolve().parent
TRACE = Path(r"C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004\trace-18004\owner-trace.jsonl")
state = json.loads((HERE / "run_state.json").read_text(encoding="utf-8"))
runs = state["runs"]
book = openpyxl.load_workbook(HERE / "CRM_Test_Questions_v2.xlsx", read_only=True, data_only=True)
questions = {r[0]: {"priority": r[2], "category": r[6], "group": r[5], "session": r[3], "turn": r[4], "expected": r[10], "question": r[1]} for r in list(book["سوالات"].values)[1:] if isinstance(r[0], int)}
events = [json.loads(line) for line in TRACE.open(encoding="utf-8", errors="replace") if line.strip()]
requests = [e for e in events if e.get("event") == "request_received" and e["utc"] >= "2026-11-11T07:30"]
assert len(requests) == len(runs) == 95, "Exact 95-run trace window required"
by_trace = defaultdict(list)
for event in events:
    by_trace[event.get("trace_id")].append(event)
for req, run in zip(requests, runs):
    seq = by_trace[req["trace_id"]]
    code = next((e["status_code"] for e in seq if e["event"] == "http_response_headers"), None)
    assert code == run["http"], "Trace/run HTTP sequence mismatch"
    run["trace_id"] = req["trace_id"]
    route = next((e.get("route") for e in reversed(seq) if e["event"] == "dispatch_outcome" and e.get("route")), None)
    route = route or next((e.get("route") for e in seq if e["event"] == "agent_proposal" and e.get("route")), "")
    run["route"] = route
    sqls = list(dict.fromkeys(e.get("sql_template", "") for e in seq if e["event"] == "native_sql_send" and e.get("sql_template")))
    run["product_sql"] = "\n-- next SQL --\n".join(sqls)
    run["provider_status"] = [e.get("status_code") for e in seq if e["event"] == "provider_transport_completed"]
    run["provider_model"] = list(dict.fromkeys(e.get("model") for e in seq if e["event"] == "external_model_attempt" and e.get("model")))
    run["errors"] = [e.get("code") or e.get("reason") for e in seq if e["event"] in ("interpretation_failed", "provider_json_rejected", "sql_validation_rejected")]
    run["sql_completed"] = sum(e["event"] == "sql_execution_completed" for e in seq)

def normalized_digits(text):
    return str(text).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))

def numeric_values(text):
    return [int(v.replace(",", "").replace("٬", "")) for v in re.findall(r"(?<!\w)[0-9۰-۹٠-٩][0-9۰-۹٠-٩,٬]*(?!\w)", str(text)) for v in [normalized_digits(v)]]

def reference(run):
    try:
        return ast.literal_eval(run["reference"])
    except (ValueError, SyntaxError):
        return None

def answer_type(run):
    if run["http"] != 200:
        return "خطا"
    answer = run["answer"] or ""
    if "GEMINI_SERVICE_ERROR" in answer or "AGENT_DATE_INVALID" in answer or "خطای" in answer:
        return "خطا"
    if "لطفاً" in answer or "مشخص نیست" in answer or "کدام" in answer or "مشتری یکتای مجاز پیدا نشد" in answer:
        return "روشن‌سازی"
    if "پشتیبانی نمی‌شود" in answer or "انجام نشد" in answer or "تأیید نشده" in answer:
        return "رد"
    return "چیز دیگر"

# The only reference-bearing rows were saved in the live minute. A missing
# reference remains unjudged, regardless of a plausible answer.
for run in runs:
    qid = run["id"]
    ref = reference(run)
    answer = run["answer"] or ""
    run["answer_type"] = answer_type(run)
    run["result"] = "نیاز به بررسی"
    run["cause"] = "UNKNOWN (احتمالی)"
    run["evidence"] = "مرجع هم‌زمان ثبت نشده است"
    run["wrong_number"] = False
    if run["http"] == 502:
        run["evidence"] = "Gemini HTTP 200؛ SQL کامل؛ API 502؛ علت دقیق داخلی نامعلوم"
    elif "AGENT_DATE_INVALID" in answer:
        run["cause"] = "DATE (اثبات‌شده)"
        run["evidence"] = "لاگ تفسیر تاریخ AGENT_DATE_INVALID دارد"
    elif "GEMINI_SERVICE_ERROR" in answer and 503 in run["provider_status"]:
        run["cause"] = "INFRA (اثبات‌شده)"
        run["evidence"] = "لاگ Gemini HTTP 503 و خطای سرویس دارد"
    if qid == 111 and "[StatusCode]" in run["product_sql"]:
        run["result"] = "رد"
        run["cause"] = "FILTER (اثبات‌شده)"
        run["evidence"] = "SQL محصول برای وضعیت فرصت از StatusCode استفاده کرد"
        run["wrong_number"] = bool(numeric_values(answer))
    if qid == 153 and numeric_values(answer):
        run["wrong_number"] = True
    if ref is None:
        continue
    if run["http"] != 200 or run["answer_type"] == "خطا":
        run["result"] = "رد"
        continue
    if qid == 28:
        run["evidence"] = "مرجع ۲ ردیف؛ شناسه‌های فهرست در run_state ذخیره نشده‌اند"
        continue
    if ref == []:
        if "0" in normalized_digits(answer) or "وجود ندارد" in answer:
            run["result"] = "قبول"
            run["cause"] = ""
            run["evidence"] = ""
        else:
            run["result"] = "رد"
            run["cause"] = "UNKNOWN (احتمالی)"
            run["evidence"] = "مرجع تهی است؛ پاسخ تهی نیست"
        continue
    if len(ref) == 1 and len(ref[0]) == 1 and isinstance(ref[0][0], int):
        expected = ref[0][0]
        if expected in numeric_values(answer):
            run["result"] = "قبول"
            run["cause"] = ""
            run["evidence"] = ""
        else:
            run["result"] = "رد"
            run["cause"] = "AGG (احتمالی)" if numeric_values(answer) else "UNKNOWN (احتمالی)"
            run["evidence"] = "عدد پاسخ با مرجع هم‌زمان برابر نیست" if numeric_values(answer) else "پاسخ عدد مرجع را ندارد"
            run["wrong_number"] = bool(numeric_values(answer))
    elif qid == 43 and len(ref) == 1 and len(ref[0]) == 2:
        expected_name, expected_count = ref[0]
        if expected_name in answer and expected_count in numeric_values(answer):
            run["result"] = "قبول"
            run["cause"] = ""
            run["evidence"] = ""
        else:
            run["result"] = "رد"
            run["cause"] = "AGG (احتمالی)"
            run["evidence"] = "مشتری یا شمارش رتبهٔ اول با مرجع برابر نیست"
            run["wrong_number"] = bool(numeric_values(answer))

by_question = defaultdict(list)
for run in runs:
    by_question[run["id"]].append(run)
question_results = {}
for qid, group in by_question.items():
    observed = {r["result"] for r in group}
    if len(group) > 1 and len({r["answer"] for r in group}) > 1 and "قبول" in observed:
        status = "ناپایدار"
    elif "رد" in observed:
        status = "رد"
    elif observed == {"قبول"}:
        status = "قبول"
    else:
        status = "نیاز به بررسی"
    if qid in (130,):
        status = "نیاز به بررسی"  # S3 turn 3 was omitted (P2).
    causes = [r for r in group if r["cause"]]
    selected = causes[0] if causes else group[0]
    question_results[str(qid)] = {"result": status, "cause": selected["cause"] if status != "قبول" else "", "evidence": selected["evidence"] if status != "قبول" else "", "reference": group[0]["reference"], "answer": " | ".join(r["answer"][:120] for r in group), "note": f"{len(group)} اجرا؛ " + ("مرجع هم‌زمان موجود" if reference(group[0]) is not None else "مرجع هم‌زمان ثبت نشده")}

state["judged_questions"] = question_results
(HERE / "judged_state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
with (HERE / "results.csv").open("w", encoding="utf-8-sig", newline="") as f:
    columns = ["id", "run", "request_id", "trace_id", "route", "model", "provider_model", "product_sql", "reference_sql", "reference", "http", "result", "cause", "evidence"]
    writer = csv.DictWriter(f, columns)
    writer.writeheader()
    for run in runs:
        writer.writerow({k: ("; ".join(map(str, run[k])) if k == "provider_model" else run.get(k, "")) for k in columns})

def sql_file():
    include = sorted({r["id"] for r in runs if r["result"] == "رد"} | {1, 11, 43, 68, 88, 96})
    lines = ["-- qbank judge: saved traces only; no CRM query executed during judging.", "-- Product SQL is the redacted trace template, not executable original SQL.", "-- Parameter values were not saved; no exact product query can be reconstructed.", "DECLARE @CompanyNiro nvarchar(200) = N'%نیرو فراب پاسارگاد%';", "DECLARE @CompanySatin nvarchar(200) = N'%ساتین%';", "DECLARE @OpenState int = 0;"]
    original = (HERE / "QBANK-SSMS.sql").read_text(encoding="utf-8").split("\n-- Q1: observed product")[0]
    # Preserve the previously prepared, independent demo references as a
    # runnable single batch; add the observed product shapes as comments.
    lines.extend(original.splitlines()[6:])
    for qid in include:
        group = by_question.get(qid, ())
        lines.append(f"\n-- Q{qid}: observed product SQL shape(s); request IDs: {', '.join(r['request_id'] for r in group) or 'not run'}")
        if not group:
            lines.append("-- No product SQL or contemporaneous reference: question not run.")
        for run in group:
            lines.append(f"-- run {run['run']}; reference saved: {run['reference'] != 'نیاز به بررسی'}")
            if qid in (30, 111):
                lines.append("-- reference SQL: " + run["reference_sql"].replace("\n", " "))
            lines.extend("-- " + segment for segment in (run["product_sql"] or "No product SQL in trace").splitlines())
            if run["reference"] == "نیاز به بررسی":
                lines.append("-- Independent reference absent at execution time; no replacement executed.")
    (HERE / "QBANK-SSMS.sql").write_text("\n".join(lines) + "\n", encoding="utf-8")

sql_file()
print("judged", len(runs), "runs", len(question_results), "questions")
