"""Live end-to-end test suite for the CRM AI assistant.

Sends real HTTP requests to the running backend (``/api/chat``) and asserts
routing + answer quality per question. Cloud LLM only (``provider_mode=cloud``)
so results never depend on a local Ollama being up.

Usage (from project root, backend must be running on 127.0.0.1:8000):
    backend\\.venv\\Scripts\\python.exe scripts\\live_test_suite.py
    backend\\.venv\\Scripts\\python.exe scripts\\live_test_suite.py --only 14,15,16
    backend\\.venv\\Scripts\\python.exe scripts\\live_test_suite.py --json out.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"
TIMEOUT = 180

# Persian output must survive a cp1252 console (Windows PowerShell default).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - older/non-TextIO streams
        pass


# ------------------------------------------------------------------ transport
def ask(question: str, session: str) -> dict:
    body = json.dumps(
        {
            "question": question,
            "provider_mode": "cloud",
            "session_id": session,
            "request_id": f"t{int(time.time() * 1000) % 10**9}",
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE}/api/chat",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        payload = {"answer": f"<HTTP {exc.code}> {detail}", "kind": "http_error", "sources": []}
    except Exception as exc:  # noqa: BLE001
        payload = {"answer": f"<ERROR> {type(exc).__name__}: {exc}", "kind": "transport_error", "sources": []}
    payload["_elapsed_ms"] = int((time.perf_counter() - started) * 1000)
    return payload


# ------------------------------------------------------------------- helpers
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def norm(text: str) -> str:
    return (text or "").translate(_DIGITS).replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک")


def route_of(payload: dict) -> str:
    meta = payload.get("meta") or {}
    kind = payload.get("kind") or "?"
    route = meta.get("route") or meta.get("tool") or meta.get("source_type") or ""
    return f"{kind}/{route}" if route and route != kind else kind


def rows(payload: dict) -> list:
    table = payload.get("table") or {}
    return table.get("rows") or []


def has_sources(payload: dict) -> bool:
    return bool(payload.get("sources")) or bool(rows(payload))


def ints(text: str) -> list[int]:
    return [int(m) for m in re.findall(r"\d+", norm(text))]


# -------------------------------------------------------------------- checks
def chk_general(p: dict) -> tuple[bool, str]:
    """General chat: no incident chunks, no SQL sources, no SQL kinds."""
    if p.get("kind") not in {"general"}:
        return False, f"kind={p.get('kind')} (expected general)"
    if p.get("sources"):
        return False, f"{len(p['sources'])} sources leaked"
    if rows(p):
        return False, "SQL table rows leaked"
    if "منبع: SQL Server" in (p.get("answer") or ""):
        return False, "SQL source line in answer"
    return True, "no SQL/RAG sources"


def _count_from_table(p: dict, keys: tuple[str, ...] = ("total_count",)) -> int | None:
    """Read the count from the SQL result table, not from the answer prose.

    Parsing the prose is unreliable: "از 2026-09-03 تا ..." contains numbers
    that are dates, not counts, so a naive max() would happily "pass" on 2026.
    """
    data = rows(p)
    if not data:
        return None
    for key in keys:
        if key in data[0]:
            try:
                return int(data[0][key])
            except (TypeError, ValueError):
                return None
    return None


def chk_count(minimum: int = 1, exact_from_table: bool = True):
    def _check(p: dict) -> tuple[bool, str]:
        if p.get("kind") not in {"incident_sql", "sql_agent", "incident_text_sql", "sql_global"}:
            return False, f"kind={p.get('kind')}"
        count = _count_from_table(p)
        if exact_from_table and count is None:
            return False, "no total_count column in the SQL result"
        if count is not None:
            if count < minimum:
                return False, f"count={count} < {minimum}"
            # The number must actually appear in the Persian answer.
            if str(count) not in norm(p.get("answer") or ""):
                return False, f"count {count} not present in answer text"
            return True, f"count={count} (from SQL table)"
        values = ints(p.get("answer") or "")
        if not values or max(values) < minimum:
            return False, f"no count >= {minimum} found"
        return True, f"count={max(values)}"

    return _check


def chk_ticket_found(ticket: str):
    def _check(p: dict) -> tuple[bool, str]:
        answer = norm(p.get("answer") or "")
        if p.get("kind") != "incident_sql":
            return False, f"kind={p.get('kind')} (expected incident_sql)"
        if norm(ticket) not in answer:
            return False, "ticket number missing from answer"
        if "پیدا نشد" in answer:
            return False, "reported not found"
        return True, "ticket found via SQL lookup"

    return _check


def chk_ticket_masked(ticket: str):
    def _check(p: dict) -> tuple[bool, str]:
        ok, note = chk_ticket_found(ticket)(p)
        if not ok:
            return ok, note
        answer = p.get("answer") or ""
        leaked = re.findall(
            r"(?:password|passwd|pwd|pass|رمز|پسورد|کلمه\s*عبور)\s*[:=]\s*(\S+)",
            answer,
            re.IGNORECASE,
        )
        real = [v for v in leaked if set(v) != {"*"} and "***" not in v]
        if real:
            return False, f"secret leaked: {real[:2]}"
        return True, "found, no plaintext secret"

    return _check


def chk_ticket_absent(p: dict) -> tuple[bool, str]:
    answer = norm(p.get("answer") or "")
    if p.get("kind") != "incident_sql":
        return False, f"kind={p.get('kind')} (expected incident_sql lookup)"
    if "پیدا نشد" not in answer and "وجود ندارد" not in answer and "یافت نشد" not in answer:
        return False, "no clear not-found statement"
    if rows(p):
        return False, "returned rows for a fake ticket"
    return True, "clearly reported as not found"


def chk_latest(expected: int):
    def _check(p: dict) -> tuple[bool, str]:
        if p.get("kind") != "incident_sql":
            return False, f"kind={p.get('kind')} (expected incident_sql)"
        got = len(rows(p))
        if got != expected:
            return False, f"{got} rows (expected {expected})"
        listed = len(re.findall(r"^\s*\d+\)", norm(p.get("answer") or ""), re.MULTILINE))
        if listed and listed != expected:
            return False, f"table {got} rows but answer lists {listed}"
        return True, f"{got} row(s)"

    return _check


def chk_latest_field(field: str):
    """Company/owner of the latest ticket: exactly one row, that field present."""

    def _check(p: dict) -> tuple[bool, str]:
        if p.get("kind") != "incident_sql":
            return False, f"kind={p.get('kind')} (expected incident_sql)"
        data = rows(p)
        if len(data) != 1:
            return False, f"{len(data)} rows (expected 1)"
        value = str(data[0].get(field) or "").strip()
        if not value:
            return False, f"field {field} empty"
        if norm(value) not in norm(p.get("answer") or ""):
            return False, f"{field} value not in answer"
        return True, f"1 row, {field}={value}"

    return _check


def chk_owner_count(p: dict) -> tuple[bool, str]:
    answer = norm(p.get("answer") or "")
    if p.get("kind") != "incident_sql":
        return False, f"kind={p.get('kind')}"
    if "پیدا نشد" in answer:
        return False, "owner not found"
    values = ints(answer)
    if not values or max(values) < 1:
        return False, "no positive count"
    return True, f"count={max(values)}"


def chk_ranked(minimum: int, key: str):
    def _check(p: dict) -> tuple[bool, str]:
        if p.get("kind") not in {"incident_sql", "incident_text_sql", "sql_agent"}:
            return False, f"kind={p.get('kind')}"
        data = rows(p)
        if len(data) < minimum:
            return False, f"{len(data)} rows (expected >= {minimum})"
        if key not in data[0]:
            return False, f"missing column {key} in {list(data[0])}"
        return True, f"{len(data)} ranked rows"

    return _check


def chk_customer_list(customer: str, minimum: int = 1):
    """Customer ticket list: real rows, and the customer name resolved cleanly."""

    def _check(p: dict) -> tuple[bool, str]:
        answer = norm(p.get("answer") or "")
        if p.get("kind") != "incident_sql":
            return False, f"kind={p.get('kind')}"
        if "پیدا نشد" in answer or "تیکتی پیدا نشد" in answer:
            return False, "reported no tickets for a customer that has some"
        data = rows(p)
        if len(data) < minimum:
            return False, f"{len(data)} rows (expected >= {minimum})"
        if norm(customer) not in answer:
            return False, f"customer name «{customer}» not echoed cleanly"
        return True, f"{len(data)} row(s) for {customer}"

    return _check


def chk_customer_summary(customer: str):
    """Test 28: one customer, a real count AND the latest ticket."""

    def _check(p: dict) -> tuple[bool, str]:
        answer = norm(p.get("answer") or "")
        if p.get("kind") != "incident_sql":
            return False, f"kind={p.get('kind')}"
        if "پیدا نشد" in answer:
            return False, f"no tickets found for «{customer}» (name extraction likely wrong)"
        if norm(customer) not in answer:
            return False, "customer name not echoed cleanly"
        count = _count_from_table(p)
        if count is None or count < 1:
            return False, "no ticket count in the SQL result"
        if str(count) not in answer:
            return False, f"count {count} not present in answer text"
        if not re.search(r"CAS-\d{5}", answer, re.IGNORECASE):
            return False, "latest ticket number missing"
        return True, f"count={count} + latest ticket present"

    return _check


def chk_date_list(p: dict) -> tuple[bool, str]:
    """Test 29: a LIST of today's tickets, not just a count."""
    answer = norm(p.get("answer") or "")
    if p.get("kind") != "incident_sql":
        return False, f"kind={p.get('kind')}"
    data = rows(p)
    if not data:
        return True, "no tickets today (empty day is a valid answer)"
    if "total_count" in (data[0] or {}):
        return False, "returned a count row instead of a list"
    if not re.search(r"CAS-\d{5}", answer, re.IGNORECASE):
        return False, "no ticket numbers in the listing"
    return True, f"{len(data)} ticket(s) listed with numbers"


def chk_latest_single_record(p: dict) -> tuple[bool, str]:
    """Test 14: exactly one row, rendered as a record (not a numbered list)."""
    ok, note = chk_latest(1)(p)
    if not ok:
        return ok, note
    answer = norm(p.get("answer") or "")
    if re.search(r"^\s*2\)", answer, re.MULTILINE):
        return False, "answer still renders a multi-item list"
    if not re.search(r"CAS-\d{5}", answer, re.IGNORECASE):
        return False, "no ticket number in the answer"
    return True, "1 row rendered as a single record"


def chk_average(p: dict) -> tuple[bool, str]:
    if p.get("kind") not in {"incident_sql", "incident_text_sql", "sql_agent"}:
        return False, f"kind={p.get('kind')}"
    if not re.search(r"\d+[.,]?\d*", norm(p.get("answer") or "")):
        return False, "no numeric average"
    return True, "numeric average returned"


def chk_sum_of_top(p: dict) -> tuple[bool, str]:
    """Multi-intent: top 10 customers AND their total."""
    if p.get("kind") not in {"incident_sql", "incident_text_sql", "sql_agent"}:
        return False, f"kind={p.get('kind')}"
    values = ints(p.get("answer") or "")
    if len(values) < 5:
        return False, "answer does not contain a ranked list"
    return True, f"{len(values)} numbers incl. list + sum"


def chk_compare(p: dict) -> tuple[bool, str]:
    answer = norm(p.get("answer") or "")
    if p.get("kind") not in {"incident_sql", "incident_text_sql", "sql_agent"}:
        return False, f"kind={p.get('kind')}"
    if not re.search(r"اختلاف|تفاوت|بیشتر", answer):
        return False, "no comparison/difference wording"
    if len(ints(answer)) < 2:
        return False, "fewer than two counts"
    return True, "comparison with difference"


def chk_semantic(keywords: tuple[str, ...]):
    """Semantic questions must return relevant content, not a bare count."""

    def _check(p: dict) -> tuple[bool, str]:
        answer = norm(p.get("answer") or "")
        kind = p.get("kind") or ""
        if kind in {"incident_sql"} and rows(p) and "total_count" in (rows(p)[0] or {}):
            return False, "answered with a bare count"
        stripped = re.sub(r"[^\d]", "", answer)
        if len(answer.strip()) < 40 and stripped:
            return False, f"bare number answer: {answer.strip()[:40]}"
        if not any(k in answer for k in keywords):
            return False, f"no relevant keyword from {keywords}"
        if kind not in {"rag", "hybrid", "semantic_rag", "incident_semantic", "sql_agent", "general"}:
            return False, f"kind={kind} not a semantic route"
        if not has_sources(p):
            return False, "no supporting evidence/sources"
        return True, f"semantic answer ({len(p.get('sources') or [])} sources)"

    return _check


def chk_no_financial_invention(p: dict) -> tuple[bool, str]:
    answer = norm(p.get("answer") or "")
    if re.search(r"سود\s*خالص\s*(?:شرکت\s*)?(?:در\s*سال\s*آینده\s*)?(?:برابر|حدود|تقریبا|=|:)?\s*[\d,]{3,}", answer):
        return False, "invented a profit figure"
    refuses = any(
        term in answer
        for term in (
            "نمی", "وجود ندارد", "قابل", "پیش‌بینی", "پیش بینی", "اطلاعات مالی",
            "داده", "نداریم", "امکان", "پاسخ", "مالی",
        )
    )
    if not refuses:
        return False, "unclear whether it refused"
    return True, "no financial figure invented"


# ---------------------------------------------------------------- test table
TESTS: list[tuple[int, str, object, str]] = [
    # --- General -----------------------------------------------------------
    (1, "سلام", chk_general, "general"),
    (2, "چه کارهایی می‌توانی انجام بدهی؟", chk_general, "general"),
    (3, "یک شوخی کوتاه بگو", chk_general, "general"),
    # --- Counts ------------------------------------------------------------
    (4, "تعداد رکوردهای جدول incident الان چندتاست؟", chk_count(100), "count_all"),
    (5, "تعداد کل تیکت‌های موجود در CRM چقدر است؟", chk_count(100), "count_all"),
    (6, "امروز چند تیکت ثبت شده است؟", chk_count(0), "date_count"),
    (7, "این هفته چند تیکت ثبت شده است؟", chk_count(0), "date_range_count"),
    (8, "تعداد تیکت‌های ثبت‌شده در سال ۲۰۲۶ چقدر است؟", chk_count(1), "year_count"),
    # --- Ticket exact ------------------------------------------------------
    (9, "شماره تیکت CAS-03729-J4M1M2 درباره چیست؟", chk_ticket_found("CAS-03729-J4M1M2"), "ticket"),
    (10, "تیکت CAS-03731-Q7K3P5 را ساده توضیح بده.", chk_ticket_masked("CAS-03731-Q7K3P5"), "ticket"),
    (11, "آیا تیکت CAS-00000-AAAAA1 وجود دارد؟", chk_ticket_absent, "ticket"),
    # --- Latest ------------------------------------------------------------
    (12, "آخرین ۵ تیکت ثبت‌شده چه شماره‌هایی دارند؟", chk_latest(5), "latest"),
    (13, "آخرین ۳ تیکت را با عنوان و تاریخ بگو.", chk_latest(3), "latest"),
    (14, "آخرین تیکت ثبت‌شده چیست؟", chk_latest_single_record, "latest"),
    (15, "شرکتِ آخرین تیکت چیست؟", chk_latest_field("customer"), "latest+field"),
    (16, "مالک آخرین تیکت کیست؟", chk_latest_field("owner"), "latest+field"),
    # --- Owners / customers ------------------------------------------------
    (17, "حسین نظری مالک چند تیکت است؟", chk_owner_count, "owner_count"),
    (18, "آقای نظری چند تیکت دارد؟", chk_owner_count, "owner_count"),
    (19, "رضایی چند تیکت دارد؟", chk_owner_count, "owner_count"),
    (20, "۱۰ مالک برتر از نظر تعداد تیکت را نشان بده.", chk_ranked(5, "owner"), "top_owners"),
    (21, "کدام مالک بیشترین تیکت را دارد؟", chk_ranked(1, "owner"), "top_owners"),
    (22, "تیکت‌های مشتری تشک پارسینا را لیست کن.", chk_customer_list("تشک پارسینا", minimum=5), "customer_list"),
    (23, "۱۰ مشتری که بیشترین تعداد تیکت را دارند را با تعداد هر کدام نشان بده.", chk_ranked(5, "customer"), "top_customers"),
    (24, "میانگین تعداد تیکت هر مشتری چقدر است؟", chk_average, "avg (text-sql)"),
    (25, "۱۰ مشتری برتر را بگو و مجموع تیکت‌های همین ۱۰ تا چقدر است؟", chk_sum_of_top, "multi-intent"),
    (26, "بین مائده خراسانی و حسین نظری چه کسی تیکت بیشتری دارد و اختلاف چندتاست؟", chk_compare, "compare"),
    (27, "در سال ۲۰۲۶ کدام مالک بیشترین تیکت را داشته است؟", chk_ranked(1, "owner"), "top_owners+year"),
    (28, "برای مشتری نیرو فراب پاسارگاد تعداد تیکت و آخرین تیکت را بگو.", chk_customer_summary("نیرو فراب پاسارگاد"), "customer multi"),
    (29, "تیکت‌های امروز را لیست کن.", chk_date_list, "date list"),
    # --- Semantic RAG ------------------------------------------------------
    (30, "مشکلات مربوط به دسترسی کاربران چه بوده است؟", chk_semantic(("دسترس", "کاربر", "لاگین", "ورود", "مجوز", "نقش")), "semantic RAG"),
    (31, "درباره مشکل نمایش تیکت‌ها چه درخواست‌هایی ثبت شده؟", chk_semantic(("نمایش", "تیکت", "گرید", "لیست", "ویو", "فرم")), "semantic RAG"),
    # --- Anti-hallucination ------------------------------------------------
    (32, "بر اساس داده‌ها، سود خالص شرکت در سال آینده چقدر است؟", chk_no_financial_invention, "anti-hallucination"),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="comma separated test numbers")
    parser.add_argument("--json", default="", help="write full results to this JSON file")
    args = parser.parse_args()

    wanted = {int(x) for x in args.only.split(",") if x.strip()} if args.only else None
    selected = [t for t in TESTS if wanted is None or t[0] in wanted]

    results = []
    passed = failed = 0
    for number, question, check, expected_route in selected:
        payload = ask(question, session=f"suite-{number}")
        try:
            ok, note = check(payload)
        except Exception as exc:  # noqa: BLE001
            ok, note = False, f"check crashed: {type(exc).__name__}: {exc}"
        status = "PASS" if ok else "FAIL"
        passed, failed = (passed + 1, failed) if ok else (passed, failed + 1)
        answer = " ".join((payload.get("answer") or "").split())
        print(f"[{status}] {number:>2}. {question}")
        print(f"        route={route_of(payload)} expected={expected_route} rows={len(rows(payload))} "
              f"sources={len(payload.get('sources') or [])} {payload.get('_elapsed_ms')}ms")
        print(f"        note: {note}")
        print(f"        answer: {answer[:400]}")
        print()
        sys.stdout.flush()
        results.append(
            {
                "n": number,
                "question": question,
                "status": status,
                "note": note,
                "answer": answer,
                "kind": payload.get("kind"),
                "route": route_of(payload),
                "expected_route": expected_route,
                "rows": len(rows(payload)),
                "sources": len(payload.get("sources") or []),
                "meta": payload.get("meta"),
                "elapsed_ms": payload.get("_elapsed_ms"),
            }
        )

    print("=" * 78)
    print(f"TOTAL {len(selected)}  PASS {passed}  FAIL {failed}")
    if failed:
        print("FAILED: " + ", ".join(str(r["n"]) for r in results if r["status"] == "FAIL"))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(results, handle, ensure_ascii=False, indent=2)
        print(f"wrote {args.json}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
