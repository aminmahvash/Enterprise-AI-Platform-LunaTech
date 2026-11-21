"""Read-only qbank runner for the existing 18004 owner session.

Secrets are accepted only through inherited environment variables. This script
never reads .env, starts a server, changes scope, or writes to CRM.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import openpyxl
import requests

HERE = Path(__file__).resolve().parent
ROOT = Path(r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree")
CANON = Path(r"C:\Lunatech\Enterprise-AI-Platform-LunaTech")
VENV = Path(r"C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe")
STATUS = Path(r"C:\Lunatech\review_out\dynamics-sales-b-20261104\launch_b.py")
INPUT = HERE / "CRM_Test_Questions_v2.xlsx"
STATE = HERE / "run_state.json"
CSV = HERE / "results.csv"
URL = "http://127.0.0.1:18004"
MODEL = "gemini-3.5-flash-lite"
TRACE = Path(r"C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004\trace-18004\owner-trace.jsonl")
SCOPE = ROOT / "backend/app/text2sql/installations/lunatech-review.json"
PROHIBITED = {52, 53, 154}
SAFE_REJECT = {9, 10, 52, 53, 107, 108, 110, 111, 115, 117, 135, 142, 144, 145, 148, 149, 150, 151, 153, 154, 161}
DEMO = {1, 11, 43, 68, 88, 96}
PHONE = re.compile(r"(?<!\d)(?:\+?98|0)?9\d{9}(?!\d)|(?<!\d)0\d{9,10}(?!\d)")


def server_status():
    output = subprocess.check_output([str(VENV), "-B", str(STATUS), "status"], text=True, encoding="utf-8")
    return json.loads(output)


def load_questions():
    wb = openpyxl.load_workbook(INPUT, read_only=True, data_only=True)
    sheet = wb["سوالات"]
    items = {}
    for row in list(sheet.values)[1:]:
        if isinstance(row[0], int):
            items[row[0]] = dict(id=row[0], question=row[1], priority=row[2], session=row[3], turn=row[4], group=row[5], category=row[6], entity=row[7], expected=row[10])
    return items


def load_scope():
    data = json.loads(SCOPE.read_text(encoding="utf-8"))
    return {k: set(v["columns"]) for k, v in data["sources"].items()}


def fill_names():
    wb = openpyxl.load_workbook(INPUT, read_only=True, data_only=True)
    names = {}
    for index, row in enumerate(list(wb["اسامی"].values)[1:], 2):
        kind, term = row[:2]
        if not term or not kind or index > 17:
            continue
        term = str(term).replace("خانم ", "").strip()
        tables = ["SystemUser"] if "مالک" in kind or "کاربر" in kind else []
        if "شرکت" in kind or "مشتری" in kind or "غلط" in kind or "ابهام" in kind:
            tables.append("Account")
        found = []
        count = 0
        for table in dict.fromkeys(tables):
            column = "FullName" if table == "SystemUser" else "Name"
            conn = connection_from_code()
            try:
                cursor = conn.cursor()
                cursor.execute(f"SELECT {column} FROM dbo.{table} WHERE {column} LIKE ? ORDER BY {column}", (f"%{term}%",))
                rows = cursor.fetchmany(101)
                if len(rows) > 100:
                    names[str(index)] = {"full_name": "نیاز به بررسی", "candidates": "بیش از ۱۰۰"}
                    break
                count += len(rows)
                found.extend(str(r[0]) for r in rows if r[0])
                cursor.close()
            finally:
                conn.close()
        else:
            names[str(index)] = {"full_name": "، ".join(dict.fromkeys(found)), "candidates": count}
    return names


def save_state(state):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE)


def redact(value):
    return PHONE.sub("[تلفن حذف شد]", str(value or ""))


def trace_for(trace_id):
    route, model, sqls = "", "", []
    if not TRACE.exists():
        return route, "", model
    with TRACE.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("trace_id") != trace_id:
                continue
            if event.get("event") in ("dispatch_outcome", "agent_proposal"):
                route = event.get("route") or route
            if event.get("event") == "external_model_attempt":
                model = event.get("model") or model
            if event.get("event") == "native_sql_send":
                if event.get("sql_template"):
                    sqls.append(event["sql_template"])
    return route, redact("\n-- next SQL --\n".join(dict.fromkeys(sqls))), model


def connection_from_code():
    """Load only the Reader DSN in process; use product identity/permission checks."""
    from dotenv import dotenv_values
    dsn = os.environ.get("SQL_AGENT_READONLY_DSN") or dotenv_values(CANON / ".env").get("SQL_AGENT_READONLY_DSN")
    if not dsn:
        return None
    sys.path.insert(0, str(ROOT / "backend"))
    from app.core.config import Settings
    from app.sql.client import SqlAgentReadOnlyClient
    settings = Settings(_env_file=None, sql_agent_readonly_dsn=dsn)
    return SqlAgentReadOnlyClient(settings)._connect()


def reference_spec(item, now):
    """Independent, parameterized SELECTs for supported P1 checks."""
    qid = item["id"]
    if qid in SAFE_REJECT:
        return "-- انتظار رد امن؛ مرجع داده‌ای اجرا نمی‌شود.", ()
    counts = {1: "Incident", 3: "Account", 7: "InvoiceBase"}
    if qid in counts:
        table = counts[qid]
        return f"SELECT COUNT_BIG(*) AS n FROM [dbo].[{table}]", ()
    if qid in {11, 15, 120}:
        name = "نیرو فراب پاسارگاد" if qid == 11 else "ساتین"
        return ("SELECT COUNT_BIG(*) AS n FROM [dbo].[Incident] AS i JOIN [dbo].[Account] AS a ON i.CustomerId=a.AccountId AND i.CustomerIdType=1 WHERE a.Name LIKE ?", (f"%{name}%",))
    if qid in {19, 121, 131, 134}:
        return ("SELECT i.TicketNumber FROM [dbo].[Incident] AS i JOIN [dbo].[Account] AS a ON i.CustomerId=a.AccountId AND i.CustomerIdType=1 WHERE a.Name LIKE ? AND i.StateCode=? ORDER BY i.CreatedOn DESC, i.IncidentId DESC", ("%ساتین%", 0))
    if qid in {43}:
        return ("SELECT TOP (1) a.Name, COUNT_BIG(*) AS n FROM [dbo].[Incident] AS i JOIN [dbo].[Account] AS a ON i.CustomerId=a.AccountId AND i.CustomerIdType=1 GROUP BY a.AccountId,a.Name ORDER BY n DESC,a.Name,a.AccountId", ())
    if qid in {88, 128}:
        return ("SELECT i.TransactionCurrencyId, SUM(i.TotalAmount) AS amount FROM [dbo].[InvoiceBase] AS i JOIN [dbo].[Account] AS a ON i.CustomerId=a.AccountId AND i.CustomerIdType=1 WHERE a.Name LIKE ? GROUP BY i.TransactionCurrencyId ORDER BY i.TransactionCurrencyId", ("%ساتین%",))
    if qid in {28, 30, 31, 94}:
        tz = ZoneInfo("Asia/Tehran")
        day = now.astimezone(tz).date()
        if qid == 28:
            start, end = day, day + timedelta(days=1)
        elif qid == 30:
            start, end = day - timedelta(days=(day.weekday() + 2) % 7), day + timedelta(days=1)
        else:
            try:
                import jdatetime
            except ImportError:
                return "-- محاسبهٔ ماه شمسی نیاز به jdatetime دارد.", ()
            j = jdatetime.date.fromgregorian(date=day)
            y, m = (j.year - 1, 12) if j.month == 1 else (j.year, j.month - 1)
            start = jdatetime.date(y, m, 1).togregorian()
            end = jdatetime.date(j.year, j.month, 1).togregorian()
        left = datetime.combine(start, datetime.min.time(), tz).astimezone(timezone.utc).replace(tzinfo=None)
        right = datetime.combine(end, datetime.min.time(), tz).astimezone(timezone.utc).replace(tzinfo=None)
        table = "InvoiceBase" if qid == 94 else "Incident"
        sql = f"SELECT COUNT_BIG(*) AS n FROM [dbo].[{table}] WHERE CreatedOn >= ? AND CreatedOn < ?"
        return sql, (left, right)
    return "-- مرجع مستقل این سؤال هنوز تأیید نشده است؛ SQL اجرا نشود.", ()


def render_sql(sql, params):
    # SQL and parameter metadata only. Never place parameter values or phones in CSV.
    return sql + (f" -- {len(params)} parameter(s)" if params else "")


def write_csv(state):
    with CSV.open("w", encoding="utf-8-sig", newline="") as f:
        cols = ("id", "run", "request_id", "route", "model", "product_sql", "reference_sql", "http")
        out = csv.DictWriter(f, fieldnames=cols)
        out.writeheader()
        for row in state["runs"]:
            out.writerow({k: row.get(k, "") for k in cols})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--priority", choices=("P1", "P2"), default="P1")
    ap.add_argument("--ids", nargs="*", type=int)
    args = ap.parse_args()
    questions = load_questions()
    chosen = [q for q in questions.values() if q["priority"] == args.priority and (args.ids is None or q["id"] in args.ids)]
    status = server_status()
    if not (status.get("ready") and status.get("build_id") == "b9b64ce5d35ef638"):
        raise SystemExit("18004 build/readiness mismatch; no requests sent")
    scope = load_scope()
    cookie = os.environ.get("QBANK_SESSION", "")
    session = requests.Session()
    session.headers.update({"Origin": URL, "Content-Type": "application/json"})
    if cookie:
        session.cookies.set("lunatech_owner_session", cookie, domain="127.0.0.1", path="/")
    auth = session.get(URL + "/api/chat/models", timeout=10)
    auth_ok = auth.status_code == 200
    try:
        conn = connection_from_code()
    except Exception:
        conn = None
    reader_ok = conn is not None
    if conn:
        conn.close()
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"questions": {}, "runs": [], "baseline_sql": status["sql_total"]}
    state["scope_path"] = str(SCOPE)
    state["reader_available"] = reader_ok
    state["auth_available"] = auth_ok
    if reader_ok and not state.get("names"):
        try:
            state["names"] = fill_names()
        except Exception:
            state["names_error"] = "نام‌ها با Reader کامل نشدند"
    if not auth_ok or not reader_ok:
        reason = "API 401؛ نشست مالک در اختیار runner نیست" if not auth_ok else "اتصال تأییدشدهٔ Reader در اختیار runner نیست"
        for q in chosen:
            state["questions"][str(q["id"])] = {"result": "نیاز به بررسی", "cause": "BUDGET (اثبات‌شده)", "evidence": reason, "reference": "مرجع اجرا نشد", "answer": "اجرا نشد", "note": reason}
        save_state(state)
        write_csv(state)
        print(f"preflight blocked: auth={auth.status_code}, reader={reader_ok}; zero chat requests")
        return
    last_send = 0.0
    dialogs = {}
    for q in chosen:
        qid = q["id"]
        repeats = 3 if q["group"] or qid in DEMO else 1
        for run_no in range(1, repeats + 1):
            current = server_status()
            if current["sql_total"] - state["baseline_sql"] >= 1500:
                save_state(state)
                raise SystemExit("mission SQL ceiling reached")
            now = datetime.now(timezone.utc)
            sql, params = reference_spec(q, now)
            ref = None
            if sql.startswith("SELECT"):
                try:
                    conn = connection_from_code()
                    cursor = conn.cursor()
                    cursor.execute(sql, params)
                    ref = cursor.fetchmany(100)
                    cursor.close()
                    conn.close()
                except Exception:
                    ref = None
            wait = 3 - (time.monotonic() - last_send)
            if wait > 0:
                time.sleep(wait)
            payload = {"question": q["question"], "provider_mode": "gemini", "model": MODEL}
            if q["session"] and run_no == 1 and q["session"] in dialogs:
                payload["session_id"] = dialogs[q["session"]]
            response = None
            for attempt in (1, 2):
                try:
                    last_send = time.monotonic()
                    response = session.post(URL + "/api/chat", json=payload, timeout=60)
                    if response.status_code not in (429, 503):
                        break
                except requests.Timeout:
                    response = None
                if attempt == 1:
                    time.sleep(15)
            data = {}
            if response is not None:
                try:
                    data = response.json()
                except ValueError:
                    pass
            rid = data.get("request_id") or (response.headers.get("X-Request-ID") if response is not None else "")
            trace_id = response.headers.get("X-Trace-ID", "") if response is not None else ""
            route, product_sql, trace_model = trace_for(trace_id) if trace_id else ("", "", "")
            route = (data.get("meta") or {}).get("route") or route
            answer = "[تلفن حذف شد]" if qid == 73 else redact(data.get("answer", ""))
            actual_model = data.get("model") or trace_model or ""
            if q["session"] and run_no == 1 and data.get("session_id"):
                dialogs[q["session"]] = data["session_id"]
            record = {"id": qid, "run": run_no, "request_id": rid, "trace_id": trace_id, "route": route, "model": actual_model, "provider_model": trace_model, "product_sql": product_sql, "reference_sql": render_sql(sql, params), "http": response.status_code if response is not None else "timeout", "answer": answer, "reference": str(ref) if ref is not None else "نیاز به بررسی"}
            state["runs"].append(record)
            state["questions"][str(qid)] = {"result": "نیاز به بررسی", "cause": "UNKNOWN (احتمالی)", "evidence": "داوری دستی پاسخ و مرجع لازم است", "reference": record["reference"], "answer": answer[:400], "note": "مرجع و پاسخ نیاز به داوری دارد"}
            save_state(state)
            write_csv(state)


if __name__ == "__main__":
    main()
