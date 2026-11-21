import json
from pathlib import Path

out = Path(__file__).resolve().parent
state = json.loads((out.parent / "isolated-state.json").read_text(encoding="utf-8-sig"))
assert state["port"] == 18004
base = Path(state["path"])
def items(path):
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            try:
                yield json.loads(line)
            except ValueError:
                continue

traces = sorted([(row["utc"], row["trace_id"]) for path in (base / "trace-18004").glob("owner-trace*.jsonl")
                 for row in items(path)
                 if row.get("event") == "request_received" and row.get("build_id") == "3c69bd584f1fe244"])
metrics = list(items(base / "metrics.jsonl"))
a2 = "d3687732-b306-477d-bc7e-30094f9591a7"
a6 = "0d9d3f2e-02e0-47b4-95fb-e6270fb9223a"
a11 = "44efafab-876e-4337-aba9-8987972b1715"
a13 = "84171d14-2c7e-4fef-8754-a36e1cf35ffb"
def at(rid):
    matches = [i for i, row in enumerate(metrics) if row.get("request_id") == rid]
    assert len(matches) == 1
    return matches[0]

a, b, c, d = map(at, (a2, a6, a11, a13))
assert [trace for _, trace in traces[:7]] == [
    "2368f577e26b", "79017592ba19", "8e79378415d4", "32ee6284560c",
    "8e5cf4462ecf", "4710bd95aa1c", "39d8b3a31d15"]
assert b-a == 4 and metrics[a-1]["status"] == metrics[a+1]["status"] == "done"
assert metrics[a-1]["llm_calls"] == 2 and metrics[a+1]["llm_calls"] == 1
assert metrics[a+2]["request_id"] == "bffc5f0a-f037-49b6-908a-5086cfb2e2dc"
assert metrics[a+3]["request_id"] == "1c72816b-8073-4493-bbb0-68ae201335d1"
assert d-c == 2 and metrics[c+1]["status"] == "unsupported"
tail = json.loads((out / "smoke-api-middle.json").read_text(encoding="utf-8"))
assert tail[-1]["request_id"] == a11
idx12 = 6 + len(tail)
assert traces[idx12][1] == "bd9878b27147"
summary = {"1": metrics[a-1]["request_id"], "3": metrics[a+1]["request_id"], "12": metrics[c+1]["request_id"],
           "method": "Sequential owner trace and sanitized metrics correlation, anchored by the exact request IDs of cases 2, 5, 6, 11 and 13.",
           "anchors": [a2, a6, a11, a13]}
(out / "ui-request-correlation.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
print(json.dumps(summary, indent=2))
