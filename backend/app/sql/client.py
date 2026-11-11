"""Read-only SQL Server client built on ODBC (pyodbc).

Authentication:
    - ``windows`` (default): ``Trusted_Connection=yes``. The current process
      must run under the Windows account defined by ``SQL_USERNAME`` — this is
      how the SQL Server sees the caller. A password can therefore NOT be sent
      for a Windows login; the service/process identity is what is trusted.
    - ``sql``: SQL Server login using ``SQL_USERNAME`` / ``SQL_PASSWORD``.

Security:
    * Passwords are never logged. The connection string is built with the
      password attached only at connect time and a safe, redacted copy is used
      for logging.
    * The layer is read-only by construction: :meth:`rows` and
      :meth:`query` only accept ``SELECT`` (a keyword guard + ``SET NOCOUNT
      ON``). No write path exists.

All failures are logged with clear, non-secret messages (authentication
failure, timeout, connection refused, database/table not found).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from functools import lru_cache
from dataclasses import dataclass, field
from typing import Any, Iterator, Sequence

from app.core.config import Settings, get_settings
from app.sql_agent.trace import sql_failure

logger = logging.getLogger(__name__)

# Process-wide, thread-safe TTL cache for schema metadata so that repeated
# database-wide questions (and index/status calls) do not re-read
# INFORMATION_SCHEMA on every turn. Keyed by a fully-qualified signature.
_SCHEMA_CACHE: dict[str, tuple[float, Any]] = {}
_SCHEMA_CACHE_LOCK = threading.Lock()

# Candidate ODBC driver names, best-first. "SQL Server" (legacy) is last.
_DRIVER_CANDIDATES = (
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
    "SQL Server Native Client 11.0",
    "SQL Server",
)


@lru_cache
def _detected_odbc_drivers() -> frozenset[str]:
    """Enumerate installed ODBC drivers once per backend process."""
    import pyodbc

    return frozenset(pyodbc.drivers())

# Everything a write could look like. Used as a belt-and-braces guard so the
# read-only layer can never mutate the source database.
_WRITE_KEYWORD = re.compile(
    r"\b(insert|update|delete|alter|drop|merge|truncate|create|grant|revoke|"
    r"rename|exec|execute|sp_|reconfigure|backup|restore)\b",
    re.IGNORECASE,
)


class ReadOnlyViolationError(ValueError):
    """Raised when a non-SELECT statement is attempted against the SQL layer."""


@dataclass
class SqlTableInfo:
    """Schema details for a table, used to decide RAG columns."""

    table: str
    columns: list[dict] = field(default_factory=list)
    database: str | None = None
    schema: str | None = None

    @property
    def column_names(self) -> list[str]:
        return [c["name"] for c in self.columns]

    def by_name(self, name: str) -> dict | None:
        for c in self.columns:
            if c["name"].lower() == name.lower():
                return c
        return None


def _safe_connection_string(parts: dict) -> str:
    """Return a connection-string copy safe for logs (password stripped)."""
    redacted = {k: ("***" if "pwd" in k.lower() or "password" in k.lower() else v) for k, v in parts.items()}
    return ";".join(f"{k}={v}" for k, v in redacted.items())


class SqlClient:
    """A thin, read-only ODBC wrapper against a SQL Server database."""

    def __init__(self, settings: Settings | None = None, driver: str | None = None) -> None:
        self._settings = settings or get_settings()
        self._driver = driver or self._resolve_driver()
        self._ping_cache: tuple[float, dict] | None = None
        self._ping_lock = threading.Lock()

    @staticmethod
    def _result_value(value):
        return _coerce(value)

    # ------------------------------------------------------------------ config
    def _resolve_driver(self) -> str:
        explicit = (self._settings.sql_driver or "").strip()
        if explicit:
            return explicit
        try:
            installed = _detected_odbc_drivers()
        except Exception as exc:  # noqa: BLE001
            logger.error("[SQL] Could not enumerate ODBC drivers: %s", _safe_error(exc))
            raise
        for candidate in _DRIVER_CANDIDATES:
            if candidate in installed:
                logger.info("[SQL] Using ODBC driver: %s", candidate)
                return candidate
        raise RuntimeError(
            "No SQL Server ODBC driver installed. Install 'ODBC Driver 17/18 "
            "for SQL Server' (or enable the legacy 'SQL Server' driver). "
            f"Detected: {sorted(installed)}"
        )

    def _build_conn_kwargs(self) -> dict:
        s = self._settings
        kwargs: dict = {
            "driver": "{}".format(self._driver),
            "server": s.sql_server_address,
            "database": s.sql_database,
            "applicationintent": "ReadOnly",  # routes to an AG readable replica when available
            "connections_only": "yes",
        }
        auth = (s.sql_auth_mode or "windows").strip().lower()
        if auth == "windows":
            kwargs["trustedconnection"] = "yes"
        elif auth == "sql":
            kwargs["uid"] = s.sql_username or ""
            kwargs["pwd"] = s.sql_password or ""
        else:
            raise ValueError(f"SQL_AUTH_MODE must be 'windows' or 'sql', got: {auth!r}")
        encrypt = (s.sql_encrypt or "no").strip().lower()
        kwargs["encrypt"] = encrypt
        kwargs["trustservercertificate"] = (s.sql_trust_server_certificate or "yes").strip().lower()
        kwargs["timeout"] = str(int(s.sql_connect_timeout or 10))
        return kwargs

    def _connect(self):
        if type(self._settings.sql_connect_timeout) is not int or self._settings.sql_connect_timeout <= 0:
            raise ValueError("Connection timeout must be a positive integer.")
        import pyodbc

        kwargs = self._build_conn_kwargs()
        logger.info(
            "[SQL] Connecting to SQL Server: %s:%s", self._settings.sql_host, self._settings.sql_port,
        )
        auth_label = "Windows Authentication" if (self._settings.sql_auth_mode or "windows").strip().lower() == "windows" else "SQL Server Authentication"
        logger.info("[SQL] Authentication method: %s", auth_label)
        logger.info("[SQL] Database: %s", self._settings.sql_database or "(not set)")
        s = self._settings
        try:
            # Connecting via the ODBC connection-string builder keeps quoting
            # correct and lets us log a redacted version of what we attempt.
            conn_str = _build_connection_string(kwargs)
            logger.debug("[SQL] DSN/connection: %s", _safe_connection_string(_parse_conn_str(conn_str)))
            conn = pyodbc.connect(conn_str, autocommit=False, readonly=True, timeout=s.sql_connect_timeout)
        except pyodbc.Error as exc:
            logger.error("[SQL] Connection failed: %s", _safe_error(exc, s))
            raise
        logger.info("[SQL] Connection successful")
        return conn

    # ------------------------------------------------------------- read-only API
    def _assert_read_only(self, sql: str) -> None:
        """Enforce the same single-statement SELECT policy for every caller.

        ``exec_readonly`` receives LLM output, but the schema and RAG helpers
        use this client too.  Keeping the guard here prevents a future caller
        from bypassing the analytics validator accidentally.
        """
        from app.sql.safety import UnsafeSqlError, validate_select

        try:
            validate_select(sql)
        except UnsafeSqlError as exc:
            raise ReadOnlyViolationError(str(exc)) from exc

    @staticmethod
    def _quote_ident(value: str) -> str:
        if not value:
            return ""
        return "[" + value.replace("]", "]]") + "]"

    def rows(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        """Execute a read-only SELECT and return rows as dicts (safe values)."""
        self._assert_read_only(sql)
        conn = self._connect()
        try:
            cursor = conn.cursor()
            cursor.execute(sql, params or ())
            logger.info("[SQL] Query executed successfully")
            cols = [c[0] for c in cursor.description or ()]
            rows: list[dict[str, Any]] = []
            batch = getattr(self._settings, "sql_sync_batch", 500) or 500
            while True:
                chunk = cursor.fetchmany(batch)
                if not chunk:
                    break
                for row in chunk:
                    rows.append({col: self._result_value(row[i]) for i, col in enumerate(cols)})
            logger.info("[SQL] Records fetched: %d", len(rows))
            return rows
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def query(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        """Alias of :meth:`rows` for readability in callers."""
        return self.rows(sql, params)

    def exec_readonly(
        self,
        sql: str,
        params: Sequence[Any] | None = None,
        max_rows: int | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Execute a validated read-only SELECT with explicit bounds.

        Unlike :meth:`rows`, this applies a statement ``timeout`` (seconds) and
        caps the number of fetched rows to ``max_rows``. This is the only path
        the analytics pipeline uses for LLM-generated SQL so a runaway query can
        never hang the backend or flood the model with millions of rows.

        Returns ``{"columns": [...], "rows": [...], "truncated": bool}``.
        """
        from app.core.request_lifetime import TurnEnded, cancel_cursor, current

        self._assert_read_only(sql)
        if type(timeout) is not int or timeout <= 0:
            raise ValueError("Query timeout must be a positive integer.")
        limit = self._settings.sql_max_rows if max_rows is None else max_rows
        if type(limit) is not int or limit <= 0:
            raise ValueError("Row limit must be a positive integer.")
        conn = cursor = None
        stage = 'connection_boundary'
        lifetime = current()
        try:
            if lifetime:
                lifetime.check()
            conn = self._connect()
            if lifetime:
                lifetime.check()
            stage = 'query_timeout_setup'
            conn.timeout = timeout
            stage = 'cursor_setup'
            cursor = conn.cursor()
            with cancel_cursor(cursor):
                stage = 'query_execute'
                cursor.execute(sql, params or ())
                stage = 'result_fetch'
                cols = [c[0] for c in cursor.description or ()]
                rows: list[dict[str, Any]] = []
                truncated = False
                want = limit if limit is not None else 200
                while True:
                    if lifetime:
                        lifetime.check()
                    chunk = cursor.fetchmany(min(want, 1000))
                    if not chunk:
                        break
                    for row in chunk:
                        if limit is not None and len(rows) >= limit:
                            truncated = True
                            break
                        rows.append({col: self._result_value(row[i]) for i, col in enumerate(cols)})
                    if limit is not None and len(rows) >= limit:
                        truncated = True
                        break
            return {"columns": cols, "rows": rows, "truncated": truncated}
        except TurnEnded:
            raise
        except Exception as exc:
            if lifetime:
                lifetime.check()
            sql_failure(stage, exc)
            from app.sql_agent.failure_category import exception_category
            failure=RuntimeError("Read-only SQL execution failed.")
            failure.error_category=exception_category(exc,'sql')
            raise failure from None
        finally:
            for resource in (cursor, conn):
                if resource is not None:
                    try:
                        resource.close()
                    except Exception:  # noqa: BLE001 - preserve the primary error
                        logger.warning("[SQL] resource cleanup failed")

    def ping(self) -> dict:
        """Light connection test: SELECT 1. Returns status without throwing."""
        s = self._settings
        try:
            import pyodbc

            kwargs = self._build_conn_kwargs()
            conn_str = _build_connection_string(kwargs)
            conn = pyodbc.connect(conn_str, autocommit=False, readonly=True, timeout=int(s.sql_connect_timeout or 10))
            try:
                cur = conn.cursor()
                cur.execute("SELECT 1")
                cur.fetchone()
            finally:
                conn.close()
            logger.info("[SQL] Connection healthy (SELECT 1 ok)")
            return {"status": "ok", "host": s.sql_host, "port": s.sql_port, "database": s.sql_database, "auth": (s.sql_auth_mode or "windows")}
        except Exception as exc:  # noqa: BLE001
            status = _classify_error(exc)
            logger.error("[SQL] Connection failed: %s (%s)", _safe_error(exc, s), status)
            return {"status": status, "host": s.sql_host, "port": s.sql_port, "database": s.sql_database, "auth": (s.sql_auth_mode or "windows"), "detail": _safe_error(exc, s)}

    def _cache_ttl(self) -> float:
        return float(getattr(self._settings, "sql_schema_cache_ttl", 120) or 120)

    @staticmethod
    def _cache_get(key: str) -> Any | None:
        with _SCHEMA_CACHE_LOCK:
            item = _SCHEMA_CACHE.get(key)
            if item is None:
                return None
            expiry, value = item
            return value if time.monotonic() < expiry else None

    @staticmethod
    def _cache_put(key: str, value: Any, ttl: float) -> None:
        with _SCHEMA_CACHE_LOCK:
            _SCHEMA_CACHE[key] = (time.monotonic() + ttl, value)

    def ping_cached(self, ttl_seconds: float = 15.0) -> dict:
        """Reuse a recent read-only health probe for request/status checks.

        Query execution still opens its normal pooled ODBC connection; only the
        repeated ``SELECT 1`` diagnostic is cached so it cannot add connection
        latency to every chat request.
        """
        now = time.monotonic()
        with self._ping_lock:
            if self._ping_cache and now - self._ping_cache[0] < ttl_seconds:
                return dict(self._ping_cache[1])
            result = self.ping()
            self._ping_cache = (now, result)
            return dict(result)

    def _scope_prefix(self) -> str:
        """Datasource scope for cache identity (host only, never secrets).

        Two sources with the same database name must never share schema
        metadata in this process-wide cache.
        """
        try:
            return str(getattr(self._settings, "sql_host", "") or "").strip().lower()
        except Exception:  # noqa: BLE001 - best-effort scope only
            return ""

    def schema(self, table: str, database: str | None = None, schema: str | None = None) -> SqlTableInfo | None:
        """Read column names/types from INFORMATION_SCHEMA for a table.

        ``database`` may be given to inspect a table living in a different
        database than the connection default. ``schema`` defaults to ``dbo``.
        """
        key = f"schema::{self._scope_prefix()}::{database or ''}::{schema or 'dbo'}::{table.lower()}"
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        catalog = self._info_catalog(database)
        schema = schema or "dbo"
        sql = (
            "SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, IS_NULLABLE "
            f"FROM {catalog}.COLUMNS "
            "WHERE TABLE_NAME = ? AND TABLE_SCHEMA = ? ORDER BY ORDINAL_POSITION"
        )
        try:
            rows = self.rows(sql, [table, schema])
        except Exception as exc:  # noqa: BLE001
            logger.error("[SQL] Schema inspection failed for %s: %s", table, _safe_error(exc))
            return None
        columns = [
            {
                "name": r.get("COLUMN_NAME"),
                "type": r.get("DATA_TYPE"),
                "max_length": r.get("CHARACTER_MAXIMUM_LENGTH"),
                "nullable": (r.get("IS_NULLABLE") or "").lower() == "yes",
            }
            for r in rows
        ]
        log_name = f"{database}.{schema}.{table}" if database else f"{schema}.{table}"
        logger.info("[SQL] Schema loaded: %s columns=%d", log_name, len(columns))
        info = SqlTableInfo(table=table, database=database, schema=schema, columns=columns)
        self._cache_put(key, info, self._cache_ttl())
        return info

    def primary_keys(self, table: str, database: str | None = None, schema: str | None = None) -> list[str]:
        """Return the primary-key column names of a table (empty if none)."""
        key = f"pk::{self._scope_prefix()}::{database or ''}::{schema or 'dbo'}::{table.lower()}"
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        catalog = self._info_catalog(database)
        schema = schema or "dbo"
        sql = (
            f"SELECT KCU.COLUMN_NAME AS col "
            f"FROM {catalog}.TABLE_CONSTRAINTS TC "
            f"JOIN {catalog}.KEY_COLUMN_USAGE KCU "
            f"ON TC.CONSTRAINT_NAME = KCU.CONSTRAINT_NAME AND TC.TABLE_NAME = KCU.TABLE_NAME "
            "AND TC.TABLE_SCHEMA = KCU.TABLE_SCHEMA "
            f"WHERE TC.CONSTRAINT_TYPE = 'PRIMARY KEY' AND TC.TABLE_NAME = ? AND TC.TABLE_SCHEMA = ? "
            f"ORDER BY KCU.ORDINAL_POSITION"
        )
        try:
            rows = self.rows(sql, [table, schema])
            result = [r.get("col") for r in rows if r.get("col")]
        except Exception as exc:  # noqa: BLE001
            logger.error("[SQL] Primary-key lookup failed for %s: %s", table, _safe_error(exc))
            return []
        self._cache_put(key, result, self._cache_ttl())
        return result

    def list_tables(self, database: str | None = None, schema: str | None = None) -> list[str]:
        """List tables/views visible in the (default) database schema (default dbo)."""
        key = f"tables::{self._scope_prefix()}::{database or ''}::{schema or 'dbo'}"
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        catalog = self._info_catalog(database)
        schema = schema or "dbo"
        sql = (
            f"SELECT TABLE_NAME AS name FROM {catalog}.TABLES "
            "WHERE TABLE_TYPE IN ('BASE TABLE','VIEW') AND TABLE_SCHEMA = ? ORDER BY TABLE_NAME"
        )
        try:
            rows = self.rows(sql, [schema])
            result = [r.get("name") for r in rows if r.get("name")]
        except Exception as exc:  # noqa: BLE001
            logger.error("[SQL] Table listing failed: %s", _safe_error(exc))
            return []
        self._cache_put(key, result, self._cache_ttl())
        return result

    def resolve_table(self, table: str, database: str | None = None, schema: str | None = None) -> str:
        """Return the real (case-correct) table name, or the input if not found.

        Useful because ``INFORMATION_SCHEMA``/object names may differ in case
        from the configured value (e.g. ``incident`` -> ``Incident``).
        """
        names = self.list_tables(database=database, schema=schema)
        for n in names:
            if n.lower() == table.lower():
                return n
        return table

    def list_databases(self) -> list[str]:
        """Best-effort list of databases visible to the login."""
        sql = "SELECT name FROM sys.databases ORDER BY name"
        try:
            rows = self.rows(sql, [])
            return [r.get("name") for r in rows if r.get("name")]
        except Exception as exc:  # noqa: BLE001
            logger.error("[SQL] Database listing failed (likely no sys.databases permission): %s", _safe_error(exc))
            return []

    def qualified_table(self, table: str, database: str | None = None, schema: str | None = None) -> str:
        """Quote a table as [schema].[table] or [database].[schema].[table].

        The schema defaults to ``dbo``; the database part is only added when a
        non-default database is explicitly requested. This yields a valid
        3-part name that SQL Server resolves correctly (as database.schema.table
        rather than schema.table).
        """
        schema = schema or "dbo"
        parts = [self._quote_ident(schema), self._quote_ident(table)]
        if database:
            parts.insert(0, self._quote_ident(database))
        return ".".join(parts)

    @staticmethod
    def _info_catalog(database: str | None) -> str:
        if database:
            return "[" + database.replace("]", "]]") + "].INFORMATION_SCHEMA"
        return "INFORMATION_SCHEMA"


def verify_execution_connection(conn, settings: Settings, *, approved_sources=None) -> None:
    """Verify the approved SQL principal and effective read-only permissions."""
    from app.sql_agent.catalog import load_catalog
    if type(settings.sql_agent_timeout) is not int or settings.sql_agent_timeout <= 0:
        raise PermissionError('Invalid execution timeout.')
    conn.timeout = settings.sql_agent_timeout
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT DB_NAME(), USER_NAME(), IS_SRVROLEMEMBER('sysadmin')")
        row = cursor.fetchone()
        if row is None or row[0] != 'LunaGroup_MSCRM' or row[1] != 'lunatech_local_reader' or row[2] != 0:
            raise PermissionError('Approved read-only SQL identity is required.')
        cursor.execute("SELECT permission_name FROM sys.fn_my_permissions(NULL, 'SERVER')")
        if any(str(r[0]).upper() not in {'CONNECT SQL', 'VIEW ANY DATABASE'} for r in cursor.fetchall()):
            raise PermissionError('Unexpected SQL server permissions.')
        cursor.execute("SELECT permission_name FROM sys.fn_my_permissions(NULL, 'DATABASE')")
        allowed = {'CONNECT', 'VIEW ANY COLUMN ENCRYPTION KEY DEFINITION', 'VIEW ANY COLUMN MASTER KEY DEFINITION'}
        if any(str(r[0]).upper() not in allowed for r in cursor.fetchall()):
            raise PermissionError('Unexpected SQL database permissions.')
        cursor.execute('SELECT COUNT(*) FROM sys.database_role_members WHERE member_principal_id=USER_ID()')
        if cursor.fetchone()[0] != 0:
            raise PermissionError('Unexpected SQL database role.')
        catalog = load_catalog() if approved_sources is None else None
        sources = catalog['tables'] if catalog is not None else approved_sources
        for spec in sources.values():
            name = spec['schema'] + '.' + spec['physical_name']
            columns = {col.casefold() for col in spec['columns']}
            cursor.execute("SELECT permission_name, subentity_name FROM sys.fn_my_permissions(?, 'OBJECT')", (name,))
            seen = set()
            for permission, column in cursor.fetchall():
                if permission == 'SELECT' and column and column.casefold() in columns:
                    seen.add(column.casefold())
                elif permission == 'SELECT' and catalog is None:
                    # Native SELECT can cover a whole object. The prototype
                    # still projects only its separately approved columns.
                    if not column:
                        seen.update(columns)
                elif (permission=='SELECT' and (
                        (catalog.get('owner_decisions',{}).get('sales_read_v1')
                         and spec['physical_name'] in ('QuoteBase','QuoteDetailBase','SalesOrderBase','SalesOrderDetailBase','InvoiceBase','InvoiceDetailBase','ProductBase','TransactionCurrencyBase','OpportunityProductBase'))
                        or (spec['physical_name']=='OpportunityBase' and column and column.casefold()=='statecode')
                        or spec['physical_name'] in ('Incident', 'ActivityPointerBase')
                )):
                    # DBA rights may exceed the pinned application projection. SQL admission still enforces that projection.
                    if not column:seen.update(columns)
                    continue
                elif permission != 'VIEW DEFINITION':
                    raise PermissionError('Unexpected source or column permissions.')
            if seen != columns:
                raise PermissionError('Approved SQL column permissions are incomplete.')
    finally:
        try:
            cursor.close()
        except Exception:
            logger.warning('[SQL] execution permission cursor cleanup failed')

def verify_owner_readonly_surface(conn):
    """Continuous owner mode: inspect effective rights, never attempt a write.

    The existing server/database/role and approved-column checks run first.
    This supplements them for impersonated identities, schema privileges and
    visible user objects/procedures in the current CRM database only.
    """
    cursor = conn.cursor()
    try:
        cursor.execute('SELECT ORIGINAL_LOGIN(), SUSER_SNAME(), USER_NAME(), DB_NAME()')
        row = cursor.fetchone()
        if (row is None or any(str(row[i]).casefold() != 'lunatech_local_reader' for i in (0,1,2))
                or row[3] != 'LunaGroup_MSCRM'):
            raise PermissionError('SQL_OWNER_IDENTITY_NOT_APPROVED')
        cursor.execute("SELECT TOP (1) 1 FROM sys.schemas AS s "
            "CROSS APPLY sys.fn_my_permissions(QUOTENAME(s.name), 'SCHEMA') AS p "
            "WHERE p.permission_name NOT IN ('VIEW DEFINITION')")
        if cursor.fetchone() is not None:
            raise PermissionError('SQL_OWNER_SCHEMA_PERMISSION_NOT_READONLY')
        cursor.execute("SELECT TOP (1) 1 FROM sys.objects AS o "
            "CROSS APPLY sys.fn_my_permissions(QUOTENAME(SCHEMA_NAME(o.schema_id))+'.'+QUOTENAME(o.name), 'OBJECT') AS p "
            "WHERE o.is_ms_shipped=0 AND p.permission_name IN "
            "('INSERT','UPDATE','DELETE','ALTER','CONTROL','EXECUTE','TAKE OWNERSHIP','IMPERSONATE')")
        if cursor.fetchone() is not None:
            raise PermissionError('SQL_OWNER_OBJECT_WRITE_OR_EXECUTE_PERMISSION')
    finally:
        cursor.close()


class SqlAgentReadOnlyClient(SqlClient):
    """SQL_AGENT never falls back to the administrative project connection."""

    @staticmethod
    def _result_value(value):
        from decimal import Decimal
        return format(value,'f') if isinstance(value,Decimal) else _coerce(value)

    def _prepare_execution_connection(self, connection):
        """Owner entrypoint wraps native cursors before permission SQL too."""
        return connection

    def _verify_execution_connection(self, connection):
        verify_execution_connection(connection, self._settings)

    def _connect(self):
        import pyodbc
        value = self._settings.sql_agent_readonly_dsn
        if not isinstance(value, str) or not value.strip():
            raise PermissionError('SQL_AGENT_READONLY_DSN is required.')
        if type(self._settings.sql_connect_timeout) is not int or self._settings.sql_connect_timeout <= 0:
            raise ValueError('Invalid execution connection timeout.')
        conn = None
        stage = 'connection_open'
        try:
            conn = pyodbc.connect(value, autocommit=False, readonly=True,
                                  timeout=self._settings.sql_connect_timeout)
            conn = self._prepare_execution_connection(conn)
            stage = 'permission_verification'
            from app.sql_agent.sql_budget import sql_category
            with sql_category('preflight'):
                self._verify_execution_connection(conn)
            return conn
        except Exception as exc:
            sql_failure(stage, exc)
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    logger.warning('[SQL] execution connection cleanup failed')
            error=PermissionError('Approved read-only SQL connection could not be verified.')
            messages={'Approved read-only SQL identity is required.':'SQL_OWNER_IDENTITY_NOT_APPROVED',
                'Unexpected SQL server permissions.':'SQL_SERVER_PERMISSION_NOT_READONLY',
                'Unexpected SQL database permissions.':'SQL_DATABASE_PERMISSION_NOT_READONLY',
                'Unexpected SQL database role.':'SQL_DATABASE_ROLE_NOT_APPROVED',
                'Unexpected source or column permissions.':'SQL_COLUMN_PERMISSION_NOT_APPROVED',
                'Approved SQL column permissions are incomplete.':'SQL_COLUMN_PERMISSION_INCOMPLETE'}
            error.verification_code=messages.get(str(exc)) if isinstance(exc,PermissionError) else None
            raise error from None


def _build_connection_string(kwargs: dict) -> str:
    """Assemble a pyodbc connection string from keyword parts."""
    parts = []
    for k, v in kwargs.items():
        parts.append(f"{k}={{{v}}}" if k in ("driver",) else f"{k}={v}")
    return ";".join(parts)


def _parse_conn_str(conn_str: str) -> dict:
    out = {}
    for chunk in conn_str.split(";"):
        if "=" in chunk:
            k, _, v = chunk.partition("=")
            out[k.strip().lower()] = v.strip()
    return out


def _coerce(value: Any) -> Any:
    """Cast SQL Server types (e.g. decimal) to JSON/Python-friendly values."""
    if value is None:
        return None
    try:
        import datetime

        if isinstance(value, (datetime.datetime, datetime.date)):
            return value.isoformat()
        if isinstance(value, (bytes, bytearray)):
            return value.decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    # Decimal -> float (numbers will serialize to JSON cleanly).
    if hasattr(value, "__class__") and value.__class__.__name__ == "Decimal":
        try:
            return float(value)
        except Exception:  # noqa: BLE001
            return str(value)
    return value


_INTERNAL_EXC = ReadOnlyViolationError


def _classify_error(exc: BaseException) -> str:
    """Map a pyodbc exception to a short, human-readable category."""
    low = f"{type(exc).__name__} {exc}".lower()
    if "28000" in low or "login" in low or "authentication" in low or "ear2" in low or "18456" in low:
        return "authentication_failed"
    if "timeout" in low or "00000" in low and "timeout" in low:
        return "connection_timeout"
    if "refused" in low or "could not open a connection" in low or "10061" in low:
        return "connection_refused"
    if "database" in low and "cannot be opened" in low:
        return "database_not_found"
    if "table" in low or "invalid object" in low or "208" in low:
        return "table_not_found"
    if "driver" in low and "not found" in low or "im002" in low:
        return "driver_not_found"
    return "unknown_error"


def _safe_error(exc: BaseException, s: Settings | None = None) -> str:
    """Human-readable error with any secret redacted."""
    msg = str(exc).strip() or type(exc).__name__
    if s and s.sql_password:
        msg = msg.replace(s.sql_password, "***")
    return msg[:1200]
