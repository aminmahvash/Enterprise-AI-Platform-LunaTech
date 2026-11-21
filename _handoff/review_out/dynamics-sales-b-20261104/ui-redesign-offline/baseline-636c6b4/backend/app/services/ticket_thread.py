"""Deterministic, read-only ticket-thread tools (no LLM).

Answers «تیکت CAS-… چه شد؟» / «جواب‌های تیکت CAS-…» by returning the ticket
header plus the merged, chronological reply thread. Every ObjectTypeCode and
the reply ActivityTypeCode include-list come from :mod:`app.sql_agent.catalog`;
no number is hard-coded in this file.

Thread composition (all free-text masked + HTML-stripped):

  * Header -- the incident row (TicketNumber/Title/CreatedOn/decoded status +
    OwnerName/CustomerName), unchanged from the existing incident view.
  * Body   -- AnnotationBase.NoteText (ObjectId=IncidentId, ObjectTypeCode=112)
    + ActivityPointerBase.Subject/Description (RegardingObjectId=IncidentId,
    RegardingObjectTypeCode=112, ActivityTypeCode in the reply include-list),
    merged into ONE list sorted by CreatedOn ascending, capped at 20 rows
    (oldest dropped first when overflowing).
"""

from __future__ import annotations

from typing import Any

from app.core.config import Settings, get_settings
from app.sql.client import SqlClient
from app.sql_agent import catalog
from app.services.company_360 import strip_html, truncate_text
from app.services.incident_sql import mask_secrets

MAX_THREAD_ROWS = 20


class TicketThreadService:
    def __init__(self, settings: Settings | None = None, client: SqlClient | None = None) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def _sql(self) -> SqlClient:
        if self._client is None:
            self._client = SqlClient(self._settings)
        return self._client

    def _db(self) -> str:
        return (self._settings.sql_default_database or self._settings.sql_database or "").strip()

    @staticmethod
    def _q(ident: str) -> str:
        return "[" + ident.replace("]", "]]") + "]"

    def _qualified(self, table_key: str) -> str:
        phys = catalog.physical_name(table_key)
        db = self._db()
        parts = ["dbo", phys]
        if db:
            parts = [db, "dbo", phys]
        return ".".join(self._q(p) for p in parts)

    def _read(self, sql: str, params: list[Any] | None = None, max_rows: int | None = None) -> list[dict]:
        result = self._sql().exec_readonly(
            sql, params=params, max_rows=max_rows, timeout=self._settings.sql_query_timeout,
        )
        return result.get("rows", [])

    def ticket(self, ticket_number: str) -> dict[str, Any] | None:
        inc = self._qualified("incident")
        sql = (
            f"SELECT TOP 1 IncidentId AS [incident_id], TicketNumber AS [ticket], "
            f"Title AS [title], CreatedOn AS [created], StatusCode AS [status_code], "
            f"OwnerIdName AS [owner], CustomerIdName AS [customer] "
            f"FROM {inc} WHERE TicketNumber = ?"
        )
        rows = self._read(sql, params=[ticket_number], max_rows=1)
        return rows[0] if rows else None

    def annotations(self, incident_id: str) -> list[dict]:
        ann = self._qualified("annotation")
        obj_code = catalog.object_type_code("incident")  # 112
        sql = (
            f"SELECT Subject AS [subject], NoteText AS [note], CreatedOn AS [created] "
            f"FROM {ann} WHERE ObjectId = ? AND ObjectTypeCode = ?"
        )
        rows = self._read(sql, params=[incident_id, obj_code], max_rows=MAX_THREAD_ROWS)
        out = []
        for r in rows:
            subject = strip_html(r.get("subject"))
            note = strip_html(r.get("note"))
            text = " ".join(x for x in (subject, note) if x)
            out.append({"source": "یادداشت", "text": text, "created": str(r.get("created") or "")})
        return out

    def activities(self, incident_id: str) -> list[dict]:
        ap = self._qualified("activitypointer")
        inc_code = catalog.object_type_code("incident")  # 112
        reply_codes = catalog.reply_activity_type_codes()
        if not reply_codes:
            return []
        in_list = ",".join("?" for _ in reply_codes)
        sql = (
            f"SELECT Subject AS [subject], Description AS [description], CreatedOn AS [created] "
            f"FROM {ap} WHERE RegardingObjectId = ? AND RegardingObjectTypeCode = ? "
            f"AND ActivityTypeCode IN ({in_list})"
        )
        rows = self._read(sql, params=[incident_id, inc_code, *reply_codes], max_rows=MAX_THREAD_ROWS)
        out = []
        for r in rows:
            subject = strip_html(r.get("subject"))
            description = strip_html(r.get("description"))
            text = " ".join(x for x in (subject, description) if x)
            out.append({"source": "فعالیت", "text": text, "created": str(r.get("created") or "")})
        return out

    def status_label(self, status_code: int | None) -> str:
        """Approved-language status label (1065, 1033 only, stable tie-break).

        Coherent with the shared full-map contract: selection filters to
        the approved set, never ranks disallowed languages into the result.
        """
        if status_code is None:
            return ""
        cfg = catalog.optionset("incident_status")
        obj_code = catalog.object_type_code(cfg.get("object_type") or "incident")
        attr_name = cfg.get("attribute") or "statuscode"
        sm = self._qualified("stringmap")
        sql = (
            f"SELECT TOP 1 Value AS [v] FROM {sm} "
            f"WHERE ObjectTypeCode = ? AND AttributeName = ? AND AttributeValue = ? AND LangId IN (1065, 1033) "
            f"ORDER BY CASE WHEN LangId = 1065 THEN 0 WHEN LangId = 1033 THEN 1 ELSE 2 END, LangId, Value"
        )
        rows = self._read(sql, params=[obj_code, attr_name, int(status_code)], max_rows=1)
        return str((rows[0].get("v") if rows else None) or "")

    def build(self, ticket_number: str) -> dict[str, Any] | None:
        ticket = self.ticket(ticket_number)
        if not ticket:
            return None
        incident_id = ticket["incident_id"]

        thread = self.annotations(incident_id) + self.activities(incident_id)
        thread.sort(key=lambda r: r.get("created") or "")

        # Cap at 20 rows, oldest dropped first (keep the latest 20).
        if len(thread) > MAX_THREAD_ROWS:
            thread = thread[-MAX_THREAD_ROWS:]

        return {
            "ticket": {
                "ticket": mask_secrets(ticket.get("ticket")),
                "title": mask_secrets(strip_html(ticket.get("title"))),
                "created": str(ticket.get("created") or "")[:10],
                "status": self.status_label(ticket.get("status_code")),
                "owner": mask_secrets(ticket.get("owner")),
                "customer": mask_secrets(ticket.get("customer")),
            },
            "thread": [
                {
                    "source": r["source"],
                    "text": mask_secrets(r["text"]),
                    "created": r["created"][:10],
                }
                for r in thread
            ],
        }


def format_ticket_thread(result: dict[str, Any]) -> str:
    """Render the ticket header + merged reply thread as Persian prose."""
    ticket = result.get("ticket") or {}
    tno = ticket.get("ticket") or "نامشخص"
    status = ticket.get("status") or ""
    lines: list[str] = [f"تیکت «{tno}»:"]
    if ticket.get("title"):
        lines.append(f"عنوان: {truncate_text(ticket['title'])}")
    if ticket.get("created"):
        lines.append(f"تاریخ ثبت: {ticket['created']}")
    if status:
        lines.append(f"وضعیت: {status}")
    if ticket.get("owner"):
        lines.append(f"مالک: {ticket['owner']}")
    if ticket.get("customer"):
        lines.append(f"مشتری: {ticket['customer']}")

    thread = result.get("thread") or []
    if thread:
        lines.append("پاسخ‌ها و فعالیت‌های تیکت:")
        for index, row in enumerate(thread, start=1):
            source = row.get("source") or ""
            text = truncate_text(row.get("text") or "")
            created = row.get("created") or ""
            lines.append(f"{index}) [{source}] {created} — {text}" if text else f"{index}) [{source}] {created}")
    else:
        lines.append("برای این تیکت پاسخی ثبت نشده است")

    lines.append("منبع: SQL Server / incident")
    return "\n".join(lines)

