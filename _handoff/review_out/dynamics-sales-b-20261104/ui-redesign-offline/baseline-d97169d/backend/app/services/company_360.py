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
from app.services.incident_sql import (
    _code_text, _escape_like, _fold_label_rows, _full_map_label_sql,
    _OPTIONSET_CACHE, _OPTIONSET_CACHE_LOCK, _OPTIONSET_CACHE_TTL_SECONDS,
    mask_secrets,
)


_ROWS_CAP = 5
_ACTIVITY_CAP = 3

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HTML_ENTITY_RE = re.compile(r"&(?:nbsp|#160|#x00a0);", re.IGNORECASE)


def _shares_token(sole: str, want: str) -> bool:
    """True when two normalized names share at least one meaningful token.

    Used to tell a lone *related* candidate (typo/substring discovery hit)
    apart from a lone *irrelevant* one: «خخخخخ» must never resolve the only
    row the probe happened to return.
    """
    ta = [t for t in (sole or "").split() if len(t) >= 3]
    tb = [t for t in (want or "").split() if len(t) >= 3]
    if not ta or not tb:
        return False
    return any(t in want for t in ta) or any(t in sole for t in tb)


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
    def find_account_candidates(self, name: str, limit: int = 20) -> list[dict[str, Any]]:
        """Discovery-only Account lookup by normalized name (never authorization).

        Literal ``LIKE`` wildcards in the candidate are escaped so a name
        containing ``%``/``_``/``[`` can never widen the match. Both the raw
        and the alef-folded spelling are queried (some collations do not
        fold ``آ``/``ا``); canonical ranking stays in
        :meth:`resolve_account_canonical`. Returns at most ``limit`` rows
        ordered by name.
        """
        from app.services.incident_sql import _normalize_alef

        normalized = " ".join((name or "").split())
        if not normalized:
            return []
        folded = _normalize_alef(normalized)
        spaced = normalized.replace("\u200c", " ")
        variants = [normalized]
        if folded != normalized:
            variants.append(folded)
        if spaced != normalized and spaced not in variants:
            variants.append(spaced)
        needles = [(f"%{_escape_like(v)}%", False) for v in variants]
        # Glued spacing alias («نیروفراب»): no substring needle can match
        # spaced data, so add a short prefix discovery needle. Ranking
        # (exact/spaceless-exact wins, the rest clarifies) stays strict —
        # this only widens candidate discovery, never authorization.
        compact = spaced.replace(" ", "")
        if ("\u200c" not in normalized and " " not in spaced
                and len(compact) >= 4):
            needles.append((f"{_escape_like(compact[:4])}%", True))

        # Multi-token discovery needles: if candidate has multiple tokens (e.g.
        # «نیرو فراب پاسرگاد» with typo in one word), add needles for the leading
        # tokens and individual significant tokens (len >= 4) to widen candidate
        # discovery for controlled fuzzy ranking.
        from app.services.incident_sql import _is_entity_stop_word, _find_entity_matches
        tokens = [t for t in spaced.split() if t]
        if len(tokens) >= 2:
            lead2 = " ".join(tokens[:2])
            if len(lead2) >= 4:
                needle = f"%{_escape_like(lead2)}%"
                if not any(n == needle for n, _ in needles):
                    needles.append((needle, False))
        for t in tokens:
            if len(t) >= 4 and not _is_entity_stop_word(t):
                needle = f"%{_escape_like(t)}%"
                if not any(n == needle for n, _ in needles):
                    needles.append((needle, False))

        acc = self._qualified("account")
        ors = " OR ".join(["Name LIKE ? ESCAPE N'\\'"] * len(needles))
        sql = (
            f"SELECT TOP {max(1, min(int(limit), 50))} AccountId AS [account_id], "
            f"Name AS [name], Telephone1 AS [telephone], Address1_City AS [city] "
            f"FROM {acc} WHERE {ors} ORDER BY Name"
        )
        return self._read(sql, params=[n for n, _ in needles],
                          max_rows=int(limit))

    def resolve_account_canonical(self, name: str) -> dict[str, Any]:
        """Canonical Account identity for a candidate name.

        Returns ``{"status", "account", "alternatives"}`` where status is
        ``"unique"`` (exact normalized or spaceless-alias match wins over
        substring, a single substring candidate resolves), ``"ambiguous"``
        (several candidates, including duplicate display names, which must
        stay distinct) or ``"none"``. Never a silent ``SELECT TOP 1``
        substring pick: ambiguity clarifies with the candidate names.

        A bounded TOP-N set alone cannot prove global uniqueness: an
        overflow probe (limit+1) detects truncation, and a single
        substring candidate with overflow clarifies instead of resolving.
        Ordering is stable (ORDER BY Name) and duplicate names stay
        distinct with IDs preserved for selection.
        """
        from app.services.incident_sql import _normalize_for_match, _find_entity_matches

        # Overflow probe: fetch one extra row to detect TOP-N truncation.
        _probe_limit = 21
        candidates = self.find_account_candidates(name, limit=_probe_limit)
        overflow = len(candidates) > 20
        if overflow:
            candidates = candidates[:20]
        if not candidates:
            return {"status": "none", "account": None, "alternatives": []}
        want = _normalize_for_match(name)
        want_compact = want.replace(" ", "")
        exact = [c for c in candidates
                 if _normalize_for_match(c.get("name")) == want
                 or (want_compact and _normalize_for_match(c.get("name")).replace(" ", "") == want_compact)]
        if len(exact) == 1 and not overflow:
            return {"status": "unique", "account": exact[0], "alternatives": []}
        if len(exact) > 1 or (len(exact) == 1 and overflow):
            pool = exact if exact else candidates
            return {"status": "ambiguous", "account": None,
                    "alternatives": [str(c.get("name") or "") for c in pool if c.get("name")]}

        # Controlled fuzzy matching via shared _find_entity_matches across discovered candidates
        candidate_names = [str(c.get("name") or "") for c in candidates if c.get("name")]
        best_name, alt_name = _find_entity_matches(name, candidate_names)
        if best_name and not alt_name and not overflow:
            matched = [c for c in candidates if str(c.get("name") or "") == best_name]
            if len(matched) == 1:
                _sole = _normalize_for_match(best_name)
                # Prefix-only overlap («آل» vs «آلفا») is not identity: an
                # approved exact name or spaceless alias is required, so the
                # single prefix candidate clarifies instead of resolving.
                if (
                    _sole
                    and _sole != want
                    and not (want_compact and _sole.replace(" ", "") == want_compact)
                    and (_sole.startswith(want) or want.startswith(_sole))
                ):
                    return {"status": "ambiguous", "account": None,
                            "alternatives": [best_name]}
                return {"status": "unique", "account": matched[0], "alternatives": []}
        if best_name and alt_name:
            return {"status": "ambiguous", "account": None,
                    "alternatives": [best_name, alt_name]}

        if len(candidates) == 1 and not overflow:
            sole = _normalize_for_match((candidates[0] or {}).get("name"))
            if sole and sole != want and not (
                    want_compact and sole.replace(" ", "") == want_compact):
                if sole.startswith(want) or want.startswith(sole):
                    return {"status": "ambiguous", "account": None,
                            "alternatives": [str(candidates[0].get("name") or "")]}
                # No match was proven above and the two strings share no
                # token: a lone candidate can never be assumed to be the
                # queried entity (never a silent TOP-1 pick).
                if not _shares_token(sole, want):
                    return {"status": "none", "account": None, "alternatives": []}
            return {"status": "unique", "account": candidates[0], "alternatives": []}
        return {"status": "ambiguous", "account": None,
                "alternatives": [str(c.get("name") or "") for c in candidates if c.get("name")]}

    def resolve_account(self, name: str) -> dict[str, Any] | None:
        """One Account row for a name, or ``None`` when absent/ambiguous.

        Backward-compatible entry point: exact (or spaceless-alias) identity
        wins; a single substring candidate resolves; ambiguity returns
        ``None`` instead of a silent ``TOP 1`` pick (use
        :meth:`resolve_account_canonical` when the alternatives matter).
        """
        outcome = self.resolve_account_canonical(name)
        if outcome.get("status") == "unique":
            return outcome.get("account")
        return None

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
    def _approved_option_mapping(self, domain: str) -> dict[str, str]:
        """Complete approved StringMap mapping under the shared contract.

        Same language policy (1065 preferred, 1033 fallback, deterministic
        tie-break), same None-aware code handling, same process cache with
        the same datasource/database + domain + ObjectTypeCode + attribute
        + language identity as the deterministic resolver — only the
        transport (this service's reader) differs. Metadata/source errors
        propagate instead of masquerading as missing mappings.
        """
        import time

        from app.services import domain_registry

        spec = domain_registry.get_domain(domain)
        if spec is None:
            raise KeyError(f"unregistered domain: {domain!r}")
        obj_code = catalog.object_type_code(spec.object_type or spec.key)
        attr_name = (spec.status_attribute or "statuscode").lower()
        database = self._db()
        key = (database, spec.key, int(obj_code), attr_name, tuple(spec.language_preference))
        now = time.monotonic()
        with _OPTIONSET_CACHE_LOCK:
            item = _OPTIONSET_CACHE.get(key)
            if item is not None and now < item[0]:
                return dict(item[1])
        sm = self._qualified("stringmap")
        sql = _full_map_label_sql(sm, tuple(spec.language_preference))
        rows = self._read(sql, params=[obj_code, attr_name], max_rows=5000)
        mapping = _fold_label_rows(rows)
        with _OPTIONSET_CACHE_LOCK:
            _OPTIONSET_CACHE[key] = (now + _OPTIONSET_CACHE_TTL_SECONDS, dict(mapping))
        return mapping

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
        # Post-process: decode StatusCode through the shared approved
        # mapping (preferred language first); handle NULL EstimatedValue.
        # Unknown codes render as themselves at the call site; a mapping
        # failure raises instead of inventing labels.
        if rows:
            labels = self._approved_option_mapping("opportunity")
            for row in rows:
                code = _code_text(row.get("status_code"))
                row["status_label"] = labels.get(code, code)
                val = row.get("estimated_value")
                row["estimated_value_display"] = "بدون مبلغ" if val is None else str(val)
        return rows

    # ------------------------------------------------------------ status code
    def status_label(self, status_code: int | None) -> str:
        """Decode an OptionSet numeric code via the shared StringMap contract.

        ObjectTypeCode/AttributeName come from the catalog; the Persian
        label (LangId 1065) is preferred over the 1033 fallback through the
        same full-map mapping the deterministic resolver uses.
        """
        if status_code is None:
            return ""
        labels = self._approved_option_mapping("incident")
        return str(labels.get(_code_text(status_code), "") or "")

    # ------------------------------------------------------------------- build
    def build_by_id(self, account_id: str) -> dict[str, Any] | None:
        """Assemble the full 360 card for a verified canonical AccountId.

        The account row is re-selected by ID (exact, no loose name), then
        every section is built through the approved Account-scoped
        relationships (account- and contact-owned tickets, opportunities,
        contacts, activities). An Account with zero related records still
        yields a valid profile; failed sections are omitted, never shown
        as confirmed zero.
        """
        wanted = str(account_id or "").strip()
        if not wanted:
            return None
        acc = self._qualified("account")
        rows = self._read(
            "SELECT TOP 1 AccountId AS [account_id], Name AS [name], "
            "Telephone1 AS [telephone], Address1_City AS [city] "
            f"FROM {acc} WHERE AccountId = ?",
            params=[wanted], max_rows=1,
        )
        account = rows[0] if rows else None
        if not account:
            return None
        account_id = account["account_id"]

        tickets = self.latest_tickets(account_id)
        status_codes = {str(row.get("status_code")) for row in tickets if row.get("status_code") is not None}
        labels = {code: self.status_label(int(code)) for code in status_codes}

        opportunities = self.latest_opportunities(account_id)

        return {
            "account": {
                "name": mask_secrets(account.get("name") or ""),
                "telephone": mask_secrets(account.get("telephone") or ""),
                "city": mask_secrets(account.get("city") or ""),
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

    def build(self, account_name: str) -> dict[str, Any] | None:
        """Assemble the full 360 card by name. Returns ``None`` when the
        account is absent or ambiguous (use :meth:`resolve_account_canonical`
        plus :meth:`build_by_id` when the distinction matters)."""
        outcome = self.resolve_account_canonical(account_name)
        if outcome.get("status") != "unique" or not outcome.get("account"):
            return None
        return self.build_by_id((outcome["account"] or {}).get("account_id"))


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

