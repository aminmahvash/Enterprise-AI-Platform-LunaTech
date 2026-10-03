with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

c = c.replace(
    'is_problem_ask = any(w in question for w in ["مشکل", "علت", "خطا"]) if question else False',
    'print("Q:", repr(question))\n                is_problem_ask = any(w in question for w in ["مشکل", "علت", "خطا"]) if question else False'
)

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)
