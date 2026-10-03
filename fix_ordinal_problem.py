import re

with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

# 1. Patch `_answer_incident_followup` to pass `question=question`
# Find all occurrences of `_continue_ticket_choice` being called without `question` inside `_answer_incident_followup`
# and add `question=question`.
c = re.sub(
    r'(self\._continue_ticket_choice\(\s*session_id,\s*str\([^)]+\),\s*operation,\s*turn_version,\s*rid)(\s*\))',
    r'\1, question=question\2',
    c
)

c = re.sub(
    r'(self\._continue_ticket_choice\(\s*session_id,\s*tickets,\s*operation,\s*turn_version,\s*rid)(\s*\))',
    r'\1, question=question\2',
    c
)


# 2. Patch `_continue_ticket_choice` itself.
# Find `answer = format_ticket_summary_answer(fresh, labels.get(str(fresh.get("status")), ""))`
# and replace it.

target = """            else:
                answer = format_ticket_summary_answer(fresh, labels.get(str(fresh.get("status")), ""))"""

replace = """            else:
                label = labels.get(str(fresh.get("status")), "")
                is_problem_ask = any(w in question for w in ["مشکل", "علت", "خطا"]) if question else False
                if is_problem_ask:
                    try:
                        desc_text = str(fresh.get("description") or "").strip()
                        ticket_no = str(fresh.get("ticket") or "")
                        notes, _ = service.get_ticket_annotations(ticket_no)
                        ans_lines = [f"شرح مشکل / جزئیات تیکت {ticket_no}:", f"شرح: {desc_text}" if desc_text else "شرح: ندارد"]
                        if notes:
                            ans_lines.append("یادداشت‌ها/راه‌حل‌ها:")
                            for n in notes:
                                ans_lines.append(f"- {n}")
                        ans_lines.append("منبع: SQL Server / incident + annotation")
                        answer = "\\n".join(ans_lines)
                    except Exception as exc:
                        answer = format_ticket_summary_answer(fresh, label)
                else:
                    answer = format_ticket_summary_answer(fresh, label)"""

c = c.replace(target, replace)

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)
