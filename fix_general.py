with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

target1 = """                if _is_explain:
                    _fp_dec = self._SimpleDecision({"intent": "summary", "scope": "bare", "ordinal": None})
                    _fp_res = self._answer_incident_followup(question, _fp_dec, session_id, rid, turn_version)
                    if _fp_res is not None and _fp_res.kind != "clarification":
                        return _fp_res
                # Terminal for retrieval purposes: answered by general chat below
                # with no SQL/RAG context at all.
                is_chat_only = True"""

replace1 = """                if _is_explain:
                    _fp_dec = self._SimpleDecision({"intent": "summary", "scope": "bare", "ordinal": None})
                    _fp_res = self._answer_incident_followup(question, _fp_dec, session_id, rid, turn_version)
                    if _fp_res is not None and _fp_res.kind != "clarification":
                        return _fp_res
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

c = c.replace(target1, replace1)

target2 = """                if _is_explain:
                    _fp_dec = self._SimpleDecision({"intent": "summary", "scope": "bare", "ordinal": None})
                    _fp_res = self._answer_incident_followup(question, _fp_dec, session_id, rid, turn_version)
                    if _fp_res is not None and _fp_res.kind != "clarification":
                        yield from self._yield_chat_result(_fp_res)
                        return
                # Terminal for retrieval purposes: answered by general chat below
                # with no SQL/RAG context at all.
                is_chat_only = True"""

replace2 = """                if _is_explain:
                    _fp_dec = self._SimpleDecision({"intent": "summary", "scope": "bare", "ordinal": None})
                    _fp_res = self._answer_incident_followup(question, _fp_dec, session_id, rid, turn_version)
                    if _fp_res is not None and _fp_res.kind != "clarification":
                        yield from self._yield_chat_result(_fp_res)
                        return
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

c = c.replace(target2, replace2)

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)
