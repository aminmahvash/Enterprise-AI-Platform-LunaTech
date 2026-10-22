param([switch]$Worker, [string]$Model='qwen2.5vl:7b')
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'local_runtime.ps1')
if (-not $Worker) { & (Join-Path $PSScriptRoot 'start_local.ps1') -EnsureRunning -Model $Model; exit $LASTEXITCODE }
if ($env:LUNATECH_LOCAL_TEST -ne '1' -or $env:LUNATECH_LOCAL_CAPABILITY.Length -lt 40) { Write-LocalEvent 'FRONTEND_BLOCKED reason=EXPLICIT_LOCAL_LAUNCH_REQUIRED'; exit 2 }
Set-Location -LiteralPath $frontendPath
$ErrorActionPreference='Continue'
$count=0
& npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort 2>&1 | ForEach-Object {
    $text=[string]$_
    if ($text -match 'Port 5173 is already in use') { Write-LocalEvent 'FRONTEND_FAILED reason=PORT_5173_IN_USE' }
    elseif ($text -match 'ready in') { Write-LocalEvent 'VITE_STARTED port=5173' }
    elseif ($text -match 'error|Error') { Write-LocalEvent 'FRONTEND_ERROR detail=WITHHELD' }
    else { $count += 1 }
}
$code=$LASTEXITCODE
Write-LocalEvent ('FRONTEND_EXIT code='+$code+' withheld_lines='+$count)
exit $code
