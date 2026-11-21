import pathlib, re

cs_path = pathlib.Path(r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app\services\chat_service.py")
text = cs_path.read_text(encoding="utf-8")

pattern = r"\n\s+try:\s+import traceback.+?except Exception:\s+pass\n"
new_text = re.sub(pattern, "\n", text, flags=re.DOTALL)
if new_text != text:
    cs_path.write_text(new_text, encoding="utf-8")
    print("Diagnostic removed successfully.")
else:
    print("Pattern not matched.")
