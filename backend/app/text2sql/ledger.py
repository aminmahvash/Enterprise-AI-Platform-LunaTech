"""Durable reservation before each live outbound operation."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

LIMITS = {"sql": 20_000, "provider": 10_000}
WIRE_MISSION = "text2sql-wire-20261110"


class BudgetError(RuntimeError):
    pass


class Ledger:
    def __init__(self, path: Path):
        self.path = path.resolve()

    def provision(self):
        # Only the one-time provisioning command calls this. A missing/corrupt
        # ledger in serve mode stops dispatch rather than creating a new budget.
        with self.path.open("xb"):
            pass
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("CREATE TABLE quota (kind TEXT PRIMARY KEY, used INT NOT NULL, ceiling INT NOT NULL)")
            conn.executemany("INSERT INTO quota VALUES (?, 0, ?)", LIMITS.items())
            conn.execute("""CREATE TABLE attempt (
                id INTEGER PRIMARY KEY, kind TEXT NOT NULL, stage TEXT NOT NULL,
                request_id TEXT NOT NULL, utc TEXT DEFAULT CURRENT_TIMESTAMP)""")

    def _open(self):
        return closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=3))

    @staticmethod
    def _check(conn):
        rows = conn.execute("SELECT kind, used, ceiling FROM quota").fetchall()
        if (len(rows) != len(LIMITS) or any(LIMITS.get(k) != cap or type(used) is not int
                                           or not 0 <= used <= cap for k, used, cap in rows)):
            raise BudgetError("budget_unavailable")
        return {k: used for k, used, _ in rows}

    def usage(self):
        try:
            with self._open() as conn:
                return self._check(conn)
        except sqlite3.Error:
            raise BudgetError("budget_unavailable") from None

    def reserve(self, kind, stage, request_id):
        try:
            with self._open() as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                if self._check(conn)[kind] >= LIMITS[kind]:
                    raise BudgetError("budget_exhausted")
                conn.execute("UPDATE quota SET used=used+1 WHERE kind=?", (kind,))
                conn.execute("INSERT INTO attempt(kind,stage,request_id) VALUES (?,?,?)", (kind, stage, request_id))
        except sqlite3.Error:
            raise BudgetError("budget_unavailable") from None


def open_wire_ledger(folder):
    """Create the independent mission once. A missing issued ledger fails closed."""
    from app.sql_agent.owner_enrollment import protect_folder, private_acl

    if folder.exists():
        private_acl(folder)
    else:
        protect_folder(folder)
    ledger = Ledger(folder / "budget.sqlite3")
    issued = folder / "issued"
    try:
        if not ledger.path.exists():
            with issued.open("x", encoding="ascii") as stream:
                stream.write(WIRE_MISSION)
            ledger.provision()
        if issued.read_text(encoding="ascii") != WIRE_MISSION:
            raise BudgetError("budget_unavailable")
    except OSError:
        raise BudgetError("budget_unavailable") from None
    ledger.usage()
    return ledger
