"""End-to-end test for the generic SQL-table -> RAG pipeline.

Run on the machine that can reach the SQL Server (uses the project venv):

    backend\\.venv\\Scripts\\python.exe backend\\test_rag_sql.py
    backend\\.venv\\Scripts\\python.exe backend\\test_rag_sql.py --table incident --database "<db>"

Flow it exercises (the phase validation target is ``incident``):
    1. connect (read-only) to SQL Server
    2. read schema + rows of the table
    3. turn rows into documents, chunk
    4. embed + store into the vector DB
    5. ask a Persian question
    6. retrieve top-K chunks and produce a Persian answer (or an honest
       "not enough data" message if the data cannot answer)

It never prints secrets, only SET/MISSING markers.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

sys.path.insert(0, ".")

from app.core.config import get_settings
from app.core.logging_setup import setup_logging
from app.services.table_rag_service import TableRagService

setup_logging()
logger = logging.getLogger("test_rag")


def main() -> int:
    parser = argparse.ArgumentParser(description="Test generic SQL->RAG pipeline")
    parser.add_argument("--database", default=None, help="database name (default: from .env)")
    parser.add_argument("--table", default=None, help="table name (default: from .env, incident)")
    parser.add_argument("--query", default=None, help="Persian question (custom)")
    parser.add_argument("--embed-only", action="store_true", help="only index, do not ask")
    parser.add_argument("--list-tables", action="store_true", help="list visible tables and exit")
    args = parser.parse_args()

    settings = get_settings()
    service = TableRagService(settings)

    if args.list_tables:
        from app.sql.client import SqlClient

        client = SqlClient(settings)
        print("== SQL status ==")
        print(client.ping())
        print("\n== Databases (if permitted) ==")
        print(client.list_databases() or "(not permitted)")
        print("\n== Tables in default DB ==")
        print(client.list_tables(args.database or None) or "(none / not permitted)")
        return 0

    pinger = service._sql().ping()
    print("== SQL Server ==")
    for k, v in pinger.items():
        print(f"  {k}: {v}")

    print(f"\n== Indexing table: database={args.database or '(default)'} table={args.table or '(default)'} ==")
    t0 = time.perf_counter()
    res = service.index_table(database=args.database, table=args.table, force=True)
    print(f"  records={res.records} documents={res.documents} chunks={res.chunks} "
          f"full={res.full} in {(time.perf_counter() - t0):.2f}s")
    print("  message:", res.message)

    if args.embed_only:
        return 0

    question = args.query or "آخرین مشکلات ثبت‌شده مشتریان چه بوده و کدام موارد نیاز به پیگیری دارند؟"
    print(f"\n== Query: {question} ==")
    t0 = time.perf_counter()
    qr = service.query(question, database=args.database, table=args.table)
    dt = time.perf_counter() - t0
    print(f"  retrieved={qr.retrieved_count} in {dt:.2f}s provider={qr.provider} model={qr.model}")
    print("\n=======================================")
    print(qr.answer)
    print("=======================================")
    if qr.sources:
        print("\n== Sources ==")
        for s in qr.sources[:10]:
            print(f"  - {s.get('table')} record_id={s.get('record_id')} score={round(s.get('distance'), 4) if s.get('distance') is not None else None} :: {s.get('text')[:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
