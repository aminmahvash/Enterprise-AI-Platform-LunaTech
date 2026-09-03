"""Verify the SSE streaming path behaves like the non-streaming path.

The UI talks to ``POST /api/chat/stream``, so the routing fixes must hold there
too: general chat must carry no sources, and a singular "آخرین تیکت" must stream
exactly one record.

Usage (backend must be running):
    backend\\.venv\\Scripts\\python.exe scripts\\live_stream_check.py
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8000"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass


def stream(question: str) -> dict:
    """Consume one SSE response and collapse it into a summary dict."""
    request_id = f"s{int(time.time() * 1000) % 10**9}"
    body = json.dumps(
        {"question": question, "provider_mode": "cloud", "request_id": request_id, "session_id": request_id},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE}/api/chat/stream", data=body,
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"}, method="POST",
    )
    out = {"answer": "", "kind": "", "sources": 0, "rows": 0, "error": ""}
    with urllib.request.urlopen(req, timeout=180) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            kind = event.get("type")
            if kind == "meta":
                out["kind"] = event.get("kind") or ""
                out["sources"] = len(event.get("sources") or [])
                out["rows"] = len(((event.get("table") or {}).get("rows")) or [])
            elif kind == "token":
                out["answer"] += event.get("content") or ""
            elif kind == "error":
                out["error"] = event.get("message") or "error"
    return out


CASES = [
    ("سلام", "general", 0, 0),
    ("یک شوخی کوتاه بگو", "general", 0, 0),
    ("چه کارهایی می‌توانی انجام بدهی؟", "general", 0, 0),
    ("تعداد کل تیکت‌های موجود در CRM چقدر است؟", "incident_sql", 0, 1),
    ("آخرین تیکت ثبت‌شده چیست؟", "incident_sql", 0, 1),
    ("مالک آخرین تیکت کیست؟", "incident_sql", 0, 1),
    ("آخرین ۳ تیکت را با عنوان و تاریخ بگو.", "incident_sql", 0, 3),
]


def main() -> int:
    failures = 0
    for question, want_kind, want_sources, want_rows in CASES:
        got = stream(question)
        problems = []
        if got["error"]:
            problems.append(f"error={got['error'][:120]}")
        if got["kind"] != want_kind:
            problems.append(f"kind={got['kind']} != {want_kind}")
        if got["sources"] != want_sources:
            problems.append(f"sources={got['sources']} != {want_sources}")
        if got["rows"] != want_rows:
            problems.append(f"rows={got['rows']} != {want_rows}")
        if not got["answer"].strip():
            problems.append("empty answer")
        if want_kind == "general" and "منبع: SQL Server" in got["answer"]:
            problems.append("SQL source line leaked into general chat")
        status = "PASS" if not problems else "FAIL"
        failures += bool(problems)
        answer = " ".join(got["answer"].split())[:160]
        print(f"[{status}] {question}")
        print(f"        kind={got['kind']} sources={got['sources']} rows={got['rows']}")
        if problems:
            print(f"        problems: {'; '.join(problems)}")
        print(f"        answer: {answer}")
        print()
    print("=" * 70)
    print(f"STREAM CHECK: {len(CASES) - failures}/{len(CASES)} PASS")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
