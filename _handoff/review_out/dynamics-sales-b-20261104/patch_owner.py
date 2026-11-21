import pathlib

p = pathlib.Path(r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app\sql_agent\owner_tools.py")
text = p.read_text(encoding="utf-8")

old_q = "urows, _ = service._execute('SELECT TOP 2 [SystemUserId] AS [id], [FullName] AS [name] FROM dbo.SystemUser WHERE [FullName] LIKE ? AND [IsDisabled] = 0', [f'%{stripped}%'], 'systemuser', 2)"
new_q = "urows, _ = service._execute('SELECT DISTINCT TOP 2 [OwnerId] AS [id], [OwnerIdName] AS [name] FROM dbo.Incident WHERE [OwnerIdName] LIKE ? AND [OwnerId] IS NOT NULL', [f'%{stripped}%'], 'incident', 2)"

assert old_q in text, "old_q not found"
text = text.replace(old_q, new_q)
p.write_text(text, encoding="utf-8")
print("Replaced successfully.")
