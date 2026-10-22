param([switch]$Worker, [string]$Model='qwen2.5vl:7b')
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'local_runtime.ps1')
if (-not $Worker) { & (Join-Path $PSScriptRoot 'start_local.ps1') -EnsureRunning -Model $Model; exit $LASTEXITCODE }
if ($env:LUNATECH_LOCAL_TEST -ne '1' -or $env:LUNATECH_LOCAL_CAPABILITY.Length -lt 40) { Write-LocalEvent 'BACKEND_BLOCKED reason=EXPLICIT_LOCAL_LAUNCH_REQUIRED'; exit 2 }
Set-Location -LiteralPath $backendPath
$ErrorActionPreference='Continue'
$count=0
& $pythonPath -B run_production.py 2>&1 | ForEach-Object {
    $text=[string]$_
    if ($text -match 'WinError 10048|address already in use') { Write-LocalEvent 'BACKEND_FAILED reason=PORT_8000_IN_USE' }
    elseif ($text -match '^((?:ModuleNotFound|Import|Permission|Value|Runtime|Type|Name|Attribute|Syntax)Error):') { Write-LocalEvent ('BACKEND_EXCEPTION type='+$Matches[1]+' detail=WITHHELD') }
    elseif ($text -match 'Application startup complete') { Write-LocalEvent 'BACKEND_APPLICATION_STARTED' }
    elseif ($text -match 'Traceback \(most recent call last\)') { Write-LocalEvent 'BACKEND_TRACEBACK detail=WITHHELD' }
    else { $count += 1 }
}
$code=$LASTEXITCODE
Write-LocalEvent ('BACKEND_EXIT code='+$code+' withheld_lines='+$count)
exit $code
