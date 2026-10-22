$projectRoot = Split-Path -Parent $PSScriptRoot
$backendPath = Join-Path $projectRoot 'backend'
$frontendPath = Join-Path $projectRoot 'frontend'
$pythonPath = Join-Path $backendPath '.venv\Scripts\python.exe'
$logDirectory = Join-Path $projectRoot 'data\logs'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$localLog = Join-Path $logDirectory 'start_local.log'

function Write-LocalEvent([string]$message) {
    Add-Content -LiteralPath $localLog -Encoding UTF8 -Value ('{0} {1}' -f [DateTimeOffset]::UtcNow.ToString('o'), $message)
    Write-Host $message
}

function Get-ProjectListener([int]$port) {
    foreach ($listener in @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $($listener.OwningProcess)"
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($process.ParentProcessId)"
        $owned = $false
        if ($port -eq 5173) {
            $command = ([string]$process.CommandLine).Replace('/', '\').ToLowerInvariant()
            $owned = $process.Name -eq 'node.exe' -and $command.Contains(($frontendPath + '\node_modules\').ToLowerInvariant()) -and $command -match 'vite'
        } else {
            $owned = $parent.ExecutablePath -eq $pythonPath -and (
                ($port -eq 8000 -and $process.CommandLine -match 'run_production\.py(?:"|\s|$)') -or
                ($port -eq 18001 -and $process.CommandLine -match 'run_sql_pilot\.py.*--local-test'))
        }
        [pscustomobject]@{Port=$port; PID=$process.ProcessId; Created=$process.CreationDate; Command=$process.CommandLine; Owned=$owned; Name=$process.Name; Address=$listener.LocalAddress}
    }
}

function Stop-ProjectLocalListeners {
    $targets = @(foreach ($port in @(5173,8000,18001)) { Get-ProjectListener $port })
    foreach ($item in $targets) {
        if (-not $item.Owned) {
            Write-LocalEvent ('STOP_BLOCKED foreign_port=' + $item.Port + ' pid=' + $item.PID + ' program=' + $item.Name)
            throw 'A required port belongs to another program; nothing stopped.'
        }
    }
    foreach ($item in $targets) {
        $current = @(Get-ProjectListener $item.Port | Where-Object { $_.PID -eq $item.PID })
        if ($current.Count -ne 1 -or -not $current[0].Owned -or $current[0].Created -ne $item.Created -or $current[0].Command -ne $item.Command) {
            throw 'Process identity changed before stop; stopping aborted.'
        }
        Stop-Process -Id $item.PID -ErrorAction Stop
        Write-LocalEvent ('PROJECT_PROCESS_STOPPED port=' + $item.Port + ' pid=' + $item.PID)
    }
    foreach ($port in @(5173,8000,18001)) {
        if (@(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue).Count) {
            throw 'A required port is still occupied; no alternate port will be used.'
        }
    }
}

function Get-LocalBuildId {
    $value = & $pythonPath -I -S -B -c "import sys;sys.path.insert(0,sys.argv[1]);from app.core.local_test import build_id;print(build_id())" $backendPath
    if ($LASTEXITCODE -ne 0 -or $value -notmatch '^[a-f0-9]{64}$') { throw 'Cannot verify project build.' }
    return $value
}

function New-LocalCapability {
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return [Convert]::ToBase64String($bytes)
}

function Test-LocalBackend([string]$buildId) {
    $info = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/local-pilot' -Headers @{'X-Lunatech-Local-Test'=$env:LUNATECH_LOCAL_CAPABILITY} -TimeoutSec 5
    if (-not $info.local_test -or -not $info.data_access_ready -or $info.build_id -ne $buildId) {
        throw 'Backend is not the authorized current local build.'
    }
    return $info
}
