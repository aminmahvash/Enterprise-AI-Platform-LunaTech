import pathlib

p = pathlib.Path(r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app\sql_agent\owner_tools.py")
text = p.read_text(encoding="utf-8")

old_142 = "count=request.operation=='count';limit=min(request.limit or 10, settings.sql_agent_max_rows)"
new_142 = "count=request.operation in ('count','sum');limit=min(request.limit or 10, settings.sql_agent_max_rows)"

old_177 = "    if count and (len(rows)!=1 or type(rows[0].get('total_count')) is not int or rows[0]['total_count']<0):raise ValueError('INVALID_COUNT_RESULT')\n    if not count and rows:"
new_177 = "    if request.operation == 'count' and (len(rows)!=1 or type(rows[0].get('total_count')) is not int or rows[0]['total_count']<0):raise ValueError('INVALID_COUNT_RESULT')\n    if not count and rows:"

assert old_142 in text, "old_142 not found"
text = text.replace(old_142, new_142, 1)

assert old_177 in text, "old_177 not found"
text = text.replace(old_177, new_177, 1)

p.write_text(text, encoding="utf-8")
print("owner_tools.py line 142 updated successfully.")
