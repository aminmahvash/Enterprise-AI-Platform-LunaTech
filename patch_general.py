with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

target = """        if decision.route is QuestionRoute.DEFINITION:
            return ChatResult(
                answer=_definition_answer(question),
                kind="definition",
                sources=[],
                meta={"source_type": "definition", "query_executed": False},
                session_id=session_id,
            )"""

replacement = """        if decision.route is QuestionRoute.DEFINITION:
            return ChatResult(
                answer=_definition_answer(question),
                kind="definition",
                sources=[],
                meta={"source_type": "definition", "query_executed": False},
                session_id=session_id,
            )
        if decision.route is QuestionRoute.GENERAL:
            return ChatResult(
                answer="من یک دستیار تخصصی CRM هستم. این سوال در دامنه اطلاعات من قرار ندارد.",
                kind="general",
                sources=[],
                meta={"source_type": "general", "query_executed": False},
                session_id=session_id,
            )"""

c = c.replace(target, replacement)

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)
