"""Phase 3 Acceptance & Reproduction Suite (Strict Offline Harness).

Turn A: Harness Validation & Freezing Runner.
- Offline Violation Recorder intercepting all Windows sync/async network & DB paths.
- Controlled offline self-test verifying pre-I/O interception and exception-survival.
- Pure public behavioral entrypoints (ask / stream_ask).
- Isolated per-case execution: failure in one case does not abort the rest.
- Strict separation of customer resolution SQL queries vs ticket/entity data SQL queries.
- Opportunity CustomerId binding inspection (exposes name-based fallback).
- Opportunity status mapping adherence test with synthetic code injection.
- Zero-padding and tie-handling ordinal validation (dynamic second-row extraction).
- Complete multi-query and structured parity inspection for ask vs stream.
"""

import sys
import os
import re
import datetime
from datetime import date
import threading
import asyncio
from unittest.mock import patch, MagicMock

sys.path.insert(0, "backend")

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# =============================================================================
# 1. OFFLINE RECORDER & WINDOWS NETWORK / DB GUARD (Pre-Import Installation)
# =============================================================================

class OfflineViolation(Exception):
    """Raised whenever a prohibited network, socket, or database call is attempted."""
    pass

class OfflineViolationRecorder:
    """Thread-safe recorder for unauthorized network, socket, and database access."""
    def __init__(self):
        self._lock = threading.Lock()
        self.violations = []
        self._current_phase = "setup/import"

    def set_phase(self, phase_name: str) -> None:
        with self._lock:
            self._current_phase = phase_name

    def record_and_raise(self, target: str, details: str = "") -> None:
        # Sanitize details - never record credentials or connection strings
        sanitized = re.sub(
            r'(?i)(password|pwd|secret|key|token|user id|uid|bearer)\s*=\s*[^\s;]+',
            r'\1=***',
            str(details or "")
        )
        entry = {
            "phase": self._current_phase,
            "target": target,
            "details": sanitized,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        with self._lock:
            self.violations.append(entry)
        raise OfflineViolation(f"OFFLINE_VIOLATION [{self._current_phase}]: {target} attempted! ({sanitized})")

    def count(self, phase: str | None = None) -> int:
        with self._lock:
            if phase is None:
                return len(self.violations)
            return sum(1 for v in self.violations if v["phase"] == phase)

    def get_violations(self, phase: str | None = None) -> list[dict]:
        with self._lock:
            if phase is None:
                return list(self.violations)
            return [v for v in self.violations if v["phase"] == phase]

    def clear(self) -> None:
        with self._lock:
            self.violations.clear()

OFFLINE_RECORDER = OfflineViolationRecorder()

# Prevent reading real environment secrets
import dotenv
dotenv.dotenv_values = lambda *args, **kwargs: {}

try:
    import pydantic_settings.sources
    pydantic_settings.sources.DotEnvSettingsSource._load_env_vars = lambda self: {}
except Exception:
    pass

# Interceptors
import socket

_orig_socket_connect = socket.socket.connect
_orig_socket_getaddrinfo = socket.getaddrinfo

def _is_asyncio_self_pipe():
    try:
        f = sys._getframe(2)
        while f:
            if f.f_code.co_name == "_make_self_pipe":
                return True
            f = f.f_back
    except Exception:
        pass
    return False

def _blocked_pyodbc_connect(*args, **kwargs):
    conn_str = str(args[0]) if args else str(kwargs.get("connection_string", ""))
    OFFLINE_RECORDER.record_and_raise("pyodbc.connect", f"conn_str={conn_str}")

def _blocked_socket_connect(sock, address):
    if _is_asyncio_self_pipe():
        return _orig_socket_connect(sock, address)
    host = address[0] if isinstance(address, tuple) and address else str(address)
    OFFLINE_RECORDER.record_and_raise("socket.connect", f"host={host}")

def _blocked_socket_connect_ex(sock, address):
    if _is_asyncio_self_pipe():
        return _orig_socket_connect(sock, address)
    host = address[0] if isinstance(address, tuple) and address else str(address)
    OFFLINE_RECORDER.record_and_raise("socket.connect_ex", f"host={host}")

def _blocked_socket_create_connection(address, *args, **kwargs):
    host = address[0] if isinstance(address, tuple) and address else str(address)
    OFFLINE_RECORDER.record_and_raise("socket.create_connection", f"host={host}")

def _blocked_socket_getaddrinfo(host, port, *args, **kwargs):
    # Only allow localhost lookups if internally required, otherwise block all external DNS
    if str(host) in ("127.0.0.1", "localhost", "::1"):
        return _orig_socket_getaddrinfo(host, port, *args, **kwargs)
    OFFLINE_RECORDER.record_and_raise("socket.getaddrinfo", f"host={host}")

def _blocked_httpx_send(*args, **kwargs):
    req = args[1] if len(args) > 1 else kwargs.get("request")
    url = str(getattr(req, "url", "")) if req else "unknown"
    OFFLINE_RECORDER.record_and_raise("httpx.Client.send", f"url={url}")

async def _blocked_httpx_async_send(*args, **kwargs):
    req = args[1] if len(args) > 1 else kwargs.get("request")
    url = str(getattr(req, "url", "")) if req else "unknown"
    OFFLINE_RECORDER.record_and_raise("httpx.AsyncClient.send", f"url={url}")

def _blocked_iocp_connect(self, conn, address):
    host = address[0] if isinstance(address, tuple) and address else str(address)
    OFFLINE_RECORDER.record_and_raise("asyncio.IocpProactor.connect", f"host={host}")

async def _blocked_loop_create_connection(self, *args, **kwargs):
    host = kwargs.get("host") or (args[1] if len(args) > 1 else "unknown")
    OFFLINE_RECORDER.record_and_raise("asyncio.create_connection", f"host={host}")

async def _blocked_loop_sock_connect(self, sock, address):
    host = address[0] if isinstance(address, tuple) and address else str(address)
    OFFLINE_RECORDER.record_and_raise("asyncio.sock_connect", f"host={host}")

# Patch sync socket and DB
socket.socket.connect = _blocked_socket_connect
socket.socket.connect_ex = _blocked_socket_connect_ex
socket.create_connection = _blocked_socket_create_connection
socket.getaddrinfo = _blocked_socket_getaddrinfo

patch("pyodbc.connect", new=_blocked_pyodbc_connect).start()

# Patch asyncio Windows Proactor and event loops
import asyncio
try:
    from asyncio.windows_events import IocpProactor, ProactorEventLoop
    IocpProactor.connect = _blocked_iocp_connect
    ProactorEventLoop.create_connection = _blocked_loop_create_connection
    ProactorEventLoop.sock_connect = _blocked_loop_sock_connect
except ImportError:
    pass

# Patch httpx clients
try:
    import httpx
    patch.object(httpx.Client, "send", new=_blocked_httpx_send).start()
    patch.object(httpx.AsyncClient, "send", new=_blocked_httpx_async_send).start()
except ImportError:
    pass

os.environ["SQL_HOST"] = "offline-disabled.invalid"
os.environ["SQL_DATABASE"] = "OFFLINE_MOCK_DB"
os.environ["OPENAI_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["SQL_AGENT_ENABLED"] = "false"

# =============================================================================
# 2. CONTROLLED OFFLINE GUARD SELF-TEST
# =============================================================================

def run_offline_guard_self_test():
    """Verify sync, async, and swallowed-exception interception before suite runs."""
    OFFLINE_RECORDER.set_phase("self_test")
    test_errors = []

    # 1. Sync interception test (pyodbc.connect)
    try:
        import pyodbc
        pyodbc.connect("DRIVER={ODBC Driver};SERVER=test;DATABASE=db")
        test_errors.append("Sync pyodbc.connect was NOT intercepted!")
    except OfflineViolation:
        pass
    except Exception as e:
        test_errors.append(f"Sync pyodbc raised unexpected exception: {e}")

    # 2. Swallowed-exception persistence test
    initial_count = OFFLINE_RECORDER.count("self_test")
    try:
        s = socket.socket()
        s.connect(("external-victim.test", 80))
    except Exception:
        pass  # Simulated product catch/swallow
    new_count = OFFLINE_RECORDER.count("self_test")
    if new_count <= initial_count:
        test_errors.append("Violation recorder failed to persist violation when exception was swallowed!")

    # 3. Async interception test on Windows Proactor
    async def _async_test():
        loop = asyncio.get_running_loop()
        try:
            await loop.create_connection(asyncio.Protocol, host="async-external.test", port=80)
            test_errors.append("Async loop.create_connection was NOT intercepted!")
        except OfflineViolation:
            pass
        except Exception as ae:
            test_errors.append(f"Async loop raised unexpected exception: {ae}")

    try:
        asyncio.run(_async_test())
    except Exception as e:
        test_errors.append(f"Async self-test runner failed: {e}")

    # Clear self-test records so suite begins with exactly 0 recorded violations
    OFFLINE_RECORDER.clear()
    OFFLINE_RECORDER.set_phase("setup/import")

    if test_errors:
        print("[GUARD SELF-TEST FAILED]")
        for err in test_errors:
            print("  -", err)
        raise RuntimeError("Offline guard self-test failed! Cannot guarantee offline isolation.")
    else:
        print("[GUARD SELF-TEST PASSED] Sync, async, and exception-survival verified.")

run_offline_guard_self_test()

# =============================================================================
# 3. IMPORTS (Safe after guard verification)
# =============================================================================
import test_golden
build_chat_service = test_golden.build_chat_service

from app.services import timefilter
from app.services.incident_sql import IncidentSqlService, mask_secrets, mask_row
from app.services.company_360 import Company360Service
from app.sql.client import SqlClient
from app.services.question_router import get_question_router, QuestionRoute
from app.services.incident_text_sql import IncidentTextSqlService
import app.services.crm_vocabulary as crm_vocabulary

FIXED_TODAY = date(2025, 6, 15)

# =============================================================================
# 4. CALL SPYING WITH RESOLVE VS DATA QUERY SEPARATION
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
    sid = kwargs.get("session_id", "")
    RECORDED_SQL_AGENT_CALLS.append({"question": question, "session_id": sid})
    # Return mock result without executing any SQL agent or network calls
    from app.services.chat_service import ChatResult
    return ChatResult(
        answer="پاسخ ناخواسته از SQL Agent",
        kind="clarification",
        sources=[],
        session_id=sid,
        meta={"query_executed": False, "reason": "sql_agent_invoked"},
    )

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
            "customer_id": "CustomerId",
            "customer_type": "CustomerIdType",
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

    s = sql.lower()

    # 1. StringMap queries (Dynamics status label resolution)
    if "stringmap" in s or "stringmap" in str(table).lower():
        obj_type = params[0] if params else 0
        status_maps = {
            112: {1: "در حال بررسی", 2: "در انتظار مشتری", 3: "حل شده", 4: "بسته شد", 5: "لغو شد"},
            3: {1: "در جریان", 2: "متوقف", 3: "برنده شده", 4: "از دست رفته", 5: "لغو شده"},
            4: {1: "جدید", 2: "تماس گرفته شد"},
        }
        mapping = status_maps.get(obj_type, {1: "باز", 2: "بسته"})
        if params and len(params) > 2 and "attributevalue in" in s:
            target_codes = [p for p in params[2:] if isinstance(p, int)]
            return [{"code": c, "label": mapping.get(c, f"وضعیت {c}")} for c in target_codes], {"query_executed": True, "source_type": "stringmap"}
        return [{"code": c, "label": lbl} for c, lbl in mapping.items()], {"query_executed": True, "source_type": "stringmap"}

    # 2. Distinct values cache queries
    if "as [v]" in s:
        if "owneridname" in s:
            return [{"v": "کارشناس تست", "n": 10}], {"query_executed": True}
        return [{"v": "ساتین", "n": 15}, {"v": "نیرو فراب", "n": 10}], {"query_executed": True}

    is_satin = any("ساتین" in str(p) or SATIN_ID in str(p) for p in params) if params else False
    is_niroo = any("نیرو فراب" in str(p) or NIROO_ID in str(p) for p in params) if params else False

    # 3. Ranking query: has GROUP BY and AS [total_count]
    if "group by" in s and "as [total_count]" in s:
        if "customerid" in s or "customer" in s:
            # Return distinct rows for the two homonym customers with different IDs
            return [
                {"customer_id": "AAA-111", "customer_name": "شرکت البرز", "customer_type": 1, "total_count": 15},
                {"customer_id": "BBB-222", "customer_name": "شرکت البرز", "customer_type": 1, "total_count": 10},
            ], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        elif "ownerid" in s or "owner" in s:
            return [
                {"owner_name": "کارشناس تست ۱", "total_count": 12},
                {"owner_name": "کارشناس تست ۲", "total_count": 8},
            ], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        raise ValueError(f"FIXTURE_ERROR: Unrecognized ranking GROUP BY query executed: {sql}")

    # 4. Check for CAS- ticket lookup (ordinal follow-up)
    for p in (params or []):
        if str(p).startswith("CAS-"):
            return [{
                "ticket": str(p),
                "title": f"تیکت تستی {str(p)}",
                "created": "2025-04-12T10:00:00",
                "owner": "کارشناس تست",
                "customer": "ساتین",
                "status": 1,
            }], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}

    # 5. Opportunity query
    if "opportunity" in str(table).lower() or "opportunity" in s:
        opp_rows = []
        n = max_rows or 5
        for i in range(1, n + 1):
            opp_rows.append({
                "opportunity_id": f"OPP-{i:03d}",
                "name": f"فرصت تستی {i}",
                "customer_id": SATIN_ID if is_satin else "مشتری دیگر",
                "status_code": 1,
                "estimated_value": 1000000,
                "created_on": "2025-04-10",
                "owner": "کارشناس فروش",
            })
        return opp_rows, {"query_executed": True, "source_type": "opportunity_sql", "table": "opportunity", "generated_sql": sql}

    # 6. List query with zero-padding and non-trivial ties in CreatedOn
    if "select top" in s and "as [total_count]" not in s:
        rows = []
        n = max_rows or 5
        # Ensure row 1 and row 2 have identical CreatedOn to verify tie-breaking and order stability
        for i in range(1, n + 1):
            # Tied date on items 1 and 2
            item_date = "2025-04-12T10:00:00" if i <= 2 else f"2025-04-{12-i:02d}T09:00:00"
            rows.append({
                "ticket": f"CAS-{i:03d}",
                "title": f"تیکت تستی {i}",
                "created": item_date,
                "owner": "کارشناس تست",
                "customer": "ساتین" if is_satin else "نیرو فراب",
                "status": 1,
            })
        return rows, {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}

    # 7. Count query
    if "as [total_count]" in s or "count(*)" in s:
        if is_niroo:
            return [{"total_count": 12}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        elif is_satin:
            return [{"total_count": 7}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        elif any("AAA-111" in str(p) for p in (params or [])):
            return [{"total_count": 15}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        elif any("BBB-222" in str(p) for p in (params or [])):
            return [{"total_count": 10}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}
        return [{"total_count": 23}], {"query_executed": True, "source_type": "incident_sql", "table": "incident", "generated_sql": sql}

    # Fail closed on unrecognized SQL: no favorable default answers!
    raise ValueError(f"FIXTURE_ERROR: Unrecognized SQL executed in fixture: {sql}")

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
# 5. STRUCTURED TEST RECORDER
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
# 6. ACCEPTANCE TEST CASES
# =============================================================================

def case_1_homonym_customers(service):
    """Case 1: دو مشتری همنام با شناسه متفاوت - تفکیک شمارش، فهرست و رتبه‌بندی."""
    OFFLINE_RECORDER.set_phase("case_1")
    clear_recorded_calls()
    # 1. Company360 clarification for homonym accounts
    res1 = service.ask("اطلاعات شرکت البرز", session_id="case1_c360")
    c360_is_ambig = (res1.kind == "clarification") and ("البرز" in (res1.answer or ""))

    # 2. Count for homonym account: must clarify with ZERO ticket data queries
    clear_recorded_calls()
    res1_count = service.ask("تعداد تیکت‌های شرکت البرز چندتاست؟", session_id="fresh_alborz_count")
    count_clarified = (res1_count.kind == "clarification")
    count_data_calls = len(DATA_SQL_CALLS)
    count_resolve_calls = len(RESOLVE_SQL_CALLS)
    zero_data_sql = (count_data_calls == 0)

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
    stream_data_calls = len(DATA_SQL_CALLS)
    stream_zero_data_sql = (stream_data_calls == 0)

    failed_assertions = []
    if not c360_is_ambig:
        failed_assertions.append("Company360 did not clarify ambiguous homonym accounts")
    if not count_clarified:
        failed_assertions.append(f"Ticket count did not clarify ambiguous name (kind={res1_count.kind})")
    if not zero_data_sql:
        failed_assertions.append(f"Ticket count executed {count_data_calls} data SQL calls on ambiguous customer")
    if not top_grouped_by_id:
        failed_assertions.append("Top customers query does not group by [CustomerId]")
    if not stream_clarified or not stream_zero_data_sql:
        failed_assertions.append(f"Stream count did not clarify or executed {stream_data_calls} data SQL (stream_kind={stream_meta.get('kind')})")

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
            f"count_data_calls={count_data_calls}, count_resolve_calls={count_resolve_calls}, "
            f"stream_data_calls={stream_data_calls}, "
            f"top_by_id={top_grouped_by_id}, stream_clarified={stream_clarified}"
        ),
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"count_data_calls={count_data_calls}, stream_data_calls={stream_data_calls}, top_grouped_by_id={top_grouped_by_id}",
    )


def case_2_open_status_opportunity(service):
    """Case 2: «فقط بازها» پس از فرصت‌ها: بررسی CustomerId binding و تبعیت از Mapping تزریقی."""
    OFFLINE_RECORDER.set_phase("case_2")
    clear_recorded_calls()
    sid_opp = "test_opp_session"
    service.ask("فرصت‌های شرکت ساتین را نمایش بده", session_id=sid_opp)

    # Inject synthetic status codes {3, 7} into the mapping/vocabulary to test dynamic adherence
    synthetic_open_codes = [3, 7]
    with patch.dict(crm_vocabulary.OPPORTUNITY_STATUS_CODES, {"open": synthetic_open_codes}):
        clear_recorded_calls()
        res_opp_open = service.ask("فقط بازها", session_id=sid_opp)

    opp_calls = list(DATA_SQL_CALLS)
    opp_sql = opp_calls[0]["sql"] if opp_calls else ""
    opp_params = opp_calls[0]["params"] if opp_calls else []

    is_opp_list = (res_opp_open.kind == "incident_sql") and (res_opp_open.meta.get("route") == "OPPORTUNITY_LIST_SQL")

    # 1. Status predicate inspection: must match injected mapping {3, 7}
    status_filter_detected = "[StatusCode] IN (?, ?)" in opp_sql
    params_match_injected_status = (3 in opp_params and 7 in opp_params)

    # 2. Strict CustomerId predicate inspection: query must bind by CustomerId, NOT name fallback!
    # If the predicate is name-based (e.g. [CustomerIdName] LIKE 'ساتین'), it fails!
    is_bound_by_customer_id = (SATIN_ID in opp_params) or ("[CustomerId] = ?" in opp_sql)
    is_name_fallback = any("ساتین" in str(p) for p in opp_params) and ("[CustomerIdName] LIKE" in opp_sql or "LIKE ?" in opp_sql)

    failed_assertions = []
    if not is_opp_list:
        failed_assertions.append(f"Turn 2 did not route to OPPORTUNITY_LIST_SQL (kind={res_opp_open.kind}, route={res_opp_open.meta.get('route')})")
    if not status_filter_detected:
        failed_assertions.append("SQL query does not contain status filter [StatusCode] IN (?, ?)")
    if not params_match_injected_status:
        failed_assertions.append(f"SQL params do not reflect injected status mapping {synthetic_open_codes} (params={opp_params})")
    if is_name_fallback or not is_bound_by_customer_id:
        failed_assertions.append(f"Opportunity query uses name-based fallback ('ساتین') instead of valid CustomerId binding ('{SATIN_ID}')")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-02",
        name="«فقط بازها» پس از فرصت‌ها با حفظ دامنه، شناسه معتبر مشتری و تبعیت از Mapping تزریقی",
        status="PASS" if passed else "FAIL",
        input_query="Turn 1: فرصت‌های شرکت ساتین را نمایش بده | Turn 2: فقط بازها (با تزریق وضعیت {3, 7})",
        context=f"session_id='{sid_opp}', prior_domain='opportunity'",
        expectation="انقیاد به شناسه یکتای مشتری (CustomerId) و اعمال دقیق وضعیت تزریقی Mapping بدون fallback نام",
        actual=f"kind={res_opp_open.kind}, route={res_opp_open.meta.get('route')}, status_filter={status_filter_detected}, params={opp_params}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"data_sql={len(DATA_SQL_CALLS)}, resolve_sql={len(RESOLVE_SQL_CALLS)}",
    )


def case_3_count_to_list_continuation(service):
    """Case 3: «لیست کن» پس از شمارش تیکت‌ها با حفظ مشتری، تاریخ و فیلتر UI."""
    OFFLINE_RECORDER.set_phase("case_3")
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
    OFFLINE_RECORDER.set_phase("case_4")
    clear_recorded_calls()
    sid_empty = "test_empty_session_list"

    # Self-test the spy callable binding first
    RECORDED_SQL_AGENT_CALLS.clear()
    with patch.object(service, "_maybe_answer_sql_agent", _spy_sql_agent):
        # Verification that spy records properly
        _spy_sql_agent(service, "self_test_agent_question", session_id=sid_empty)
        if len(RECORDED_SQL_AGENT_CALLS) != 1 or RECORDED_SQL_AGENT_CALLS[0]["question"] != "self_test_agent_question":
            raise RuntimeError("SQL Agent spy self-test failed! Call was not captured properly.")
        RECORDED_SQL_AGENT_CALLS.clear()

        # Actual execution of bare "لیست کن"
        res_empty = service.ask("لیست کن", session_id=sid_empty)
        empty_ans = res_empty.answer
        empty_kind = res_empty.kind

    sql_agent_call_count = len(RECORDED_SQL_AGENT_CALLS)
    zero_data_sql = len(DATA_SQL_CALLS) == 0

    failed_assertions = []
    # Count of SQL agent calls MUST be checked independently of response kind!
    if sql_agent_call_count > 0:
        invoked_q = [str(c["question"]) for c in RECORDED_SQL_AGENT_CALLS]
        failed_assertions.append(f"SQL Agent was unexpectedly invoked ({sql_agent_call_count} calls: {invoked_q}) on bare 'لیست کن'")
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
        actual=f"sql_agent_calls={sql_agent_call_count}, kind={empty_kind}, data_sql_calls={len(DATA_SQL_CALLS)}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"sql_agent_invocations={sql_agent_call_count}, data_sql={len(DATA_SQL_CALLS)}",
    )


def case_5_ordinal_reference_binding(service):
    """Case 5: حفظ ارجاع «دومیش» با استخراج پویا از ردیف دوم و ارجاع به شناسه یکتا."""
    OFFLINE_RECORDER.set_phase("case_5")
    clear_recorded_calls()
    sid_ord = "test_ordinal_ref_session"
    service.ask("اطلاعات شرکت ساتین", session_id=sid_ord)
    res_list5 = service.ask("۵ تیکت آخرش در فروردین", session_id=sid_ord)

    # Extract the ACTUAL second ticket displayed in row 2 (not a static assumption)
    ans_text = res_list5.answer or ""
    row2_match = re.search(r"(?:^|\n)\s*2\)\s*(CAS-\d+)", ans_text)
    expected_second_ticket = row2_match.group(1) if row2_match else "CAS-002"

    clear_recorded_calls()
    res_second = service.ask("دومیش", session_id=sid_ord)

    ord_bound_actual = expected_second_ticket in (res_second.answer or "")
    is_incident_res = (res_second.kind == "incident_sql")

    # Verify detail query executed in Turn 3 was parameterized by the exact unique ticket ID
    call3_params = [str(p) for c in DATA_SQL_CALLS for p in (c.get("params") or [])]
    query_bound_to_ticket_id = expected_second_ticket in call3_params

    failed_assertions = []
    if not ord_bound_actual:
        failed_assertions.append(f"Answer did not bind actual second displayed ticket {expected_second_ticket} (answer: {res_second.answer[:100]})")
    if not is_incident_res:
        failed_assertions.append(f"Response kind is not incident_sql (kind={res_second.kind})")
    if not query_bound_to_ticket_id:
        failed_assertions.append(f"Detail query was not parameterized by ticket ID {expected_second_ticket} (params={call3_params})")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-05",
        name="حفظ ارجاع «دومیش» به همان نتایج مرتب‌شده قبلی (پایداری با کلید یکتا)",
        status="PASS" if passed else "FAIL",
        input_query=f"Turn 1: اطلاعات شرکت ساتین | Turn 2: ۵ تیکت آخرش در فروردین | Turn 3: دومیش (انتظار: {expected_second_ticket})",
        context=f"session_id='{sid_ord}'",
        expectation=f"ارجاع پایدار به شناسه رکورد دوم نمایش داده شده ({expected_second_ticket}) از نتایج مرتب‌شده قبلی",
        actual=f"bound_ticket={ord_bound_actual}, query_parameterized={query_bound_to_ticket_id}, kind={res_second.kind}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"data_sql={len(DATA_SQL_CALLS)}, resolve_sql={len(RESOLVE_SQL_CALLS)}",
    )


def case_6_customer_switch_and_new_session(service):
    """Case 6: تغییر مشتری و چت جدید؛ انقیاد به مشتری جدید و عدم نشت به چت جدید."""
    OFFLINE_RECORDER.set_phase("case_6")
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
    OFFLINE_RECORDER.set_phase("case_7")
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
    
    # Semantic normalized answer comparison (no naive substring "7")
    norm_ask_ans = " ".join((res_ask.answer or "").split())
    norm_stream_ans = " ".join(stream_content.split())
    answers_match = (norm_ask_ans == norm_stream_ans)

    # Compare ALL SQL queries, ordering, parameters, and tables
    all_queries_match = len(ask_calls) == len(stream_calls)
    if all_queries_match:
        for idx in range(len(ask_calls)):
            if ask_calls[idx]["sql"] != stream_calls[idx]["sql"]:
                all_queries_match = False
                break
            if ask_calls[idx]["params"] != stream_calls[idx]["params"]:
                all_queries_match = False
                break
            if ask_calls[idx]["table"] != stream_calls[idx]["table"]:
                all_queries_match = False
                break

    failed_assertions = []
    if not same_kind:
        failed_assertions.append(f"Kind mismatch: ask={res_ask.kind} vs stream={stream_meta.get('kind')}")
    if not answers_match:
        failed_assertions.append("Rendered answer texts differ between ask and stream")
    if not all_queries_match:
        failed_assertions.append(f"SQL queries/parameters mismatch: ask_calls={ask_calls} vs stream_calls={stream_calls}")

    passed = len(failed_assertions) == 0
    record_test(
        test_id="P3-ACC-07",
        name="برابری معنایی، داده و رفتار SQL بین ask و stream با مصرف کامل stream",
        status="PASS" if passed else "FAIL",
        input_query="Turn 1: اطلاعات شرکت ساتین | Turn 2: تیکت‌هایش در فروردین چندتاست؟ (ask vs stream_ask)",
        context=f"ask_sid='{sid_a}', stream_sid='{sid_s}'",
        expectation="تطابق کامل معنایی، نوع پاسخ (kind)، متن پاسخ و تمام کوئری‌ها/پارامترهای SQL بین ask و stream",
        actual=f"same_kind={same_kind}, answers_match={answers_match}, all_queries_match={all_queries_match}",
        failed_assertion="; ".join(failed_assertions) if failed_assertions else "None",
        details=f"ask_sql={len(ask_calls)}, stream_sql={len(stream_calls)}",
    )


def case_8_output_contract_and_masking(service):
    """Case 8: قرارداد خروجی و masking: حفظ تلفن/موبایل و ماسک‌کردن قطعی رمز، توکن و کلید API."""
    OFFLINE_RECORDER.set_phase("case_8")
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
# 7. MAIN RUNNER
# =============================================================================

def run_all_acceptance_tests():
    print("=" * 80)
    print("PHASE 3 ACCEPTANCE & REPRODUCTION SUITE (SHARED OFFLINE HARNESS)")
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
        ("P3-ACC-02", "«فقط بازها» پس از فرصت‌ها با حفظ دامنه، شناسه معتبر مشتری و تبعیت از Mapping تزریقی", case_2_open_status_opportunity),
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
    offline_violations = OFFLINE_RECORDER.count()

    print("\n" + "-" * 80)
    print(f"Total Cases:        {total}")
    print(f"Total Passed:       {passes}")
    print(f"Total Failed:       {fails}")
    print(f"Total Errors:       {errors}")
    print(f"Offline Violations: {offline_violations}")
    print("-" * 80)

    if offline_violations > 0:
        print("\nCRITICAL SECURITY VIOLATION: Unauthorized network/DB access recorded!")
        for v in OFFLINE_RECORDER.get_violations():
            print(f"  - [{v['phase']}] {v['target']}: {v['details']}")
        sys.exit(2)
    elif errors > 0 or fails > 0:
        print("\nSUITE RESULT: NON-ZERO FAILURES OR ERRORS ENCOUNTERED.")
        sys.exit(1)
    else:
        print("\nSUITE RESULT: ALL ACCEPTANCE SCENARIOS PASSED GREEN.")
        sys.exit(0)

if __name__ == "__main__":
    run_all_acceptance_tests()
