import re

with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

# Locate the single record summary handling:
#             return self._finalize_followup(
#                 format_ticket_summary_answer(fresh, label),
#                 session_id, question, rid, sql_calls, "",
#             )

replacement = """
            is_problem_ask = any(w in question for w in ["مشکل", "علت", "خطا"])
            if intent == "summary" and is_problem_ask:
                try:
                    desc_text = str(fresh.get("description") or "").strip()
                    ticket_no = str(fresh.get("ticket") or "")
                    notes, meta_notes = service.get_ticket_annotations(ticket_no)
                    sql_calls += 1
                    ans_lines = [f"شرح مشکل / جزئیات تیکت {ticket_no}:", f"شرح: {desc_text}" if desc_text else "شرح: ندارد"]
                    if notes:
                        ans_lines.append("یادداشت‌ها/راه‌حل‌ها:")
                        for n in notes:
                            ans_lines.append(f"- {n}")
                    ans_lines.append("منبع: SQL Server / incident + annotation")
                    ans = "\\n".join(ans_lines)
                except Exception as exc:
                    ans = format_ticket_summary_answer(fresh, label)
                
                return self._finalize_followup(
                    ans,
                    session_id, question, rid, sql_calls, "",
                )

            return self._finalize_followup(
                format_ticket_summary_answer(fresh, label),
                session_id, question, rid, sql_calls, "",
            )
"""

c = c.replace('            return self._finalize_followup(\n                format_ticket_summary_answer(fresh, label),\n                session_id, question, rid, sql_calls, "",\n            )', replacement)

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)

