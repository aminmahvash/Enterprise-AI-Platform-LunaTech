param([switch]$EnsureRunning, [string]$Model = 'qwen2.5vl:7b', [switch]$GeminiSynthetic)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'local_runtime.ps1')
$statePath = Join-Path $logDirectory 'local-runtime.json'
$started = @()
$completed = $false

function Open-LocalPanel {
    Write-LocalEvent 'READY frontend=http://127.0.0.1:5173 backend=http://127.0.0.1:8000'
    # Opening the browser is an explicit part of start_local.bat's contract.
    Start-Process 'http://127.0.0.1:5173'
}

try {
    # Batch/-File launches must not depend on Security cmdlet auto-loading.
    # Resolve the installed Windows module before stopping a healthy runtime.
    Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1') -ErrorAction Stop
    if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Project Python is missing; nothing installed.' }
    if (-not (Test-Path -LiteralPath (Join-Path $frontendPath 'node_modules\.bin\vite.cmd'))) {
        throw 'Existing Vite is missing; nothing installed.'
    }
    $buildId = Get-LocalBuildId
    if ($EnsureRunning -and (Test-Path -LiteralPath $statePath)) {
        try {
            $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
            $secret = ConvertTo-SecureString $state.CapabilityProtected
            $env:LUNATECH_LOCAL_CAPABILITY = [Net.NetworkCredential]::new('', $secret).Password
            if ($state.BuildId -eq $buildId -and $state.Model -eq $Model -and [bool]$state.GeminiSynthetic -eq [bool]$GeminiSynthetic -and [DateTimeOffset]::Parse($state.ExpiresAt) -gt [DateTimeOffset]::UtcNow) {
                $back = @(Get-ProjectListener 8000)
                $front = @(Get-ProjectListener 5173)
                if ($back.Count -eq 1 -and $front.Count -eq 1 -and $back[0].Owned -and $front[0].Owned -and $back[0].PID -eq $state.BackendPID -and $front[0].PID -eq $state.FrontendPID) {
                    $null = Test-LocalBackend $buildId
                    $viaVite = Invoke-RestMethod -Uri 'http://127.0.0.1:5173/api/local-identity' -TimeoutSec 5
                    if ($viaVite.user_id -eq 'local_sql_test_operator' -and $viaVite.data_access_ready) {
                        Write-LocalEvent 'CURRENT_PROJECT_BUILD_REUSED version_verified=true'
                        Open-LocalPanel
                        $completed = $true
                        exit 0
                    }
                }
            }
        } catch { Write-LocalEvent 'OLD_LOCAL_RUNTIME_NOT_READY restarting_only_verified_project_processes=true' }
    }
    Stop-ProjectLocalListeners
    $env:LUNATECH_LOCAL_TEST = '1'
    $env:LUNATECH_LOCAL_CAPABILITY = New-LocalCapability
    $env:BACKEND_HOST = '127.0.0.1'
    $env:BACKEND_PORT = '8000'
    $env:OLLAMA_MODEL = $Model
    # Owner-approved client-only IPv4 loopback alias; same Ollama/port/model.
    $env:OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
    $env:PILOT_MODE = 'true'
    $env:PILOT_DEV_STUB_AUTH = 'false'
    # Match install_local_test: validate the selected local model against
    # the connected inventory before startup, including its exact tag case.
    $env:PILOT_DYNAMIC_LOCAL_MODELS = 'true'
    if ($GeminiSynthetic) {
        # Explicit process-only opt-in for fixed-text health testing, not chat/CRM egress.
        $env:ENVIRONMENT = 'development'
        $env:GEMINI_EXPERIMENTAL_ENABLED = 'true'
        $env:GEMINI_SYNTHETIC_FIXTURE = 'true'
    }
    $env:HF_HUB_OFFLINE = '1'
    $env:TRANSFORMERS_OFFLINE = '1'
    $env:HF_HUB_DISABLE_TELEMETRY = '1'
    Write-LocalEvent 'CHECKING_REAL_SQL_AND_OLLAMA no_business_records_read=true'
    & $pythonPath -I -B (Join-Path $backendPath 'check_local_services.py') --model $Model | ForEach-Object { Write-LocalEvent ([string]$_) }
    if ($LASTEXITCODE -ne 0) { throw 'SQL/metadata/model preflight failed; see reason above.' }
    $backendWorker = Join-Path $PSScriptRoot 'start_backend_logged.ps1'
    $backProcess = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-File',('"'+$backendWorker+'"'),'-Worker') -WindowStyle Hidden -PassThru
    $started += $backProcess
    $ready = $false
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        if ($backProcess.HasExited) { throw 'Backend exited before readiness; inspect start_local.log.' }
        try { $info = Test-LocalBackend $buildId; $ready = $true; break } catch {}
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) { throw 'Backend did not become ready on port 8000 within 30 seconds.' }
    Write-LocalEvent 'BACKEND_READY port=8000 readonly_identity_verified=true version_verified=true'
    $frontendWorker = Join-Path $PSScriptRoot 'start_frontend_logged.ps1'
    $frontProcess = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-File',('"'+$frontendWorker+'"'),'-Worker') -WindowStyle Hidden -PassThru
    $started += $frontProcess
    $ready = $false
    for ($attempt = 0; $attempt -lt 40; $attempt++) {
        if ($frontProcess.HasExited) { throw 'Frontend exited before readiness; inspect start_local.log.' }
        try {
            $identity = Invoke-RestMethod -Uri 'http://127.0.0.1:5173/api/local-identity' -TimeoutSec 2
            if ($identity.user_id -eq 'local_sql_test_operator' -and $identity.data_access_ready) { $ready = $true; break }
        } catch {}
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) { throw 'Vite did not authenticate the local test identity within 20 seconds.' }
    $encrypted = ConvertFrom-SecureString (ConvertTo-SecureString $env:LUNATECH_LOCAL_CAPABILITY -AsPlainText -Force)
    $back = @(Get-ProjectListener 8000); $front = @(Get-ProjectListener 5173)
    if ($back.Count -ne 1 -or $front.Count -ne 1 -or -not $back[0].Owned -or -not $front[0].Owned) { throw 'Runtime listener ownership changed.' }
    $state = @{CapabilityProtected=$encrypted; BuildId=$buildId; Model=$Model; GeminiSynthetic=[bool]$GeminiSynthetic; ExpiresAt=$info.expires_at; BackendPID=$back[0].PID; FrontendPID=$front[0].PID}
    $state | ConvertTo-Json | Set-Content -LiteralPath ($statePath+'.tmp') -Encoding UTF8
    Move-Item -LiteralPath ($statePath+'.tmp') -Destination $statePath -Force
    Open-LocalPanel
    $completed = $true
    exit 0
} catch {
    # Orchestrator exceptions are fixed messages above, never raw driver text.
    Write-LocalEvent ('START_LOCAL_FAILED type=' + $_.Exception.GetType().Name)
    if ($_.Exception -is [System.Management.Automation.CommandNotFoundException]) {
        $commandName = $_.Exception.CommandName
        if ($commandName -match '^[A-Za-z][A-Za-z0-9_.-]{0,60}$') {
            Write-LocalEvent ('START_LOCAL_COMMAND_MISSING command=' + $commandName + ' line=' + $_.InvocationInfo.ScriptLineNumber)
        }
    }
    $safe = @('Project Python is missing; nothing installed.','Existing Vite is missing; nothing installed.',
        'A required port belongs to another program; nothing stopped.','Process identity changed before stop; stopping aborted.',
        'A required port is still occupied; no alternate port will be used.',
        'SQL/metadata/model preflight failed; see reason above.','Backend exited before readiness; inspect start_local.log.',
        'Backend did not become ready on port 8000 within 30 seconds.','Frontend exited before readiness; inspect start_local.log.',
        'Vite did not authenticate the local test identity within 20 seconds.','Runtime listener ownership changed.')
    if ($_.Exception.Message -in $safe) { Write-LocalEvent $_.Exception.Message }
    exit 1
} finally {
    if (-not $completed -and $started.Count) {
        # Only listeners created by this launch, still verified against this project.
        foreach ($port in @(5173,8000)) {
            foreach ($item in @(Get-ProjectListener $port)) {
                if ($item.Owned) { Stop-Process -Id $item.PID -ErrorAction SilentlyContinue }
            }
        }
    }
}
