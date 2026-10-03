with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    lines = f.readlines()
for i, line in enumerate(lines):
    if 'is_problem_ask' in line:
        print(str(i+1) + ': ' + repr(line.strip()))
