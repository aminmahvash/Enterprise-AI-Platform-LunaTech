"""Repair-batch acceptance battery (six items + full regression).

Covers, in the mandated priority order:
  1. credential masking in ALL THREE outgoing layers (answer/rows/sources+meta)
  2. «بی-جواب» / «بی جواب» / «بی‌جواب» / «بی-پاسخ» all reach the analysis path
  3. confident-but-irrelevant answers are refused (no count_all/DEFINITION/top)
  4. glued suffix extraction («چطوره», «تیکتهای X»)
  5. route-aware slot-fill after thread / 360
  6. «جدول‌ها را توضیح بده» describes every catalog table

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_repair_batch.py
"""

from __future__ import annotations

import sys

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from app.services.chat_service import ChatResult, _format_schema_overview, fill_slots  # noqa: E402
from app.services.incident_sql import (  # noqa: E402
    IncidentSqlService,
    is_plausible_entity_name,
    mask_secrets,
)
from app.services.question_router import QuestionRoute, get_question_router  # noqa: E402

FAILURES: list[str] = []


def check(label: str, actual, expected) -> None:
    if actual == expected:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def check_true(label: str, cond: bool, detail: str = "") -> None:
    if cond:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {detail}")
        FAILURES.append(label)


def route(q: str) -> QuestionRoute:
    return get_question_router().classify(q).route


# --------------------------------------------------------------- item 1
def test_item1_masking_all_layers() -> None:
    print("1) credential masking in every outgoing layer")
    secret = "Shayan462@"
    desc = f"یک یوزر با تمام دسترسی بساز\nusername: shayan\npassword: {secret}"
    row = {"ticket": "CAS-03731-Q7K3P5", "description": desc, "created": "2026-09-01"}
    res = ChatResult(
        answer=f"خلاصه: {desc}",
        kind="incident_sql",
        sources=[{"text": f"evidence: {desc}"}],
        table={"columns": list(row), "rows": [dict(row)]},
        meta={"generated_sql": f"-- {desc}", "sample": [dict(row)]},
        session_id="t",
    )
    check_true("answer masked", secret not in res.answer)
    check_true("table.rows masked", secret not in str(res.table))
    check_true("sources masked", secret not in str(res.sources))
    check_true("meta masked", secret not in str(res.meta))
    check_true("label preserved", "***" in str(res.table["rows"][0]["description"]))
    check("innocent prose intact", mask_secrets("یوزر با تمام دسترسی"), "یوزر با تمام دسترسی")


# --------------------------------------------------------------- item 2
def test_item2_unanswered_normalisation() -> None:
    print("2) «بی-جواب» term normalisation (hyphen/ZWNJ/space all equal)")
    for q in (
        "کدام مشتری‌ها بیشترین تیکت بی-جواب را دارند؟",
        "کدام مشتری‌ها بیشترین تیکت بی جواب را دارند؟",
        "کدام مشتری‌ها بیشترین تیکت بی‌جواب را دارند؟",
        "کدام مشتری بیشترین تیکت بی-پاسخ دارد؟",
        "کدام مشتری بیشترین تیکت بی پاسخ دارد؟",
    ):
        check_true(f"not top-customers: {q[:38]}…", route(q) is not QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL)
        check(f"-> SQL_AGENT: {q[:30]}…", route(q), QuestionRoute.SQL_AGENT)
    # ticket ids keep their hyphens (regression from the normalisation fix)
    check("CAS id still routes to lookup", route("تیکت CAS-03729-J4M1M2 درباره چیست؟"), QuestionRoute.INCIDENT_TICKET_SQL)


# --------------------------------------------------------------- item 3
def test_item3_no_confident_irrelevant() -> None:
    print("3) confident-but-irrelevant answers refused")
    banned = {
        QuestionRoute.INCIDENT_COUNT_SQL,
        QuestionRoute.INCIDENT_DATE_COUNT_SQL,
        QuestionRoute.INCIDENT_YEAR_COUNT_SQL,
        QuestionRoute.DEFINITION,
        QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL,
    }
    for q in (
        "کدام مشتری قرارداد فسخ کرده",
        "وضعیت لرزش زمین چطور",
        "مشترک‌ترین موضوع ماه اخیر",
    ):
        r = route(q)
        check_true(f"{q[:34]}… not a bogus deterministic answer ({r.value})", r not in banned, f"-> {r.value}")
    # verb phrases are not entity names
    check("«قرارداد فسخ کرده» rejected as name", is_plausible_entity_name("قرارداد فسخ کرده"), False)
    check("«نیرو فراب» accepted as name", is_plausible_entity_name("نیرو فراب"), True)
    # two-company compare has a real route now
    check("compare two companies", route("مقایسه نیرو فراب و خانه سرمایه"), QuestionRoute.COMPANY_COMPARE_SQL)
    # most-common subject goes to the multi-table agent
    check("most-common subject", route("مشترک‌ترین موضوع ماه اخیر"), QuestionRoute.SQL_AGENT)


# --------------------------------------------------------------- item 4
def test_item4_glued_suffixes() -> None:
    print("4) glued question/plural suffixes stripped")
    e = IncidentSqlService.extract_entity_candidate
    check("«چطوره»", e("شرکت نیرو فراب چطوره؟")[1], "نیرو فراب")
    check("«چطور؟»", e("وضعیت مشتری مدیران صنعت چطور؟")[1], "مدیران صنعت")
    check("«تیکتهای X» glued", IncidentSqlService.extract_latest_entity("اخرین تیکتهای بهینه چوب")[1], "بهینه چوب")
    check("«تیکت‌های X» ZWNJ", IncidentSqlService.extract_latest_entity("آخرین تیکت‌های بهینه چوب")[1], "بهینه چوب")
    check("«تعداد تیکتهای شیخی»", e("تعداد تیکتهای شیخی")[1], "شیخی")
    check("«و جوابش چی بود»", e("آخرین تیکت خانه سرمایه و جوابش چی بود؟")[1], "خانه سرمایه")


# --------------------------------------------------------------- item 5
def test_item5_slot_fill() -> None:
    print("5) route-aware slot-fill")
    thread = {"route": "TICKET_THREAD", "raw_question": "تیکت CAS-03746-P2V5Y4 چه شد؟"}
    card = {"route": "COMPANY_360", "raw_question": "اطلاعات شرکت نیرو فراب"}
    r1 = fill_slots(thread, "جوابش چی بود؟") or ""
    check_true("thread + «جوابش چی بود؟» keeps ticket", "CAS-03746-P2V5Y4" in r1, r1)
    check_true("thread follow-up is a thread ask", "جواب" in r1, r1)
    r2 = fill_slots(thread, "چرا کنسل شد؟") or ""
    check_true("thread + «چرا کنسل شد؟» keeps ticket", "CAS-03746-P2V5Y4" in r2, r2)
    r3 = fill_slots(card, "تماس هاش چیا بود؟") or ""
    check_true("360 + «تماس هاش» keeps company", "نیرو فراب" in r3, r3)
    r4 = fill_slots(card, "تیکتاش چنده؟") or ""
    check_true("360 + «تیکتاش چنده» -> count of same company", "نیرو فراب" in r4 and "چند" in r4, r4)
    # no nonsense concatenation any more
    check_true("no «چند تیکت دارد» glued onto a reply fragment", "جوابش چی بود چند تیکت" not in r1, r1)
    # date follow-up regression
    prev = {"route": "INCIDENT_DATE_COUNT_SQL", "raw_question": "امروز چند تیکت ثبت شده است؟"}
    check("date follow-up «دیروز چی؟»", fill_slots(prev, "دیروز چی؟"), "دیروز چند تیکت ثبت شده است؟")


# --------------------------------------------------------------- item 6
def test_item6_schema_overview() -> None:
    print("6) «جدول‌ها را توضیح بده» -> all catalog tables")
    from app.sql_agent import catalog

    for q in ("جدول‌ها را توضیح بده", "جداول را توضیح بده", "جدولها را توضیح بده"):
        check(f"route {q}", route(q), QuestionRoute.SCHEMA_OVERVIEW)
    text = _format_schema_overview()
    for key in catalog.table_names():
        check_true(f"overview mentions «{key}»", key in text)
    check_true("more than incident described", text.count("•") >= 5, f"bullets={text.count('•')}")


# --------------------------------------------------- full regression battery
def test_regression() -> None:
    print("R) full regression")
    check("360 مدیران صنعت", route("وضعیت مشتری مدیران صنعت چطور؟"), QuestionRoute.COMPANY_360)
    check("360 نیرو فراب", route("وضعیت مشتری نیرو فراب چطور؟"), QuestionRoute.COMPANY_360)
    check("اطلاعات شرکت پارس فریم", route("اطلاعات شرکت پارس فریم"), QuestionRoute.COMPANY_360)
    check("latest+thread خانه سرمایه", route("آخرین تیکت خانه سرمایه و جوابش چی بود؟"), QuestionRoute.LATEST_THREAD)
    check("company list ماه", route("شرکت‌هایی که این ماه تیکت ثبت کرده‌اند"), QuestionRoute.COMPANY_LIST_SQL)
    check("«تیکتای خراسانی چنده»", route("تیکتای خراسانی چنده"), QuestionRoute.INCIDENT_OWNER_SQL)
    check("«چند تیکت نیرو فراب دارد؟»", route("چند تیکت نیرو فراب دارد؟"), QuestionRoute.INCIDENT_OWNER_SQL)
    check("«تعداد تیکت های شیخی» entity", IncidentSqlService.extract_entity_candidate("تعداد تیکت های شیخی")[1], "شیخی")
    check("ticket thread CAS", route("تیکت CAS-03746-P2V5Y4 چه شد؟"), QuestionRoute.TICKET_THREAD)
    check("bare CAS lookup", route("CAS-03746-P2V5Y4 چیست"), QuestionRoute.INCIDENT_TICKET_SQL)
    check("greeting", route("سلام"), QuestionRoute.GENERAL)
    check("total count", route("تعداد کل تیکت‌های موجود در CRM چقدر است؟"), QuestionRoute.INCIDENT_COUNT_SQL)


def main() -> int:
    for t in (
        test_item1_masking_all_layers,
        test_item2_unanswered_normalisation,
        test_item3_no_confident_irrelevant,
        test_item4_glued_suffixes,
        test_item5_slot_fill,
        test_item6_schema_overview,
        test_regression,
    ):
        t()
        print()
    if FAILURES:
        print(f"RESULT: {len(FAILURES)} failure(s)")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("RESULT: ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
