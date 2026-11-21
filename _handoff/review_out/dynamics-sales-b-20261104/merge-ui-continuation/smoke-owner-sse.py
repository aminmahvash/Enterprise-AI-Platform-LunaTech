"""Owner-authenticated smoke via the same SSE endpoint as the panel."""
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

import httpx

ROOT = Path.cwd()
OUT = Path(__file__).resolve().parent
state = json.loads((OUT.parent / "isolated-state.json").read_text(encoding="utf-8-sig"))
if state["port"] != 18004:
    raise SystemExit("Unexpected runtime")
os.environ["LUNATECH_OWNER_STATE_DIR"] = state["path"]
sys.path.insert(0, str(ROOT / "backend"))
from app.sql_agent.owner_local_control import control

ORIGIN = "http://127.0.0.1:18004"
BUILD = "3c69bd584f1fe244"
LOCAL = ("local", "qwen2.5:14B")
QUESTIONS = {
    "2": "تیکت‌های باز چند تاست؟",
    "6": "نیرو فراب چند تیکت زده؟",
    "7": "آخرین تیکت نیرو فراب",
    "8": "مائده خراسانی چند تا تیکت دارد؟",
    "8-owner": "مالک",
    "9الف": "تیکت‌های باز مائده خراسانی",
    "9ب": "اولیش چی بوده",
    "10هفته": "این هفته چند تیکت ثبت شده؟",
    "10ماه": "این ماه؟",
    "10قبل": "ماه قبل؟",
    "11": "چند فرصت باز داریم؟",
    "13": "بیشترین مبلغ فاکتور نگین سنگ کریمی",
    "14": "تیکت‌های باز چند تاست؟",
    "15": "فروش ماه بعد را پیش‌بینی کن",
}
TICKET = re.compile(r"\bCAS-\d+(?:-[A-Z0-9]+)?\b", re.I)
CODE = re.compile(r"AGENT_REFERENCE_INVALID|RESOURCE_EXHAUSTED|BUDGET_EXHAUSTED|SQL_BUDGET\w*|\[(?:429|502|503)\]", re.I)
BUDGET = re.compile(r"سقف.{0,25}(?:بودجه|پایلوت)|BUDGET_EXHAUSTED|SQL_BUDGET", re.I)
FAILURES = {"error", "failed", "execution_failed", "generation_failed", "cancelled", "transport_error", "timeout"}
group = sys.argv[1]
destination = OUT / f"smoke-api-{group}.json"
collected = []

def usage(client):
    response = client.get("/api/ui_info")
    if response.status_code != 200:
        return {"http": response.status_code}
    data = response.json()
    return {"table_count": len(data.get("tables") or []), "today": data.get("today")}

def ask(client, key, model=LOCAL, previous=None):
    payload = {"question": QUESTIONS[key], "provider_mode": model[0], "model": model[1],
               "request_id": str(uuid.uuid4()), "date_filter": "all"}
    if previous:
        payload["session_id"] = previous["session"]
        if previous.get("result_id") and key == "9ب":
            payload["visible_result_id"] = previous["result_id"]
    before = usage(client)
    started = time.perf_counter()
    meta = {}
    content = []
    table = None
    request_id = payload["request_id"]
    actual = None
    session = None
    done = False
    http = None
    err = None
    same_build = False
    try:
        with client.stream("POST", "/api/chat/stream", json=payload, headers={"Accept": "text/event-stream"}) as response:
            http = response.status_code
            same_build = response.headers.get("x-lunatech-build") == BUILD
            if http == 200 and same_build:
                for line in response.iter_lines():
                    if not line.startswith("data: "):
                        continue
                    event = json.loads(line[6:])
                    kind = event.get("type")
                    session = event.get("session_id") or session
                    request_id = event.get("request_id") or request_id
                    if kind == "meta":
                        meta = event.get("meta") or {}
                        table = event.get("table")
                        if event.get("model"):
                            actual = event["model"]
                    elif kind == "token":
                        content.append(event.get("content") or "")
                    elif kind == "done":
                        done = True
                        if event.get("model"):
                            actual = event["model"]
                    elif kind == "error":
                        err = str(event.get("message") or event.get("detail") or "")
            elif http != 200:
                response.read()
                try:
                    err = str(response.json().get("detail", ""))
                except (ValueError, AttributeError):
                    err = ""
    except (httpx.HTTPError, ValueError) as exc:
        err = type(exc).__name__
    ms = round((time.perf_counter() - started) * 1000)
    answer = "".join(content).strip()
    first = (answer or err or "").split("\n", 1)[0]
    if re.search(r"یادداشت", first):
        first = "[خط اول مرتبط با یادداشت ثبت نشد]"
    # Only report narrow structured fields and the first display line.
    cols = (table or {}).get("columns") or []
    rows = (table or {}).get("rows") or []
    row_tickets = [TICKET.findall(" ".join(str(r.get(c) or "") for c in cols if re.search(r"ticket|number|شماره", c, re.I))) for r in rows if isinstance(r, dict)]
    fields = [{c: r.get(c) for c in cols if re.search(r"count|amount|value|price|total|owner.*name|state|status|ticketnumber", c, re.I) and not re.search(r"id$", c, re.I)} for r in rows[:2] if isinstance(r, dict)]
    code = CODE.search(answer + " " + (err or ""))
    status = meta.get("status")
    output = dict(case=key, question=QUESTIONS[key], requested=":".join(model), actual_model=actual,
                  request_id=request_id, duration_ms=ms, http=http, same_build=same_build, done=done,
                  status=status, reason=meta.get("reason"), query_executed=meta.get("query_executed"), first_line=first, row_count=len(rows),
                  row_tickets=row_tickets[:12], tickets=list(dict.fromkeys(TICKET.findall(answer))),
                  fields=fields, code=meta.get("code") or (code[0] if code else None), budget=bool(BUDGET.search(answer + " " + (err or ""))),
                  clarifications=meta.get("clarification_options") or [], usage_changed=before != usage(client))
    output["error"] = http != 200 or not same_build or err is not None or not done or status in FAILURES
    collected.append(output)
    destination.write_text(json.dumps(collected, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: output[key] for key in ("case", "status", "error", "duration_ms", "request_id", "row_count", "http")}), flush=True)
    return {"session": session, "result_id": (table or {}).get("result_id"), "output": output}

def run(client, key, model=LOCAL, previous=None):
    first = ask(client, key, model, previous)
    if first["output"]["error"] and first["output"]["same_build"] and key != "14":
        return ask(client, key, model, previous)
    return first

with httpx.Client(base_url=ORIGIN, trust_env=False, timeout=None, headers={"Origin": ORIGIN}) as client:
    auth = control(18004, "bootstrap")
    if not auth or client.post("/api/local-owner/bootstrap", json=auth).status_code != 200:
        raise SystemExit("Owner bootstrap unavailable")
    auth.clear()
    models = client.get("/api/chat/models").json().get("models", [])
    allowed = [(row.get("provider"), row.get("id")) for row in models if row.get("available")]
    if LOCAL not in allowed:
        raise SystemExit("Approved local model unavailable")
    if group == "middle":
        for key in ("6", "7", "8"):
            result = run(client, key)
            if key == "8" and "مالک" in result["output"]["clarifications"] and result["session"]:
                run(client, "8-owner", previous=result)
        listed = run(client, "9الف")
        first_ticket = (listed["output"].get("row_tickets") or [[]])[0]
        if listed["session"] and not any(ticket.upper().startswith("CAS-03935") for ticket in first_ticket):
            run(client, "9ب", previous=listed)
        else:
            collected.append(dict(case="9ب", question=QUESTIONS["9ب"], requested=":".join(LOCAL), error=True,
                                  reason="Safe list context unavailable"))
            destination.write_text(json.dumps(collected, ensure_ascii=False, indent=2), encoding="utf-8")
        for key in ("10هفته", "10ماه", "10قبل", "11"):
            run(client, key)
    elif group == "end":
        run(client, "13")
        gemini = next((choice for choice in allowed if choice[0] == "gemini"), None)
        if gemini:
            run(client, "14", gemini)
        else:
            collected.append(dict(case="14", question=QUESTIONS["14"], error=True, reason="Approved Gemini model unavailable"))
            destination.write_text(json.dumps(collected, ensure_ascii=False, indent=2), encoding="utf-8")
        run(client, "15")
    elif group == "count":
        run(client, "2")
    else:
        raise SystemExit("Unknown group")
