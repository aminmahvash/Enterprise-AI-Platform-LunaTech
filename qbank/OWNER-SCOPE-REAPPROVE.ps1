# امین این فایل را در PowerShell تعاملی، با همان حساب Windows مالک اجرا کند.
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('reapprove-scope', 'restore-scope', 'restart')]
    [string] $Action
)

$utf8 = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = $utf8
[Console]::InputEncoding = $utf8

$ownerPython = 'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe'
if ($Action -eq 'restart') {
    $env:GEMINI_KEY_FROM_ENV = 'true'
    $env:TEXT2SQL_ENABLED = 'true'
    $env:UNIFIED_CHAT_ENABLED = 'true'
    $env:OFFLINE_RULES_ENABLED = 'false'
    $env:FLUENT_ANSWER_ENABLED = 'true'
    $env:SCHEMA_BUILDER_ENABLED = 'true'
    $scopeLauncher = 'C:\Lunatech\review_out\dynamics-sales-b-20261104\launch_b.py'
    & $ownerPython -B $scopeLauncher stop
    if ($LASTEXITCODE -ne 0) { throw 'توقف 18004 کامل نشد.' }
    $scopeStopDeadline = [DateTime]::UtcNow.AddSeconds(60)
    while ((Get-NetTCPConnection -LocalPort 18004 -State Listen -ErrorAction SilentlyContinue) -and [DateTime]::UtcNow -lt $scopeStopDeadline) {
        Start-Sleep -Milliseconds 300
    }
    if (Get-NetTCPConnection -LocalPort 18004 -State Listen -ErrorAction SilentlyContinue) {
        throw 'پورت 18004 هنوز آزاد نشده است. دوباره دستور restart را اجرا کنید.'
    }
    & $ownerPython -B $scopeLauncher start
    if ($LASTEXITCODE -ne 0) { throw 'راه‌اندازی 18004 کامل نشد.' }
    return
}

$ownerBridge = @'
import os
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import patch

action = sys.argv[1]
worktree = Path(r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree")
launcher = worktree.parent.parent / "dynamics-sales-b-20261104" / "launch_b.py"
environment = {}

def capture_environment(command, **options):
    environment.update(options["env"])
    return subprocess.CompletedProcess(command, 0)

# Obtain the existing launcher's configuration without starting or stopping it.
# No credential or configuration value is printed or copied to another file.
with patch.object(sys, "argv", [str(launcher), "status"]), patch.object(subprocess, "run", capture_environment):
    try:
        runpy.run_path(str(launcher), run_name="__main__")
    except SystemExit as result:
        if result.code != 0:
            raise

command = [sys.executable, "-B", str(worktree / "backend" / "run_owner_pilot.py"),
           "--configure-owner", "--port", "18004", action]
if action == "reapprove-scope":
    command.extend(["--add", "dbo.ActivityPointer", "dbo.new_asterisklog", "dbo.new_CaseTimers"])
# Inherit this terminal's input so the owner types the required confirmation.
raise SystemExit(subprocess.run(command, cwd=worktree, env=environment).returncode)
'@

$bridgeFile = Join-Path ([IO.Path]::GetTempPath()) ('owner-scope-' + [guid]::NewGuid().ToString('N') + '.py')
$previousPythonEncoding = [Environment]::GetEnvironmentVariable('PYTHONIOENCODING', 'Process')
try {
    [IO.File]::WriteAllText($bridgeFile, $ownerBridge, $utf8)
    $env:PYTHONIOENCODING = 'utf-8'
    & $ownerPython -B $bridgeFile $Action
    $bridgeExitCode = $LASTEXITCODE
} finally {
    [Environment]::SetEnvironmentVariable('PYTHONIOENCODING', $previousPythonEncoding, 'Process')
    Remove-Item -LiteralPath $bridgeFile -ErrorAction SilentlyContinue
}
if ($bridgeExitCode -ne 0) {
    throw 'فرمان دامنه کامل نشد. پیام فارسی و کد پیگیری بالا را بررسی کنید.'
}
