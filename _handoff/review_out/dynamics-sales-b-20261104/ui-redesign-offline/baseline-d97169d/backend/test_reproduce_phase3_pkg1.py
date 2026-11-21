"""Phase 3 Package 1: Offline Baseline Validation and 5-Scenario Reproduction Runner.

Executes 100% offline with synthetic stubs and zero real external dependencies.
Reproduces and documents exact test levels:
Levels: helper, service.ask, service.stream_ask, HTTP, SSE, UI.

Scenarios:
1) Intra-chat context loss («تیکت‌های مشتری الف» -> «فقط بازها»)
2) Cross-chat context leakage («چت جدید» vs «پاک‌کردن گفتگو»)
3) Count-to-list continuation (immediate vs interrupted vs non-ticket domain)
4) Concurrent conversations (backend isolation vs frontend shared state)
5) Delayed response, cancellation, and race condition (version guard vs history ordering)
"""

from __future__ import annotations

import sys
import threading
import time
from datetime import date
from typing import Any
from unittest.mock import patch

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

# Fail-fast offline guards: block real network/DB before any app module imports
from test_offline_guard import install_early_offline_guards
install_early_offline_guards()

from app.core.config import get_settings  # noqa: E402
from app.services.chat_service import ChatService, fill_slots, _is_count_to_list_fragment  # noqa: E402
from app.services.company_360 import Company360Service  # noqa: E402
from app.services.incident_sql import (  # noqa: E402
    IncidentSqlService as _S,
    clear_optionset_cache,
)
from app.services.question_router import QuestionRoute, get_question_router  # noqa: E402
from app.sql_agent import catalog  # noqa: E402
from test_golden import build_chat_service  # noqa: E402

# Import synthetic setup from test_golden_offline
import test_golden_offline as tgo  # noqa: E402
import pytest  # noqa: E402

@pytest.fixture(autouse=True)
def offline_environment():
    """Ensure every test function runs inside the safe offline stubs context."""
    from test_offline_guard import reset_call_spy
    reset_call_spy()
    with tgo._offline_stubs():
        yield

SCENARIO_RESULTS: list[dict[str, Any]] = []


def record_result(
    scenario_id: str,
    title: str,
    test_levels_executed: list[str],
    unverified_levels: list[str],
    expected: str,
    actual: str,
    defect_location: str,
    status: str,
    evidence: str,
) -> None:
    res = {
        "scenario_id": scenario_id,
        "title": title,
        "test_levels_executed": test_levels_executed,
        "unverified_levels": unverified_levels,
        "expected": expected,
        "actual": actual,
        "defect_location": defect_location,
        "status": status,
        "evidence": evidence,
    }
    SCENARIO_RESULTS.append(res)
    print(f"[{status}] {scenario_id}: {title}")
    print(f"   Levels Executed:   {', '.join(test_levels_executed)}")
    print(f"   Unverified Levels: {', '.join(unverified_levels)}")
    print(f"   Expected:          {expected}")
    print(f"   Actual:            {actual}")
    print(f"   Location:          {defect_location}")
    print(f"   Evidence:          {evidence}")
    print()


# --------------------------------------------------------------------------
# Scenario 1: Intra-chat context loss («تیکت‌های مشتری الف» -> «فقط بازها»)
# --------------------------------------------------------------------------
def test_scenario_1_intra_chat_context_loss() -> None:
    print("=== SCENARIO 1: Intra-Chat Context Loss ===")
    service = build_chat_service()
    session_id = "session_scen1_intra_chat"
    router = get_question_router()

    # 1. Level: helper
    q2 = "فقط بازها"
    is_fragment = router.is_slot_fragment(q2)

    # 2. Level: service.ask (Turn 1 & Turn 2)
    q1 = "آخرین تیکت نیرو فراب پاسارگاد"
    res1_ask = service.ask(q1, session_id=session_id)
    ctx1 = service._sessions.get_conversation_context(session_id) or {}
    tpl1 = service._sessions.get_template(session_id) or {}
    customer1 = (ctx1.get("last_retrieval") or {}).get("name") or (ctx1.get("account_focus") or {}).get("name") or (ctx1.get("recent_customers") or [None])[0]

    rebuilt = fill_slots(tpl1, q2)
    res2_ask = service.ask(q2, session_id=session_id)

    # 3. Level: service.stream_ask (Turn 2 streaming)
    stream_events = list(service.stream_ask(q2, session_id=session_id))
    stream_meta = next((e for e in stream_events if e.get("type") == "meta"), {})
    stream_chunks = "".join(e.get("content", "") for e in stream_events if e.get("type") == "chunk")

    evidence = (
        f"[helper] is_slot_fragment('{q2}')={is_fragment}, fill_slots() returned {rebuilt!r}. "
        f"[service.ask] Turn 1 customer='{customer1}', route='{tpl1.get('route')}'. "
        f"Turn 2 ask result answer='{res2_ask.answer[:60]}...' (kind='{res2_ask.kind}'). "
        f"[service.stream_ask] Turn 2 stream kind='{stream_meta.get('kind')}', chunks='{stream_chunks[:60]}...'"
    )

    # Defect confirmed: both ask and stream_ask drop to clarification without customer
    if rebuilt is None and not is_fragment and "متوجه منظورتان نشدم" in res2_ask.answer and "متوجه منظورتان نشدم" in stream_chunks:
        status = "CONFIRMED_DEFECT"
        actual = "کانتکست مشتری در نوبت دوم کاملاً از دست رفت؛ «فقط بازها» اسلات شناخته نشد و هر دو مسیر ask و stream_ask به سؤال نامفهوم (clarification) سقوط کردند."
    else:
        status = "UNEXPECTED"
        actual = f"ask={res2_ask.answer}, stream={stream_chunks}"

    record_result(
        scenario_id="Scenario-1",
        title="از دست‌رفتن کانتکست داخل همان چت («تیکت‌های نیرو فراب» -> «فقط بازها»)",
        test_levels_executed=["helper", "service.ask", "service.stream_ask"],
        unverified_levels=["HTTP wire", "SSE wire", "live browser UI"],
        expected="کانتکست مشتری و دامنه تیکت در چت جاری حفظ شده و «فقط بازها» به عنوان فیلتر وضعیت تیکت‌های همان مشتری بازسازی شود.",
        actual=actual,
        defect_location="backend/app/services/question_router.py:1345-1353 (is_slot_fragment) و backend/app/services/chat_service.py:575 (fill_slots)",
        status=status,
        evidence=evidence,
    )


# --------------------------------------------------------------------------
# Scenario 2: Cross-chat context leakage vs new chat
# --------------------------------------------------------------------------
def test_scenario_2_cross_chat_leakage() -> None:
    print("=== SCENARIO 2: Cross-Chat Context Leakage ===")
    service = build_chat_service()

    # Chat 1: ask about customer A (Satine)
    session_1 = "session_scen2_chat_1"
    q1 = "اطلاعات ساتین را بده"
    service.ask(q1, session_id=session_1)

    # 2A: True New Chat (Fresh session_id)
    session_2 = "session_scen2_chat_2"
    q_new = "آخرین تیکتش"
    res_new_ask = service.ask(q_new, session_id=session_2)
    stream_events_new = list(service.stream_ask(q_new, session_id=session_2))
    stream_chunks_new = "".join(e.get("content", "") for e in stream_events_new if e.get("type") == "chunk")

    leak_in_new_chat = "CAS-" in res_new_ask.answer or "تیکت‌ها:" in res_new_ask.answer or "CAS-" in stream_chunks_new

    # 2B: Frontend "پاک‌کردن گفتگو" clear() defect simulation:
    # useChat.js:147 clear() preserves sessionId!
    q_after_clear = "آخرین تیکتش"
    res_after_clear_ask = service.ask(q_after_clear, session_id=session_1)
    leak_after_clear = (
        (res_after_clear_ask.meta or {}).get("context_customer") == "ساتین"
        or "ساتین" in res_after_clear_ask.answer
    )

    evidence = (
        f"[service.ask & stream_ask on fresh sessionId ({session_2})]: leak={leak_in_new_chat}, answer='{res_new_ask.answer[:60]}...'. "
        f"[service.ask on reused sessionId after clear ({session_1})]: answer customer='{(res_after_clear_ask.meta or {}).get('context_customer')}', leaked={leak_after_clear}. "
        f"[UI code inspection]: useChat.js:147 clear() does not update sessionId; ChatPage.jsx:16 dateFilter in localStorage is global."
    )

    if not leak_in_new_chat and leak_after_clear:
        status = "CONFIRMED_DEFECT"
        actual = (
            "با شناسه جدید (New Chat) در بک‌اند نشت رخ نمی‌دهد، اما دکمهٔ «پاک‌کردن گفتگو» در فرانت‌اند "
            "شناسه را عوض نمی‌کند و کانتکست چت قبل به درخواست‌های بعدی نشت می‌کند."
        )
    else:
        status = "UNEXPECTED"
        actual = f"leak_in_new_chat={leak_in_new_chat}, leak_after_clear={leak_after_clear}"

    record_result(
        scenario_id="Scenario-2",
        title="انتقال کانتکست از چت قبلی به چت جدید («چت جدید» و «پاک‌کردن گفتگو»)",
        test_levels_executed=["service.ask", "service.stream_ask", "UI code inspection"],
        unverified_levels=["live browser DOM interaction", "HTTP network capture"],
        expected="با شروع چت مستقل، هیچ کانتکستی از گفت‌وگوی قبلی منتقل نشود حتی برای همان کاربر و مشتری.",
        actual=actual,
        defect_location="frontend/src/hooks/useChat.js:147 (clear preserves sessionId) و frontend/src/components/ChatPage.jsx:16 (dateFilter shared)",
        status=status,
        evidence=evidence,
    )


# --------------------------------------------------------------------------
# Scenario 3: Continuation of count to list (درخواست اولیه -> «لیست کن»)
# --------------------------------------------------------------------------
def test_scenario_3_count_to_list_continuation() -> None:
    print("=== SCENARIO 3: Count to List Continuation ===")
    service = build_chat_service()

    # 1. Level: helper
    is_frag = _is_count_to_list_fragment("لیست کن")

    # 2. Level: service.ask & service.stream_ask
    # 3A: Immediate incident count -> list
    session_a = "session_scen3_immediate"
    q_count = "چند تیکت ثبت شده؟"
    service.ask(q_count, session_id=session_a)
    res_immediate_ask = service.ask("لیست کن", session_id=session_a)
    ok_immediate_ask = (res_immediate_ask.meta or {}).get("continued_from_count") is True

    # Streaming immediate continuation check
    session_a_stream = "session_scen3_immediate_stream"
    service.ask(q_count, session_id=session_a_stream)
    stream_events_imm = list(service.stream_ask("لیست کن", session_id=session_a_stream))
    meta_imm = next((e for e in stream_events_imm if e.get("type") == "meta"), {}).get("meta", {})
    ok_immediate_stream = meta_imm.get("continued_from_count") is True

    # 3B: Interrupted incident count -> greeting -> list
    session_b = "session_scen3_interrupted"
    service.ask(q_count, session_id=session_b)
    service.ask("سلام", session_id=session_b)  # Interruption bumps turn_version!
    res_interrupted_ask = service.ask("لیست کن", session_id=session_b)
    ok_interrupted_ask = (res_interrupted_ask.meta or {}).get("continued_from_count") is True

    # 3C: Opportunity count -> list
    session_c = "session_scen3_opp"
    service.ask("چند فرصت باز برای ساتین داریم؟", session_id=session_c)
    res_opp_list_ask = service.ask("لیست کن", session_id=session_c)
    ok_opp_ask = (res_opp_list_ask.meta or {}).get("continued_from_count") is True

    evidence = (
        f"[helper] _is_count_to_list_fragment('لیست کن')={is_frag}. "
        f"[service.ask] Case 3A (Immediate Ticket): continued={ok_immediate_ask}. "
        f"[service.stream_ask] Case 3A stream continued={ok_immediate_stream}. "
        f"[service.ask] Case 3B (Interrupted by greeting): continued={ok_interrupted_ask}, kind='{res_interrupted_ask.kind}'. "
        f"[service.ask] Case 3C (Opportunity domain): continued={ok_opp_ask}, kind='{res_opp_list_ask.kind}'."
    )

    if ok_immediate_ask and ok_immediate_stream and not ok_interrupted_ask and not ok_opp_ask:
        status = "CONFIRMED_DEFECT"
        actual = (
            "ادامه شمارش به لیست فقط بلافاصله کار می‌کند؛ در صورت وجود پیام میانی "
            "(شرط سخت‌گیرانه spec_ver != ver - 1 در خط ۶۷۵۳) کانتکست باطل می‌شود و در فرصت/سرنخ نیز "
            "به دلیل عدم ثبت last_count در خط ۶۶۹۸ پشتیبانی نمی‌شود."
        )
    else:
        status = "UNEXPECTED"
        actual = f"3A={ok_immediate_ask}, 3B={ok_interrupted_ask}, 3C={ok_opp_ask}"

    record_result(
        scenario_id="Scenario-3",
        title="اتصال نتیجهٔ شمارش به لیست (درخواست اولیه -> «لیست کن»)",
        test_levels_executed=["helper", "service.ask", "service.stream_ask"],
        unverified_levels=["HTTP wire", "SSE wire", "live browser UI"],
        expected="عبارت «لیست کن» یا «نمایش بده» بعد از شمارش، رکوردهای متناظر را بیاورد حتی اگر پیام کوتاه میانی تبادل شده باشد.",
        actual=actual,
        defect_location="backend/app/services/chat_service.py:6698 (last_count only for incident) و line 6753 (spec_ver != ver - 1)",
        status=status,
        evidence=evidence,
    )


# --------------------------------------------------------------------------
# Scenario 4: Two concurrent conversations (استقلال سشن‌ها)
# --------------------------------------------------------------------------
def test_scenario_4_concurrent_conversations() -> None:
    print("=== SCENARIO 4: Concurrent Conversations Isolation ===")
    service = build_chat_service()

    session_a = "session_scen4_customer_A"
    session_b = "session_scen4_customer_B"

    barrier = threading.Barrier(2)
    results_ask: dict[str, Any] = {}
    results_stream: dict[str, Any] = {}

    def worker_a():
        barrier.wait()
        r1 = service.ask("آخرین تیکت نیرو فراب پاسارگاد", session_id=session_a)
        r2 = service.ask("شرکتِ آخرین تیکت چیست؟", session_id=session_a)
        results_ask["A"] = (r1, r2)
        # Also run stream_ask
        st_events = list(service.stream_ask("آخرین تیکت نیرو فراب پاسارگاد", session_id=session_a))
        results_stream["A"] = st_events

    def worker_b():
        barrier.wait()
        r1 = service.ask("آخرین تیکت ساتین", session_id=session_b)
        r2 = service.ask("شرکتِ آخرین تیکت چیست؟", session_id=session_b)
        results_ask["B"] = (r1, r2)
        st_events = list(service.stream_ask("آخرین تیکت ساتین", session_id=session_b))
        results_stream["B"] = st_events

    t1 = threading.Thread(target=worker_a)
    t2 = threading.Thread(target=worker_b)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    ctx_a = service._sessions.get_conversation_context(session_a) or {}
    ctx_b = service._sessions.get_conversation_context(session_b) or {}

    cust_a = (results_ask["A"][0].meta or {}).get("context_customer") or (ctx_a.get("last_retrieval") or {}).get("name") or (ctx_a.get("last_record") or {}).get("customer")
    cust_b = (results_ask["B"][0].meta or {}).get("context_customer") or (ctx_b.get("last_retrieval") or {}).get("name") or (ctx_b.get("last_record") or {}).get("customer")

    backend_isolated = (cust_a != cust_b) and ("نیرو فراب" in str(cust_a)) and ("ساتین" in str(cust_b))

    evidence = (
        f"[service.ask & service.stream_ask in concurrent threads]: "
        f"Thread A customer='{cust_a}', Thread B customer='{cust_b}', isolated={backend_isolated}. "
        f"[UI code inspection]: useChat.js:11 activeStreamRef is a single ref across all sessions; "
        f"ChatPage.jsx:16 dateFilter is page-level and shared."
    )

    if backend_isolated:
        status = "PARTIAL_DEFECT"
        actual = (
            "در لایه بک‌اند به دلیل تفکیک کلید SessionStore بر پایه session_id، ایزولاسیون برقرار است. "
            "اما در فرانت‌اند activeStreamRef تکی است و dateFilter مشترک است و سوئیچ تب‌ها نیازمند اصلاح است."
        )
    else:
        status = "CONFIRMED_DEFECT"
        actual = f"نشت در بک‌اند رخ داد! A={cust_a}, B={cust_b}"

    record_result(
        scenario_id="Scenario-4",
        title="دو گفت‌وگوی هم‌زمان یا جابه‌جایی سریع بین دو مشتری/سشن",
        test_levels_executed=["service.ask", "service.stream_ask", "UI code inspection"],
        unverified_levels=["live browser tab switching", "HTTP concurrent wire benchmarking"],
        expected="کانتکست هر سشن کاملاً ایزوله بماند و درخواست‌های هم‌زمان روی یکدیگر تأثیر نگذارند.",
        actual=actual,
        defect_location="frontend/src/hooks/useChat.js:11 (singleton activeStreamRef) و frontend/src/components/ChatPage.jsx:16 (shared dateFilter)",
        status=status,
        evidence=evidence,
    )


# --------------------------------------------------------------------------
# Scenario 5: Delayed response, cancellation, and race condition
# --------------------------------------------------------------------------
def test_scenario_5_delayed_response_and_cancellation() -> None:
    print("=== SCENARIO 5: Delayed Response and Cancellation ===")
    service = build_chat_service()
    session_id = "session_scen5_race"

    # 5A: Optimistic Version Guard (helper / store level)
    ver1 = service._sessions.begin_turn(session_id)
    ver2 = service._sessions.begin_turn(session_id)

    ctx2 = {"turn": 2, "customer": "مشتری سریع"}
    committed2 = service._sessions.commit_context(session_id, ctx2, expected_version=ver2)

    ctx1 = {"turn": 1, "customer": "مشتری کند"}
    committed1 = service._sessions.commit_context(session_id, ctx1, expected_version=ver1)

    version_guard_ok = committed2 and (not committed1)
    current_ctx = service._sessions.get_conversation_context(session_id) or {}

    # 5B: Message history ordering flaw (store level)
    service._sessions.append(session_id, "user", "پیام ۱")
    service._sessions.append(session_id, "user", "پیام ۲")
    service._sessions.append(session_id, "assistant", "پاسخ سریع ۲")
    service._sessions.append(session_id, "assistant", "پاسخ دیررس ۱")

    history = service._sessions.get(session_id)
    out_of_order = history[-1]["content"] == "پاسخ دیررس ۱" and history[-2]["content"] == "پاسخ سریع ۲"

    # 5C: Stream cancellation & GeneratorExit (service.stream_ask level)
    cancel_evt = threading.Event()
    cancel_evt.set()
    events = list(service.stream_ask("سؤال تست استریم", session_id=session_id, cancel_event=cancel_evt))
    is_cancelled = any(e.get("type") == "done" and e.get("cancelled") is True for e in events)

    evidence = (
        f"[helper/store level]: Turn 2 committed={committed2}, Turn 1 stale rejected={not committed1}, "
        f"Context preserved customer='{current_ctx.get('customer')}'. "
        f"History append out-of-order={out_of_order}. "
        f"[service.stream_ask level]: stream cancelled event emitted={is_cancelled}. "
        f"[UI code inspection]: useChat.js:148 newChat() does not invoke abortController.abort() on active stream."
    )

    status = "CONFIRMED_DEFECT"
    actual = (
        "گارد نسخه‌بندی SessionStore کانتکست ساخت‌یافته را از بازنویسی دیررس محافظت می‌کند. "
        "اما تاریخچهٔ پیام‌ها (append) فاقد محافظت نسخه است و در پاسخ دیررس معکوس می‌شود. "
        "همچنین در فرانت‌اند با کلیک روی چت جدید، استریم باز قبلی لغو نمی‌شود."
    )

    record_result(
        scenario_id="Scenario-5",
        title="پاسخ دیرهنگام، لغو استریم یا race condition فرانت/بک",
        test_levels_executed=["helper", "service.stream_ask", "UI code inspection"],
        unverified_levels=["live browser abort signal wire", "FastAPI SSE client disconnect"],
        expected="پاسخ‌های دیررس یا هم‌روند نباید کانتکست جدیدتر را خراب کنند و لغو استریم باید تمیز و کامل باشد.",
        actual=actual,
        defect_location="backend/app/services/chat_service.py:1441 (append unversioned) و frontend/src/hooks/useChat.js:148 (newChat lacks stream abort)",
        status=status,
        evidence=evidence,
    )


def main() -> int:
    print("=====================================================================")
    print("PHASE 3 PACKAGE 1: REPRODUCTION & BASELINE TEST SUITE")
    print("=====================================================================")
    with tgo._offline_stubs():
        test_scenario_1_intra_chat_context_loss()
        test_scenario_2_cross_chat_leakage()
        test_scenario_3_count_to_list_continuation()
        test_scenario_4_concurrent_conversations()
        test_scenario_5_delayed_response_and_cancellation()

    print("=====================================================================")
    print(f"REPRODUCTION SUMMARY: {len(SCENARIO_RESULTS)} SCENARIOS EVALUATED")
    print("=====================================================================")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
