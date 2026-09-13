"""Deterministic, read-only Company 360-card tools (no LLM).

Answers «اطلاعات شرکت X» / «وضعیت شرکت X» / «شرکت X چطوره؟» by assembling a
fixed card from the CRM base tables, reading every entity/ObjectTypeCode and
the incident->customer polymorphic mapping from :mod:`app.sql_agent.catalog`.

Sections (all capped, all free-text masked, no HTML, 0 LLM):

  * Company card   -- Account ``Name``/``Telephone1``/``Address1_City``.
  * Tickets        -- total count (dual Account|Contact join, so contact-owned
                      tickets are not missed) + last 5 decoded rows.
  * Contacts       -- count + first 5 (``FullName``/``Telephone1``) via
                      ``ParentCustomerId``.
  * Latest activity-- best-effort (``RegardingObjectTypeCode`` = account), cap 3,
                      omitted silently when empty.

If the account is not found the caller renders «پیدا نشد»; an empty *section*
is omitted rather than shown as an empty header.
"""

from __future__ import annotations

import re
from typing import Any

from app.core.config import Settings, get_settings
from app.sql.client import SqlClient
from app.sql_agent import catalog
from app.services.incident_sql import mask_secrets


_ROWS_CAP = 5
_ACTIVITY_CAP = 3

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HTML_ENTITY_RE = re.compile(r"&(?:nbsp|#160|#x00a0);", re.IGNORECASE)


def strip_html(value: Any) -> str:
    """Remove simple HTML tags/entities from a CRM free-text cell.

    Deliberately conservative (no new dependency): only tag/entity removal, no
    entity decoding beyond the non-breaking space. Anything more complex is
    left as-is rather than mangled.
    """
    text = "" if value is None else str(value)
    text = _HTML_TAG_RE.sub(" ", text)
    text = _HTML_ENTITY_RE.sub(" ", text)
    return " ".join(text.split())


# Bug 5 (batch 4.1): cap free text so a giant ActivityPointer/Annotation cell
# can't flood an answer. Apply AFTER masking.
FREE_TEXT_CAP = 300


def truncate_text(value: Any, cap: int = FREE_TEXT_CAP) -> str:
    text = "" if value is None else str(value)
    if len(text) <= cap:
        return text
    return text[:cap].rstrip() + "…"


class Company360Service:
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

    # ------------------------------------------------------------- resolution
    def resolve_account(self, name: str) -> dict[str, Any] | None:
        """One Account row via parameterized ``LIKE N'%name%'`` on ``Account.Name``.

        Both prefix and suffix are tolerated (substring match), exactly like the
        owner/customer LIKE in :mod:`app.services.incident_sql`. Full name is
        matched, never truncated, so «نیرو فراب پاسارگاد» resolves the same as
        «نیرو فراب».
        """
        normalized = " ".join((name or "").split())
        if not normalized:
            return None
        acc = self._qualified("account")
        sql = (
            f"SELECT TOP 1 AccountId AS [account_id], Name AS [name], "
            f"Telephone1 AS [telephone], Address1_City AS [city] "
            f"FROM {acc} WHERE Name LIKE ? ORDER BY Name"
        )
        rows = self._read(sql, params=[f"%{normalized}%"], max_rows=1)
        return rows[0] if rows else None

    def _ticket_filter(self) -> tuple[str, list[Any]]:
        """Half-open incident filter: account-owned OR account's contacts.

        Uses a parameterised subquery on Contact.ParentCustomerId so the 24
        contact-owned tickets (CustomerIdType=2) are never missed.
        """
        inc = self._qualified("incident")
        contact = self._qualified("contact")
        type_col = catalog.incident_customer_type_column()  # CustomerIdType
        return (
            f"(i.{type_col} = 1 AND i.CustomerId = ?) OR "
            f"(i.{type_col} = 2 AND i.CustomerId IN (SELECT ContactId FROM {contact} WHERE ParentCustomerId = ?))",
            [],
        )

    # --------------------------------------------------------------- tickets
    def ticket_count(self, account_id: str) -> int:
        inc = self._qualified("incident")
        contact = self._qualified("contact")
        type_col = catalog.incident_customer_type_column()
        sql = (
            f"SELECT COUNT(*) AS [c] FROM {inc} i WHERE "
            f"(i.{type_col} = 1 AND i.CustomerId = ?) OR "
            f"(i.{type_col} = 2 AND i.CustomerId IN "
            f"(SELECT ContactId FROM {contact} WHERE ParentCustomerId = ?))"
        )
        rows = self._read(
            sql, params=[account_id, account_id], max_rows=1,
        )
        return int((rows[0].get("c") if rows else None) or 0)

    def latest_tickets(self, account_id: str, limit: int = _ROWS_CAP) -> list[dict]:
        inc = self._qualified("incident")
        contact = self._qualified("contact")
        type_col = catalog.incident_customer_type_column()
        sql = (
            f"SELECT TOP {int(limit)} i.TicketNumber AS [ticket], i.Title AS [title], "
            f"i.CreatedOn AS [created], i.StatusCode AS [status_code] "
            f"FROM {inc} i WHERE "
            f"(i.{type_col} = 1 AND i.CustomerId = ?) OR "
            f"(i.{type_col} = 2 AND i.CustomerId IN "
            f"(SELECT ContactId FROM {contact} WHERE ParentCustomerId = ?)) "
            f"ORDER BY i.CreatedOn DESC"
        )
        rows = self._read(sql, params=[account_id, account_id], max_rows=int(limit))
        return rows

    # ---------------------------------------------------------------- contacts
    def contacts(self, account_id: str, limit: int = _ROWS_CAP) -> list[dict]:
        contact = self._qualified("contact")
        sql = (
            f"SELECT TOP {int(limit)} FullName AS [fullname], Telephone1 AS [telephone] "
            f"FROM {contact} WHERE ParentCustomerId = ? ORDER BY FullName"
        )
        rows = self._read(sql, params=[account_id], max_rows=int(limit))
        return rows

    def contact_count(self, account_id: str) -> int:
        contact = self._qualified("contact")
        sql = f"SELECT COUNT(*) AS [c] FROM {contact} WHERE ParentCustomerId = ?"
        rows = self._read(sql, params=[account_id], max_rows=1)
        return int((rows[0].get("c") if rows else None) or 0)

    # --------------------------------------------------------- latest activity
    def latest_activities(self, account_id: str, limit: int = _ACTIVITY_CAP) -> list[dict]:
        ap = self._qualified("activitypointer")
        account_code = catalog.object_type_code("account")  # 1
        sql = (
            f"SELECT TOP {int(limit)} Subject AS [subject], Description AS [description], "
            f"CreatedOn AS [created] FROM {ap} "
            f"WHERE RegardingObjectTypeCode = ? AND RegardingObjectId = ? "
            f"ORDER BY CreatedOn DESC"
        )
        rows = self._read(sql, params=[account_code, account_id], max_rows=int(limit))
        return rows

    # ----------------------------------------------------------- opportunities
    def opportunity_count(self, account_id: str) -> int:
        """Count opportunities where CustomerId = account_id."""
        opp = self._qualified("opportunity")
        sql = f"SELECT COUNT(*) AS [c] FROM {opp} WHERE CustomerId = ?"
        rows = self._read(sql, params=[account_id], max_rows=1)
        return int((rows[0].get("c") if rows else None) or 0)

    def latest_opportunities(self, account_id: str, limit: int = 3) -> list[dict]:
        """Latest opportunities for account with status labels and value handling."""
        opp = self._qualified("opportunity")
        sql = (
            f"SELECT TOP {int(limit)} OpportunityId AS [opportunity_id], Name AS [name], "
            f"StatusCode AS [status_code], EstimatedValue AS [estimated_value], "
            f"CreatedOn AS [created_on], ActualCloseDate AS [actual_close_date] "
            f"FROM {opp} WHERE CustomerId = ? ORDER BY CreatedOn DESC"
        )
        rows = self._read(sql, params=[account_id], max_rows=int(limit))
        # Post-process: decode StatusCode via StringMap, handle NULL EstimatedValue
        if rows:
            status_codes = {str(row.get("status_code")) for row in rows if row.get("status_code") is not None}
            labels = {}
            if status_codes:
                cfg = catalog.optionset("opportunity_status")
                obj_code = catalog.object_type_code(cfg.get("object_type") or "opportunity")
                attr_name = cfg.get("attribute") or "statuscode"
                sm = self._qualified("stringmap")
                placeholders = ", ".join(["?"] * len(status_codes))
                sql_labels = (
                    f"SELECT AttributeValue AS [code], Value AS [label] FROM {sm} "
                    f"WHERE ObjectTypeCode = ? AND AttributeName = ? AND AttributeValue IN ({placeholders}) "
                    f"ORDER BY CASE WHEN LangId = 1065 THEN 0 ELSE 1 END"
                )
                label_rows = self._read(sql_labels, params=[obj_code, attr_name, *[int(c) for c in status_codes]], max_rows=len(status_codes))
                for lr in label_rows:
                    labels[str(lr.get("code"))] = lr.get("label") or ""
            for row in rows:
                code = str(row.get("status_code") or "")
                row["status_label"] = labels.get(code, code)
                val = row.get("estimated_value")
                row["estimated_value_display"] = "بدون مبلغ" if val is None else str(val)
        return rows

    # ------------------------------------------------------------ status code
    def status_label(self, status_code: int | None) -> str:
        """Decode an OptionSet numeric code via StringMap (three-way join).

        ObjectTypeCode/AttributeName/AttributeValue come from the catalog; the
        Persian label (LangId 1065) is preferred over English (1033).
        """
        if status_code is None:
            return ""
        cfg = catalog.optionset("incident_status")
        obj_code = catalog.object_type_code(cfg.get("object_type") or "incident")
        attr_name = cfg.get("attribute") or "statuscode"
        sm = self._qualified("stringmap")
        sql = (
            f"SELECT TOP 1 Value AS [v] FROM {sm} "
            f"WHERE ObjectTypeCode = ? AND AttributeName = ? AND AttributeValue = ? "
            f"ORDER BY CASE WHEN LangId = 1065 THEN 0 ELSE 1 END"
        )
        rows = self._read(sql, params=[obj_code, attr_name, int(status_code)], max_rows=1)
        return str((rows[0].get("v") if rows else None) or "")

    # ------------------------------------------------------------------- build
    def build(self, account_name: str) -> dict[str, Any] | None:
        """Assemble the full 360 card. Returns ``None`` when the account is absent."""
        account = self.resolve_account(account_name)
        if not account:
            return None
        account_id = account["account_id"]

        tickets = self.latest_tickets(account_id)
        status_codes = {str(row.get("status_code")) for row in tickets if row.get("status_code") is not None}
        labels = {code: self.status_label(int(code)) for code in status_codes}

        opportunities = self.latest_opportunities(account_id)

        return {
            "account": {
                "name": account.get("name") or "",
                "telephone": account.get("telephone") or "",
                "city": account.get("city") or "",
            },
            "ticket_count": self.ticket_count(account_id),
            "tickets": [
                {
                    "ticket": mask_secrets(row.get("ticket")),
                    "title": mask_secrets(strip_html(row.get("title"))),
                    "created": str(row.get("created") or "")[:10],
                    "status": labels.get(str(row.get("status_code")), ""),
                }
                for row in tickets
            ],
            "contact_count": self.contact_count(account_id),
            "contacts": [
                {
                    "fullname": mask_secrets(row.get("fullname")),
                    "telephone": mask_secrets(row.get("telephone")),
                }
                for row in self.contacts(account_id)
            ],
            "opportunity_count": self.opportunity_count(account_id),
            "opportunities": [
                {
                    "name": mask_secrets(row.get("name")),
                    "status": row.get("status_label", ""),
                    "value": row.get("estimated_value_display", "بدون مبلغ"),
                    "created": str(row.get("created_on") or "")[:10] if row.get("created_on") else "",
                }
                for row in opportunities
            ],
            "activities": [
                {
                    "subject": mask_secrets(strip_html(row.get("subject"))),
                    "description": mask_secrets(strip_html(row.get("description"))),
                    "created": str(row.get("created") or "")[:10],
                }
                for row in self.latest_activities(account_id)
            ],
        }


def format_company_360(card: dict[str, Any]) -> str:
    """Render the 360 card as Persian prose. Empty sections are omitted entirely."""
    account = card.get("account") or {}
    name = account.get("name") or ""
    lines: list[str] = [f"اطلاعات شرکت «{name}»:"]

    phone = account.get("telephone") or ""
    city = account.get("city") or ""
    if phone or city:
        parts = []
        if phone:
            parts.append(f"تلفن: {phone}")
        if city:
            parts.append(f"شهر: {city}")
        lines.append("«" + " — ".join(parts) + "»")

    tickets = card.get("tickets") or []
    ticket_count = card.get("ticket_count") or 0
    if ticket_count or tickets:
        lines.append(f"تیکت‌ها: {ticket_count} تیکت در مجموع")
        for row in tickets:
            status = f" ({row['status']})" if row.get("status") else ""
            lines.append(
                f"  - {row.get('ticket') or 'بدون شماره'} — "
                f"{truncate_text(row.get('title') or 'بدون عنوان')}"
                f" — {row.get('created') or 'تاریخ نامشخص'}{status}"
            )

    contacts = card.get("contacts") or []
    contact_count = card.get("contact_count") or 0
    if contact_count or contacts:
        lines.append(f"تماس‌ها: {contact_count} نفر")
        for row in contacts:
            phone = f" — {row.get('telephone')}" if row.get("telephone") else ""
            lines.append(f"  - {row.get('fullname') or 'نامشخص'}{phone}")

    opportunities = card.get("opportunities") or []
    opportunity_count = card.get("opportunity_count") or 0
    if opportunity_count or opportunities:
        lines.append(f"فرصت‌ها: {opportunity_count} فرصت در مجموع")
        for row in opportunities:
            status = f" ({row['status']})" if row.get("status") else ""
            lines.append(
                f"  - {row.get('name') or 'بدون نام'}{status} — {row.get('value') or 'بدون مبلغ'} — {row.get('created') or 'تاریخ نامشخص'}"
            )

    activities = card.get("activities") or []
    if activities:
        lines.append("آخرین فعالیت‌ها:")
        for row in activities:
            text = " ".join(
                truncate_text(x) for x in (row.get("subject"), row.get("description")) if x
            )
            lines.append(f"  - {row.get('created') or ''} — {text}" if text else f"  - {row.get('created') or ''}")

    lines.append("منبع: SQL Server / Account")
    return "\n".join(lines)

