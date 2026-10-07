"""Offline acceptance and reproduction suite for Phase 3 Step 2.
Shared offline runner comparing baseline (3fcf097) and WIP (d730c8b):
- Pure public behavioral entrypoints (ask / stream_ask).
- Completely isolated per-case execution (no single-case crash stops the suite).
- Distinction of API_INCOMPATIBILITY/SETUP_ERROR from behavioral FAIL.
- Strict separation of customer resolution SQL queries vs ticket/entity data SQL queries.
- Strict offline isolation guard installed prior to service imports.
"""

import sys
import os
import re
import datetime
from datetime import date
from unittest.mock import patch, MagicMock

sys.path.insert(0, "backend")

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# =============================================================================
# 1. EARLY OFFLINE ISOLATION (Installed before any app services import)
# =============================================================================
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

os.environ["SQL_HOST"] = "offline-disabled.invalid"
os.environ["SQL_DATABASE"] = "OFFLINE_MOCK_DB"
os.environ["OPENAI_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["SQL_AGENT_ENABLED"] = "false"

# =============================================================================
# 2. IMPORTS
# =============================================================================
import test_golden
build_chat_service = test_golden.build_chat_service

from app.services import timefilter
from app.services.incident_sql import IncidentSqlService, mask_secrets, mask_row
from app.services.company_360 import Company360Service
from app.sql.client import SqlClient
from app.services.question_router import get_question_router, QuestionRoute
from app.services.incident_text_sql import IncidentTextSqlService

FIXED_TODAY = date(2025, 6, 15)

# =============================================================================
# 3. CALL SPYING WITH RESOLVE VS DATA QUERY SEPARATION
# =============================================================================
RESOLVE_SQL_CALLS = []
DATA_SQL_CALLS = []
RECORDED_SQL_CALLS = []
RECORDED_SQL_AGENT_CALLS = []

def clear_recorded_calls():
    RESOLVE_SQL_CALLS.clear()
    DATA_SQL_CALLS.clear()
    RECORDED_SQL_CALLS.clear()
    RECORDED_SQL_AGENT_CALLS.clear()

def _spy_sql_agent(self, question, *args, **kwargs):
    RECORDED_SQL_AGENT_CALLS.append(question)
    raise OfflineViolation(f"SQL_AGENT_INVOKED: Unexpected SQL Agent invocation for '{question}'")

def _fake_sql(self):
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
    return _FakeSqlClient()

def _fake_mapping(self, table=None):
    if table == "lead":
        return ("lead", "lead", {"company": "CompanyName", "lead_id": "LeadId", "status": "StatusCode"})
    if table == "opportunity":
        return ("opportunity", "opportunity", {
            "customer": "CustomerIdName",
            "opportunity_id": "OpportunityId",
            "name": "Name",
            "status": "StatusCode",
            "created": "CreatedOn",
            "estimated_value": "EstimatedValue",
            "owner": "OwnerIdName",
        })
    return ("incident", "incident", {
        "created": "CreatedOn",
        "customer": "CustomerIdName",
        "customer_id": "CustomerId",
        "customer_type": "CustomerIdType",
        "ticket": "TicketNumber",
        "title": "Title",
        "status": "StatusCode",
        "owner": "OwnerIdName",
    })

SATIN_ID = "11111111-2222-3333-4444-555555555555"
NIROO_ID = "99999999-8888-7777-6666-555555555555"

def _fake_incident_execute(self, sql, params, table=None, max_rows=None):
    call_entry = {"sql": sql, "params": params, "table": table, "source": "IncidentSql._execute"}
    DATA_SQL_CALLS.append(call_entry)
    RECORDED_SQL_CALLS.append(call_entry)

    is_satin = any("ساتین" in str(p) or SATIN_ID in str(p) for p in params) if params else False
    is_niroo = any("نیرو فراب" in str(p) or NIROO_ID in str(p) for p in params) if params else False

    # Check for CAS- ticket lookup (ordinal follow-up)
    for p in (params or []):
        if str(p).startswith("CAS-"):
            return [{
                "ticket": str(p),
                "title": f"تیکت تستی {str(p)}",
                "created": "2025-04-12",
                "owner": "کارشناس تست",
                "customer": "ساتین",
                "status": 1,
            }], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}

    # If opportunity query
    if "opportunity" in str(table).lower() or "opportunity" in sql.lower():
        opp_rows = []
        for i in range(1, (max_rows or 5) + 1):
            opp_rows.append({
                "opportunity_id": f"OPP-00{i}",
                "name": f"فرصت تستی {i}",
                "customer_id": "ساتین" if is_satin else "مشتری دیگر",
                "status_code": 1,
                "estimated_value": 1000000,
                "created_on": "2025-04-10",
                "owner": "کارشناس فروش",
            })
        return opp_rows, {"query_executed": True, "source_type": "opportunity_sql", "table": "opportunity", "generated_sql": sql}

    # If list query
    if "SELECT TOP" in sql and "AS [total_count]" not in sql:
        rows = []
        n = max_rows or 5
        for i in range(1, n + 1):
            rows.append({
                "ticket": f"CAS-00{i}",
                "title": f"تیکت تستی {i}",
                "created": f"2025-04-{10+i:02d}",
                "owner": "کارشناس تست",
                "customer": "ساتین" if is_satin else "نیرو فراب",
                "status": 1,
            })
        return rows, {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}

    # Count query
    if "AS [total_count]" in sql or "COUNT(*)" in sql:
        if is_niroo:
            return [{"total_count": 12}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        elif is_satin:
            return [{"total_count": 7}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        return [{"total_count": 23}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}

    # Default ranking / aggregation
    return [
        {"customer_id": "AAA-111", "customer_name": "شرکت البرز 1", "customer_type": 1, "total_count": 15},
        {"customer_id": "BBB-222", "customer_name": "شرکت البرز 2", "customer_type": 1, "total_count": 10},
    ], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}

def _fake_company_read(self, sql, params=None, max_rows=None):
    call_entry = {"sql": sql, "params": params, "source": "Company360._read"}
    RESOLVE_SQL_CALLS.append(call_entry)
    RECORDED_SQL_CALLS.append(call_entry)

    if params:
        for p in params:
            raw = str(p).replace("%", "").strip()
            if "البرز" in raw:
                return [
                    {"account_id": "AAA-111", "name": "شرکت البرز", "telephone": "021-11111111"},
                    {"account_id": "BBB-222", "name": "شرکت البرز", "telephone": "021-22222222"},
                ]
            if "نیرو" in raw or NIROO_ID in raw:
                return [{"account_id": NIROO_ID, "name": "نیرو فراب", "telephone": "021-99999999"}]
            if "ساتین" in raw or SATIN_ID in raw:
                return [{"account_id": SATIN_ID, "name": "ساتین", "telephone": "021-12345678"}]
    return [{"account_id": SATIN_ID, "name": "ساتین", "telephone": "021-12345678"}]

# =============================================================================
# 4. STRUCTURED TEST RECORDER
# =============================================================================
TEST_RESULTS = []

def record_test(test_id, name, status, input_query, context, expectation, actual, failed_assertion="None", details=""):
    TEST_RESULTS.append({
        "id": test_id,
        "name": name,
        "status": status,  # "PASS", "FAIL", or "ERROR"
        "input": input_query,
        "context": context,
        "expectation": expectation,
        "actual": actual,
        "failed_assertion": failed_assertion,
        "details": details,
    })

# =============================================================================
# 5. INDEPENDENT ACCEPTANCE CASE IMPLEMENTATIONS
# =============================================================================

def case_1_homonym_customers(service):
    """Case 1: دو مشتری همنام با شناسه متفاوت - تفکیک شمارش، فهرست و رتبه‌بندی."""
    clear_recorded_calls()
    # 1. Company360 clarification for homonym account names
    res1 = service.ask("اطلاعات شرکت البرز", session_id="case1_c360")
    c360_is_ambig = (res1.kind == "clarification") and ("البرز" in res1.answer)

    # 2. Count for homonym account name via public ask: MUST clarify with ZERO data queries
    clear_recorded_calls()
    res1_count = service.ask("تعداد تیکت‌های شرکت البرز چندتاست؟", session_id="fresh_alborz_count")
    count_clarified = (res1_count.kind == "clarification")
    zero_data_sql = len(DATA_SQL_CALLS) == 0

    # 3. Ranking separation: ranking query must group by customer ID, not just ambiguous name
    clear_recorded_calls()
    res1_top = service.ask("کدام مشتری‌ها بیشترین تیکت را دارند؟", session_id="case1_rank")
    rank_calls = list(DATA_SQL_CALLS)
    rank_sql = rank_calls[-1]["sql"] if rank_calls else ""
    top_grouped_by_id = "GROUP BY [CustomerId]" in rank_sql or ("[CustomerId]" in rank_sql and "GROUP BY" in rank_sql)

    # 4. Stream parity on homonym count clarification
    clear_recorded_calls()
    events1 = list(service.stream_ask("تعداد تیکت‌های شرکت البرز چندتاست؟", session_id="stream_alborz_count"))
    stream_meta = next((e for e in events1 if e.get("type") == "meta"), {})
    stream_clarified = (stream_meta.get("kind") == "clarification")
    stream_zero_data_sql = len(DATA_SQL_CALLS) == 0

    failed_assertions = []
    if not c360_is_ambig:
        failed_assertions.append("Company360 did not clarify ambiguous homonym accounts")
    if not count_clarified:
        failed_assertions.append(f"Ticket count did not clarify ambiguous name (kind={res1_count.kind})")
    if not zero_data_sql:
        failed_assertions.append(f"Ticket count executed {len(DATA_SQL_CALLS)} data SQL calls on ambiguous customer")
    if not top_grouped_by_id:
        failed_assertions.append("Top customers query does not group by [CustomerId]")
    if not stream_clarified or not stream_zero_data_sql:
        failed_assertions.append(f"Stream count did not clarify or executed data SQL (stream_kind={stream_meta.get('kind')})")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-01",
        name="دو مشتری همنام با شناسه متفاوت - تفکیک شمارش، فهرست و رتبه‌بندی",
        status="PASS" if passed else "FAIL",
        input_query="1) اطلاعات شرکت البرز | 2) تعداد تیکت‌های شرکت البرز چندتاست؟ | 3) کدام مشتری‌ها بیشترین تیکت را دارند؟",
        context="fresh_sessions (case1_c360, fresh_alborz_count, case1_rank)",
        expectation="شفاف‌سازی همنام‌ها؛ ۰ کوئری داده تیکت؛ تفکیک CustomerId در رتبه‌بندی؛ برابری ask و stream",
        actual=(
            f"c360_ambig={c360_is_ambig}, count_kind={res1_count.kind}, "
            f"data_sql_calls={len(DATA_SQL_CALLS)}, resolve_sql_calls={len(RESOLVE_SQL_CALLS)}, "
            f"top_by_id={top_grouped_by_id}, stream_clarified={stream_clarified}"
        ),
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"resolve_sql={len(RESOLVE_SQL_CALLS)}, data_sql={len(DATA_SQL_CALLS)}",
    )


def case_2_open_status_opportunity(service):
    """Case 2: «فقط بازها» پس از فرصت‌ها با حفظ دامنه و وضعیت Mapping [1, 2]."""
    clear_recorded_calls()
    sid_opp = "test_opp_session"
    service.ask("فرصت‌های شرکت ساتین را نمایش بده", session_id=sid_opp)

    clear_recorded_calls()
    res_opp_open = service.ask("فقط بازها", session_id=sid_opp)

    opp_calls = list(DATA_SQL_CALLS)
    opp_sql = opp_calls[0]["sql"] if opp_calls else ""
    opp_params = opp_calls[0]["params"] if opp_calls else []

    # Mapping status codes for Open Opportunity are [1, 2] (Dynamics 365 Open: 1=In Progress, 2=On Hold)
    has_status_filter = "[StatusCode] IN (?, ?)" in opp_sql
    has_status_params = (1 in opp_params and 2 in opp_params and 5 not in opp_params)
    is_opp_list = (res_opp_open.kind == "incident_sql") and (res_opp_open.meta.get("route") == "OPPORTUNITY_LIST_SQL")

    failed_assertions = []
    if not is_opp_list:
        failed_assertions.append(f"Turn 2 did not route to OPPORTUNITY_LIST_SQL (kind={res_opp_open.kind}, route={res_opp_open.meta.get('route')})")
    if not has_status_filter:
        failed_assertions.append("SQL query does not contain open status filter [StatusCode] IN (?, ?)")
    if not has_status_params:
        failed_assertions.append(f"SQL parameters do not match open status [1, 2] (params={opp_params})")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-02",
        name="«فقط بازها» پس از فرصت‌ها با حفظ دامنه و وضعیت Mapping [1, 2]",
        status="PASS" if passed else "FAIL",
        input_query="Turn 1: فرصت‌های شرکت ساتین را نمایش بده | Turn 2: فقط بازها",
        context=f"session_id='{sid_opp}', prior_domain='opportunity'",
        expectation="حفظ دامنه opportunity و اعمال وضعیت‌های باز مطابق Mapping [1, 2] بدون hardcode",
        actual=f"kind={res_opp_open.kind}, route={res_opp_open.meta.get('route')}, status_filter={has_status_filter}, params={opp_params}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"data_sql={len(DATA_SQL_CALLS)}, resolve_sql={len(RESOLVE_SQL_CALLS)}",
    )


def case_3_count_to_list_continuation(service):
    """Case 3: «لیست کن» پس از شمارش تیکت‌ها با حفظ مشتری، تاریخ و فیلتر UI."""
    clear_recorded_calls()
    sid_count_list = "test_count_to_list"
    res_c1 = service.ask("تعداد تیکت‌های شرکت ساتین در فروردین چندتاست؟", session_id=sid_count_list)
    ctx_c1 = service._sessions.get_conversation_context(sid_count_list) or {}
    last_count = ctx_c1.get("last_count")

    clear_recorded_calls()
    res_c2 = service.ask("لیست کن", session_id=sid_count_list)
    calls_c2 = list(DATA_SQL_CALLS)

    c2_preserved_customer = bool(last_count and last_count.get("customer") == "ساتین")
    c2_preserved_date = len(calls_c2) > 0 and any("2025-03-21" in str(c.get("params")) for c in calls_c2)
    c2_is_list = (res_c2.kind == "incident_sql") and ("LIST" in str(res_c2.meta.get("route", "")))

    failed_assertions = []
    if not c2_preserved_customer:
        failed_assertions.append("Customer 'ساتین' not preserved in last_count context")
    if not c2_preserved_date:
        failed_assertions.append("Date range (2025-03-21) not preserved in list SQL params")
    if not c2_is_list:
        failed_assertions.append(f"Turn 2 did not route to list query (kind={res_c2.kind}, route={res_c2.meta.get('route')})")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-03",
        name="«لیست کن» پس از شمارش تیکت‌ها با حفظ مشتری، تاریخ و فیلتر UI",
        status="PASS" if passed else "FAIL",
        input_query="Turn 1: تعداد تیکت‌های شرکت ساتین در فروردین چندتاست؟ | Turn 2: لیست کن",
        context=f"session_id='{sid_count_list}', last_count={last_count}",
        expectation="تبدیل شمارش به فهرست با حفظ مشتری 'ساتین' و بازه زمانی فروردین",
        actual=f"cust_preserved={c2_preserved_customer}, date_preserved={c2_preserved_date}, kind={res_c2.kind}, route={res_c2.meta.get('route')}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"data_sql={len(DATA_SQL_CALLS)}, resolve_sql={len(RESOLVE_SQL_CALLS)}",
    )


def case_4_empty_session_list(service):
    """Case 4: «لیست کن» در session خالی بدون فراخوانی retrieval یا SQL Agent."""
    clear_recorded_calls()
    sid_empty = "test_empty_session_list"
    with patch.object(service, "_maybe_answer_sql_agent", _spy_sql_agent):
        RECORDED_SQL_AGENT_CALLS.clear()
        try:
            res_empty = service.ask("لیست کن", session_id=sid_empty)
            sql_agent_invoked = False
            empty_ans = res_empty.answer
            empty_kind = res_empty.kind
        except OfflineViolation:
            sql_agent_invoked = True
            empty_ans = "CRASH: SQL Agent invoked!"
            empty_kind = "exception"

    c4_clarified = (not sql_agent_invoked) and (empty_kind == "clarification") and (len(RECORDED_SQL_AGENT_CALLS) == 0)
    zero_data_sql = len(DATA_SQL_CALLS) == 0

    failed_assertions = []
    if sql_agent_invoked:
        failed_assertions.append("SQL Agent was unexpectedly invoked on bare 'لیست کن'")
    if empty_kind != "clarification":
        failed_assertions.append(f"Response kind is not clarification (kind={empty_kind})")
    if not zero_data_sql:
        failed_assertions.append(f"Data SQL queries executed in empty session: {len(DATA_SQL_CALLS)}")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-04",
        name="«لیست کن» در session خالی بدون فراخوانی retrieval یا SQL Agent",
        status="PASS" if passed else "FAIL",
        input_query="لیست کن",
        context=f"session_id='{sid_empty}' (fresh empty session)",
        expectation="شفاف‌سازی فوری (clarification) با ۰ فراخوانی retrieval و ۰ فراخوانی SQL Agent",
        actual=f"sql_agent_invoked={sql_agent_invoked}, kind={empty_kind}, data_sql_calls={len(DATA_SQL_CALLS)}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"sql_agent_calls={len(RECORDED_SQL_AGENT_CALLS)}, data_sql={len(DATA_SQL_CALLS)}",
    )


def case_5_ordinal_reference_binding(service):
    """Case 5: حفظ ارجاع «دومیش» به همان نتایج مرتب‌شده قبلی (پایداری با کلید یکتا)."""
    clear_recorded_calls()
    sid_ord = "test_ordinal_ref_session"
    service.ask("اطلاعات شرکت ساتین", session_id=sid_ord)
    res_list5 = service.ask("۵ تیکت آخرش در فروردین", session_id=sid_ord)

    clear_recorded_calls()
    res_second = service.ask("دومیش", session_id=sid_ord)

    ord_bound_cas = "CAS-002" in (res_second.answer or "")
    is_incident_res = (res_second.kind == "incident_sql")

    failed_assertions = []
    if not ord_bound_cas:
        failed_assertions.append(f"Answer did not bind CAS-002 (answer: {res_second.answer[:100]})")
    if not is_incident_res:
        failed_assertions.append(f"Response kind is not incident_sql (kind={res_second.kind})")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-05",
        name="حفظ ارجاع «دومیش» به همان نتایج مرتب‌شده قبلی (پایداری با کلید یکتا)",
        status="PASS" if passed else "FAIL",
        input_query="Turn 1: اطلاعات شرکت ساتین | Turn 2: ۵ تیکت آخرش در فروردین | Turn 3: دومیش",
        context=f"session_id='{sid_ord}'",
        expectation="ارجاع پایدار به شناسه رکورد دوم (CAS-002) از نتایج مرتب‌شده قبلی",
        actual=f"bound_cas002={ord_bound_cas}, kind={res_second.kind}, ans_prefix={res_second.answer[:60]}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"data_sql={len(DATA_SQL_CALLS)}, resolve_sql={len(RESOLVE_SQL_CALLS)}",
    )


def case_6_customer_switch_and_new_session(service):
    """Case 6: تغییر مشتری و چت جدید؛ انقیاد به مشتری جدید و عدم نشت به چت جدید."""
    clear_recorded_calls()
    sid_sw = "test_switch_session"
    service.ask("اطلاعات شرکت ساتین", session_id=sid_sw)
    service.ask("اطلاعات شرکت نیرو فراب", session_id=sid_sw)

    clear_recorded_calls()
    res_sw3 = service.ask("تیکت‌هایش در فروردین چندتاست؟", session_id=sid_sw)
    sw_calls = list(DATA_SQL_CALLS)
    sw_params = sw_calls[0]["params"] if sw_calls else []
    sw_bound_niroo = any("نیرو فراب" in str(p) or NIROO_ID in str(p) for p in sw_params)
    sw_leaked_satin = any("ساتین" in str(p) for p in sw_params)

    # Fresh session: pronoun follow-up without prior context must clarify with 0 data queries
    sid_brand_new = "brand_new_chat_session"
    clear_recorded_calls()
    res_new_chat = service.ask("تیکت‌هایش در فروردین چندتاست؟", session_id=sid_brand_new)
    blocked_new = (res_new_chat.kind == "clarification")
    zero_data_sql_new = len(DATA_SQL_CALLS) == 0

    failed_assertions = []
    if not sw_bound_niroo:
        failed_assertions.append("Customer switch did not bind to 'نیرو فراب'")
    if sw_leaked_satin:
        failed_assertions.append("Previous customer 'ساتین' leaked into switch query")
    if not blocked_new:
        failed_assertions.append(f"Fresh chat follow-up was not clarified (kind={res_new_chat.kind})")
    if not zero_data_sql_new:
        failed_assertions.append(f"Fresh chat executed {len(DATA_SQL_CALLS)} data SQL queries")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-06",
        name="تغییر مشتری و چت جدید؛ انقیاد به مشتری جدید و عدم نشت به چت جدید",
        status="PASS" if passed else "FAIL",
        input_query="Session A: ساتین -> نیرو فراب -> تیکت‌هایش در فروردین چندتاست؟ | Session B: تیکت‌هایش در فروردین چندتاست؟",
        context=f"Session A: {sid_sw} | Session B (fresh): {sid_brand_new}",
        expectation="انقیاد کامل به مشتری جدید بدون نشت قبلی؛ در چت جدید مسدودسازی با ۰ کوئری داده",
        actual=f"bound_niroo={sw_bound_niroo}, leaked_satin={sw_leaked_satin}, fresh_blocked={blocked_new}, fresh_data_sql={len(DATA_SQL_CALLS)}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"sw_params={sw_params}, fresh_calls={len(DATA_SQL_CALLS)}",
    )


def case_7_ask_vs_stream_parity(service):
    """Case 7: برابری معنایی، داده و رفتار SQL بین ask و stream با مصرف کامل stream."""
    clear_recorded_calls()
    sid_a = "compare_ask_session"
    sid_s = "compare_stream_session"

    service.ask("اطلاعات شرکت ساتین", session_id=sid_a)
    clear_recorded_calls()
    res_ask = service.ask("تیکت‌هایش در فروردین چندتاست؟", session_id=sid_a)
    ask_calls = list(DATA_SQL_CALLS)

    service.ask("اطلاعات شرکت ساتین", session_id=sid_s)
    clear_recorded_calls()
    events = list(service.stream_ask("تیکت‌هایش در فروردین چندتاست؟", session_id=sid_s))
    stream_content = "".join(e.get("content", "") for e in events if e.get("type") == "chunk")
    stream_meta = next((e for e in events if e.get("type") == "meta"), {})
    stream_calls = list(DATA_SQL_CALLS)

    same_kind = res_ask.kind == stream_meta.get("kind")
    same_count = ("7" in res_ask.answer) and ("7" in stream_content)
    same_sql = len(ask_calls) == len(stream_calls) and (ask_calls[0]["params"] == stream_calls[0]["params"] if ask_calls else False)

    failed_assertions = []
    if not same_kind:
        failed_assertions.append(f"Kind mismatch: ask={res_ask.kind} vs stream={stream_meta.get('kind')}")
    if not same_count:
        failed_assertions.append(f"Count 7 mismatch in answers: ask='{res_ask.answer[:50]}' vs stream='{stream_content[:50]}'")
    if not same_sql:
        failed_assertions.append(f"SQL mismatch: ask_calls={len(ask_calls)} vs stream_calls={len(stream_calls)}")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-07",
        name="برابری معنایی، داده و رفتار SQL بین ask و stream با مصرف کامل stream",
        status="PASS" if passed else "FAIL",
        input_query="Turn 1: اطلاعات شرکت ساتین | Turn 2: تیکت‌هایش در فروردین چندتاست؟ (ask vs stream_ask)",
        context=f"ask_sid='{sid_a}', stream_sid='{sid_s}'",
        expectation="تطابق کامل معنایی، نوع پاسخ (kind) و پارامترهای SQL بین ask و stream",
        actual=f"same_kind={same_kind}, same_count={same_count}, same_sql={same_sql}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"ask_sql={len(ask_calls)}, stream_sql={len(stream_calls)}",
    )


def case_8_output_contract_and_masking(service):
    """Case 8: قرارداد خروجی و masking: حفظ تلفن/موبایل و ماسک‌کردن قطعی رمز، توکن و کلید API."""
    raw_fixture = (
        "مشتری: شرکت ساتین\n"
        "تلفن شرکت: 021-12345678\n"
        "شماره همراه کارشناس: 09121234567\n"
        "password: SuperSecret123!\n"
        "token: tok_abcdef98765\n"
        "api_key: ak_test_456\n"
        "گذرواژه: Pass$word99\n"
    )
    masked_text = mask_secrets(raw_fixture)
    phone_intact = "021-12345678" in masked_text
    mobile_intact = "09121234567" in masked_text
    pass_masked = "SuperSecret123!" not in masked_text and "password: ***" in masked_text
    tok_masked = "tok_abcdef98765" not in masked_text and "token: ***" in masked_text
    api_masked = "ak_test_456" not in masked_text and "api_key: ***" in masked_text
    gw_masked = "Pass$word99" not in masked_text and "گذرواژه: ***" in masked_text

    raw_row = {
        "title": "درخواست ریست پسورد",
        "description": "کاربر اعلام کرد password: MyPass456 و تلفن تماس 021-88888888 است.",
        "telephone": "021-88888888",
    }
    m_row = mask_row(raw_row)
    row_pass_masked = "MyPass456" not in str(m_row["description"])
    row_phone_kept = "021-88888888" in str(m_row["telephone"])

    failed_assertions = []
    if not phone_intact:
        failed_assertions.append("Landline phone number was unexpectedly masked or altered")
    if not mobile_intact:
        failed_assertions.append("Mobile phone number was unexpectedly masked or altered")
    if not pass_masked:
        failed_assertions.append("Password was not masked with 'password: ***'")
    if not tok_masked:
        failed_assertions.append("Token was not masked with 'token: ***'")
    if not api_masked:
        failed_assertions.append("API key was not masked with 'api_key: ***'")
    if not gw_masked:
        failed_assertions.append("Persian گذرواژه was not masked with 'گذرواژه: ***'")
    if not row_pass_masked:
        failed_assertions.append("Row description password was not masked")
    if not row_phone_kept:
        failed_assertions.append("Row telephone field was not kept intact")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-08",
        name="قرارداد خروجی و masking: حفظ تلفن/موبایل و ماسک‌کردن قطعی رمز، توکن و کلید API",
        status="PASS" if passed else "FAIL",
        input_query="Synthetic fixture text & row with phone, mobile, password, token, api_key",
        context="Contract validation (mask_secrets, mask_row)",
        expectation="تلفن و موبایل ساختاریافته حفظ شوند؛ تمام توکن‌ها، گذرواژه‌ها و کلیدهای API ماسک شوند",
        actual=f"phone_intact={phone_intact}, mobile_intact={mobile_intact}, pass_masked={pass_masked}, tok_masked={tok_masked}, api_masked={api_masked}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details="Structured contact info preserved; credentials replaced with ***",
    )

# =============================================================================
# 6. MAIN RUNNER
# =============================================================================

def run_all_acceptance_tests():
    print("=" * 80)
    print("PHASE 3 ACCEPTANCE & REPRODUCTION SUITE (SHARED OFFLINE RUNNER)")
    print("=" * 80)

    patches = [
        patch("app.services.timefilter.tehran_today", return_value=FIXED_TODAY),
        patch.object(IncidentSqlService, "_execute", _fake_incident_execute),
        patch.object(IncidentSqlService, "_mapping", _fake_mapping),
        patch.object(IncidentSqlService, "_sql", _fake_sql),
        patch.object(Company360Service, "_sql", _fake_sql),
        patch.object(Company360Service, "_read", _fake_company_read),
        patch.object(SqlClient, "ping_cached", return_value={"status": "ok"}),
        patch.object(SqlClient, "ping", return_value={"status": "ok"}),
    ]
    for p in patches:
        p.start()

    service = build_chat_service()

    cases = [
        ("P3-ACC-01", "دو مشتری همنام با شناسه متفاوت - تفکیک شمارش، فهرست و رتبه‌بندی", case_1_homonym_customers),
        ("P3-ACC-02", "«فقط بازها» پس از فرصت‌ها با حفظ دامنه و وضعیت Mapping [1, 2]", case_2_open_status_opportunity),
        ("P3-ACC-03", "«لیست کن» پس از شمارش تیکت‌ها با حفظ مشتری، تاریخ و فیلتر UI", case_3_count_to_list_continuation),
        ("P3-ACC-04", "«لیست کن» در session خالی بدون فراخوانی retrieval یا SQL Agent", case_4_empty_session_list),
        ("P3-ACC-05", "حفظ ارجاع «دومیش» به همان نتایج مرتب‌شده قبلی (پایداری با کلید یکتا)", case_5_ordinal_reference_binding),
        ("P3-ACC-06", "تغییر مشتری و چت جدید؛ انقیاد به مشتری جدید و عدم نشت به چت جدید", case_6_customer_switch_and_new_session),
        ("P3-ACC-07", "برابری معنایی، داده و رفتار SQL بین ask و stream با مصرف کامل stream", case_7_ask_vs_stream_parity),
        ("P3-ACC-08", "قرارداد خروجی و masking: حفظ تلفن/موبایل و ماسک‌کردن قطعی رمز، توکن و کلید API", case_8_output_contract_and_masking),
    ]

    for cid, cname, cfunc in cases:
        clear_recorded_calls()
        try:
            cfunc(service)
        except (ImportError, AttributeError, TypeError) as api_err:
            record_test(
                test_id=cid,
                name=cname,
                status="ERROR",
                input_query="-",
                context="-",
                expectation="اجرای موفق بدون خطای API",
                actual=f"خطای سازگاری API: {type(api_err).__name__}: {api_err}",
                failed_assertion=f"{type(api_err).__name__}: {api_err}",
                details=f"API_INCOMPATIBILITY: {api_err}",
            )
        except Exception as ex:
            record_test(
                test_id=cid,
                name=cname,
                status="ERROR",
                input_query="-",
                context="-",
                expectation="اجرای موفق بدون خطای Setup",
                actual=f"خطای غیرمنتظره: {type(ex).__name__}: {ex}",
                failed_assertion=f"{type(ex).__name__}: {ex}",
                details=f"SETUP_ERROR: {ex}",
            )

    # -------------------------------------------------------------------------
    # PRINT STRUCTURED EXECUTION REPORT
    # -------------------------------------------------------------------------
    print("\n" + "=" * 80)
    print("ACCEPTANCE TEST EXECUTION REPORT")
    print("=" * 80)
    for r in TEST_RESULTS:
        print(f"\n[{r['status']}] {r['id']}: {r['name']}")
        print(f"       Input:            {r['input']}")
        print(f"       Context:          {r['context']}")
        print(f"       Expectation:      {r['expectation']}")
        print(f"       Actual:           {r['actual']}")
        print(f"       Failed Assertion: {r['failed_assertion']}")
        print(f"       Details:          {r['details']}")

    total = len(TEST_RESULTS)
    passes = sum(1 for r in TEST_RESULTS if r["status"] == "PASS")
    fails = sum(1 for r in TEST_RESULTS if r["status"] == "FAIL")
    errors = sum(1 for r in TEST_RESULTS if r["status"] == "ERROR")

    print("\n" + "-" * 80)
    print(f"Total Cases:  {total}")
    print(f"Total Passed: {passes}")
    print(f"Total Failed: {fails}")
    print(f"Total Errors: {errors}")
    print("-" * 80)

    if errors > 0 or fails > 0:
        print("\nSUITE RESULT: NON-ZERO FAILURES OR ERRORS ENCOUNTERED.")
        sys.exit(1)
    else:
        print("\nSUITE RESULT: ALL ACCEPTANCE SCENARIOS PASSED GREEN.")
        sys.exit(0)

if __name__ == "__main__":
    run_all_acceptance_tests()
