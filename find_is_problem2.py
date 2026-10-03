with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    lines = f.readlines()
with open("is_problem_lines.txt", "w", encoding="utf-8") as out:
    for i, line in enumerate(lines):
        if 'is_problem_ask' in line:
            out.write(str(i+1) + ': ' + line.strip() + '\n')
