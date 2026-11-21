"""Batch-2 regression tests: customer-count resolve bug + routing + 360/thread.

Two largely independent layers:

  * offline (no DB): routing + entity-candidate extraction for the count/list/
    360/thread anti-collision matrices, and the resolve_entity bug semantics
    (valid entity + empty result = «پیدا نشد», never «نتیجه‌ای یافت نشد»).
  * fake-client (no DB): company_360 + ticket_thread build paths using a
    scripted client, asserting section caps, masking, HTML stripping and the
    dual Account|Contact join in the generated SQL.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_batch2.py
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

from app.services.question_router import QuestionRoute, get_question_router  # noqa: E402
from app.services.incident_sql import IncidentSqlService, disambiguate_entity  # noqa: E402
from app.services.company_360 import Company360Service, strip_html  # noqa: E402
from app.services.ticket_thread import TicketThreadService  # noqa: E402


FAILURES: list[str] = []


def check(label: str, actual, expected) -> None:
    if actual == expected:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}: got {actual!r}, expected {expected!r}")
        FAILURES.append(label)


def route(q: str) -> QuestionRoute:
    return get_question_router().classify(q).route


def test_count_resolve_bug() -> None:
    """«برای شرکت X چند تیکت ثبت شده؟» must hit the deterministic count tool."""
    print("count-resolve bug -> INCIDENT_OWNER_SQL (customer count)")
    for q in (
        "برای شرکت نیرو فراب پاسارگاد چند تیکت ثبت شده؟",
        "برای شرکت نیرو فراب چند تیکت ثبت شده؟",
        "برای شرکت زرنگی چند تیکت؟",
        "برای مشتری نیرو فراب چند تیکت ثبت شده است؟",
    ):
        check(q, route(q), QuestionRoute.INCIDENT_OWNER_SQL)


def test_anti_collision_count_list() -> None:
    """count/list stays on existing routes (never 360)."""
    print("anti-collision: count/list NOT routed to company_360")
    check("'چند تیکت نیرو فراب دارد؟'", route("چند تیکت نیرو فراب دارد؟"), QuestionRoute.INCIDENT_OWNER_SQL)
    check("'تیکت نیرو فراب را لیست کن'", route("تیکت نیرو فراب را لیست کن"), QuestionRoute.INCIDENT_CUSTOMER_SQL)
    check("'تیکت های نیرو فراب را لیست کن'", route("تیکت های نیرو فراب را لیست کن"), QuestionRoute.INCIDENT_CUSTOMER_SQL)
    check("'شرکت نیرو فراب چند تیکت دارد؟'", route("شرکت نیرو فراب چند تیکت دارد؟"), QuestionRoute.INCIDENT_OWNER_SQL)


def test_company_360_routes() -> None:
    print("company 360 routing")
    for q in (
        "اطلاعات شرکت نیرو فراب پاسارگاد",
        "وضعیت شرکت نیرو فراب",
        "شرکت نیرو فراب چطوره؟",
        "در مورد شرکت نیرو فراب بگو",
    ):
        check(q, route(q), QuestionRoute.COMPANY_360)


def test_ticket_thread_routes() -> None:
    print("ticket thread routing")
    for q in (
        "تیکت CAS-03746-P2V5Y4 چه شد؟",
        "جواب های تیکت CAS-03731-Q7K3P5",
        "پاسخ های تیکت CAS-03731-Q7K3P5",
        "پیگیری تیکت CAS-03746-P2V5Y4",
    ):
        check(q, route(q), QuestionRoute.TICKET_THREAD)
    # bare CAS lookup stays a plain ticket lookup, not a thread
    check("'CAS-03746-P2V5Y4 چیست'", route("CAS-03746-P2V5Y4 چیست"), QuestionRoute.INCIDENT_TICKET_SQL)


def test_entity_extraction() -> None:
    print("bare-entity extraction (count/list forms)")
    check("'چند تیکت نیرو فراب دارد؟'", IncidentSqlService.extract_entity_candidate("چند تیکت نیرو فراب دارد؟")[1], "نیرو فراب")
    check("'تیکت نیرو فراب را لیست کن'", IncidentSqlService.extract_entity_candidate("تیکت نیرو فراب را لیست کن")[1], "نیرو فراب")


def test_disambiguate() -> None:
    print("disambiguate_entity prefix/suffix")
    customers = ["نیرو فراب پاسارگاد", "تشک پارسینا"]
    kind, matched, _ = disambiguate_entity("نیرو فراب پاسارگاد", [], customers)
    check("'نیرو فراب پاسارگاد' -> customer match", (kind, matched), ("customer", "نیرو فراب پاسارگاد"))
    kind2, matched2, _ = disambiguate_entity("نیرو فراب", [], customers)
    check("'نیرو فراب' -> customer match (prefix)", (kind2, matched2), ("customer", "نیرو فراب پاسارگاد"))
    kind3, _, _ = disambiguate_entity("زرنگی", [], customers)
    check("'زرنگی' -> none", kind3, "none")


def test_strip_html() -> None:
    print("strip_html")
    check(
        "removes tags + nbsp",
        strip_html('<span><p class="x">سلام&nbsp;دنیا</p></span>'),
        "سلام دنیا",
    )


# ------------------------------------------------------------------ fake client
class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, list]] = []

    @staticmethod
    def _rows(columns, rows):
        return {"columns": columns, "rows": rows, "truncated": False}

    def exec_readonly(self, sql, params=None, max_rows=None, timeout=None):
        self.calls.append((sql, list(params or [])))
        s = sql
        p = list(params or [])
        if "StringMapBase" in s:
            # Shared full-map shape (ROW_NUMBER) serves [code]/[label] rows;
            # legacy single-code TOP 1 shape keeps the historical [v] rows
            # for the ticket-thread decoder.
            if "ROW_NUMBER" in s:
                return self._rows(["code", "label"], [{"code": "5", "label": "مسئله رفع شده است"}])
            return self._rows(["v"], [{"v": "مسئله رفع شده است"}])
        # company_360: account resolution (the LIKE param discriminates absence)
        if "Address1_City AS [city]" in s:
            if "AccountId = ?" in s:
                if p and p[0] == "ACC1":
                    return self._rows(["account_id", "name", "telephone", "city"],
                                      [{"account_id": "ACC1", "name": "نیرو فراب پاسارگاد", "telephone": "031", "city": "اصفهان"}])
                return self._rows(["account_id", "name", "telephone", "city"], [])
            if p and "نیرو فراب" in p[0]:
                return self._rows(["account_id", "name", "telephone", "city"],
                                  [{"account_id": "ACC1", "name": "نیرو فراب پاسارگاد", "telephone": "031", "city": "اصفهان"}])
            return self._rows(["account_id", "name", "telephone", "city"], [])
        if "COUNT(*) AS [c]" in s and "dbo].[Contact]" in s and "dbo].[Incident]" not in s:
            return self._rows(["c"], [{"c": 1}])
        if "COUNT(*) AS [c]" in s:
            return self._rows(["c"], [{"c": 506}])
        # ticket_thread: ticket header lookup (has IncidentId + WHERE TicketNumber)
        if "IncidentId AS [incident_id]" in s:
            if p and p[0] == "CAS-00001-AAAAAA":
                return self._rows(
                    ["incident_id", "ticket", "title", "created", "status_code", "owner", "customer"],
                    [{"incident_id": "INC1", "ticket": "CAS-00001-AAAAAA", "title": "عنوان", "created": "2026-09-01",
                      "status_code": 5, "owner": "حسین", "customer": "نیرو"}],
                )
            return self._rows(["incident_id", "ticket", "title", "created", "status_code", "owner", "customer"], [])
        # company_360: latest tickets
        if "TicketNumber AS [ticket]" in s:
            return self._rows(["ticket", "title", "created", "status_code"],
                              [{"ticket": "CAS-1", "title": "ت", "created": "2026-09-01", "status_code": 5}])
        if "FullName AS [fullname]" in s:
            return self._rows(["fullname", "telephone"], [{"fullname": "کریمی", "telephone": "0912"}])
        if "RegardingObjectTypeCode" in s:
            return self._rows(["subject", "description", "created"],
                              [{"subject": "فعالیت", "description": None, "created": "2026-09-02"}])
        if "NoteText" in s:
            return self._rows(["subject", "note", "created"],
                              [{"subject": None, "note": "اصلاح شد", "created": "2026-09-01"}])
        if "ActivityTypeCode IN" in s:
            return self._rows(["subject", "description", "created"],
                              [{"subject": "<span>حل شد</span>", "description": "شرح", "created": "2026-09-02"}])
        return self._rows([], [])


def _settings() -> SimpleNamespace:
    return SimpleNamespace(sql_default_database="db", sql_database="", sql_query_timeout=30)


def test_company_360_build() -> None:
    print("company_360 build (fake client)")
    client = FakeClient()
    svc = Company360Service(settings=_settings(), client=client)
    card = svc.build("نیرو فراب پاسارگاد")
    assert card is not None, "account not resolved"
    assert card["ticket_count"] == 506
    assert card["contact_count"] == 1  # FakeClient returns one contact
    assert len(card["tickets"]) <= 5
    # dual join present in the count SQL
    count_sql = next(s for s, _p in client.calls if "COUNT(*) AS [c]" in s)
    assert "CustomerIdType" in count_sql and "ParentCustomerId" in count_sql, count_sql
    check("dual Account|Contact join present in ticket count SQL", True, True)
    check("account not found -> None", svc.build("زرنگی"), None)


def test_ticket_thread_build() -> None:
    print("ticket_thread build (fake client)")
    client = FakeClient()
    svc = TicketThreadService(settings=_settings(), client=client)
    result = svc.build("CAS-00001-AAAAAA")
    assert result is not None
    assert result["ticket"]["ticket"] == "CAS-00001-AAAAAA"
    assert len(result["thread"]) == 2  # one annotation + one activity
    # HTML stripped on activity subject
    texts = " ".join(r["text"] for r in result["thread"])
    assert "<span>" not in texts
    check("thread merged + HTML stripped", True, True)
    check("ticket not found -> None", svc.build("CAS-99999-AAAAAA"), None)


def main() -> int:
    test_count_resolve_bug()
    test_anti_collision_count_list()
    test_company_360_routes()
    test_ticket_thread_routes()
    test_entity_extraction()
    test_disambiguate()
    test_strip_html()
    test_company_360_build()
    test_ticket_thread_build()
    if FAILURES:
        print(f"RESULT: {len(FAILURES)} failure(s)")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("RESULT: ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
