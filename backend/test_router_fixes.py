"""Offline regression tests for the router/extractor fixes (bugs A-G).

No live SQL Server, no LLM, no vector store: this only exercises the pure
classification and extraction logic, so it is safe to run anywhere and fast
enough for a pre-commit check.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_router_fixes.py
"""

from __future__ import annotations

import sys
from datetime import date

sys.path.insert(0, "backend")

# Fail-fast offline guards: block real network/DB before any app module imports
from test_offline_guard import install_early_offline_guards
install_early_offline_guards()

from app.services import timefilter  # noqa: E402
from app.services.chat_service import _validated_ticket_answer, fill_slots  # noqa: E402
from app.sql_agent.formatter import format_results  # noqa: E402
from app.services.company_360 import Company360Service  # noqa: E402
from app.services.incident_sql import (  # noqa: E402
    IncidentSqlService,
    _find_entity_matches,
    disambiguate_entity,
    format_latest_answer,
    format_latest_entity_answer,
    format_owner_comparison_answer,
    format_ticket_answer,
    format_top_customers_sum_answer,
    mask_rows,
    mask_secrets,
)
from app.services.question_router import QuestionRoute, get_question_router  # noqa: E402

# Safe synthetic offline accounts stub for Company360Service._read
def _fake_router_accounts_read(self, sql, params=None, max_rows=None):
    accs = [
        {"account_id": "00000000-0000-0000-0000-000000000001", "name": "نیرو فراب پاسارگاد", "telephone": "02111111", "city": "تهران"},
        {"account_id": "00000000-0000-0000-0000-000000000002", "name": "شرکت مهندسی ساتین", "telephone": "02122222", "city": "تهران"},
        {"account_id": "00000000-0000-0000-0000-000000000003", "name": "مدیران خودرو", "telephone": "02133333", "city": "تهران"},
        {"account_id": "00000000-0000-0000-0000-000000000004", "name": "مدیران پارس", "telephone": "02144444", "city": "اصفهان"},
    ]
    if params:
        out = []
        for p in params:
            raw = str(p).replace("%", "").strip()
            for a in accs:
                if raw and raw in a["name"]:
                    if a not in out:
                        out.append(a)
        return out
    return accs


ORIGINAL_COMPANY360_READ = Company360Service._read
import contextlib


@contextlib.contextmanager
def patch_company_read(fake_fn):
    """Context manager for temporary scoped monkeypatching of Company360Service._read."""
    orig = Company360Service._read
    Company360Service._read = fake_fn
    try:
        yield
    finally:
        Company360Service._read = orig


from typing import Any

FAILURES: list[str] = []
KNOWN_PRODUCT_FAILURES: list[dict[str, Any]] = []

from app.services.crm_vocabulary import (
    OPPORTUNITY_PRECEDENCE,
    OPPORTUNITY_STATUS_ALIASES,
    resolve_statuses,
)


def test_status_resolver_prefers_longest_overlapping_phrase():
    print("H5) longest overlapping phrase wins")
    check(
        "موقتا متوقف single onhold",
        resolve_statuses(
            "فرصت موقتا متوقف ساتین",
            OPPORTUNITY_STATUS_ALIASES.items(),
            OPPORTUNITY_PRECEDENCE,
        ),
        [("موقتا متوقف", "onhold")],
    )


def test_status_resolver_keeps_disjoint_statuses():
    print("H5) disjoint statuses kept")
    check(
        "باز + برنده kept",
        resolve_statuses(
            "فرصت باز و برنده",
            OPPORTUNITY_STATUS_ALIASES.items(),
            OPPORTUNITY_PRECEDENCE,
        ),
        [("باز", "open"), ("برنده", "won")],
    )


def test_status_resolver_does_not_match_open_inside_lost():
    print("H5) no substring match inside lost")
    check(
        "بازنده lost only",
        resolve_statuses(
            "فرصت بازنده",
            OPPORTUNITY_STATUS_ALIASES.items(),
            OPPORTUNITY_PRECEDENCE,
        ),
        [("بازنده", "lost")],
    )


def check(label: str, actual, expected) -> None:
    if actual == expected:
        print(f"  ok   {label}: {actual}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def check_true(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {detail}")
        FAILURES.append(label)


def route(question: str) -> QuestionRoute:
    return get_question_router().classify(question).route


def test_monkeypatch_restores_identity() -> None:
    """Guard: Company360Service._read patch restores original identity upon scope exit."""
    print("Guard) Company360Service._read patch identity restoration")
    orig_identity = Company360Service._read
    dummy_fn = lambda self, *a, **kw: []
    with patch_company_read(dummy_fn):
        check("read patched inside scope", Company360Service._read is dummy_fn, True)
    check("read restored after scope", Company360Service._read is orig_identity, True)


def setup_function():
    """Clear failures before each test so failures do not leak between test functions."""
    FAILURES.clear()


def teardown_function():
    """Ensure any failure or forbidden access recorded during pytest execution raises AssertionError immediately."""
    from test_offline_guard import FORBIDDEN_ACCESS_ATTEMPTS
    if FORBIDDEN_ACCESS_ATTEMPTS:
        raise AssertionError(f"Forbidden access detected in router test: {len(FORBIDDEN_ACCESS_ATTEMPTS)} events")
    if FAILURES:
        last = FAILURES[-1]
        FAILURES.clear()
        raise AssertionError(f"Check failure in test function: {last}")


def test_general_chat_routes() -> None:
    """Bug B: greetings / capability / joke never reach a data route."""
    print("B) general chat -> GENERAL")
    for question in (
        "سلام",
        "سلام خوبی",
        "صبح بخیر",
        "ممنون",
        "چه کارهایی می‌توانی انجام بدهی؟",
        "چه کاری می‌تونی برام انجام بدی؟",
        "قابلیت‌هایت چیست؟",
        "خودت را معرفی کن",
        "یک شوخی بگو",
        "یک شوخی کوتاه بگو",
        "یه جوک تعریف کن",
    ):
        check(f"{question!r}", route(question), QuestionRoute.GENERAL)


def test_unrecognized_inputs_clarify() -> None:
    """Unknown short/long noise must never reach SQL-Agent or return a count."""
    print("H) unrecognized input -> CLARIFY")
    for question in ("ا", "م", "امنتخهعغنت", "abc", "ژ ک ف"):
        check(f"{question!r}", route(question), QuestionRoute.CLARIFY)


def test_count_synonyms() -> None:
    """Bug E: every total-count phrasing hits the deterministic count tool."""
    print("E) total count synonyms -> INCIDENT_COUNT_SQL")
    for question in (
        "تعداد رکوردهای جدول incident الان چندتاست؟",
        "تعداد کل تیکت‌های موجود در CRM چقدر است؟",
        "تعداد کل تیکت ها چندتا هست؟",
        "چند تیکت ثبت شده؟",
        "در کل چند تیکت داریم؟",
        "مجموعا چند تیکت در سیستم هست؟",
    ):
        check(f"{question!r}", route(question), QuestionRoute.INCIDENT_COUNT_SQL)


def test_latest_routes_and_limits() -> None:
    """Bug A: singular latest = TOP 1; explicit N = TOP N; field-of-latest = 1 field."""
    print("A) latest routing + limits")
    check("'آخرین تیکت ثبت‌شده چیست؟' route", route("آخرین تیکت ثبت‌شده چیست؟"), QuestionRoute.INCIDENT_LATEST_SQL)
    check("'آخرین ۵ تیکت' route", route("آخرین ۵ تیکت ثبت‌شده چه شماره‌هایی دارند؟"), QuestionRoute.INCIDENT_LATEST_SQL)
    check("'شرکتِ آخرین تیکت' route", route("شرکتِ آخرین تیکت چیست؟"), QuestionRoute.INCIDENT_LATEST_FIELD_SQL)
    check("'مالک آخرین تیکت' route", route("مالک آخرین تیکت کیست؟"), QuestionRoute.INCIDENT_LATEST_FIELD_SQL)

    extract = IncidentSqlService.extract_latest_limit
    check("limit('آخرین تیکت ثبت‌شده چیست؟')", extract("آخرین تیکت ثبت‌شده چیست؟"), 1)
    check("limit('آخرین تیکت')", extract("آخرین تیکت"), 1)
    check("limit('جدیدترین تیکت کدام است؟')", extract("جدیدترین تیکت کدام است؟"), 1)
    check("limit('آخرین ۵ تیکت ...')", extract("آخرین ۵ تیکت ثبت‌شده چه شماره‌هایی دارند؟"), 5)
    check("limit('آخرین ۳ تیکت ...')", extract("آخرین ۳ تیکت را با عنوان و تاریخ بگو."), 3)
    check("limit('آخرین 12 تیکت')", extract("آخرین 12 تیکت"), 12)
    check("limit('۱۰ تیکت آخر')", extract("۱۰ تیکت آخر را نشان بده"), 10)

    field = IncidentSqlService.extract_latest_field
    check("field('شرکتِ آخرین تیکت چیست؟')", field("شرکتِ آخرین تیکت چیست؟"), "customer")
    check("field('مالک آخرین تیکت کیست؟')", field("مالک آخرین تیکت کیست؟"), "owner")
    check("field('آخرین تیکت ثبت‌شده چیست؟')", field("آخرین تیکت ثبت‌شده چیست؟"), None)
    check("field('آخرین ۳ تیکت را با عنوان و تاریخ بگو.')", field("آخرین ۳ تیکت را با عنوان و تاریخ بگو."), None)


def test_semantic_routes() -> None:
    """Bug C: content questions go to the semantic path, not an aggregate."""
    print("C) semantic ticket-content questions -> INCIDENT_SEMANTIC_SQL")
    for question in (
        "مشکلات مربوط به دسترسی کاربران چه بوده است؟",
        "درباره مشکل نمایش تیکت‌ها چه درخواست‌هایی ثبت شده؟",
        "مشکلات مربوط به گزارش‌ها چه بوده است؟",
    ):
        check(f"{question!r}", route(question), QuestionRoute.INCIDENT_SEMANTIC_SQL)
    # A metric word must still win: that is a number question, not a summary.
    check(
        "'تعداد مشکلات مربوط به دسترسی چندتاست؟' stays analytical",
        route("تعداد مشکلات مربوط به دسترسی چندتاست؟") is not QuestionRoute.INCIDENT_SEMANTIC_SQL,
        True,
    )

    terms = IncidentSqlService.extract_search_terms("مشکلات مربوط به دسترسی کاربران چه بوده است؟")
    check_true("search terms contain 'دسترسی'", any("دسترس" in t for t in terms), f"got {terms}")
    check_true("search terms contain 'کاربر'", any("کاربر" in t for t in terms), f"got {terms}")
    topic = IncidentSqlService.extract_topic("مشکلات مربوط به دسترسی کاربران چه بوده است؟")
    check_true("topic extracted", "دسترسی" in topic, f"got {topic!r}")


def test_opportunity_routes() -> None:
    """Standalone فرصت questions must reach the deterministic opportunity tools
    BEFORE the ticket-content semantic fallback, with OPEN={1,2}/WON={3}."""
    print("Opp) opportunity routing (count/list/status) + semantic guard")
    router = get_question_router()

    count = router.classify("نیرو فراب چند فرصت داره؟")
    check("'نیرو فراب چند فرصت داره؟' -> OPPORTUNITY_COUNT_SQL", count.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
    check("count params name", (count.params or {}).get("name"), "نیرو فراب")
    check("count has no status filter", (count.params or {}).get("statuses"), None)

    listing = router.classify("فرصت‌های نیرو فراب")
    check("'فرصت‌های نیرو فراب' -> OPPORTUNITY_LIST_SQL", listing.route, QuestionRoute.OPPORTUNITY_LIST_SQL)
    check("list params name", (listing.params or {}).get("name"), "نیرو فراب")

    open_list = router.classify("فرصت‌های باز نیرو فراب")
    check("'فرصت‌های باز نیرو فراب' -> OPPORTUNITY_LIST_SQL", open_list.route, QuestionRoute.OPPORTUNITY_LIST_SQL)
    check("open statuses = {1,2}", (open_list.params or {}).get("statuses"), [1, 2])

    won_list = router.classify("فرصت‌های برنده نیرو فراب")
    check("'فرصت‌های برنده نیرو فراب' -> OPPORTUNITY_LIST_SQL", won_list.route, QuestionRoute.OPPORTUNITY_LIST_SQL)
    check("won statuses = {3}", (won_list.params or {}).get("statuses"), [3])

    cancelled = router.classify("فرصت‌های لغو شده نیرو فراب")
    check("'فرصت‌های لغو شده نیرو فراب' -> OPPORTUNITY_LIST_SQL", cancelled.route, QuestionRoute.OPPORTUNITY_LIST_SQL)

    open_count = router.classify("تعداد فرصت‌های باز نیرو فراب")
    check("'تعداد فرصت‌های باز نیرو فراب' -> OPPORTUNITY_COUNT_SQL", open_count.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
    check("open count statuses = {1,2}", (open_count.params or {}).get("statuses"), [1, 2])

    # Anti-collision: ticket questions keep their ticket routes.
    check("'نیرو فراب چند تیکت داره؟' stays ticket", route("نیرو فراب چند تیکت داره؟"), QuestionRoute.INCIDENT_OWNER_SQL)
    check("'چند تیکت داریم در مجموع؟' stays total", route("چند تیکت داریم در مجموع؟"), QuestionRoute.INCIDENT_COUNT_SQL)
    check("'اطلاعات شرکت نیرو فراب پاسرگاد' stays 360", route("اطلاعات شرکت نیرو فراب پاسرگاد"), QuestionRoute.COMPANY_360)
    # The catalog subject is never swallowed by the ticket-content semantic path.
    check(
        "فرصت sentence is not semantic",
        route("فرصت‌های نیرو فراب") is not QuestionRoute.INCIDENT_SEMANTIC_SQL,
        True,
    )
    check(
        "قرارداد sentence is not ticket-semantic",
        route("مشکلات مربوط به قرارداد چه بوده است؟") is not QuestionRoute.INCIDENT_SEMANTIC_SQL,
        True,
    )
    # Non-catalog ticket-content questions keep the semantic path.
    check(
        "'مشکلات مربوط به دسترسی کاربران ...' stays semantic",
        route("مشکلات مربوط به دسترسی کاربران چه بوده است؟"),
        QuestionRoute.INCIDENT_SEMANTIC_SQL,
    )


def test_owner_and_customer_routes() -> None:
    print("D/G) owner + customer routing")
    check("'۱۰ مالک برتر ...'", route("۱۰ مالک برتر از نظر تعداد تیکت را نشان بده."), QuestionRoute.INCIDENT_TOP_OWNERS_SQL)
    check("'کدام مالک بیشترین تیکت را دارد؟'", route("کدام مالک بیشترین تیکت را دارد؟"), QuestionRoute.INCIDENT_TOP_OWNERS_SQL)
    check("'در سال ۲۰۲۶ کدام مالک بیشترین ...'", route("در سال ۲۰۲۶ کدام مالک بیشترین تیکت را داشته است؟"), QuestionRoute.INCIDENT_TOP_OWNERS_YEAR_SQL)
    check("'حسین نظری مالک چند تیکت است؟'", route("حسین نظری مالک چند تیکت است؟"), QuestionRoute.INCIDENT_OWNER_SQL)
    check("'آقای نظری چند تیکت دارد؟'", route("آقای نظری چند تیکت دارد؟"), QuestionRoute.INCIDENT_OWNER_SQL)
    check("'رضایی چند تیکت دارد؟'", route("رضایی چند تیکت دارد؟"), QuestionRoute.INCIDENT_OWNER_SQL)
    check("'میانگین تعداد تیکت هر مشتری ...'", route("میانگین تعداد تیکت هر مشتری چقدر است؟"), QuestionRoute.INCIDENT_AVG_CUSTOMER_SQL)
    check("'بین A و B ... اختلاف'", route("بین مائده خراسانی و حسین نظری چه کسی تیکت بیشتری دارد و اختلاف چندتاست؟"), QuestionRoute.INCIDENT_OWNER_COMPARE_SQL)
    check("'برای مشتری X تعداد تیکت و آخرین تیکت'", route("برای مشتری نیرو فراب پاسارگاد تعداد تیکت و آخرین تیکت را بگو."), QuestionRoute.INCIDENT_CUSTOMER_SUMMARY_SQL)
    check("'تیکت‌های مشتری X را لیست کن'", route("تیکت‌های مشتری تشک پارسینا را لیست کن."), QuestionRoute.INCIDENT_CUSTOMER_SQL)
    check("'تیکت‌های امروز را لیست کن'", route("تیکت‌های امروز را لیست کن."), QuestionRoute.INCIDENT_DATE_LIST_SQL)
    check("'امروز چند تیکت ثبت شده است؟'", route("امروز چند تیکت ثبت شده است؟"), QuestionRoute.INCIDENT_DATE_COUNT_SQL)
    check("'این هفته چند تیکت ثبت شده است؟'", route("این هفته چند تیکت ثبت شده است؟"), QuestionRoute.INCIDENT_DATE_COUNT_SQL)
    check("'تعداد تیکت‌های سال ۲۰۲۶'", route("تعداد تیکت‌های ثبت‌شده در سال ۲۰۲۶ چقدر است؟"), QuestionRoute.INCIDENT_YEAR_COUNT_SQL)
    check("'۱۰ مشتری بیشترین تعداد ...'", route("۱۰ مشتری که بیشترین تعداد تیکت را دارند را با تعداد هر کدام نشان بده."), QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL)
    check("'۱۰ مشتری برتر + مجموع'", route("۱۰ مشتری برتر را بگو و مجموع تیکت‌های همین ۱۰ تا چقدر است؟"), QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL)

    names = IncidentSqlService.extract_comparison_names(
        "بین مائده خراسانی و حسین نظری چه کسی تیکت بیشتری دارد و اختلاف چندتاست؟"
    )
    check("comparison names", names, ("مائده خراسانی", "حسین نظری"))


def test_ticket_routes() -> None:
    print("D) exact ticket lookup")
    check("real ticket", route("شماره تیکت CAS-03729-J4M1M2 درباره چیست؟"), QuestionRoute.INCIDENT_TICKET_SQL)
    check("fake ticket", route("آیا تیکت CAS-00000-AAAAA1 وجود دارد؟"), QuestionRoute.INCIDENT_TICKET_SQL)
    answer = format_ticket_answer("CAS-00000-AAAAA1", None)
    check_true("not-found wording", "پیدا نشد" in answer and "وجود ندارد" in answer, answer)
    check_true("not-found names the ticket", "CAS-00000-AAAAA1" in answer, answer)


def test_secret_masking() -> None:
    """Bug F: credentials in Description are never echoed back."""
    print("F) secret masking")
    # Synthetic values only: never paste a real credential from the CRM into a
    # test file, even though this one is only pattern-matched and never used.
    cases = [
        ("username: someuser password: Fake123@", "Fake123@"),
        ("password=Hunter2!", "Hunter2!"),
        ("رمز عبور: Abcd1234", "Abcd1234"),
        ("پسورد کاربر Xy12345 است", "Xy12345"),
        ("api_key: sk-live-abcdef123456", "sk-live-abcdef123456"),
        ("token = eyJhbGciOiJIUzI1", "eyJhbGciOiJIUzI1"),
    ]
    for text, secret in cases:
        masked = mask_secrets(text)
        check_true(f"masked {secret!r}", secret not in masked, f"-> {masked!r}")
        check_true(f"kept label for {secret!r}", "***" in masked, f"-> {masked!r}")
    # Ordinary text must survive untouched.
    plain = "کاربر نمی‌تواند وارد سیستم شود و خطای دسترسی می‌گیرد."
    check("plain text untouched", mask_secrets(plain), plain)
    # The ticket formatter applies it.
    row = {"ticket": "CAS-1", "title": "ثبت یوزر", "description": "username: someuser password: Fake123@"}
    check_true("ticket answer masks secret", "Fake123@" not in format_ticket_answer("CAS-1", row))


def test_formatters() -> None:
    print("A/G) formatter shapes")
    single = format_latest_answer([{"ticket": "CAS-1", "title": "t", "created": "2026-09-02", "owner": "o", "customer": "c"}])
    check_true("single latest is a record, not a list", "آخرین تیکت ثبت‌شده:" in single and "1)" not in single, single)
    multi = format_latest_answer([
        {"ticket": "CAS-1", "title": "a", "created": "2026-09-02"},
        {"ticket": "CAS-2", "title": "b", "created": "2026-09-01"},
    ])
    check_true("two latest rows render a numbered list", "1)" in multi and "2)" in multi, multi)

    compare = format_owner_comparison_answer("الف", 10, "ب", 4)
    check_true("comparison states winner", "الف" in compare and "بیشتری" in compare, compare)
    check_true("comparison difference is 6", "اختلاف 6" in compare, compare)

    summed = format_top_customers_sum_answer([
        {"customer": "c1", "ticket_count": 5},
        {"customer": "c2", "ticket_count": 3},
    ])
    check_true("sum computed in code", "مجموع تیکت‌های همین 2 مشتری: 8" in summed, summed)


def test_three_layer_masking() -> None:
    """Bug 1: a credential is masked in evidence (to LLM), rows (to UI) AND text."""
    print("F2) three-layer secret masking")
    secret = "Shayan462@"
    evidence = {"title": f"password: {secret}", "description": "username: someuser"}
    # Layer 1/2: a synthetic evidence row, once masked, must drop the secret.
    masked_row = mask_rows([evidence])[0]
    check_true("row cell masked", secret not in masked_row["title"], f"-> {masked_row['title']!r}")
    check_true("label kept", "***" in masked_row["title"], f"-> {masked_row['title']!r}")
    # Layer 3: the final formatter must not echo the secret back.
    answer = format_latest_entity_answer("owner", "سراج", {"title": f"password: {secret}", "ticket": "CAS-1"})
    check_true("format masks secret", secret not in answer, answer)
    # A raw evidence string sent to the LLM must also be masked.
    check_true("evidence text masked", secret not in mask_secrets(f"رمز عبور: {secret}"), "")


def test_chat_result_masks_every_layer() -> None:
    """Repair batch item 1: the ChatResult boundary masks ALL outgoing layers.

    Regression guard for a real leak: the ticket-lookup route returned masked
    prose but shipped the RAW row (``password: Shayan462@``) inside
    ``table.rows``/``meta``, so the UI showed the credential under the answer.
    Masking now happens in ``ChatResult.__post_init__``, so this test asserts the
    object every route must return -- not the helpers in isolation (the old test
    passed while the leak was live).
    """
    print("R1) ChatResult masks answer + rows + sources + meta")
    from app.services.chat_service import ChatResult

    secret = "Shayan462@"
    raw_desc = f"سلام یک یوزر بساز\nusername: shayan\npassword: {secret}"
    raw_row = {"ticket": "CAS-03731-Q7K3P5", "description": raw_desc, "created": "2026-09-01"}

    result = ChatResult(
        answer=f"خلاصه: {raw_desc}",
        kind="incident_sql",
        sources=[{"text": f"evidence: {raw_desc}", "record_id": "CAS-03731-Q7K3P5"}],
        table={"columns": list(raw_row.keys()), "rows": [dict(raw_row)]},
        meta={"generated_sql": f"-- {raw_desc}", "sample": [dict(raw_row)]},
        session_id="t",
    )

    check_true("layer1 answer masked", secret not in result.answer, result.answer[:60])
    check_true("layer2 table.rows masked", secret not in str(result.table), str(result.table)[:80])
    check_true("layer3 sources masked", secret not in str(result.sources), str(result.sources)[:80])
    check_true("layer3 meta masked", secret not in str(result.meta), str(result.meta)[:80])
    # The label must survive so the reader still knows a credential was involved.
    check_true("row keeps *** label", "***" in str(result.table["rows"][0]["description"]), "")
    # Non-string cells must pass through untouched.
    check("non-string cell intact", result.table["rows"][0]["ticket"], "CAS-03731-Q7K3P5")
    # Innocent prose must NOT be corrupted by the bare-username rule.
    check(
        "innocent «یوزر با» not over-masked",
        mask_secrets("یک یوزر با تمام دسترسی ها"),
        "یک یوزر با تمام دسترسی ها",
    )
    # Unlabelled adjacent username/password pair from live semantic evidence.
    pair_secret = "3edc$RFV"
    pair_user = "m.asgari"
    pair_row = {"description": f"لطفا ایجاد کنید {pair_user} {pair_secret}"}
    pair_result = ChatResult(
        answer=pair_row["description"],
        kind="semantic",
        sources=[{"payload": {"text": pair_row["description"]}}],
        table={"columns": ["description"], "rows": [dict(pair_row)]},
        meta={"nested": [dict(pair_row)]},
    )
    for label, payload in (
        ("pair answer", pair_result.answer),
        ("pair rows", str(pair_result.table)),
        ("pair sources nested", str(pair_result.sources)),
        ("pair meta nested", str(pair_result.meta)),
    ):
        check_true(label, pair_user not in payload and pair_secret not in payload, payload)

    # Context-labelled password must also mask a non-key:value username.
    context = ChatResult(
        answer="نام کاربری Acc4 pass:X",
        kind="semantic",
        sources=[{"text": "نام کاربری Acc4 pass:X"}],
        table={"columns": ["description"], "rows": [{"description": "نام کاربری Acc4 pass:X"}]},
    )
    check_true("context username Acc4 masked", "Acc4" not in str(context), str(context))

    # Real order identifiers are numeric evidence, never passwords.
    order_text = "کد سفارش 69111156 و 69109009"
    check("numeric order ids untouched", mask_secrets(order_text), order_text)


def test_latest_entity_no_match_guard() -> None:
    """Bug 2: a missing entity must yield «پیدا نشد», never an unfiltered result."""
    print("G2) latest-entity no-match guard")
    answer = format_latest_entity_answer("owner", "سراج", None)
    check_true("no-match says not found", "پیدا نشد" in answer, answer)
    check_true("no-match names the entity", "سراج" in answer, answer)
    customer_answer = format_latest_entity_answer("customer", "پارس فریم", None)
    check_true("customer no-match not found", "پیدا نشد" in customer_answer, customer_answer)


def test_entity_extraction_and_honorifics() -> None:
    """Bug 2: honorifics are stripped; functional words never become an entity."""
    print("G3) entity extraction + honorifics")
    xe = IncidentSqlService.extract_latest_entity
    check("'آخرین تیکت آقای سراج' -> owner 'سراج'", xe("آخرین تیکت آقای سراج"), ("owner", "سراج"))
    check("'آخرین تیکت شرکت پارس فریم مال کیه' -> customer 'پارس فریم'", xe("آخرین تیکت شرکت پارس فریم مال کیه"), ("customer", "پارس فریم"))
    check("'آخرین تیکت آقای امید سراج' strips honorific", xe("آخرین تیکت آقای امید سراج"), ("owner", "امید سراج"))
    check("'مالکِ آخرین تیکت کیست؟' -> no entity", xe("مالکِ آخرین تیکت کیست؟"), None)
    check("'آخرین تیکت ثبت‌شده چیست؟' -> no entity", xe("آخرین تیکت ثبت‌شده چیست؟"), None)
    # «۲ مشتری اول از نظر ...» must not invent a customer named «اول از نظر».
    check("'۲ مشتری اول از نظر ...' -> no customer", IncidentSqlService.extract_customer_name("۲ مشتری اول از نظر تعداد تیکت را بگو"), "")


def test_latest_entity_routing() -> None:
    """Bug 2 anti-collision: entity-latest vs field-of-latest vs global latest."""
    print("G4) latest-entity routing anti-collision")
    check("'آخرین تیکت آقای سراج' -> entity route", route("آخرین تیکت آقای سراج"), QuestionRoute.INCIDENT_LATEST_ENTITY_SQL)
    check("'آخرین تیکت شرکت پارس فریم مال کیه' -> entity route", route("آخرین تیکت شرکت پارس فریم مال کیه"), QuestionRoute.INCIDENT_LATEST_ENTITY_SQL)
    check("'مالکِ آخرین تیکت کیست؟' -> still field-of-latest", route("مالکِ آخرین تیکت کیست؟"), QuestionRoute.INCIDENT_LATEST_FIELD_SQL)
    check("'آخرین تیکت ثبت‌شده چیست؟' -> still global latest", route("آخرین تیکت ثبت‌شده چیست؟"), QuestionRoute.INCIDENT_LATEST_SQL)


def test_bare_name_entity_and_no_match() -> None:
    """Regression: a bare name (no honorific) is extracted as a *candidate* and
    resolved to owner/customer against the DB name lists (not by wording)."""
    print("G5) bare-name candidate + DB disambiguation")
    xe = IncidentSqlService.extract_latest_entity
    owners = ["مهسا رضایی", "حسین نظری", "مائده خراسانی"]
    customers = ["نیرو فراب پاسارگاد", "تشک پارسینا"]

    # 1) multi-token bare name -> customer (full DB name contains the token).
    check("'اخرین تیکت نیرو فراب' -> candidate", xe("اخرین تیکت نیرو فراب"), ("candidate", "نیرو فراب"))
    kind, matched, ambiguous = disambiguate_entity("نیرو فراب", owners, customers)
    check("'نیرو فراب' -> customer", kind, "customer")
    check_true("customer name contains 'نیرو فراب'", "نیرو فراب" in (matched or ""), matched)
    check("'نیرو فراب' not ambiguous", ambiguous, False)

    # 2) full multi-token name -> same customer, full name.
    check("'اخرین تیکت نیرو فراب پاسارگاد' -> candidate", xe("اخرین تیکت نیرو فراب پاسارگاد"), ("candidate", "نیرو فراب پاسارگاد"))
    kind, matched, _ambiguous = disambiguate_entity("نیرو فراب پاسارگاد", owners, customers)
    check("'نیرو فراب پاسارگاد' -> customer", kind, "customer")
    check("full name preserved", matched, "نیرو فراب پاسارگاد")

    # 3) single token that only an owner matches -> owner.
    check("'اخرین تیکت رضایی' -> candidate", xe("اخرین تیکت رضایی"), ("candidate", "رضایی"))
    kind, matched, _ambiguous = disambiguate_entity("رضایی", owners, customers)
    check("'رضایی' -> owner", kind, "owner")
    check_true("owner name contains 'رضایی'", "رضایی" in (matched or ""), matched)

    # 4) matches neither -> «پیدا نشد», never whole-system latest.
    check("'آخرین تیکت زرنگی' -> candidate", xe("آخرین تیکت زرنگی"), ("candidate", "زرنگی"))
    kind, matched, _ambiguous = disambiguate_entity("زرنگی", owners, customers)
    check("'زرنگی' -> none", kind, "none")
    check_true("'زرنگی' no-match message", "پیدا نشد" in format_latest_entity_answer("none", "زرنگی", None))

    # 5) explicit customer path (marker) stays untouched.
    check("'آخرین تیکت شرکت پارس فریم مال کیه' -> customer", xe("آخرین تیکت شرکت پارس فریم مال کیه"), ("customer", "پارس فریم"))
    # 6) completely no name -> still whole-system TOP 1.
    check("'آخرین تیکت' -> global latest", route("آخرین تیکت"), QuestionRoute.INCIDENT_LATEST_SQL)
    # 7) field word before latest -> still field-of-latest.
    check("'مالک اخرین تیکت کیه؟' -> field-of-latest", route("مالک اخرین تیکت کیه؟"), QuestionRoute.INCIDENT_LATEST_FIELD_SQL)
    # 8) a number is not an entity -> still global latest.
    check("'اخرین تیکت ۵ تا اخیر' -> no entity", xe("اخرین تیکت ۵ تا اخیر"), None)
    check("'اخرین تیکت ۵ تا اخیر' -> global latest", route("اخرین تیکت ۵ تا اخیر"), QuestionRoute.INCIDENT_LATEST_SQL)


def test_unified_entity_resolution() -> None:
    """Unified entity resolution across ALL entity tools (no per-tool copy-paste).

    Positive + negative for count-by-owner/customer: a bare name in a count
    sentence must resolve to the concrete DB owner/customer, never silently drop
    the filter and report a whole-system total.
    """
    print("H) unified entity resolution (count / owner / customer)")
    xc = IncidentSqlService.extract_entity_candidate
    xe = IncidentSqlService.extract_latest_entity
    owners = ["صبا شیخی", "حسین نظری", "مائده خراسانی", "مهسا رضایی"]
    customers = ["نیرو فراب پاسارگاد", "تشک پارسینا"]

    # 1) «تعداد تیکت های شیخی» -> owner «صبا شیخی» (not whole-system total).
    check("'تعداد تیکت های شیخی' -> candidate 'شیخی'", xc("تعداد تیکت های شیخی"), (None, "شیخی"))
    check("'تعداد تیکت های شیخی' -> owner count route", route("تعداد تیکت های شیخی"), QuestionRoute.INCIDENT_OWNER_SQL)
    kind, matched, _a = disambiguate_entity("شیخی", owners, customers)
    check("'شیخی' -> owner", kind, "owner")
    check("owner matched full name", matched, "صبا شیخی")

    # 2) «صبا شیخی مالک چند تیکته؟» -> owner «صبا شیخی» (regression: was «ه» -> 982).
    check("'صبا شیخی مالک چند تیکته؟' -> owner 'صبا شیخی'", xc("صبا شیخی مالک چند تیکته؟"), ("owner", "صبا شیخی"))
    check("'صبا شیخی مالک چند تیکته؟' -> owner count route", route("صبا شیخی مالک چند تیکته؟"), QuestionRoute.INCIDENT_OWNER_SQL)

    # 3) «تعداد تیکت های زرنگی» -> no match -> «پیدا نشد» (never 1743).
    kind, matched, _a = disambiguate_entity("زرنگی", owners, customers)
    check("'زرنگی' -> none", kind, "none")
    check_true("'زرنگی' not-found message", "پیدا نشد" in format_latest_entity_answer("none", "زرنگی", None))

    # 4) «تعداد تیکت های نیرو فراب» -> customer «نیرو فراب پاسارگاد».
    check("'تعداد تیکت های نیرو فراب' -> candidate", xc("تعداد تیکت های نیرو فراب"), (None, "نیرو فراب"))
    kind, matched, _a = disambiguate_entity("نیرو فراب", owners, customers)
    check("'نیرو فراب' -> customer", kind, "customer")
    check("customer matched full name", matched, "نیرو فراب پاسارگاد")

    # 5) «حسین نظری مالک چند تیکت است؟» -> owner «حسین نظری» (current behavior).
    check("'حسین نظری مالک چند تیکت است؟' -> owner", xc("حسین نظری مالک چند تیکت است؟"), ("owner", "حسین نظری"))

    # 6) «کدام مالک بیشترین تیکت را دارد» -> still top-owners (ranking, unchanged).
    check("'کدام مالک بیشترین تیکت را دارد' -> top owners", route("کدام مالک بیشترین تیکت را دارد"), QuestionRoute.INCIDENT_TOP_OWNERS_SQL)

    # 7) phase-1 latest-entity cases still untouched.
    check("'آخرین تیکت آقای سراج' -> owner", xe("آخرین تیکت آقای سراج"), ("owner", "سراج"))
    check("'آخرین تیکت نیرو فراب' -> candidate", xe("آخرین تیکت نیرو فراب"), ("candidate", "نیرو فراب"))


def test_slot_filling() -> None:
    """Slot-filling: a fragment reuses the previous template; no template -> None."""
    print("I1) slot-filling (ellipsis)")
    tpl = {"route": "INCIDENT_DATE_COUNT_SQL", "raw_question": "امروز چند تیکت ثبت شده است؟"}
    # End-to-end chain at the classification level: the fragment alone reaches
    # SQL_AGENT (the exact state the ask/stream_ask hook keys on), then
    # fill_slots rebuilds it and the rebuilt question re-classifies correctly.
    check("'دیروز چی' alone -> SQL_AGENT (hook trigger)", route("دیروز چی"), QuestionRoute.SQL_AGENT)
    rebuilt = fill_slots(tpl, "دیروز چی")
    check_true("'دیروز چی' rebuilds a date question", rebuilt and "دیروز" in rebuilt and "چند تیکت" in rebuilt, rebuilt)
    check("'دیروز چی' rebuild routes to date-count", route(rebuilt), QuestionRoute.INCIDENT_DATE_COUNT_SQL)
    # 2) negative: no template -> None (-> «کامل‌تر بپرسید»).
    check("no template -> None", fill_slots(None, "دیروز چی"), None)
    # entity fragment -> entity-count (via the one shared entity chain).
    # Expectation intentionally changed by the repair-batch confidence rule:
    # a complete «<company> چطور؟» is now an explicit 360 intent, not a slot.
    check("'نیرو فراب چطور؟' alone -> COMPANY_360", route("نیرو فراب چطور؟"), QuestionRoute.COMPANY_360)
    rebuilt_entity = fill_slots(tpl, "نیرو فراب چطور؟")
    check("'نیرو فراب چطور؟' rebuilds entity question", rebuilt_entity, "نیرو فراب چند تیکت دارد؟")
    check("rebuilt entity routes to owner/customer count", route(rebuilt_entity), QuestionRoute.INCIDENT_OWNER_SQL)
    # 5) anti-collision: a full question is NOT a fragment.
    check("'دیروز چند تیکت ثبت شد؟' full -> None", fill_slots(tpl, "دیروز چند تیکت ثبت شد؟"), None)
    check("'دیروز چند تیکت ثبت شد؟' direct route", route("دیروز چند تیکت ثبت شد؟"), QuestionRoute.INCIDENT_DATE_COUNT_SQL)


def test_repair_batch_guards() -> None:
    """Repair batch: no slot injection, confidence gates, fuzzy resolution."""
    print("R2) repair-batch slot/confidence/fuzzy guards")
    from app.services.chat_service import _format_schema_overview
    from app.services.question_router import get_question_router

    router = get_question_router()
    previous_thread = {"route": "TICKET_THREAD", "raw_question": "تیکت CAS-03608-AAAAAA چه شد؟"}
    full = "کدام مشتری‌ها بیشترین تیکت بی-جواب را دارند؟"
    check_true("full semantic question is not a fragment", not router.is_slot_fragment(full))
    check("full question receives no previous ticket", fill_slots(previous_thread, full), None)
    check("full semantic route stays SQL_AGENT", route(full), QuestionRoute.SQL_AGENT)
    for variant in (
        "کدام مشتری‌ها بیشترین تیکت بی-جواب را دارند؟",
        "کدام مشتری‌ها بیشترین تیکت بی جواب را دارند؟",
        "کدام مشتری‌ها بیشترین تیکت بی‌جواب را دارند؟",
        "کدام مشتری بیشترین تیکت بی-پاسخ را دارد؟",
    ):
        check(f"semantic spelling -> SQL_AGENT: {variant[:28]}", route(variant), QuestionRoute.SQL_AGENT)
        check_true(f"semantic spelling not a fragment: {variant[:25]}", not router.is_slot_fragment(variant))
    check_true("unknown status question is complete, not a slot", not router.is_slot_fragment("وضعیت لرزش زمین چطور"))
    check("unknown status without entity -> sql_agent", route("وضعیت لرزش زمین چطور"), QuestionRoute.SQL_AGENT)
    check("contract termination -> sql_agent", route("کدام مشتری قرارداد فسخ کرده"), QuestionRoute.SQL_AGENT)
    check("most-common subject -> sql_agent", route("مشترک‌ترین موضوع ماه اخیر"), QuestionRoute.SQL_AGENT)
    check("company compare route", route("مقایسه نیرو فراب و خانه سرمایه"), QuestionRoute.COMPANY_COMPARE_SQL)

    # Fuzzy resolver: exact -> substring -> edit distance <=2, with safeguards.
    customers = ["نیرو فراب پاسارگاد", "ملک مقوا", "کارخانه ملک مقوا", "دیوار افزار", "دیوار گستر"]
    check("fuzzy پاسرگاد", _find_entity_matches("نیرو فراب پاسرگاد", customers)[0], "نیرو فراب پاسارگاد")
    check("fuzzy پسارگاد token", _find_entity_matches("پسارگاد", customers)[0], "نیرو فراب پاسارگاد")
    check("سراج never matches unrelated names", _find_entity_matches("سراج", customers)[0], None)
    best, alt = _find_entity_matches("ملک مقوا", customers)
    check("shared-prefix chooses shorter", best, "ملک مقوا")
    check("shared-prefix exposes alternative", alt, "کارخانه ملک مقوا")
    best, alt = _find_entity_matches("دیوار", customers)
    check_true("multi candidate chooses a nearest", best in ("دیوار افزار", "دیوار گستر"), best)
    check_true("multi candidate discloses alternative", alt in ("دیوار افزار", "دیوار گستر") and alt != best, alt)

    # Glued suffix regression.
    check("اخرین تیکتهای X", IncidentSqlService.extract_latest_entity("اخرین تیکتهای بهینه چوب"), ("candidate", "بهینه چوب"))
    check("آخرین تیکت‌های X", IncidentSqlService.extract_latest_entity("آخرین تیکت‌های بهینه چوب"), ("candidate", "بهینه چوب"))
    check("typoed company is a 360 route", route("شرکت نیرو فراب پاسرگاد چطوره"), QuestionRoute.COMPANY_360)

    # Compact catalog output: 10-15 lines, 3-4 key columns/table.
    overview = _format_schema_overview()
    check_true("schema overview <=15 lines", len(overview.splitlines()) <= 15, str(len(overview.splitlines())))
    check_true("schema overview includes all core tables", all(t in overview for t in ("incident", "account", "contact", "annotation", "activitypointer")))
    for q in ("جدول‌ها را توضیح بده", "جدولها را توضیح بده", "جداول را توضیح بده"):
        check(f"{q!r} -> SCHEMA_OVERVIEW", route(q), QuestionRoute.SCHEMA_OVERVIEW)

    # Route-aware slot families + orphan fragment.
    thread_tpl = {"route": "TICKET_THREAD", "raw_question": "تیکت CAS-03746-P2V5Y4 چه شد؟"}
    card_tpl = {"route": "COMPANY_360", "raw_question": "اطلاعات شرکت نیرو فراب"}
    check_true("thread follow-up keeps ticket", "CAS-03746-P2V5Y4" in (fill_slots(thread_tpl, "جوابش چی بود؟") or ""))
    check_true("thread why follow-up keeps ticket", "CAS-03746-P2V5Y4" in (fill_slots(thread_tpl, "چرا کنسل شد؟") or ""))
    check_true("360 contacts follow-up keeps company", "نیرو فراب" in (fill_slots(card_tpl, "تماس هاش چیا بود؟") or ""))
    check_true("360 ticket-count follow-up keeps company", "نیرو فراب" in (fill_slots(card_tpl, "تیکتاش چنده؟") or ""))
    check("orphan date fragment has no rebuild", fill_slots(None, "دیروز چی"), None)


def test_jalali_months() -> None:
    """Named Persian months resolve to a Gregorian range (anchor 2026-09-02 = 1405/06/11)."""
    print("I2) named Jalali months")
    today = date(2026, 9, 2)
    r = timefilter.jalali_month_range("از اول شهریور تا امروز چند تیکت ثبت شده؟", today)
    check("'از اول شهریور تا امروز' start", r.start_iso, "2026-08-23")
    r = timefilter.jalali_month_range("از اول فروردین تا امروز چند تیکت ثبت شده؟", today)
    check("'از اول فروردین تا امروز' start", r.start_iso, "2026-03-21")
    # routing: it must reach the date-count tool (not total count).
    check("'از اول شهریور ...' -> date-count route", route("از اول شهریور تا امروز چند تیکت ثبت شده؟"), QuestionRoute.INCIDENT_DATE_COUNT_SQL)


def test_phase1_regression_guard() -> None:
    """Phase-1 behaviours must stay intact after the date/entity changes."""
    print("I3) phase-1 regression + date-vs-entity")
    owners = ["صبا شیخی", "حسین نظری", "مائده خراسانی", "مهسا رضایی"]
    customers = ["نیرو فراب پاسارگاد", "تشک پارسینا"]
    # 6) «تعداد تیکت های شیخی» -> owner صبا شیخی.
    kind, matched, _a = disambiguate_entity("شیخی", owners, customers)
    check("'شیخی' -> owner", kind, "owner")
    check("owner matched", matched, "صبا شیخی")
    # 7) «اخرین تیکت نیرو فراب» -> customer path (candidate resolves to customer).
    check("'اخرین تیکت نیرو فراب' -> candidate", IncidentSqlService.extract_latest_entity("اخرین تیکت نیرو فراب"), ("candidate", "نیرو فراب"))
    kind, matched, _a = disambiguate_entity("نیرو فراب", owners, customers)
    check("'نیرو فراب' -> customer", kind, "customer")
    # 8) «اخرین تیکت زرنگی» -> «پیدا نشد».
    kind, matched, _a = disambiguate_entity("زرنگی", owners, customers)
    check("'زرنگی' -> none", kind, "none")
    check_true("'زرنگی' not-found", "پیدا نشد" in format_latest_entity_answer("none", "زرنگی", None))
    # 9) «چند تیکت داریم؟» -> still whole-scope count.
    check("'در کل چند تیکت داریم؟' -> count_all", route("در کل چند تیکت داریم؟"), QuestionRoute.INCIDENT_COUNT_SQL)
    # 10) «تعداد تیکت های امروز» -> date route, «امروز» never an entity.
    check("'تعداد تیکت های امروز' -> date-count", route("تعداد تیکت های امروز"), QuestionRoute.INCIDENT_DATE_COUNT_SQL)
    check("'تعداد تیکت های امروز' -> no entity candidate", IncidentSqlService.extract_entity_candidate("تعداد تیکت های امروز"), None)


def test_phase2_bugfixes() -> None:
    """Phase-2 live-test regressions: scope words, count-vs-list, month windows."""
    print("I4) phase-2 bug fixes")
    # 1) scope words must reinforce count-all, never become an entity.
    check("'تعداد تیکت ها در کل' -> count_all", route("تعداد تیکت ها در کل"), QuestionRoute.INCIDENT_COUNT_SQL)
    check("'تعداد تیکت ها موجود' -> count_all", route("تعداد تیکت ها موجود"), QuestionRoute.INCIDENT_COUNT_SQL)
    check("'تعداد تیکت ها در کل' no entity", IncidentSqlService.extract_entity_candidate("تعداد تیکت ها در کل"), None)
    # 2) count intent wins over list for a month window.
    check("'تعداد تیکت های ماه اخیر' -> count route", route("تعداد تیکت های ماه اخیر"), QuestionRoute.INCIDENT_DATE_COUNT_SQL)
    # 3) count template + «این ۳ ماه چی» rebuilds to a count question.
    tpl = {"route": "INCIDENT_DATE_COUNT_SQL", "raw_question": "امروز چند تیکت ثبت شده است؟"}
    rebuilt = fill_slots(tpl, "این ۳ ماه چی")
    check("'این ۳ ماه چی' -> count question", rebuilt, "این ۳ ماه چند تیکت ثبت شده است؟")
    check("'این ۳ ماه چی' rebuild -> count route", route(rebuilt), QuestionRoute.INCIDENT_DATE_COUNT_SQL)
    # 4) «در ۳ ماه اخیر» and «این ۳ ماه» are the SAME canonical range.
    today = date(2026, 9, 8)
    a = timefilter.jalali_month_range("در ۳ ماه اخیر چند تیکت؟", today)
    b = timefilter.jalali_month_range("این ۳ ماه چند تیکت ثبت شده؟", today)
    check("'این ۳ ماه' == 'در 3 ماه اخیر' start", a.start_iso, b.start_iso)
    check("'3 ماه' canonical start", a.start_iso, "2026-06-22")
    # 5) phase-1 + slot-fill دیروز/هفته/ماه untouched.
    check("'تعداد تیکت های شیخی' -> owner route", route("تعداد تیکت های شیخی"), QuestionRoute.INCIDENT_OWNER_SQL)
    check("'دیروز چی' rebuild date", fill_slots(tpl, "دیروز چی"), "دیروز چند تیکت ثبت شده است؟")


def test_shorthand_owner_extraction() -> None:
    """«X چند تیکت دارد؟» extracts X (not the trailing punctuation)."""
    print("I5) shorthand 'X چند تیکت دارد؟' extraction")
    xc = IncidentSqlService.extract_entity_candidate
    check("'رضایی چند تیکت دارد؟' -> 'رضایی'", xc("رضایی چند تیکت دارد؟"), (None, "رضایی"))
    check("'حسین نظری چند تیکت دارد؟' -> 'حسین نظری'", xc("حسین نظری چند تیکت دارد؟"), (None, "حسین نظری"))
    # regression: genitive count still yields the bare name.
    kind, name = xc("تعداد تیکت های شیخی؟")
    check("'تعداد تیکت های شیخی؟' -> 'شیخی'", name, "شیخی")
    # punctuation-only / single-char => no entity.
    check("'رضایی؟' alone -> no entity", xc("رضایی؟"), None)
    check("'؟' alone -> no entity", xc("؟"), None)


def test_phase3_features() -> None:
    """Phase-3: username mask, CAS validation, single_value label, DEFINITION."""
    print("J) phase-3 features")

    # 1) username + password masked in all three layers; plain prose untouched.
    masked = mask_secrets("username: shayan password: Xyz123")
    check_true("username value masked", "shayan" not in masked, masked)
    check_true("password value masked", "Xyz123" not in masked, masked)
    check_true("username: X explicit mask", "shayan" not in mask_secrets("username: shayan"), "")
    check_true("user name: X mask", "shayan" not in mask_secrets("user name: shayan"), "")
    check("plain username prose untouched", mask_secrets("این یوزر دسترسی ندارد"), "این یوزر دسترسی ندارد")
    row_masked = mask_rows([{"desc": "username: shayan password: Xyz123"}])[0]
    check_true("rows layer masked", "shayan" not in row_masked["desc"] and "Xyz123" not in row_masked["desc"], row_masked["desc"])

    # 2) CAS validation: fake references dropped, real kept.
    cleaned = _validated_ticket_answer(
        "تیکت CAS-99999-AAAAAA و CAS-03729-J4M1M2 مشکل داشت CAS-031?)",
        {"CAS-03729-J4M1M2"},
    )
    check_true("fake CAS dropped", "CAS-99999-AAAAAA" not in cleaned, cleaned)
    check_true("real CAS kept", "CAS-03729-J4M1M2" in cleaned, cleaned)

    # 3) single_value label: entity + field label.
    sv = format_results("single_value", [{"columns": ["cnt"], "rows": [{"cnt": 756}], "truncated": False}], entity="مائده خراسانی", unit="تیکت")
    check("single_value labeled", sv, "مائده خراسانی: 756 تیکت")
    check("single_value unlabeled keeps نتیجه", format_results("single_value", [{"columns": ["cnt"], "rows": [{"cnt": 756}], "truncated": False}]), "نتیجه: 756")

    # 4) DEFINITION + anti-collision.
    check("'اینسیدنت چیه' -> DEFINITION", route("اینسیدنت چیه"), QuestionRoute.DEFINITION)
    check("'آخرین تیکت' -> latest", route("آخرین تیکت"), QuestionRoute.INCIDENT_LATEST_SQL)
    check("'چند تیکت داریم؟' -> count_all", route("چند تیکت داریم؟"), QuestionRoute.INCIDENT_COUNT_SQL)
    check("'داینامیکس چیست' not DEFINITION", route("داینامیکس چیست") is not QuestionRoute.DEFINITION, True)

    # 6) surrender + slot-fill + date.
    check("'رضایی چند تیکت دارد؟' -> 'رضایی'", IncidentSqlService.extract_entity_candidate("رضایی چند تیکت دارد؟"), (None, "رضایی"))
    check("'؟' never an entity", IncidentSqlService.extract_entity_candidate("؟"), None)
    tpl = {"route": "INCIDENT_DATE_COUNT_SQL", "raw_question": "امروز چند تیکت ثبت شده است؟"}
    check("'دیروز چی' slot-fill", fill_slots(tpl, "دیروز چی"), "دیروز چند تیکت ثبت شده است؟")
    r = timefilter.jalali_month_range("از اول فروردین چند تیکت", date(2026, 9, 8))
    check("'از اول فروردین' start", r.start_iso, "2026-03-21")
    check("'از اول فروردین چند تیکت' -> date-count", route("از اول فروردین چند تیکت ثبت شده؟"), QuestionRoute.INCIDENT_DATE_COUNT_SQL)


def test_surrender_and_verbose() -> None:
    """Task-6 surrender: invalid candidate never reaches no-match; verbose reuses entity."""
    print("K) surrender + verbose slot-fill")
    tpl = {"route": "INCIDENT_TICKET_SQL", "raw_question": "CAS-03731-Q7K3P5 را توضیح بده"}

    # "what is X?" fragment is a definition ask, never an entity fill.
    check("'داینامیکس چیه' -> no entity fill", fill_slots(tpl, "داینامیکس چیه"), None)
    # A full statement is not an entity fill.
    check("'این یوزر دسترسی ندارد' -> no entity fill", fill_slots(tpl, "این یوزر دسترسی ندارد"), None)
    # Verbose reuses the previous entity/ticket.
    check("'کامل بنویس' -> verbose previous", fill_slots(tpl, "کامل بنویس"), "CAS-03731-Q7K3P5 را توضیح بده کامل")
    check("'به صورت کامل توضیح بده' -> verbose previous", fill_slots(tpl, "به صورت کامل توضیح بده"), "CAS-03731-Q7K3P5 را توضیح بده کامل")
    # Verbose phrases are not treated as plain follow-up (so they reach slot-fill).
    check("'به صورت کامل توضیح بده' not GENERAL follow-up", route("به صورت کامل توضیح بده") is not QuestionRoute.GENERAL, True)
    check("'توضیح بده' still follow-up GENERAL", route("توضیح بده"), QuestionRoute.GENERAL)

    # Routing: these never become an entity/no-match route.
    check("'داینامیکس چیه' not DEFINITION", route("داینامیکس چیه") is not QuestionRoute.DEFINITION, True)
    check("'داینامیکس چیه' not entity route", route("داینامیکس چیه") not in (QuestionRoute.INCIDENT_OWNER_SQL, QuestionRoute.INCIDENT_CUSTOMER_SQL), True)
    check("'این یوزر دسترسی ندارد' not entity route", route("این یوزر دسترسی ندارد") not in (QuestionRoute.INCIDENT_OWNER_SQL, QuestionRoute.INCIDENT_CUSTOMER_SQL, QuestionRoute.INCIDENT_LATEST_ENTITY_SQL), True)

    # Valid entity still resolves.
    check("'رضایی چند تیکت دارد؟' -> 'رضایی'", IncidentSqlService.extract_entity_candidate("رضایی چند تیکت دارد؟"), (None, "رضایی"))


def test_glued_verb_extraction() -> None:
    """Glued count verb («چندتاست») is stripped from the entity candidate."""
    print("L) glued-verb extraction")
    xc = IncidentSqlService.extract_entity_candidate
    # 1) «تعداد تیکت های خانم رضایی چندتاست» -> «رضایی» (not «رضایی چندتاست»).
    kind1, name1 = xc("تعداد تیکت های خانم رضایی چندتاست")
    check("'...خانم رضایی چندتاست' -> 'رضایی'", name1, "رضایی")
    # 2) «رضایی چندتاست» -> «رضایی» (route owner, never «رضایی چندتاست پیدا نشد»).
    check("'رضایی چندتاست' -> 'رضایی'", xc("رضایی چندتاست"), (None, "رضایی"))
    # 3) «حسین نظری چندتاست؟» -> «حسین نظری».
    check("'حسین نظری چندتاست؟' -> 'حسین نظری'", xc("حسین نظری چندتاست؟"), (None, "حسین نظری"))
    # 4) regressions.
    check("'تعداد تیکت های رضایی' -> 'رضایی'", xc("تعداد تیکت های رضایی"), (None, "رضایی"))
    check("'رضایی چند تیکت دارد؟' -> 'رضایی'", xc("رضایی چند تیکت دارد؟"), (None, "رضایی"))
    check("'اخرین تیکت رضایی' -> candidate 'رضایی'", IncidentSqlService.extract_latest_entity("اخرین تیکت رضایی"), ("candidate", "رضایی"))
    check("'تعداد تیکت های شیخی' -> 'شیخی'", xc("تعداد تیکت های شیخی"), (None, "شیخی"))
    # 5) surrender: «داینامیکس چیه» never an entity / not-found.
    check("'داینامیکس چیه' -> no entity", xc("داینامیکس چیه"), None)
    check("'داینامیکس چیه' -> sql_agent (not entity)", route("داینامیکس چیه") not in (QuestionRoute.INCIDENT_OWNER_SQL, QuestionRoute.INCIDENT_CUSTOMER_SQL, QuestionRoute.INCIDENT_LATEST_ENTITY_SQL), True)


def test_unicode_word_boundary() -> None:
    """H3: one shared Unicode-letter boundary for status/word matching."""
    print("M) unicode word boundary (shared implementation)")
    from app.services import crm_vocabulary
    from app.services.question_router import _contains_word as router_contains

    cw = crm_vocabulary.contains_word
    # Required probes: punctuation-adjacent phrases match ...
    check("برنده؟ matches", cw("چند فرصت برنده؟", "برنده"), True)
    check("برنده، matches", cw("فرصت برنده، ساتین", "برنده"), True)
    # ... while a status inside a larger word never matches.
    check("باز not in بازنده", cw("فرصت بازنده", "باز"), False)
    check("بازنده matches", cw("فرصت بازنده ساتین", "بازنده"), True)
    # Router delegates to the single implementation.
    check("router delegates (punct)", router_contains("چند فرصت برنده؟", "برنده"), True)
    check("router delegates (inside)", router_contains("فرصت بازنده", "باز"), False)
    # Latin behavior unchanged.
    check("latin token", cw("ticket CAS-03729-J4M1M2", "CAS-03729-J4M1M2"), True)
    check("latin prefix is a token", cw("وضعیت 3", "3"), True)
    # نیم‌فاصله behavior: ZWNJ is a boundary, not a letter.
    check("zwnj spelling matches itself", cw("پیش‌فروش", "پیش‌فروش"), True)
    check("space spelling matches itself", cw("پیش فروش", "پیش فروش"), True)
    check("space vs zwnj still distinct", cw("پیش‌فروش", "پیش فروش"), False)


def test_opportunity_multi_status_params() -> None:
    """Phase 3: disjoint opportunity statuses union (never resolved[0]-only)."""
    print("P3) opportunity multi-status params")
    router = get_question_router()

    direct = router.classify("فرصت‌های باز و برنده")
    check("'فرصت‌های باز و برنده' -> LIST", direct.route, QuestionRoute.OPPORTUNITY_LIST_SQL)
    check("union codes", (direct.params or {}).get("statuses"), [1, 2, 3])
    check("canonicals", (direct.params or {}).get("status_canonicals"), ["open", "won"])
    check("no entity", (direct.params or {}).get("name"), None)

    count = router.classify("تعداد فرصت‌های باز و برنده")
    check("'تعداد ... باز و برنده' -> COUNT", count.route, QuestionRoute.OPPORTUNITY_COUNT_SQL)
    check("count union codes", (count.params or {}).get("statuses"), [1, 2, 3])

    satin = router.classify("فرصت‌های باز و برنده ساتین")
    check("satin name", (satin.params or {}).get("name"), "ساتین")
    check("satin codes", (satin.params or {}).get("statuses"), [1, 2, 3])

    niroo = router.classify("فرصت‌های باز و برنده نیرو فراب")
    check("niroo name", (niroo.params or {}).get("name"), "نیرو فراب")

    for global_q in ("فرصت‌های باز و برنده در کل", "فرصت‌های باز و برنده در مجموع"):
        gdec = router.classify(global_q)
        check(f"{global_q[:22]} no entity", (gdec.params or {}).get("name"), None)
        check(f"{global_q[:22]} codes", (gdec.params or {}).get("statuses"), [1, 2, 3])

    triple = router.classify("فرصت‌های باز و برنده و معلق ساتین")
    check("triple codes dedup", (triple.params or {}).get("statuses"), [1, 2, 3])
    check("triple canonicals", (triple.params or {}).get("status_canonicals"), ["onhold", "open", "won"])
    check("triple name", (triple.params or {}).get("name"), "ساتین")

    # Single-status behavior unchanged.
    check("open stays [1,2]", (router.classify("فرصت‌های باز ساتین").params or {}).get("statuses"), [1, 2])
    check("won stays [3]", (router.classify("فرصت‌های برنده ساتین").params or {}).get("statuses"), [3])
    check("onhold stays [2]", (router.classify("فرصت‌های معلق ساتین").params or {}).get("statuses"), [2])
    # Unknown status still honest, never a filter.
    lost = router.classify("فرصت‌های بازنده ساتین")
    check("lost unknown_status", (lost.params or {}).get("unknown_status"), "بازنده")
    check("lost no filter", (lost.params or {}).get("statuses"), None)


def test_lead_multi_status_params() -> None:
    """Phase 3: disjoint lead statuses union through the shared mechanism."""
    print("P3) lead multi-status params")
    router = get_question_router()
    whole = router.classify("تعداد سرنخ‌های جدید و لغو شده")
    check("lead whole COUNT", whole.route, QuestionRoute.LEAD_COUNT_SQL)
    check("lead union codes", (whole.params or {}).get("statuses"), [1, 7])
    check("lead canonicals", (whole.params or {}).get("status_canonicals"), ["new", "cancelled"])
    named = router.classify("سرنخ‌های جدید و لغو شده نیرو فراب")
    check("lead LIST", named.route, QuestionRoute.LEAD_LIST_SQL)
    check("lead name", (named.params or {}).get("name"), "نیرو فراب")
    check("lead named codes", (named.params or {}).get("statuses"), [1, 7])
    single = router.classify("سرنخ‌های جدید نیرو فراب")
    check("lead single stays [1]", (single.params or {}).get("statuses"), [1])


def test_opportunity_union_canonicals() -> None:
    """Phase 3V/§4+§6: every union preserves canonicals, codes, and labels."""
    print("P3V) opportunity union canonicals")
    from app.services import crm_vocabulary as vocab

    def plan(text: str):
        return vocab.build_opportunity_status_plan([
            (p, c) for p, c in vocab.resolve_statuses(
                text, vocab.OPPORTUNITY_STATUS_ALIASES.items(), vocab.OPPORTUNITY_PRECEDENCE
            )
        ])

    single_open = plan("باز")
    check("open canonicals", list(single_open.canonical_statuses), ["open"])
    check("open codes", list(single_open.status_codes), [1, 2])
    single_won = plan("برنده")
    check("won canonicals", list(single_won.canonical_statuses), ["won"])
    check("won codes", list(single_won.status_codes), [3])
    open_won = plan("باز برنده")
    check("open+won canonicals", list(open_won.canonical_statuses), ["open", "won"])
    check("open+won codes", list(open_won.status_codes), [1, 2, 3])
    check("open+won labels", open_won.display, "باز و برنده")
    open_onhold = plan("باز معلق")
    check("open+onhold canonicals", list(open_onhold.canonical_statuses), ["onhold", "open"])
    check("open+onhold codes", list(open_onhold.status_codes), [1, 2])
    check_true("open+onhold both labels", open_onhold.display == "معلق و باز", open_onhold.display)
    won_onhold = plan("برنده معلق")
    check("won+onhold canonicals", list(won_onhold.canonical_statuses), ["onhold", "won"])
    check("won+onhold codes", list(won_onhold.status_codes), [2, 3])
    check("won+onhold labels", won_onhold.display, "معلق و برنده")
    triple = plan("باز برنده معلق")
    check("triple canonicals", list(triple.canonical_statuses), ["onhold", "open", "won"])
    check("triple codes", list(triple.status_codes), [1, 2, 3])
    check_true("codes are ints", all(type(c) is int for c in triple.status_codes), triple.status_codes)
    check("codes sorted deduped", list(triple.status_codes), sorted(set(triple.status_codes)))


def test_opportunity_unsupported_words() -> None:
    """Phase 3V/§6: lost/cancelled contribute no codes and no canonicals."""
    print("P3V) unsupported opportunity words")
    from app.services import crm_vocabulary as vocab
    from app.services.question_router import _norm

    def resolved(text: str):
        return vocab.resolve_statuses(
            _norm(text), vocab.OPPORTUNITY_STATUS_ALIASES.items(), vocab.OPPORTUNITY_PRECEDENCE
        )

    check("بازنده lost", resolved("فرصت‌های بازنده"), [("بازنده", "lost")])
    check("لغو شده cancelled", [c for _, c in resolved("فرصت‌های لغو شده")], ["cancelled"])
    check("لغوشده cancelled", [c for _, c in resolved("فرصت‌های لغوشده")], ["cancelled"])
    check("در جریان in_progress", [c for _, c in resolved("فرصت‌های در جریان")], ["in_progress"])
    check("متوقف onhold", [c for _, c in resolved("فرصت‌های متوقف")], ["onhold"])
    check("باز open", [c for _, c in resolved("فرصت‌های باز")], ["open"])
    check("برنده won", [c for _, c in resolved("فرصت‌های برنده")], ["won"])
    check("duplicate aliases collapse", resolved("فرصت موقتا متوقف متوقف"), [("موقتا متوقف", "onhold")])
    # No namespace mixing into execution: lead-only words are visible to
    # opportunity only as the unsupported «foreign» canonical (fail-closed),
    # never as an executable filter.
    check("جدید foreign to opp", resolved("فرصت‌های جدید"), [("جدید", "foreign")])
    check("نکردیم bare invisible", resolved("نکردیم"), [])
    # ... and opportunity-only words are invisible to lead.
    lead_resolved = vocab.resolve_statuses(
        _norm("سرنخ‌های برنده"), vocab.LEAD_STATUS_ALIASES.items(), vocab.LEAD_PRECEDENCE
    )
    check("برنده invisible to lead", lead_resolved, [])
    # Unsupported words never reach a plan's canonicals or codes.
    lost_plan = vocab.build_opportunity_status_plan(resolved("فرصت‌های بازنده"))
    check("lost plan canonicals", list(lost_plan.canonical_statuses), [])
    check("lost plan codes", list(lost_plan.status_codes), [])
    mixed_plan = vocab.build_opportunity_status_plan(resolved("فرصت‌های برنده و لغوشده"))
    check("won+لغوشده canonicals", list(mixed_plan.canonical_statuses), ["won"])
    check("won+لغوشده codes", list(mixed_plan.status_codes), [3])


def test_opportunity_subject_variants() -> None:
    """Phase 3V/§10.10: subject spellings route identically; unsupported stays visible."""
    print("P3V) opportunity subject variants")
    router = get_question_router()
    from app.sql_agent.catalog import load_catalog
    statuses = load_catalog()['tables']['opportunity']['option_values']['StatusCode']['values']
    check('installation metadata open state codes', sorted(v['value'] for v in statuses if v['state_value']==0), [1,2])
    for question in ("فرصت‌های باز", "فرصتهای باز"):
        decision = router.classify(question)
        check(f"{question[:20]} route", decision.route, QuestionRoute.OPPORTUNITY_LIST_SQL)
        check(f"{question[:20]} codes", (decision.params or {}).get("statuses"), [1, 2])
        check(f"{question[:20]} canonicals", (decision.params or {}).get("status_canonicals"), ["open"])
    for question, codes, canonicals in (
        ("فرصت‌های در جریان", [1], ["in_progress"]),
        ("فرصت‌های متوقف", [2], ["onhold"]),
        ("فرصت‌های برنده", [3], ["won"]),
        ("فرصت‌های باز و برنده", [1, 2, 3], ["open", "won"]),
        ("فرصت‌های در جریان و متوقف", [1, 2], ["onhold", "in_progress"]),
    ):
        decision = router.classify(question)
        check(f"{question[:24]} codes", (decision.params or {}).get("statuses"), codes)
        check(f"{question[:24]} canonicals", (decision.params or {}).get("status_canonicals"), canonicals)
    # Unsupported: router preserves rejection info, never an unfiltered plan.
    # «بازنده» carries unknown_status; «جدید»/«لغوشده» carry no filter so the
    # coverage guard clarifies instead of executing.
    lost = router.classify("فرصت‌های بازنده")
    check("بازنده unknown", (lost.params or {}).get("unknown_status"), "بازنده")
    for question in ("فرصت‌های جدید", "فرصتهای جدید", "فرصت‌های لغوشده"):
        params = router.classify(question).params or {}
        check(f"{question[:20]} no filter", params.get("statuses"), None)
        check(f"{question[:20]} no unknown collapse", params.get("unknown_status"), None)
    # Lead side stays namespaced.
    for question, codes, canonicals in (
        ("سرنخ‌های جدید", [1], ["new"]),
        ("سرنخهای جدید و لغوشده", [1, 7], ["new", "cancelled"]),
    ):
        decision = router.classify(question)
        check(f"{question[:24]} lead route", decision.route, QuestionRoute.LEAD_LIST_SQL)
        check(f"{question[:24]} lead codes", (decision.params or {}).get("statuses"), codes)
        check(f"{question[:24]} lead canonicals", (decision.params or {}).get("status_canonicals"), canonicals)


def test_global_scope_phrases() -> None:
    """Phase 3: every approved global phrase blocks customer inheritance."""
    print("P3) global scope phrases")
    from app.services.chat_service import _has_global_scope, fill_slots

    tpl = {"route": "OPPORTUNITY_LIST_SQL", "raw_question": "فرصت‌های موقتا متوقف ساتین"}
    for phrase_q in (
        "تعداد فرصت‌های باز و برنده در کل",
        "تعداد فرصت‌های باز و برنده در مجموع",
        "تعداد فرصت‌های برنده در مجموع",
        "فرصت‌های باز و برنده مجموعاً",
        "فرصت‌های باز و برنده مجموعا",
        "فرصت‌ها به طور کلی",
        "تعداد فرصت‌های برنده کل",
    ):
        check_true(f"global: {phrase_q[:30]}", _has_global_scope(phrase_q), phrase_q)
        check(f"blocks inherit: {phrase_q[:30]}", fill_slots(tpl, phrase_q), None)
    # An explicit customer is still extracted (it wins for the SQL plan).
    check_true("explicit satin not global-only", not _has_global_scope("فرصت‌های باز ساتین"))
    check_true("explicit niroo not global", not _has_global_scope("فرصت‌های باز و برنده نیرو فراب"))


def test_multi_status_slot_fill() -> None:
    """Phase 3: follow-up inherits the customer and keeps every status."""
    print("P3) multi-status slot-fill")
    tpl = {"route": "OPPORTUNITY_LIST_SQL", "raw_question": "فرصت‌های موقتا متوقف ساتین"}
    rebuilt = fill_slots(tpl, "تعداد فرصت‌های باز و برنده")
    check("multi inherits satin", rebuilt, "تعداد فرصت‌های باز و برنده ساتین")
    check("rebuilt routes COUNT", route(rebuilt), QuestionRoute.OPPORTUNITY_COUNT_SQL)
    # Explicit entity in the fragment wins; nothing is inherited.
    check("explicit wins", fill_slots(tpl, "فرصت‌های باز و برنده نیرو فراب"), None)
    # Single-status rebuild shape unchanged.
    check("single rebuild", fill_slots(tpl, "تعداد فرصت‌های باز"), "ساتین چند فرصت باز دارد؟")


def test_structural_company_guard_and_lead_count() -> None:
    """Step 1 & Step 2: Structural company guard and lead count entity extraction."""
    print("P3-Fixes) structural company guard + lead count entity")
    router = get_question_router()

    # Positive: at least 4 phrases without company name (وضعیت/اطلاعات/گزارش/چطور) -> SQL_AGENT
    check("'وضعیت پروژه چیست؟' -> SQL_AGENT", route("وضعیت پروژه چیست؟"), QuestionRoute.SQL_AGENT)
    check("'اطلاعات تکمیلی سیستم را بده' -> SQL_AGENT", route("اطلاعات تکمیلی سیستم را بده"), QuestionRoute.SQL_AGENT)
    check("'گزارش جامع سیستم چیست؟' -> SQL_AGENT", route("گزارش جامع سیستم چیست؟"), QuestionRoute.SQL_AGENT)
    check("'سیستم چطور کار می‌کند؟' -> SQL_AGENT", route("سیستم چطور کار می‌کند؟"), QuestionRoute.SQL_AGENT)

    # Negative: at least 4 phrases with invalid/unresolved company name -> CLARIFY
    check("'وضعیت شرکت خخخخخ چطور است؟' -> CLARIFY", route("وضعیت شرکت خخخخخ چطور است؟"), QuestionRoute.CLARIFY)
    check("'اطلاعات شرکت xyz123 را بده' -> CLARIFY", route("اطلاعات شرکت xyz123 را بده"), QuestionRoute.CLARIFY)
    check("'شرکت نامعتبر۱۲۳ چطوره' -> CLARIFY", route("شرکت نامعتبر۱۲۳ چطوره"), QuestionRoute.CLARIFY)
    check("'وضعیت شرکت فلان چیست؟' -> CLARIFY", route("وضعیت شرکت فلان چیست؟"), QuestionRoute.CLARIFY)

    # Valid company 360 forms still route to COMPANY_360
    check("'اطلاعات شرکت نیرو فراب پاسرگاد' -> COMPANY_360", route("اطلاعات شرکت نیرو فراب پاسرگاد"), QuestionRoute.COMPANY_360)
    check("'نیرو فراب چطور؟' -> COMPANY_360", route("نیرو فراب چطور؟"), QuestionRoute.COMPANY_360)
    check("'شرکت نیرو فراب پاسرگاد چطوره' -> COMPANY_360", route("شرکت نیرو فراب پاسرگاد چطوره"), QuestionRoute.COMPANY_360)

    # Step 2: Lead count with company name «بتا» is entity, NOT unknown_status
    lead_count = router.classify("چند سرنخ بتا هست؟")
    check("'چند سرنخ بتا هست؟' -> LEAD_COUNT_SQL", lead_count.route, QuestionRoute.LEAD_COUNT_SQL)
    check("lead count params name", (lead_count.params or {}).get("name"), "بتا")
    check("lead count no unknown_status", (lead_count.params or {}).get("unknown_status"), None)

    lead_latest = router.classify("آخرین سرنخ بتا")
    check("'آخرین سرنخ بتا' -> LEAD_LIST_SQL", lead_latest.route, QuestionRoute.LEAD_LIST_SQL)
    check("lead latest params name", (lead_latest.params or {}).get("name"), "بتا")


def test_discovery_irrelevant_candidates_clarify_not_default_pick() -> None:
    """Discovery candidates without valid match must clarify, never pick default TOP 1."""
    print("P3-Guard) irrelevant discovery candidate clarifies without default pick")
    svc = Company360Service()

    # 1. Direct canonical resolution check: noise input yields no selected account
    res_noise = svc.resolve_account_canonical("خخخخخ")
    check("noise has no resolved account", res_noise.get("account"), None)
    check_true("noise status is none or ambiguous", res_noise.get("status") in ("none", "ambiguous"))

    # 2. Router check: noise queries with company structure route to CLARIFY, never COMPANY_360
    check("'وضعیت شرکت خخخخخ چطور است؟' -> CLARIFY", route("وضعیت شرکت خخخخخ چطور است؟"), QuestionRoute.CLARIFY)
    check("'اطلاعات شرکت xyz123 را بده' -> CLARIFY", route("اطلاعات شرکت xyz123 را بده"), QuestionRoute.CLARIFY)

    # 3. Deliberate typo in known customer «نیرو فراب پاسرگاد» correctly resolves to «نیرو فراب پاسارگاد»
    res_typo = svc.resolve_account_canonical("نیرو فراب پاسرگاد")
    check("intentional typo resolves", res_typo.get("status"), "unique")
    check("intentional typo name matches canonical", (res_typo.get("account") or {}).get("name"), "نیرو فراب پاسارگاد")
    check("'اطلاعات شرکت نیرو فراب پاسرگاد' -> COMPANY_360", route("اطلاعات شرکت نیرو فراب پاسرگاد"), QuestionRoute.COMPANY_360)


def test_resolver_single_irrelevant_candidate() -> None:
    """Section 5: Resolver behavior when discovery returns exactly 1 irrelevant candidate."""
    print("P3-Item5-Resolver) single irrelevant candidate at resolver boundary")
    svc = Company360Service()
    fake_read = lambda self, sql, params=None, max_rows=None: [
        {"account_id": "00000000-0000-0000-0000-000000000099", "name": "شرکت مهندسی کاوشگران بی‌ربط", "telephone": "02199999", "city": "مشهد"}
    ]
    with patch_company_read(fake_read):
        # Witness 1: discovery is called and returns exactly 1 candidate
        cands = svc.find_account_candidates("خخخخخ")
        check("discovery yields exactly 1 candidate", len(cands), 1)
        check("candidate name matches injected record", cands[0]["name"], "شرکت مهندسی کاوشگران بی‌ربط")

        # Witness 2: real unmocked resolver consumes this candidate
        outcome = svc.resolve_account_canonical("خخخخخ")
        status = outcome.get("status")
        account = outcome.get("account")
        is_rejected = (status in ("none", "ambiguous")) and (account is None)
        if not is_rejected:
            detail = (
                f"resolve_account_canonical selected '{(account or {}).get('name')}' as 'unique' for noise query 'خخخخخ' "
                f"because company_360.py:216 unconditionally resolves single candidate."
            )
            print(f"  FAIL KNOWN PRODUCT DEFECT: {detail}")
            KNOWN_PRODUCT_FAILURES.append({"test": "resolver_single_irrelevant_candidate", "detail": detail})
        else:
            print("  ok   single irrelevant candidate rejected by resolver")


def test_router_single_irrelevant_candidate() -> None:
    """Section 5: Router classification when discovery returns exactly 1 irrelevant candidate."""
    print("P3-Item5-Router) router classification with 1 irrelevant candidate")
    router = get_question_router()
    fake_read = lambda self, sql, params=None, max_rows=None: [
        {"account_id": "00000000-0000-0000-0000-000000000099", "name": "شرکت مهندسی کاوشگران بی‌ربط", "telephone": "02199999", "city": "مشهد"}
    ]
    with patch_company_read(fake_read):
        classified = router.classify("وضعیت شرکت خخخخخ چطور است؟")
        if classified.route != QuestionRoute.CLARIFY:
            detail = (
                f"Router classified noise query as {classified.route.value} instead of CLARIFY "
                f"because resolver erroneously picked single candidate."
            )
            print(f"  FAIL KNOWN PRODUCT DEFECT: {detail}")
            KNOWN_PRODUCT_FAILURES.append({"test": "router_single_irrelevant_candidate", "detail": detail})
        else:
            print("  ok   router correctly classified as CLARIFY")


def test_eight_previous_inputs_under_single_irrelevant_discovery() -> None:
    """Section 5: Evaluate the 8 previous inputs when discovery returns exactly 1 irrelevant candidate.

    Inputs 1-4 (no company structure) -> expected: SQL_AGENT (passes)
    Inputs 5-8 (unresolved company) -> expected: CLARIFY (desired).
    Under product bug in company_360.py:216, 5-8 resolve the irrelevant candidate and route to COMPANY_360!
    Each input is tested and reported independently.
    """
    print("P3-Item5-8Inputs) 8 previous inputs under single irrelevant candidate discovery")
    router = get_question_router()
    fake_read = lambda self, sql, params=None, max_rows=None: [
        {"account_id": "00000000-0000-0000-0000-000000000099", "name": "شرکت مهندسی کاوشگران بی‌ربط", "telephone": "02199999", "city": "مشهد"}
    ]
    with patch_company_read(fake_read):
        cases = [
            ("INP-1", "وضعیت پروژه چیست؟", QuestionRoute.SQL_AGENT),
            ("INP-2", "اطلاعات تکمیلی سیستم را بده", QuestionRoute.SQL_AGENT),
            ("INP-3", "گزارش جامع سیستم چیست؟", QuestionRoute.SQL_AGENT),
            ("INP-4", "سیستم چطور کار می‌کند؟", QuestionRoute.SQL_AGENT),
            ("INP-5", "وضعیت شرکت خخخخخ چطور است؟", QuestionRoute.CLARIFY),
            ("INP-6", "اطلاعات شرکت xyz123 را بده", QuestionRoute.CLARIFY),
            ("INP-7", "شرکت نامعتبر۱۲۳ چطوره", QuestionRoute.CLARIFY),
            ("INP-8", "وضعیت شرکت فلان چیست؟", QuestionRoute.CLARIFY),
        ]

        for cid, query, exp_route in cases:
            actual_route = router.classify(query).route
            if actual_route == exp_route:
                print(f"  ok   [{cid}] '{query}' -> {actual_route.value}")
            else:
                detail = (
                    f"[{cid}] '{query}': expected route {exp_route.value}, got {actual_route.value} "
                    f"(resolved irrelevant candidate due to company_360.py:216)"
                )
                print(f"  FAIL [{cid}] {detail}")
                KNOWN_PRODUCT_FAILURES.append({"test": cid, "detail": detail})


REGRESSION_TESTS = [
    test_monkeypatch_restores_identity,
    test_discovery_irrelevant_candidates_clarify_not_default_pick,
    test_structural_company_guard_and_lead_count,
    test_status_resolver_prefers_longest_overlapping_phrase,
    test_status_resolver_keeps_disjoint_statuses,
    test_status_resolver_does_not_match_open_inside_lost,
    test_general_chat_routes,
    test_unrecognized_inputs_clarify,
    test_count_synonyms,
    test_latest_routes_and_limits,
    test_semantic_routes,
    test_opportunity_routes,
    test_owner_and_customer_routes,
    test_ticket_routes,
    test_secret_masking,
    test_formatters,
    test_three_layer_masking,
    test_chat_result_masks_every_layer,
    test_latest_entity_no_match_guard,
    test_entity_extraction_and_honorifics,
    test_latest_entity_routing,
    test_bare_name_entity_and_no_match,
    test_unified_entity_resolution,
    test_slot_filling,
    test_repair_batch_guards,
    test_jalali_months,
    test_phase1_regression_guard,
    test_phase2_bugfixes,
    test_shorthand_owner_extraction,
    test_phase3_features,
    test_surrender_and_verbose,
    test_glued_verb_extraction,
    test_unicode_word_boundary,
    test_opportunity_multi_status_params,
    test_lead_multi_status_params,
    test_opportunity_subject_variants,
    test_opportunity_union_canonicals,
    test_opportunity_unsupported_words,
    test_global_scope_phrases,
    test_multi_status_slot_fill,
]

ACCEPTANCE_TESTS = [
    test_resolver_single_irrelevant_candidate,
    test_router_single_irrelevant_candidate,
    test_eight_previous_inputs_under_single_irrelevant_discovery,
]


def main() -> int:
    suite = "all"
    for i, arg in enumerate(sys.argv):
        if arg == "--suite" and i + 1 < len(sys.argv):
            suite = sys.argv[i + 1].lower()

    # -------------------------------------------------------------------------
    # Suite Membership Validation (Item 3)
    # -------------------------------------------------------------------------
    reg_set = set(REGRESSION_TESTS)
    acc_set = set(ACCEPTANCE_TESTS)

    # 1. No duplicate test definitions
    if len(REGRESSION_TESTS) != len(reg_set):
        print("ERROR: Duplicate test entries found in REGRESSION_TESTS!")
        return 2
    if len(ACCEPTANCE_TESTS) != len(acc_set):
        print("ERROR: Duplicate test entries found in ACCEPTANCE_TESTS!")
        return 2

    # 2. Intersection must be strictly empty
    intersection = reg_set & acc_set
    if intersection:
        print(f"ERROR: Suite intersection is not empty: {[t.__name__ for t in intersection]}!")
        return 2

    # 3. Union equals all defined tests in this module starting with test_
    all_module_tests = {
        obj for name, obj in globals().items()
        if name.startswith("test_") and callable(obj)
    }
    union_set = reg_set | acc_set
    if union_set != all_module_tests:
        unassigned = all_module_tests - union_set
        unknown = union_set - all_module_tests
        print(f"ERROR: Suite membership mismatch! Unassigned: {[t.__name__ for t in unassigned]}, Unknown: {[t.__name__ for t in unknown]}")
        return 2

    if suite == "regression":
        tests_to_run = REGRESSION_TESTS
        selected = len(REGRESSION_TESTS)
        deselected = len(ACCEPTANCE_TESTS)
    elif suite == "acceptance":
        tests_to_run = ACCEPTANCE_TESTS
        selected = len(ACCEPTANCE_TESTS)
        deselected = len(REGRESSION_TESTS)
    else:
        suite = "all"
        tests_to_run = REGRESSION_TESTS + ACCEPTANCE_TESTS
        selected = len(tests_to_run)
        deselected = 0

    print("=" * 70)
    print(f"ROUTER FIXES RUNNER (Suite: {suite.upper()})")
    print(f"Selection: {selected} selected, {deselected} deselected, {len(tests_to_run)} to execute")
    print("=" * 70)

    with patch_company_read(_fake_router_accounts_read):
        for test in tests_to_run:
            try:
                test()
            except AssertionError as exc:
                FAILURES.append(str(exc))
            except Exception as exc:
                FAILURES.append(f"{test.__name__} raised {type(exc).__name__}: {exc}")
            print()

    assert Company360Service._read is ORIGINAL_COMPANY360_READ, "Company360Service._read identity was not restored!"

    from test_offline_guard import FORBIDDEN_ACCESS_ATTEMPTS
    if FORBIDDEN_ACCESS_ATTEMPTS:
        print(f"FORBIDDEN ACCESS DETECTED IN ROUTER RUNNER: {len(FORBIDDEN_ACCESS_ATTEMPTS)} attempts!")
        return 1

    print("\n" + "=" * 70)
    # Exercise the real assertion collector and normal suite exit path.
    if "--test-intentional-failure" in sys.argv:
        sensitivity_label = "INTENTIONAL_SENSITIVITY_CHECK_FAILED"
        failures_before = len(FAILURES)
        check(sensitivity_label, "intentional-actual", "intentional-expected")
        if (
            len(FAILURES) == failures_before + 1
            and FAILURES[-1] == sensitivity_label
        ):
            print(
                "__INTENTIONAL_SENSITIVITY_WITNESS__: "
                "router check() recorded intentional mismatch"
            )

    print(f"ROUTER RUNNER SUMMARY (Suite: {suite.upper()})")
    print("=" * 70)
    print(f"Tests executed: {len(tests_to_run)} (selected: {selected}, deselected: {deselected})")

    if suite in ("regression", "all"):
        if not FAILURES:
            print(f"Baseline Regression Checks ({len(REGRESSION_TESTS)}): ALL PASSED (0 failures)")
        else:
            print(f"Baseline Regression Checks: FAILED ({len(FAILURES)} failures):")
            for f in FAILURES:
                print(f"  - {f}")

    if suite in ("acceptance", "all"):
        if KNOWN_PRODUCT_FAILURES:
            print(f"\nProduct Acceptance Criteria Checks ({len(KNOWN_PRODUCT_FAILURES)} assertion ناموفق مرتبط با D4):")
            for kf in KNOWN_PRODUCT_FAILURES:
                print(f"  - [{kf['test']}]: {kf['detail']}")
        else:
            print("Product Acceptance Criteria Checks: None failed")

    if suite == "regression":
        exit_code = 1 if FAILURES else 0
    elif suite == "acceptance":
        exit_code = 1 if (KNOWN_PRODUCT_FAILURES or FAILURES) else 0
    else:
        exit_code = 1 if (FAILURES or KNOWN_PRODUCT_FAILURES) else 0

    print(f"\nFinal Suite Result: exit_code={exit_code}")
    return exit_code


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    raise SystemExit(main())
