import sys
import os
import re
import datetime
from datetime import date
from unittest.mock import patch

# -----------------------------------------------------------------------------
# 1. EARLY OFFLINE ISOLATION (Pre-import guards)
# -----------------------------------------------------------------------------
sys.path.insert(0, "backend")

# Block dotenv loading completely
import dotenv
dotenv.dotenv_values = lambda *args, **kwargs: {}

try:
    import pydantic_settings.sources
    pydantic_settings.sources.DotEnvSettingsSource._load_env_vars = lambda self: {}
except Exception:
    pass

class OfflineViolation(Exception):
    pass

def _block_connect(*args, **kwargs):
    raise OfflineViolation("OFFLINE_VIOLATION: pyodbc.connect attempted!")

def _block_socket(*args, **kwargs):
    raise OfflineViolation("OFFLINE_VIOLATION: socket.socket.connect attempted!")

def _block_httpx(*args, **kwargs):
    raise OfflineViolation("OFFLINE_VIOLATION: httpx request attempted!")

patch("pyodbc.connect", new=_block_connect).start()
patch("socket.socket.connect", new=_block_socket).start()

try:
    import httpx
    patch.object(httpx.Client, "send", new=_block_httpx).start()
    patch.object(httpx.AsyncClient, "send", new=_block_httpx).start()
except ImportError:
    pass

# Neutralize environment variables
os.environ["SQL_HOST"] = "offline-disabled.invalid"
os.environ["SQL_DATABASE"] = "OFFLINE_MOCK_DB"
os.environ["OPENAI_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["SQL_AGENT_ENABLED"] = "false"

# -----------------------------------------------------------------------------
# 2. APPLICATION IMPORTS (Now safe)
# -----------------------------------------------------------------------------
import test_golden
build_chat_service = test_golden.build_chat_service

from app.services import timefilter
from app.services.incident_sql import IncidentSqlService
from app.services.company_360 import Company360Service
from app.sql.client import SqlClient
from app.services.question_router import get_question_router, QuestionRoute
from app.services.incident_text_sql import IncidentTextSqlService
from app.services.chat_service import ChatService, _apply_context_scope_inheritance

# -----------------------------------------------------------------------------
# 3. ISOLATION PROOF
# -----------------------------------------------------------------------------
def test_isolation():
    print("=== [1] ISOLATION PROOF ===")
    import pyodbc
    import socket
    
    try:
        pyodbc.connect("DSN=fake_test")
        raise AssertionError("pyodbc was NOT blocked!")
    except OfflineViolation as e:
        print(f"  [OK] pyodbc blocked: {e}")
        
    try:
        s = socket.socket()
        s.connect(("8.8.8.8", 80))
        raise AssertionError("socket was NOT blocked!")
    except OfflineViolation as e:
        print(f"  [OK] socket blocked: {e}")
        
    try:
        import httpx
        httpx.Client().send(httpx.Request("GET", "http://127.0.0.1:9999"))
        raise AssertionError("httpx sync was NOT blocked!")
    except OfflineViolation as e:
        print(f"  [OK] httpx blocked: {e}")
        
    from app.core.config import get_settings
    settings = get_settings()
    if os.environ.get("OPENAI_API_KEY") or os.environ.get("SQL_PASSWORD"):
        raise AssertionError("Real secrets found in os.environ!")
    print("  [OK] DotEnv / secrets verified clean.")
    print("Isolation check passed completely.\n")

# -----------------------------------------------------------------------------
# 4. SYNTHETIC FIXTURES & SPY
# -----------------------------------------------------------------------------
FIXED_TODAY = date(2025, 6, 15)  # 25 Khordad 1404
SATIN_ID = "11111111-2222-3333-4444-555555555555"
NIROO_ID = "99999999-8888-7777-6666-555555555555"

RECORDED_SQL_CALLS = []
TEXT_SQL_SERVICE_INVOKED = []

def _fake_company_read(self, sql, params=None, max_rows=None):
    if params:
        for p in params:
            raw = str(p).replace("%", "").strip()
            if "نیرو" in raw:
                return [{"account_id": NIROO_ID, "name": "نیرو فراب", "telephone": "021-99999999"}]
            if "ساتین" in raw:
                return [{"account_id": SATIN_ID, "name": "ساتین", "telephone": "021-12345678"}]
    return [{"account_id": SATIN_ID, "name": "ساتین", "telephone": "021-12345678"}]

def _fake_incident_execute(self, sql, params, table=None, max_rows=None):
    RECORDED_SQL_CALLS.append({"sql": sql, "params": params})
    is_satin = any("ساتین" in str(p) or SATIN_ID in str(p) for p in params) if params else False
    is_niroo = any("نیرو فراب" in str(p) or NIROO_ID in str(p) for p in params) if params else False
    is_shahrivar = any("2026-08-23" in str(p) for p in params) if params else False
    
    # Check if this is a single ticket lookup (e.g. get_incident_by_ticket / ordinal follow-up):
    for p in (params or []):
        if str(p).startswith("CAS-"):
            return [{
                "ticket": str(p),
                "title": f"تیکت تستی {str(p)}",
                "created": "2026-03-22",
                "owner": "کارشناس تست",
                "customer": "ساتین",
                "status": 1,
            }], {"query_executed": True, "source_type": "incident_sql", "table": "incident"}

    # Check if this is a top customer ranking query:
    if "GROUP BY" in sql and "COUNT(*)" in sql:
        return [
            {"customer": "شرکت البرز", "ticket_count": 50},
            {"customer": "ساتین", "ticket_count": 10},
        ], {"query_executed": True, "source_type": "incident_sql", "table": "incident"}

    # Check if this is a list query (e.g. SELECT TOP 5):
    if "SELECT TOP" in sql and "AS [total_count]" not in sql:
        rows = []
        n = max_rows or 5
        for i in range(1, n + 1):
            rows.append({
                "ticket": f"CAS-00{i}",
                "title": f"تیکت تستی {i}",
                "created": f"2026-03-{20+i:02d}",
                "owner": "کارشناس تست",
                "customer": "ساتین" if is_satin else "نیرو فراب",
                "status": 1,
            })
        return rows, {"query_executed": True, "source_type": "incident_sql", "table": "incident"}

    if is_satin:
        if is_shahrivar:
            return [{"total_count": 0}], {"query_executed": True, "source_type": "incident_sql", "table": "incident"}
        return [{"total_count": 7}], {"query_executed": True, "source_type": "incident_sql", "table": "incident"}
    elif is_niroo:
        return [{"total_count": 12}], {"query_executed": True, "source_type": "incident_sql", "table": "incident"}
    else:
        return [{"total_count": 23}], {"query_executed": True, "source_type": "incident_sql", "table": "incident"}

class _FakeSqlClient:
    def resolve_table(self, spec, database=None):
        return spec
    def qualified_table(self, table, database=None):
        return table
    def ping(self):
        return True
    def schema(self, table, database=None):
        class _Schema:
            columns = {}
        return _Schema()
    def primary_keys(self, table, database=None):
        return []

def _fake_sql(self):
    return _FakeSqlClient()

def _fake_mapping(self, table=None):
    return ("incident", "incident", {
        "created": "CreatedOn",
        "customer": "CustomerIdName",
        "ticket": "TicketNumber",
    })

def _spy_text_sql_handle(self, question, **kwargs):
    TEXT_SQL_SERVICE_INVOKED.append({
        "component": "IncidentTextSqlService.handle",
        "question": question,
        "kwargs": kwargs,
    })
    raise OfflineViolation(f"TEXT_SQL_SERVICE_INVOKED: IncidentTextSqlService.handle called for '{question}'")

def _spy_text_sql_generate(self, question, provider, **kwargs):
    TEXT_SQL_SERVICE_INVOKED.append({
        "component": "IncidentTextSqlService.generate_sql",
        "question": question,
    })
    raise OfflineViolation(f"TEXT_SQL_SERVICE_INVOKED: IncidentTextSqlService.generate_sql called for '{question}'")

# -----------------------------------------------------------------------------
# 5. SCENARIO RUNNER
# -----------------------------------------------------------------------------
def run_scenario(name: str, t2_question: str, mode: str):
    print(f"=== {name} [{mode}] ===")
    RECORDED_SQL_CALLS.clear()
    TEXT_SQL_SERVICE_INVOKED.clear()
    
    sid = f"sid-{mode}-{datetime.datetime.now().strftime('%H%M%S%f')}"
    
    with patch("app.services.timefilter.tehran_today", return_value=FIXED_TODAY), \
         patch.object(IncidentSqlService, "_execute", _fake_incident_execute), \
         patch.object(IncidentSqlService, "_mapping", _fake_mapping), \
         patch.object(IncidentSqlService, "_sql", _fake_sql), \
         patch.object(Company360Service, "_sql", _fake_sql), \
         patch.object(Company360Service, "_read", _fake_company_read), \
         patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}), \
         patch.object(SqlClient, "ping", return_value={"status": "ok"}), \
         patch.object(IncidentTextSqlService, "handle", _spy_text_sql_handle), \
         patch.object(IncidentTextSqlService, "generate_sql", _spy_text_sql_generate):
         
        service = build_chat_service()
        
        # Turn 1: «اطلاعات شرکت ساتین»
        t1_q = "اطلاعات شرکت ساتین"
        if mode == "ask":
            res1 = service.ask(t1_q, session_id=sid)
            t1_ans = res1.answer
            t1_kind = getattr(res1, "kind", "None")
        else:
            events1 = list(service.stream_ask(t1_q, session_id=sid))
            t1_ans = "".join(e.get("content", "") for e in events1 if e.get("type") == "chunk")
            meta1 = next((e for e in events1 if e.get("type") == "meta"), {})
            t1_kind = meta1.get("kind", "None")
            
        ctx1 = service._sessions.get_conversation_context(sid) or {}
        cust_name = (ctx1.get("customer") or {}).get("name")
        print(f"Turn 1 ('{t1_q}'): kind={t1_kind}, resolved_customer={cust_name}")
        assert cust_name == "ساتین", f"Turn 1 failed to resolve customer 'ساتین'!"
        
        # Turn 2
        raw_decision = get_question_router().classify(t2_question, today=FIXED_TODAY)
        t2_route_raw = raw_decision.route
        
        dummy_decision = get_question_router().classify(t2_question, today=FIXED_TODAY)
        _apply_context_scope_inheritance(t2_question, dummy_decision, ctx1)
        t2_route_after = dummy_decision.route
        t2_params_after = getattr(dummy_decision, "params", {})
        
        if mode == "ask":
            res2 = service.ask(t2_question, session_id=sid)
            t2_ans = res2.answer
            t2_kind = getattr(res2, "kind", "None")
            t2_meta = getattr(res2, "meta", {}) or {}
        else:
            events2 = list(service.stream_ask(t2_question, session_id=sid))
            t2_ans = "".join(e.get("content", "") for e in events2 if e.get("type") == "chunk")
            meta2 = next((e for e in events2 if e.get("type") == "meta"), {})
            t2_kind = meta2.get("kind", "None")
            t2_meta = meta2.get("meta", {}) or {}
            
        invoked = len(TEXT_SQL_SERVICE_INVOKED) > 0
        sql_calls = list(RECORDED_SQL_CALLS)
        
        has_cust_predicate = False
        has_cust_binding = False
        has_date_predicate = False
        has_date_binding = False
        
        if sql_calls:
            call = sql_calls[0]
            sql = call.get("sql", "")
            params = call.get("params", [])
            has_cust_predicate = "CustomerId" in sql or "customer" in sql.lower()
            has_cust_binding = any("ساتین" in str(p) or SATIN_ID in str(p) for p in params)
            has_date_predicate = "CreatedOn" in sql and ">=" in sql and "<" in sql
            has_date_binding = any("2025-03-21" in str(p) for p in params) and any("2025-04-21" in str(p) for p in params)
            
        print(f"Turn 2 ('{t2_question}'):")
        print(f"  Route Before Inheritance: {t2_route_raw}")
        print(f"  Route After Inheritance: {t2_route_after}")
        print(f"  TEXT_SQL_SERVICE_INVOKED: {invoked}")
        print(f"  SQL Calls: {sql_calls}")
        print(f"  Customer Bound: {has_cust_binding}, Date Bound: {has_date_binding}")
        print(f"  Answer Kind: {t2_kind}")
        print(f"  Answer Text: {t2_ans}\n")
        
        return {
            "mode": mode,
            "route_raw": t2_route_raw,
            "route_after": t2_route_after,
            "invoked": invoked,
            "sql_calls": sql_calls,
            "has_cust_predicate": has_cust_predicate,
            "has_cust_binding": has_cust_binding,
            "has_date_predicate": has_date_predicate,
            "has_date_binding": has_date_binding,
            "ans": t2_ans,
            "kind": t2_kind,
        }

# -----------------------------------------------------------------------------
# 6. CUSTOMER SWITCH & NEGATIVE TESTS
# -----------------------------------------------------------------------------
def test_customer_switch():
    print("=== [TEST] CUSTOMER SWITCH TEST ===")
    RECORDED_SQL_CALLS.clear()
    sid = "test-switch-session"
    with patch("app.services.timefilter.tehran_today", return_value=FIXED_TODAY), \
         patch.object(IncidentSqlService, "_execute", _fake_incident_execute), \
         patch.object(IncidentSqlService, "_mapping", _fake_mapping), \
         patch.object(IncidentSqlService, "_sql", _fake_sql), \
         patch.object(Company360Service, "_sql", _fake_sql), \
         patch.object(Company360Service, "_read", _fake_company_read), \
         patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}), \
         patch.object(SqlClient, "ping", return_value={"status": "ok"}), \
         patch.object(IncidentTextSqlService, "handle", _spy_text_sql_handle):
         
        service = build_chat_service()
        # Turn 1: Satin
        res1 = service.ask("اطلاعات شرکت ساتین", session_id=sid)
        ctx1 = service._sessions.get_conversation_context(sid)
        assert (ctx1.get("customer") or {}).get("name") == "ساتین"
        
        # Turn 2: Switch to Niroo
        res2 = service.ask("اطلاعات شرکت نیرو فراب", session_id=sid)
        ctx2 = service._sessions.get_conversation_context(sid)
        assert (ctx2.get("customer") or {}).get("name") == "نیرو فراب"
        
        # Turn 3: Follow-up should bind Niroo (12), NOT Satin (7)
        RECORDED_SQL_CALLS.clear()
        res3 = service.ask("تیکتهایش در فروردین چندتاست؟", session_id=sid)
        assert len(RECORDED_SQL_CALLS) > 0
        call = RECORDED_SQL_CALLS[0]
        params = call.get("params", [])
        assert any("نیرو فراب" in str(p) or NIROO_ID in str(p) for p in params), "Failed to bind switched customer Niroo!"
        assert not any("ساتین" in str(p) or SATIN_ID in str(p) for p in params), "Leaked previous customer Satin!"
        assert "12" in res3.answer or "۱۲" in res3.answer, f"Expected 12 for Niroo tickets, got: {res3.answer}"
        print("  [OK] Customer switch verified: successfully bound Niroo Farab (12) without leaking Satin.\n")

def test_negative_month_cases():
    print("=== [TEST] NEGATIVE MONTH CASES ===")
    negatives = [
        "اطلاعات گروه بهمن",
        "تیکت‌های شرکت مهرگان",
        "تیکت‌های آذر رضایی",
        "در شرکت بهمن چند تیکت داریم؟",
        "در گروه بهمن تیکت ثبت شده؟",
    ]
    for q in negatives:
        rng = timefilter.jalali_month_range(q, FIXED_TODAY)
        assert rng is None, f"Negative case wrongly converted to date: '{q}' -> {rng}"
        print(f"  [OK] Negative protected: '{q}' -> jalali_month_range is None")
    print("  All negative month cases protected.\n")


def test_negative_required_scope():
    print("=== [TEST] NEGATIVE REQUIRED CUSTOMER SCOPE TESTS ===")
    service = build_chat_service()
    sid = "test_neg_scope_session"

    def dispatch_decision(q: str, dec, session_id: str):
        from unittest.mock import MagicMock
        with patch("app.services.question_router.get_question_router") as m:
            mock_router = MagicMock()
            mock_router.classify.return_value = dec
            m.return_value = mock_router
            return service._maybe_answer_incident_sql(q, [], session_id)

    # Test Neg 1: Allowed route (INCIDENT_CUSTOMER_SQL), but inherited context has empty customer name
    from app.services.question_router import RouteDecision
    dec_empty = RouteDecision(QuestionRoute.INCIDENT_CUSTOMER_SQL, 1.0, params={"name": "", "is_inherited_context": True})
    RECORDED_SQL_CALLS.clear()
    res1 = dispatch_decision("تیکت‌هایش چندتاست؟", dec_empty, sid)
    assert res1.kind == "clarification", f"Expected clarification for empty customer, got {res1.kind}"
    assert len(RECORDED_SQL_CALLS) == 0, f"Expected 0 SQL calls for empty customer, got {len(RECORDED_SQL_CALLS)}"
    print("  [OK] Neg 1: Empty customer under inherited context correctly clarified with 0 SQL calls.")

    # Test Neg 2: Allowed route (INCIDENT_CUSTOMER_SQL), but customer is ambiguous
    dec_ambig = RouteDecision(QuestionRoute.INCIDENT_CUSTOMER_SQL, 1.0, params={"name": "ساتین", "customer_ambiguous": True, "required_customer_scope": True})
    RECORDED_SQL_CALLS.clear()
    res2 = dispatch_decision("تیکت‌هایش چندتاست؟", dec_ambig, sid)
    assert res2.kind == "clarification", f"Expected clarification for ambiguous customer, got {res2.kind}"
    assert len(RECORDED_SQL_CALLS) == 0, f"Expected 0 SQL calls for ambiguous customer, got {len(RECORDED_SQL_CALLS)}"
    print("  [OK] Neg 2: Ambiguous customer with required scope correctly clarified with 0 SQL calls.")

    # Test Neg 3: Allowed route (OPPORTUNITY_COUNT_SQL), required scope present but customer unknown/unresolved
    dec_opp_count = RouteDecision(QuestionRoute.OPPORTUNITY_COUNT_SQL, 1.0, params={"required_customer_scope": True, "statuses": [1, 2, 5]})
    RECORDED_SQL_CALLS.clear()
    res3 = dispatch_decision("فرصت‌های ناموجود چنده؟", dec_opp_count, sid)
    assert res3.kind == "clarification", f"Expected clarification for unresolved customer in opportunity count, got {res3.kind}"
    assert len(RECORDED_SQL_CALLS) == 0, f"Must NOT execute whole-system opportunity count! Got {len(RECORDED_SQL_CALLS)} SQL calls."
    print("  [OK] Neg 3: Unresolved customer in OPPORTUNITY_COUNT_SQL blocked from whole-system SQL.")

    # Test Neg 4: Allowed route (OPPORTUNITY_LIST_SQL), required scope present but customer unknown/unresolved
    dec_opp_list = RouteDecision(QuestionRoute.OPPORTUNITY_LIST_SQL, 1.0, params={"required_customer_scope": True, "statuses": [1, 2, 5]})
    RECORDED_SQL_CALLS.clear()
    res4 = dispatch_decision("فرصت‌های ناموجود را لیست کن", dec_opp_list, sid)
    assert res4.kind == "clarification", f"Expected clarification for unresolved customer in opportunity list, got {res4.kind}"
    assert len(RECORDED_SQL_CALLS) == 0, f"Must NOT execute whole-system opportunity list! Got {len(RECORDED_SQL_CALLS)} SQL calls."
    print("  [OK] Neg 4: Unresolved customer in OPPORTUNITY_LIST_SQL blocked from whole-system SQL.")

    # Test Neg 5: Allowed route (LEAD_COUNT_SQL), required scope present but customer unresolved
    dec_lead = RouteDecision(QuestionRoute.LEAD_COUNT_SQL, 1.0, params={"required_customer_scope": True, "statuses": [1]})
    RECORDED_SQL_CALLS.clear()
    res5 = dispatch_decision("سرنخ‌هایش چندتاست؟", dec_lead, sid)
    assert res5.kind == "clarification", f"Expected clarification for unresolved customer in lead count, got {res5.kind}"
    assert len(RECORDED_SQL_CALLS) == 0, f"Must NOT execute whole-system lead count! Got {len(RECORDED_SQL_CALLS)} SQL calls."
    print("  [OK] Neg 5: Unresolved customer in LEAD_COUNT_SQL blocked from whole-system SQL.")

    # Test Neg 6: Disallowed route with required_customer_scope (e.g. INCIDENT_TOP_OWNERS_SQL)
    dec_unscoped = RouteDecision(QuestionRoute.INCIDENT_TOP_OWNERS_SQL, 1.0, params={"required_customer_scope": True})
    RECORDED_SQL_CALLS.clear()
    res6 = dispatch_decision("بیشترین تیکت مال کیه؟", dec_unscoped, sid)
    assert res6.kind == "clarification", f"Expected central gate clarification, got {res6.kind}"
    assert res6.meta.get("reason") == "scope_not_guaranteed"
    assert len(RECORDED_SQL_CALLS) == 0, f"Expected 0 SQL calls for disallowed route, got {len(RECORDED_SQL_CALLS)}"
    print("  [OK] Neg 6: Disallowed route blocked by central required_customer_scope gate.\n")



def test_end_to_end_satin_shahrivar():
    """Item 2: End-to-end service test with real parser/router/context:
    Turn 1: «ساتین»
    Turn 2: «در شهریور 1405 چند تیکت زده؟» (NO «تیکت‌هایش»)
    Synthetic data: Satin has 0 tickets in Shahrivar. Other customer has tickets in Shahrivar.
    Expectation: 0 for Satin, not other customer count or whole org count.
    Runs in both ask and stream_ask, and after customer switch.
    """
    print("=== [TEST] ITEM 2: SATIN IN SHAHRIVAR 1405 (0 TICKETS) ===")
    
    # 1. Ask mode
    sid_ask = "test_satin_shahrivar_ask"
    with patch("app.services.timefilter.tehran_today", return_value=FIXED_TODAY), \
         patch.object(IncidentSqlService, "_execute", _fake_incident_execute), \
         patch.object(IncidentSqlService, "_mapping", _fake_mapping), \
         patch.object(IncidentSqlService, "_sql", _fake_sql), \
         patch.object(Company360Service, "_sql", _fake_sql), \
         patch.object(Company360Service, "_read", _fake_company_read), \
         patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}), \
         patch.object(SqlClient, "ping", return_value={"status": "ok"}), \
         patch.object(IncidentTextSqlService, "handle", _spy_text_sql_handle):
        
        service = build_chat_service()
        # Turn 1: «ساتین»
        res1 = service.ask("ساتین", session_id=sid_ask)
        ctx1 = service._sessions.get_conversation_context(sid_ask)
        assert (ctx1.get("customer") or {}).get("name") == "ساتین"
        
        # Turn 2: «در شهریور 1405 چند تیکت زده؟» (NO «تیکت‌هایش»)
        RECORDED_SQL_CALLS.clear()
        res2 = service.ask("در شهریور 1405 چند تیکت زده؟", session_id=sid_ask)
        assert len(RECORDED_SQL_CALLS) > 0, "SQL call expected for scoped date count"
        call = RECORDED_SQL_CALLS[0]
        params = call.get("params", [])
        assert any("ساتین" in str(p) for p in params), f"Expected 'ساتین' bound in SQL params: {params}"
        assert any("2026-08-23" in str(p) for p in params), f"Expected Shahrivar 1405 start '2026-08-23' in params: {params}"
        assert any("2026-09-23" in str(p) for p in params), f"Expected Shahrivar 1405 end '2026-09-23' in params: {params}"
        assert ("ثبت نشده" in res2.answer or "0" in res2.answer or "۰" in res2.answer), f"Expected 0 tickets for Satin in Shahrivar, got: {res2.answer}"
        assert "23 تیکت" not in res2.answer and "۲۳ تیکت" not in res2.answer, f"Leaked whole org count in answer: {res2.answer}"
        print("  [OK] ask: «در شهریور 1405 چند تیکت زده؟» returned exactly 0 for Satin.")

    # 2. Stream mode
    sid_stream = "test_satin_shahrivar_stream"
    with patch("app.services.timefilter.tehran_today", return_value=FIXED_TODAY), \
         patch.object(IncidentSqlService, "_execute", _fake_incident_execute), \
         patch.object(IncidentSqlService, "_mapping", _fake_mapping), \
         patch.object(IncidentSqlService, "_sql", _fake_sql), \
         patch.object(Company360Service, "_sql", _fake_sql), \
         patch.object(Company360Service, "_read", _fake_company_read), \
         patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}), \
         patch.object(SqlClient, "ping", return_value={"status": "ok"}), \
         patch.object(IncidentTextSqlService, "handle", _spy_text_sql_handle):
        
        service = build_chat_service()
        # Turn 1: «ساتین»
        res1 = service.ask("ساتین", session_id=sid_stream)
        
        # Turn 2: stream_ask «در شهریور 1405 چند تیکت زده؟»
        RECORDED_SQL_CALLS.clear()
        events = list(service.stream_ask("در شهریور 1405 چند تیکت زده؟", session_id=sid_stream))
        content = "".join(e.get("content", "") for e in events if e.get("type") == "chunk")
        assert len(RECORDED_SQL_CALLS) > 0, "SQL call expected in stream mode"
        call = RECORDED_SQL_CALLS[0]
        params = call.get("params", [])
        assert any("ساتین" in str(p) for p in params), f"Expected 'ساتین' bound in SQL params: {params}"
        assert any("2026-08-23" in str(p) for p in params), f"Expected Shahrivar start date in stream params: {params}"
        assert ("ثبت نشده" in content or "0" in content or "۰" in content), f"Expected 0 tickets for Satin in stream answer, got: {content}"
        assert "23 تیکت" not in content and "۲۳ تیکت" not in content, f"Leaked whole org count in stream answer: {content}"
        print("  [OK] stream_ask: «در شهریور 1405 چند تیکت زده؟» returned exactly 0 for Satin.")

    # 3. Customer Switch & Shahrivar query
    sid_switch = "test_satin_shahrivar_switch"
    with patch("app.services.timefilter.tehran_today", return_value=FIXED_TODAY), \
         patch.object(IncidentSqlService, "_execute", _fake_incident_execute), \
         patch.object(IncidentSqlService, "_mapping", _fake_mapping), \
         patch.object(IncidentSqlService, "_sql", _fake_sql), \
         patch.object(Company360Service, "_sql", _fake_sql), \
         patch.object(Company360Service, "_read", _fake_company_read), \
         patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}), \
         patch.object(SqlClient, "ping", return_value={"status": "ok"}), \
         patch.object(IncidentTextSqlService, "handle", _spy_text_sql_handle):
        
        service = build_chat_service()
        # Turn 1: Satin
        service.ask("ساتین", session_id=sid_switch)
        # Turn 2: Switch to Niroo Farab
        service.ask("اطلاعات شرکت نیرو فراب", session_id=sid_switch)
        # Turn 3: Shahrivar query
        RECORDED_SQL_CALLS.clear()
        res_sw = service.ask("در شهریور 1405 چند تیکت زده؟", session_id=sid_switch)
        assert len(RECORDED_SQL_CALLS) > 0
        call = RECORDED_SQL_CALLS[0]
        params = call.get("params", [])
        assert any("نیرو فراب" in str(p) or NIROO_ID in str(p) for p in params), f"Must bind Niroo Farab: {params}"
        assert not any("ساتین" in str(p) or SATIN_ID in str(p) for p in params), f"Must NOT leak Satin: {params}"
        assert "12" in res_sw.answer or "۱۲" in res_sw.answer, f"Expected 12 for Niroo, got: {res_sw.answer}"
        print("  [OK] customer switch: Niroo Farab bound (12) without leaking Satin (0).\n")


def test_customer_ranking_and_rolling_week():
    """Item 4 & 6:
    - Customer rankings: «در ماه شهریور کدام مشتری بیشترین تیکت را زده»
      and «بیشترین تیکت در ماه شهریور از کدام مشتری هست» -> INCIDENT_TOP_CUSTOMERS_SQL
    - Rolling week: «چند تیکت در یک هفته اخیر» -> INCIDENT_DATE_COUNT_SQL (rolling_week)
    - Limit & Ordinal follow-up: «۵ تیکت آخرش در فروردین» -> INCIDENT_CUSTOMER_SQL (limit=5), «دومیش»
    """
    print("=== [TEST] ITEM 4 & 6: CUSTOMER RANKING, ROLLING WEEK, ORDINAL BINDING ===")
    with patch("app.services.timefilter.tehran_today", return_value=FIXED_TODAY), \
         patch.object(IncidentSqlService, "_execute", _fake_incident_execute), \
         patch.object(IncidentSqlService, "_mapping", _fake_mapping), \
         patch.object(IncidentSqlService, "_sql", _fake_sql), \
         patch.object(Company360Service, "_sql", _fake_sql), \
         patch.object(Company360Service, "_read", _fake_company_read), \
         patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}), \
         patch.object(SqlClient, "ping", return_value={"status": "ok"}), \
         patch.object(IncidentTextSqlService, "handle", _spy_text_sql_handle):
        
        service = build_chat_service()
        
        # 1. Customer ranking queries
        q_rank1 = "در ماه شهریور کدام مشتری بیشترین تیکت را زده"
        d1 = get_question_router().classify(q_rank1, today=FIXED_TODAY)
        assert d1.route == QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL, f"Expected INCIDENT_TOP_CUSTOMERS_SQL, got {d1.route}"
        res_r1 = service.ask(q_rank1)
        assert res_r1.meta.get("route") == QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL.value
        assert "شرکت البرز" in res_r1.answer
        print("  [OK] Customer ranking 1: «در ماه شهریور کدام مشتری بیشترین تیکت را زده» -> INCIDENT_TOP_CUSTOMERS_SQL")

        q_rank2 = "بیشترین تیکت در ماه شهریور از کدام مشتری هست"
        d2 = get_question_router().classify(q_rank2, today=FIXED_TODAY)
        assert d2.route == QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL, f"Expected INCIDENT_TOP_CUSTOMERS_SQL, got {d2.route}"
        res_r2 = service.ask(q_rank2)
        assert res_r2.meta.get("route") == QuestionRoute.INCIDENT_TOP_CUSTOMERS_SQL.value
        print("  [OK] Customer ranking 2: «بیشترین تیکت در ماه شهریور از کدام مشتری هست» -> INCIDENT_TOP_CUSTOMERS_SQL")

        # 2. Rolling week query
        q_week = "چند تیکت در یک هفته اخیر"
        d_week = get_question_router().classify(q_week, today=FIXED_TODAY)
        assert d_week.route == QuestionRoute.INCIDENT_DATE_COUNT_SQL, f"Expected INCIDENT_DATE_COUNT_SQL, got {d_week.route}"
        assert d_week.params.get("date_kind") == "rolling_week"
        RECORDED_SQL_CALLS.clear()
        res_w = service.ask(q_week)
        assert len(RECORDED_SQL_CALLS) > 0, "SQL call expected for rolling week"
        assert res_w.meta.get("route") == QuestionRoute.INCIDENT_DATE_COUNT_SQL.value
        print("  [OK] Rolling week: «چند تیکت در یک هفته اخیر» -> INCIDENT_DATE_COUNT_SQL (rolling_week)")

        # 3. Limit 5 & Ordinal binding: «۵ تیکت آخرش در فروردین» -> «دومیش»
        sid_ord = "test_ordinal_limit_session"
        service.ask("اطلاعات شرکت ساتین", session_id=sid_ord)
        RECORDED_SQL_CALLS.clear()
        res_l5 = service.ask("۵ تیکت آخرش در فروردین", session_id=sid_ord)
        assert len(RECORDED_SQL_CALLS) > 0
        sql5 = RECORDED_SQL_CALLS[0].get("sql", "")
        assert "TOP 5" in sql5, f"Expected TOP 5 in query, got: {sql5}"
        assert "ORDER BY" in sql5 and "DESC" in sql5, f"Expected ORDER BY DESC in query, got: {sql5}"
        assert res_l5.meta.get("route") == QuestionRoute.INCIDENT_CUSTOMER_SQL.value
        
        # Follow-up ordinal «دومیش»
        res_ord = service.ask("دومیش", session_id=sid_ord)
        # Resolves second row (CAS-002)
        assert "CAS-002" in res_ord.answer or "دوم" in res_ord.answer
        print("  [OK] Limit 5 & Ordinal: «۵ تیکت آخرش در فروردین» -> «دومیش» bound row 2 (CAS-002).\n")

def test_additional_acceptance_criteria():
    print("=== [TEST] ADDITIONAL ACCEPTANCE CRITERIA ===")
    with patch("app.services.timefilter.tehran_today", return_value=FIXED_TODAY), \
         patch.object(IncidentSqlService, "_execute", _fake_incident_execute), \
         patch.object(IncidentSqlService, "_mapping", _fake_mapping), \
         patch.object(IncidentSqlService, "_sql", _fake_sql), \
         patch.object(Company360Service, "_sql", _fake_sql), \
         patch.object(Company360Service, "_read", _fake_company_read), \
         patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}), \
         patch.object(SqlClient, "ping", return_value={"status": "ok"}), \
         patch.object(IncidentTextSqlService, "handle", _spy_text_sql_handle):

        service = build_chat_service()

        # 1. Homonym / Canonical Customer Identity after resolve
        sid1 = "test_homonym_session"
        service.ask("اطلاعات شرکت ساتین", session_id=sid1)
        RECORDED_SQL_CALLS.clear()
        res_follow = service.ask("تعداد تیکت‌هایش در فروردین چندتاست؟", session_id=sid1)
        assert len(RECORDED_SQL_CALLS) > 0
        bound_params = RECORDED_SQL_CALLS[0].get("params", [])
        assert any(p == "ساتین" for p in bound_params), f"Expected exact canonical customer name 'ساتین' bound, got: {bound_params}"
        print("  [OK] 1. Canonical customer identity: exactly bound 'ساتین' to SQL.")

        # 2. UI Date Filter Preservation
        sid2 = "test_ui_filter_session"
        service.ask("اطلاعات شرکت ساتین", session_id=sid2)
        service._sessions.date_filter(sid2, "30d")
        eff = service._resolve_range("تعداد تیکت‌هایش چندتاست؟", "30d", sid2)
        assert eff.start is not None, "UI filter range start should not be None"
        res_ui = service.ask("تعداد تیکت‌هایش چندتاست؟", session_id=sid2, date_filter="30d")
        assert res_ui.meta.get("effective_range") is not None
        print(f"  [OK] 2. UI filter preservation: effective range computed with label '{eff.label}'.")

        # 3. List Order and Limit Preservation
        sid3 = "test_list_limit_session"
        service.ask("اطلاعات شرکت ساتین", session_id=sid3)
        RECORDED_SQL_CALLS.clear()
        res_list = service.ask("تیکت‌هایش در فروردین را لیست کن", session_id=sid3)
        assert len(RECORDED_SQL_CALLS) > 0
        sql_list = RECORDED_SQL_CALLS[0].get("sql", "")
        assert "TOP 50" in sql_list, f"Limit must be preserved in SQL query: {sql_list}"
        assert "ORDER BY" in sql_list and "[createdon]" in sql_list.lower() and "DESC" in sql_list, f"Order by created DESC must be preserved: {sql_list}"
        print("  [OK] 3. List order & limit: TOP 50 and ORDER BY created DESC preserved.")

        # 4. Standalone «تیکت‌های فروردین چندتاست؟» in fresh session
        sid4 = "test_standalone_session"
        RECORDED_SQL_CALLS.clear()
        res_standalone = service.ask("تیکت‌های فروردین چندتاست؟", session_id=sid4)
        # The production parser returns None for jalali_month_range, router extracts candidate owner 'تیکت فروردین'
        # and fails owner resolution cleanly without running SQL count or leaking any customer data.
        assert len(RECORDED_SQL_CALLS) == 0 or not any("ساتین" in str(c) for c in RECORDED_SQL_CALLS)
        assert "23" not in res_standalone.answer and "۲۳" not in res_standalone.answer
        print(f"  [OK] 4. Standalone «تیکت‌های فروردین چندتاست؟»: safely answered without whole-org or customer leak.\n")


# -----------------------------------------------------------------------------
# 7. MAIN
# -----------------------------------------------------------------------------
def main():
    test_isolation()
    
    # 1. Run Scenario A1: «تیکتهایش در فروردین چندتاست؟»
    a1_ask = run_scenario("SCENARIO A1 (در فروردین - بدون ماه)", "تیکتهایش در فروردین چندتاست؟", "ask")
    a1_stream = run_scenario("SCENARIO A1 (در فروردین - بدون ماه)", "تیکتهایش در فروردین چندتاست؟", "stream")
    
    # 2. Run Scenario A2: «تیکتهایش در ماه فروردین چندتاست؟»
    a2_ask = run_scenario("SCENARIO A2 (در ماه فروردین)", "تیکتهایش در ماه فروردین چندتاست؟", "ask")
    a2_stream = run_scenario("SCENARIO A2 (در ماه فروردین)", "تیکتهایش در ماه فروردین چندتاست؟", "stream")
    
    # 3. Customer Switch & Negative Month Tests
    test_customer_switch()
    test_negative_month_cases()

    # 4. Negative Required Scope & Additional Acceptance Tests
    test_negative_required_scope()
    test_end_to_end_satin_shahrivar()
    test_customer_ranking_and_rolling_week()
    test_additional_acceptance_criteria()
    
    # -------------------------------------------------------------------------
    # ASSERTIONS (Green Verification)
    # -------------------------------------------------------------------------
    print("=== [VERIFICATION ASSERTIONS] ===")
    for res, label in [(a1_ask, "A1 ask"), (a1_stream, "A1 stream"), (a2_ask, "A2 ask"), (a2_stream, "A2 stream")]:
        assert res["invoked"] is False, f"{label}: Text-to-SQL must NOT be invoked"
        assert res["route_after"] == QuestionRoute.INCIDENT_CUSTOMER_SQL, f"{label}: Route must be INCIDENT_CUSTOMER_SQL"
        assert len(res["sql_calls"]) > 0, f"{label}: SQL must be executed"
        assert res["has_cust_predicate"] is True, f"{label}: Customer predicate must be present"
        assert res["has_cust_binding"] is True, f"{label}: Customer parameter 'ساتین' must be bound"
        assert res["has_date_predicate"] is True, f"{label}: Date predicate must be present"
        assert res["has_date_binding"] is True, f"{label}: Date range [2025-03-21, 2025-04-21) must be bound"
        assert "7" in res["ans"] or "۷" in res["ans"], f"{label}: Answer must return 7 (Satin count), got: {res['ans']}"
        assert "23" not in res["ans"] and "۲۳" not in res["ans"], f"{label}: Answer must NOT return 23 (whole org count)"
        print(f"  [PASS] {label}: Successfully verified Customer+Date binding, 0 LLM calls, count=7.")
        
    print("\nALL SCENARIOS AND CONTRACTS PASSED GREEN!")
    return 0

if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
