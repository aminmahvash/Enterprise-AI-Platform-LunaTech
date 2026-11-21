این دستور فقط برای اجرای دستی امین در مأموریتی با اجازهٔ تغییر دامنه است؛ ایجنت آن را اجرا نکرده است.
هستهٔ ابزار `--column` دارد، اما wrapper فعلی تنها سه منبع ثابت را می‌افزاید. کد زیر از همان wrapper یک کپی موقت می‌سازد، محیط همان راه‌انداز را نگه می‌دارد و همهٔ ستون‌های مصوب فعلی Incident را همراه CreatedByName به ابزار رسمی می‌دهد. واردکردن فقط ستون تازه، مجموعهٔ قبلی را جایگزین می‌کند و صحیح نیست.
در ترمینال همان هویت DPAPI مالک اجرا شود؛ اختلاف باید فقط افزودن CreatedByName باشد. ثبت همچنان به تأیید تایپی ابزار رسمی نیاز دارد و گزینهٔ غیرتعاملی ندارد. این دستور GRANT انجام نمی‌دهد.

```powershell
$ownerScopeManual = 'C:\Lunatech\review_out\dynamics-text2sql-20261110\qbank\OWNER-SCOPE-REAPPROVE.ps1'
$ownerScopeSource = [IO.File]::ReadAllText($ownerScopeManual, [Text.Encoding]::UTF8)
$ownerScopeOldLine = '    command.extend(["--add", "dbo.ActivityPointer", "dbo.new_asterisklog", "dbo.new_CaseTimers"])'
$ownerScopeNewLines = @'
    with patch.dict(os.environ, environment):
        sys.path.insert(0, str(worktree / "backend"))
        from app.sql_agent.owner_enrollment import restricted_snapshot
        incident_columns = list(restricted_snapshot().sources["incident"]["columns"])
    if "CreatedByName" not in incident_columns:
        incident_columns.append("CreatedByName")
    command.extend(["--add", "dbo.Incident"])
    for column in incident_columns:
        command.extend(["--column", "dbo.Incident." + column])
'@
if (-not $ownerScopeSource.Contains($ownerScopeOldLine)) {
    throw 'نسخهٔ wrapper تغییر کرده است؛ این دستور اجرا نشد.'
}
$ownerScopeTempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$ownerScopeTempScript = Join-Path $ownerScopeTempRoot ('incident-column-' + [guid]::NewGuid().ToString('N') + '.ps1')
try {
    [IO.File]::WriteAllText($ownerScopeTempScript, $ownerScopeSource.Replace($ownerScopeOldLine, $ownerScopeNewLines), [Text.UTF8Encoding]::new($true))
    & $ownerScopeTempScript -Action reapprove-scope
} finally {
    if ([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($ownerScopeTempScript)).TrimEnd('\') -ne $ownerScopeTempRoot.TrimEnd('\')) {
        throw 'مسیر فایل موقت معتبر نیست.'
    }
    if (Test-Path -LiteralPath $ownerScopeTempScript) { Remove-Item -LiteralPath $ownerScopeTempScript }
}
```

پس از ثبت واقعی، مطابق پیام ابزار باید 18004 ری‌استارت شود. افزودن این ستون به نسخهٔ چت نیز بعداً از مدیریت اسکیما انجام می‌شود؛ این دستور هیچ نسخه‌ای را فعال نمی‌کند.
مبنای بررسی: `C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\run_owner_pilot.py:95` و `C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app\sql_agent\owner_scope_reapproval.py:175`.
