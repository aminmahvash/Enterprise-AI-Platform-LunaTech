import json
import re
from datetime import datetime
from pathlib import Path

out = Path(__file__).resolve().parent
state = json.loads((out.parent / "isolated-state.json").read_text(encoding="utf-8-sig"))
assert state["port"] == 18004
scope = json.loads((Path(state["path"]) / "scope-baseline.json").read_text(encoding="utf-8-sig"))
ui = json.loads((out / "smoke-ui.json").read_text(encoding="utf-8"))
traces = {row["trace"]: {} for row in ui if row.get("trace")}
folder = Path(state["path"]) / "trace-18004"
for file in sorted(folder.glob("owner-trace*.jsonl")):
    with file.open(encoding="utf-8-sig") as stream:
        for line in stream:
            try:
                item = json.loads(line)
            except (ValueError, TypeError):
                continue
            trace = item.get("trace_id")
            if trace not in traces or item.get("build_id") != "3c69bd584f1fe244":
                continue
            dest = traces[trace]
            event = item.get("event")
            if event == "request_received":
                dest["received"] = item.get("utc")
            if event in {"request_completed", "request_failed", "sse_terminal", "http_body_closed", "request_finished"}:
                dest[event] = item.get("utc")
            if event == "interpretation_failed" and re.fullmatch(r"[A-Z0-9_]{3,90}", item.get("code", "")):
                dest["error_code"] = item["code"]
            if event == "native_sql_send" and re.search("annotation", item.get("sql_template", ""), re.I):
                dest["automatic_annotation_sql"] = True
            if event == "record_analysis_started":
                dest["record_analysis_started"] = True
            if event == "provider_transport_completed":
                model = item.get("model")
                if model and model not in dest.setdefault("observed_models", []):
                    dest["observed_models"].append(model)
for record in traces.values():
    finish = record.get("sse_terminal") or record.get("request_failed") or record.get("request_completed")
    if finish and record.get("received"):
        record["duration_ms"] = round(1000 * (datetime.fromisoformat(finish) - datetime.fromisoformat(record["received"])).total_seconds())
summary = {"whitelist": len(scope["sources"]), "traces": traces}
(out / "ui-trace-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
print(json.dumps(summary, indent=2))
