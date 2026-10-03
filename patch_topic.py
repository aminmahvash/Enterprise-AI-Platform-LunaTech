import re

with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

topic_method = """
    def _answer_incident_topic_search(
        self,
        question: str,
        decision,
        history: list[dict[str, str]],
        session_id: str,
        max_tokens: int | None = None,
        provider_mode: str = "auto",
        model_override: str | None = None,
        request_id: str = "",
        effective_range=None,
    ) -> ChatResult:
        rid = request_id or ""
        params = decision.params or {}
        keyword = str(params.get("keyword") or "").strip()
        
        try:
            service = self._incident_sql()
            rows, meta = service.search_incidents(
                [keyword], limit=5,
                start_date=effective_range.start_iso if effective_range else None,
                end_date=effective_range.end_iso if effective_range else None,
            )
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("[INCIDENT_TOPIC_SEARCH] failed request_id=%s %s", rid or "-", exc)
            return self._unavailable_result(session_id, rid)

        if not rows:
            answer = f"هیچ تیکتی با موضوع یا حاوی کلمه «{keyword}» پیدا نشد."
            if effective_range and effective_range.start:
                answer = self._range_result(answer, effective_range, empty=True)
            return ChatResult(
                answer=answer, kind="incident_topic_search", sources=[],
                table={"columns": [], "rows": []},
                meta={"source_type": "incident_topic_search", "query_executed": True, "keyword": keyword, "route": "INCIDENT_TOPIC_SEARCH_SQL", "context_tickets": []},
                session_id=session_id,
            )

        lines = [f"تیکت‌های مرتبط با موضوع «{keyword}»:"]
        for row in rows:
            ticket = row.get("ticket") or "?"
            title = row.get("title") or "بدون عنوان"
            customer = row.get("customer") or "نامشخص"
            created = str(row.get("created") or "")[:10]
            desc = str(row.get("description") or "").replace("\\n", " ")[:150]
            lines.append(f" - {ticket} | {title} (مشتری: {customer}، تاریخ: {created})\\n   خلاصه: {desc}...")
        
        lines.append("\\nمنبع: SQL Server / incident")
        answer = "\\n".join(lines)
        if effective_range and effective_range.start:
            answer = self._range_result(answer, effective_range, empty=False)

        self._sessions.append(session_id, "user", question)
        self._sessions.append(session_id, "assistant", answer)

        return ChatResult(
            answer=answer, kind="incident_topic_search", sources=[],
            table={"columns": list(rows[0].keys()) if rows else [], "rows": rows},
            meta={
                "source_type": "incident_topic_search", "query_executed": True,
                "keyword": keyword, "route": "INCIDENT_TOPIC_SEARCH_SQL",
                "context_tickets": [r.get("ticket") for r in rows if r.get("ticket")]
            },
            session_id=session_id,
        )
"""

c = c.replace("    def _answer_incident_semantic(", topic_method + "\n    def _answer_incident_semantic(")

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)
