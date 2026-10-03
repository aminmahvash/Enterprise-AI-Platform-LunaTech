with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

c = c.replace(
    'except Exception as exc:\n                        answer = format_ticket_summary_answer(fresh, label)',
    'except Exception as exc:\n                        print("EXC:", exc)\n                        answer = format_ticket_summary_answer(fresh, label)'
)

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)
