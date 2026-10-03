with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

target = """    def _continue_ticket_choice(
        self, session_id: str, ticket_id: str, operation: dict,
        turn_version: int, request_id: str,
    ) -> ChatResult:"""

replace = """    def _continue_ticket_choice(
        self, session_id: str, ticket_id: str, operation: dict,
        turn_version: int, request_id: str, question: str = "",
    ) -> ChatResult:"""

c = c.replace(target, replace)

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)
