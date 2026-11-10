"""Reader dispatch, account resolution and fixed metadata query boundaries."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
import re
from time import monotonic
from uuid import UUID

from app.sql.client import SqlAgentReadOnlyClient, verify_execution_connection, verify_owner_readonly_surface
from app.text2sql.catalog import ident
from app.text2sql.ledger import BudgetError, LIMITS
from app.text2sql.validation import MAX_ROWS, Query

# The legacy Reader's native timeout ceiling is 15s. The mission allows up
# to 30s per SELECT; use the stricter value for preflight and user queries.
QUERY_TIMEOUT = 15
LOOKUP_TIMEOUT = 5
CANDIDATE_CAP = 8


class ReadError(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Result:
    columns: list
    rows: list
    capped: bool = False


class _MeteredCursor:
    def __init__(self, connection):
        self.connection = connection
        self.cursor = None

    def execute(self, sql, *params):
        self.close()
        conn = self.connection
        conn.conn.timeout = _remaining(conn.deadline, QUERY_TIMEOUT)
        self.cursor = conn.conn.cursor()
        conn.ledger.reserve("sql", "reader_preflight", conn.request_id)
        self.cursor.execute(sql, *params)
        return self

    def close(self):
        if self.cursor is not None:
            self.cursor.close()
            self.cursor = None

    def __getattr__(self, name):
        return getattr(self.cursor, name)


class _MeteredConnection:
    def __init__(self, conn, ledger, request_id, deadline):
        self.conn = conn
        self.ledger = ledger
        self.request_id = request_id
        self.deadline = deadline

    @property
    def timeout(self):
        return self.conn.timeout

    @timeout.setter
    def timeout(self, value):
        self.conn.timeout = value

    def cursor(self):
        return _MeteredCursor(self)

    def close(self):
        self.conn.close()


class _ReaderConnection(SqlAgentReadOnlyClient):
    def __init__(self, settings, ledger, request_id, deadline, approved_sources):
        super().__init__(settings.model_copy(update={
            "sql_agent_timeout": QUERY_TIMEOUT, "sql_connect_timeout": LOOKUP_TIMEOUT,
        }))
        self.ledger = ledger
        self.request_id = request_id
        self.preflight_error = None
        self.deadline = deadline
        self.approved_sources = approved_sources

    def _prepare_execution_connection(self, connection):
        # The shared client sanitizes connection exceptions. Preserve the
        # budget category across that wrapper without exposing native errors.
        outer = self

        class TrackingLedger:
            def reserve(self, *args):
                try:
                    outer.ledger.reserve(*args)
                except BudgetError as exc:
                    outer.preflight_error = exc
                    raise

        return _MeteredConnection(connection, TrackingLedger(), self.request_id, self.deadline)

    def _verify_execution_connection(self, connection):
        verify_execution_connection(connection, self._settings, approved_sources=self.approved_sources)

    def open_verified(self):
        try:
            conn = self._connect()
        except Exception as exc:
            if self.preflight_error:
                raise self.preflight_error from None
            if monotonic() + 1 >= self.deadline:
                raise ReadError("timeout") from None
            raise ReadError("permission" if getattr(exc, "verification_code", None) else "connection") from None
        try:
            verify_owner_readonly_surface(conn)
        except Exception as exc:
            conn.close()
            if isinstance(exc, (BudgetError, ReadError)):
                raise
            raise ReadError("permission") from None
        return conn.conn


class LiveReader:
    """Uses only an existing DSN already approved in the host composition."""
    live = True

    def __init__(self, settings, ledger, installation):
        if not settings.sql_agent_readonly_dsn.strip():
            raise ValueError("Existing Reader DSN required")
        self.settings = settings.model_copy(deep=True)
        self.ledger = ledger
        self.approved_sources = installation.snapshot(installation.sources).sources

    def execute(self, query, request_id, *, stage="query", timeout=QUERY_TIMEOUT, limit=MAX_ROWS):
        import pyodbc
        if self.ledger.usage()["sql"] >= LIMITS["sql"]:
            raise BudgetError("budget_exhausted")
        deadline = monotonic() + 30
        client = _ReaderConnection(self.settings, self.ledger, request_id, deadline, self.approved_sources)
        try:
            with closing(client.open_verified()) as conn:
                conn.timeout = _remaining(deadline, timeout)
                with closing(conn.cursor()) as cursor:
                    self.ledger.reserve("sql", stage, request_id)
                    cursor.execute(query.sql, query.params)
                    if cursor.description is None:
                        raise ReadError("reader_error")
                    columns = [item[0] for item in cursor.description]
                    rows = cursor.fetchmany(limit + 1)
                    if monotonic() >= deadline:
                        raise ReadError("timeout")
                    return Result(columns, [[_value(cell) for cell in row] for row in rows[:limit]],
                                  len(rows) > limit)
        except pyodbc.Error as exc:
            state = str(exc.args[0]) if exc.args else ""
            if state.startswith("08"):
                raise ReadError("connection") from None
            if state in ("HYT00", "HYT01"):
                raise ReadError("timeout") from None
            # Only query compilation errors are eligible for repair.
            native = " ".join(str(arg) for arg in exc.args[1:])
            if state in ("42S02", "42S22") or state == "42000" and re.search(r"\((?:102|156|207|208)\)", native):
                raise ReadError("execution") from None
            raise ReadError("permission" if state == "42000" else "reader_error") from None


def _remaining(deadline, ceiling):
    seconds = min(int(deadline - monotonic()), ceiling)
    if seconds < 1:
        raise ReadError("timeout")
    return seconds


def _value(value):
    if value is None or type(value) in (bool, int, float, str):
        return value
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise ReadError("reader_error")


def normalize_company(value):
    return re.sub(r"[\s\u200c\u200d]+", "", value.translate(str.maketrans("يك", "یک"))).casefold()


def company_query(installation, *, name=None, company_id=None):
    source = installation.sources.get("account")
    if not source:
        raise ReadError("permission")
    table = f"[{ident(source['schema'])}].[{ident(source['table'])}]"
    if company_id is not None:
        sql = f"SELECT TOP 2 [AccountId], [Name] FROM {table} WHERE [AccountId] = ?"
        return Query(sql, (company_id,), ("company_id",)), 2
    token = normalize_company(name or "")
    if not 2 <= len(token) <= 100:
        raise ReadError("company_name")
    # Fixed, reviewed SQL. LIKE metacharacters supplied by a user are literal.
    escaped = token.replace("~", "~~").replace("%", "~%").replace("_", "~_").replace("[", "~[")
    clean = "[Name]"
    for original, replacement in (("ي", "ی"), ("ك", "ک"), (" ", ""), ("\u00a0", ""),
                                  ("\u200c", ""), ("\u200d", ""), ("\t", ""), ("\r", ""), ("\n", "")):
        clean = f"REPLACE({clean}, N'{original}', N'{replacement}')"
    sql = (f"SELECT TOP {CANDIDATE_CAP + 1} [AccountId], [Name] FROM {table} "
           f"WHERE LOWER({clean}) LIKE ? ESCAPE N'~' ORDER BY [Name], [AccountId]")
    return Query(sql, (f"%{escaped}%",), ("company_pattern",)), CANDIDATE_CAP
