"""Explicit offline doubles used by 18006 until a live scope is authorized."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import sqlglot
from sqlglot import exp

from app.providers.base import ModelResponse
from app.text2sql.reader import ReadError, Result, normalize_company

ALPHA = "80000000-0000-0000-0000-000000000001"
BETA = "80000000-0000-0000-0000-000000000002"
THIRD = "80000000-0000-0000-0000-000000000003"

ROWS = {
    "Account": [
        (ALPHA, "شرکت نمونه آلفا", 0, "021-00000001", None, None, "021-00000009"),
        (BETA, "شرکت نمونه بتا", 0, "021-00000002", None, None, None),
        (THIRD, "شرکت گاما", 1, None, None, None, None),
    ],
    "Contact": [
        ("mock-contact-1", "مخاطب آزمایشی آلفا", ALPHA, 1, "021-00000011", None, None, "0900-000-0001"),
        ("mock-contact-2", "مخاطب آزمایشی بتا", BETA, 1, "021-00000012", None, None, "0900-000-0002"),
        ("mock-contact-3", "والد از نوع دیگر", ALPHA, 2, "021-00000099", None, None, None),
    ],
    "Incident": [
        ("mock-case-1", "FIX-001", ALPHA, 1, 0, "2026-10-01T08:00:00"),
        ("mock-case-2", "FIX-002", ALPHA, 1, 1, "2026-10-02T08:00:00"),
        ("mock-case-3", "FIX-003", BETA, 1, 0, "2026-10-03T08:00:00"),
        ("mock-case-4", "FIX-004", ALPHA, 2, 1, "2026-10-04T08:00:00"),
    ],
    "InvoiceBase": [
        ("mock-invoice-1", "FIX-INV-1", ALPHA, 1, 2000),
        ("mock-invoice-2", "FIX-INV-2", BETA, 1, 4500),
        ("mock-invoice-3", "FIX-INV-3", ALPHA, 1, 3000),
    ],
    "OpportunityBase": [
        ("mock-opp-1", "فرصت اول آزمایشی", 1, 5500),
        ("mock-opp-2", "فرصت دوم آزمایشی", 2, 7500),
        ("mock-opp-3", "فرصت بسته آزمایشی", 3, 9000),
    ],
}


def connection(installation):
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("ATTACH DATABASE ':memory:' AS dbo")
        for spec in installation.sources.values():
            types = {"int": "INTEGER", "decimal": "DECIMAL", "nvarchar": "TEXT",
                     "uniqueidentifier": "TEXT", "datetime": "TEXT"}
            fields = ", ".join(f"[{name}] {types[field['type']]}"
                               + (" PRIMARY KEY" if name == spec["key"] else "")
                               for name, field in spec["columns"].items())
            table = spec["table"]
            conn.execute(f"CREATE TABLE dbo.[{table}] ({fields})")
            markers = ", ".join("?" for _ in spec["columns"])
            conn.executemany(f"INSERT INTO dbo.[{table}] VALUES ({markers})", ROWS[table])
        conn.execute("PRAGMA query_only=ON")
        return conn
    except Exception:
        conn.close()
        raise


class FixtureReader:
    live = False

    def __init__(self, installation):
        self.installation = installation

    def execute(self, query, request_id, *, stage="query", timeout=5, limit=200):
        try:
            tree = sqlglot.parse_one(query.sql, read="tsql")
            tree = tree.transform(lambda node: exp.Literal.string(node.this) if isinstance(node, exp.National) else node)
            sql = tree.sql(dialect="sqlite")
            params = query.params
            if query.names and set(query.names) == {"company_pattern"}:
                # SQL Server LIKE and SQLite GLOB both support these bracket classes.
                import re

                sql = sql.replace(" LIKE ?", " GLOB ?")
                params = tuple(re.sub(r"\[[^\]]+\]|%", lambda m: "*" if m[0] == "%" else m[0],
                                      value.replace("*", "[*]").replace("?", "[?]")) for value in params)
            with closing(connection(self.installation)) as conn:
                cursor = conn.execute(sql, params)
                columns = [item[0] for item in cursor.description]
                rows = cursor.fetchmany(limit + 1)
            return Result(columns, [list(row) for row in rows[:limit]], len(rows) > limit)
        except (sqlite3.Error, sqlglot.errors.SqlglotError):
            raise ReadError("execution") from None


PHONES = (
    "SELECT a.Telephone1 AS CompanyPhone1, a.Telephone2 AS CompanyPhone2, "
    "a.Telephone3 AS CompanyPhone3, a.Fax AS CompanyFax, c.FullName AS ContactName, "
    "c.Telephone1 AS ContactPhone1, c.Telephone2 AS ContactPhone2, "
    "c.Telephone3 AS ContactPhone3, c.MobilePhone AS ContactMobile "
    "FROM dbo.Account AS a LEFT JOIN dbo.Contact AS c "
    "ON a.AccountId = c.ParentCustomerId AND c.ParentCustomerIdType = 1"
)


class FixtureModel:
    """Deterministic fake, with no token counts and no network."""
    def generate(self, payload, stage, request_id):
        question = normalize_company(payload["question"])
        action = "query"
        reason = None
        names = ["account"]
        company = next((name for name in ("آلفا", "بتا", "گاما", "نمونه") if name in question), None)
        current = any(word in question for word in ("اینشرکت", "اینمشتری", "شماره‌هاش", "شمارههاش",
                                                     "تیکتهایش", "مخاطب‌هایش", "مخاطبهایش"))
        scope = "named" if company else "current" if current else "global"
        params = {}
        sql = ""
        if "شماره" in question or "فکس" in question or "تلفن" in question:
            names, action, sql = ["account", "contact"], "company_phones", PHONES
        elif "مخاطب" in question:
            names, sql = ["contact"], "SELECT c.FullName FROM dbo.Contact c ORDER BY c.FullName"
        elif "فاکتور" in question:
            names = ["invoice"]
            if "بیشترین" in question:
                sql = "SELECT MAX(i.TotalAmount) AS MaxAmount FROM dbo.InvoiceBase i"
            else:
                sql = "SELECT i.InvoiceNumber, i.TotalAmount FROM dbo.InvoiceBase i ORDER BY i.InvoiceNumber"
        elif "فرصت" in question:
            names = ["opportunity"]
            params = {"p1": 1, "p2": 2}
            if "بزرگ" in question or "بیشترین" in question:
                sql = ("SELECT TOP 1 o.Name, o.EstimatedValue FROM dbo.OpportunityBase o "
                       "WHERE o.StatusCode IN (:p1, :p2) ORDER BY o.EstimatedValue DESC, o.OpportunityId")
            else:
                sql = "SELECT COUNT_BIG(*) AS OpportunityCount FROM dbo.OpportunityBase o WHERE o.StatusCode IN (:p1, :p2)"
        elif "تیکت" in question and "بیشترین" in question:
            names = ["incident", "account"]
            sql = ("SELECT TOP 1 a.Name, COUNT_BIG(*) AS TicketCount FROM dbo.Incident i "
                   "JOIN dbo.Account a ON i.CustomerId = a.AccountId AND i.CustomerIdType = 1 "
                   "GROUP BY a.Name, a.AccountId ORDER BY TicketCount DESC, a.AccountId")
        elif "تیکت" in question:
            names = ["incident"]
            where = " WHERE i.StateCode = :p1" if "باز" in question else ""
            params = {"p1": 0} if where else {}
            if "چند" in question or "تعداد" in question:
                sql = "SELECT COUNT_BIG(*) AS TicketCount FROM dbo.Incident i" + where
            else:
                sql = "SELECT i.TicketNumber, i.StateCode FROM dbo.Incident i" + where + " ORDER BY i.TicketNumber"
        elif "فعال" in question:
            params = {"p1": 1 if "غیرفعال" in question else 0}
            sql = "SELECT a.Name, a.StateCode FROM dbo.Account a WHERE a.StateCode = :p1 ORDER BY a.Name"
        elif company or current:
            sql = "SELECT a.Name FROM dbo.Account a"
        else:
            reason = "definition"
        if stage == "plan":
            answer = dict(sources=names, scope=scope, company_name=company, purpose=action, reason=reason)
        else:
            answer = dict(sql=sql, parameters=params, reason=reason)
        return ModelResponse(json.dumps(answer, ensure_ascii=False), None, "fixture", "fixture")
