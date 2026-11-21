import pathlib

ROOT = pathlib.Path(r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app")

# 1. owner_tools.py
ot_path = ROOT / "sql_agent" / "owner_tools.py"
ot_text = ot_path.read_text(encoding="utf-8")

old_c = "count=p['operation']=='count'"
new_c = "count=p['operation'] in ('count','sum')"

assert old_c in ot_text, "old_c not found"
ot_text = ot_text.replace(old_c, new_c, 1)
ot_path.write_text(ot_text, encoding="utf-8")
print("1. owner_tools.py count/sum updated.")

# 2. semantic_request.py
sr_path = ROOT / "sql_agent" / "semantic_request.py"
sr_text = sr_path.read_text(encoding="utf-8")

old_lim = "    if request.limit:"
new_lim = "    if request.limit and request.operation not in ('count', 'sum'):"

assert old_lim in sr_text, "old_lim not found"
sr_text = sr_text.replace(old_lim, new_lim, 1)
sr_path.write_text(sr_text, encoding="utf-8")
print("2. semantic_request.py limit check updated.")
