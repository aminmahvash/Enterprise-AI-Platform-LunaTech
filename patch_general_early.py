with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

ask_target = """        if route is QuestionRoute.CLARIFY:
            return self._followup_clarification(
                decision.reason, "router_clarify", session_id, request_id=rid,
            )"""

ask_replace = ask_target + """
        if route is QuestionRoute.GENERAL:
            ans = "من یک دستیار تخصصی CRM هستم. این سوال در دامنه اطلاعات من قرار ندارد."
            self._sessions.append(session_id, "user", question)
            self._sessions.append(session_id, "assistant", ans)
            return ChatResult(
                answer=ans,
                kind="general",
                sources=[],
                meta={"source_type": "general", "query_executed": False},
                session_id=session_id,
            )"""

c = c.replace(ask_target, ask_replace)

stream_target = """        if route is QuestionRoute.CLARIFY:
            yield from self._stream_followup_clarification(
                decision.reason, "router_clarify", session_id, request_id=rid,
            )
            return"""

stream_replace = stream_target + """
        if route is QuestionRoute.GENERAL:
            ans = "من یک دستیار تخصصی CRM هستم. این سوال در دامنه اطلاعات من قرار ندارد."
            self._sessions.append(session_id, "user", question)
            self._sessions.append(session_id, "assistant", ans)
            yield self._chunk(ans, "message")
            yield self._chunk(
                {
                    "source_type": "general",
                    "query_executed": False,
                },
                "meta",
            )
            yield self._chunk("general", "kind")
            yield self._chunk("done", "progress")
            return"""

c = c.replace(stream_target, stream_replace)

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)
