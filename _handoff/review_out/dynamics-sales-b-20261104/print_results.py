import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

with open("C:/Lunatech/review_out/dynamics-sales-b-20261104/live_15_results.json", "r", encoding="utf-8") as f:
    data = json.load(f)

for c in ("cycle_1", "cycle_2"):
    print(f"\n==================== {c.upper()} ====================")
    for i, d in enumerate(data[c], 1):
        q = d.get("question", "")
        st = d.get("status", "")
        meta = d.get("meta", {})
        ans = d.get("answer", "").strip()
        print(f"\n--- S{i:02d}: {q} ---")
        print(f"Status: {st} | Elapsed: {d['elapsed']:.2f}s | Trace: {d['trace_id']}")
        print(f"Meta: {meta}")
        print(f"Answer: {ans[:200]}")
