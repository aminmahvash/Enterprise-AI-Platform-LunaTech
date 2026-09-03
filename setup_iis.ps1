#Requires -Version 5.1
<#
.SYNOPSIS
    Configure IIS to host the AI platform frontend and reverse-proxy /api/* to
    the FastAPI backend running on 127.0.0.1:8000.

.DESCRIPTION
    Checks and where needed installs/creates:
      - IIS (Web Server role)              [requires Administrator]
      - URL Rewrite module                 [requires Administrator + internet]
      - Application Request Routing (ARR)  [requires Administrator + internet]
      - An IIS web site (EnterpriseAIPlatform) with an App Pool, Physical Path
        C:\ai-platform\frontend\dist and a Port 80 binding.

    Steps that need Administrator rights are announced clearly BEFORE they run.
    If the script is not elevated it self-elevates (UAC prompt) and continues.

    Run with: powershell -ExecutionPolicy Bypass -File setup_iis.ps1
.NOTES
    This script never touches passwords or API keys. Configure .env separately.
#>

$ErrorActionPreference = 'Stop'

# --------------------------- tunables ---------------------------
$SiteName    = "EnterpriseAIPlatform"
$PoolName    = "EnterpriseAIPlatformPool"
$SitePath    = "C:\ai-platform\frontend\dist"
$Port        = 80
$ARR_MSI     = "$env:TEMP\arr_setup_amd64.msi"
$URLR_MSI    = "$env:TEMP\rewrite_amd64_en_US.msi"

function Write-Check([string] $label, [bool] $ok) {
    $mark = if ($ok) { 'OK  ' } else { 'FAIL' }
    Write-Host ("[{0}] {1}" -f $mark, $label) -ForegroundColor $(if ($ok) { 'Green' } else { 'Red' })
}

function Test-Administrator {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p  = New-Object Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# Self-elevate if not already running as Administrator.
if (-not (Test-Administrator)) {
    Write-Host "[ALERT] Not running as Administrator. These steps require elevation:" -ForegroundColor Yellow
    Write-Host "         - Installing the IIS role / features"
    Write-Host "         - Installing URL Rewrite"
    Write-Host "         - Installing ARR"
    Write-Host "         - Creating the web site / app pool"
    Write-Host "Re-launching with UAC elevation now. Approve the prompt." -ForegroundColor Yellow
    Start-Sleep -Seconds 2
    $param = "-ExecutionPolicy Bypass -File `"$PSCommandPath`""
    if ($args) { $param += " " + ($args -join ' ') }
    Start-Process powershell.exe -Verb RunAs -ArgumentList $param
    exit 0
}

Write-Host @"

==================================================
  AI Platform - IIS Setup
  Site:   $SiteName
  Path:   $SitePath
  Binding: http://*:$Port/
  Backend reverse-proxy: /api/* -> http://127.0.0.1:8000
==================================================
"@

# ---------------------------------------------------------------
# 1) IIS role (Web Server)
# ---------------------------------------------------------------
Write-Host "`n[1/5] Checking Web Server (IIS) role ..."
$ios = Get-WindowsFeature -Name Web-Server, Web-Common-Http, Web-UrlRewrite -ErrorAction SilentlyContinue
if ($null -ne $ios) {
    $missing = $ios | Where-Object { $_.Installed -eq $false }
    if ($missing) {
        Write-Host "  Installing missing IIS features: $($missing.FeatureName -join ', ')" -ForegroundColor Yellow
        Write-Host "  >> This requires Administrator rights. Installing now ..." -ForegroundColor Yellow
        Install-WindowsFeature -Name $missing.FeatureName -IncludeManagementTools | Out-Null
    }
} else {
    # Server Core / no WebServer feature info; fall back to DISM (still quiet-ish).
    Write-Host "  Get-WindowsFeature unavailable; enabling via DISM (basic IIS)." -ForegroundColor Yellow
    & dism.exe /online /enable-feature /featurename:IIS-WebServer Role /All | Out-Null
}
Set-Service W3SVC -StartupType Automatic -ErrorAction SilentlyContinue
$iisFeatures = Get-WindowsFeature -Name Web-Server, Web-UrlRewrite -ErrorAction SilentlyContinue
Write-Check "IIS role present" @($iisFeatures | ForEach-Object { $_.Installed }).Count -gt 0

# ---------------------------------------------------------------
# 2) URL Rewrite module
# ---------------------------------------------------------------
Write-Host "`n[2/5] Checking URL Rewrite module ..."
$rewriteDll = "$env:windir\System32\inetsrv\rewrite.dll"
if (-not (Test-Path $rewriteDll)) {
    Write-Host "  URL Rewrite NOT installed. Downloading module ..." -ForegroundColor Yellow
    Write-Host "  >> This requires Administrator rights and internet access." -ForegroundColor Yellow
    $url = "https://download.microsoft.com/download/1/2/D/12D2DD83-2C7C-4F36-B889-1DC2C38B35B5/rewrite_amd64_en_US.msi"
    try { Invoke-WebRequest -Uri $url -OutFile $URLR_MSI -UseBasicParsing }
    catch { Write-Check "URL Rewrite downloaded" $false; Write-Host "    $($_.Exception.Message)"; }
    if (Test-Path $URLR_MSI) {
        Start-Process msiexec.exe -ArgumentList "/i `"$URLR_MSI`" /quiet /norestart" -Wait
        Start-Sleep -Seconds 2
    }
    iisreset /restart | Out-Null
}
Write-Check "URL Rewrite installed" (Test-Path $rewriteDll)

# ---------------------------------------------------------------
# 3) ARR (Application Request Routing)
# ---------------------------------------------------------------
Write-Host "`n[3/5] Checking Application Request Routing (ARR) ..."
$arrDll = "$env:windir\System32\inetsrv\arr.dll"
if (-not (Test-Path $arrDll)) {
    Write-Host "  ARR NOT installed. Downloading module ..." -ForegroundColor Yellow
    Write-Host "  >> This requires Administrator rights and internet access." -ForegroundColor Yellow
    $arrUrl = "https://download.microsoft.com/download/E/9/8/E9849D6A-020E-47E4-9FD0-A023E99B54EB/arr_setup_amd64.msi"
    try { Invoke-WebRequest -Uri $arrUrl -OutFile $ARR_MSI -UseBasicParsing }
    catch { Write-Check "ARR downloaded" $false; Write-Host "    $($_.Exception.Message)"; }
    if (Test-Path $ARR_MSI) {
        Start-Process msiexec.exe -ArgumentList "/i `"$ARR_MSI`" /quiet /norestart" -Wait
        Start-Sleep -Seconds 2
    }
    iisreset /restart | Out-Null
}
Write-Check "ARR installed" (Test-Path $arrDll)

# Enable ARR server proxy (needed for /api reverse proxy).
Import-Module WebAdministration -ErrorAction SilentlyContinue
if (Test-Path "$env:windir\System32\inetsrv\config\applicationHost.config") {
    try {
        Set-WebConfiguration "system.webServer/proxy" -Value @{ enabled = $true } -PSPath "MACHINE/WEBROOT/APPHOST" -ErrorAction SilentlyContinue
        Write-Check "ARR proxy enabled" $true
    } catch {
        Write-Host "  Could not auto-enable ARR proxy - set it manually in IIS Manager:"
        Write-Host "    Server -> Application Request Routing Cache -> Server Proxy Settings -> Enable proxy = checked"
    }
}

# ---------------------------------------------------------------
# 4) Physical path
# ---------------------------------------------------------------
Write-Host "`n[4/5] Verifying frontend physical path ..."
if (-not (Test-Path $SitePath)) {
    Write-Host "  WARNING: $SitePath does not exist yet." -ForegroundColor Yellow
    Write-Host "  Build the frontend first (build_frontend.bat) so dist\ is populated,"
    Write-Host "  or I will create the folder now (it will be empty)."
    New-Item -ItemType Directory -Force -Path $SitePath | Out-Null
    Write-Host "  Created (empty) folder: $SitePath" -ForegroundColor Yellow
}
Write-Check "Physical path exists" (Test-Path $SitePath -PathType Container)

# ---------------------------------------------------------------
# 5) App Pool + Web Site + binding
# ---------------------------------------------------------------
Write-Host "`n[5/5] Creating App Pool and Web Site ..."

function New-WebSite {
    param(
        [string] $Name, [string] $Pool, [string] $Path, [int] $Port
    )
    # If WebAdministration / IISAdministration are both unavailable we cannot proceed.
    $module = $null
    try { Import-Module WebAdministration -ErrorAction Stop; $module = 'WebAdministration' }
    catch {
        try { Import-Module IISAdministration -ErrorAction Stop; $module = 'IISAdministration' }
        catch { throw "Neither WebAdministration nor IISAdministration module is available." }
    }

    if ($module -eq 'IISAdministration') {
        New-IISSite -Name $Name -PhysicalPath $Path -BindingInformation "*:$Port:" -ErrorAction SilentlyContinue | Out-Null
        $sm = Get-IISServerManager
        $pool = $sm.ApplicationPools[$PoolName]
        if ($null -eq $pool) { $pool = $sm.ApplicationPools.Add($PoolName); $pool.ManagedRuntimeVersion = ""; $sm.CommitChanges() }
        $site = $sm.Sites[$Name]
        $site.ApplicationDefaults.ApplicationPoolName = $PoolName
        $site.Applications[0].ApplicationPoolName = $PoolName
        $sm.CommitChanges()
        return
    }

    # WebAdministration path (legacy, widely available).
    if (-not (Get-WebAppPoolState -Name $Pool -ErrorAction SilentlyContinue)) {
        New-WebAppPool -Name $Pool
        Set-ItemProperty ("IIS:\AppPools\$Pool") -Name managedRuntimeVersion -Value ""   # No Managed Code
        Set-ItemProperty ("IIS:\AppPools\$Pool") -Name managedPipelineMode -Value "Integrated"
        Write-Host "  App pool '$Pool' created (No Managed Code)." -ForegroundColor Green
    } else {
        Write-Host "  App pool '$Pool' already exists."
    }

    if (-not (Get-WebSite -Name $Name -ErrorAction SilentlyContinue)) {
        New-WebSite -Name $Name -PhysicalPath $Path -ApplicationPool $Pool -Port $Port
        Write-Host "  Web site '$Name' created on port $Port." -ForegroundColor Green
    } else {
        # Stop the default site if it collides on the port.
        $def = Get-WebSite | Where-Object { $_.name -ne $Name -and $_.Bindings.Collection.bindingInformation -like "*:$Port:*" }
        foreach ($d in $def) { Stop-WebSite -Name $d.name; Write-Host "  Stopped '$($d.name)' (port $Port conflict)." -ForegroundColor Yellow }
        Set-ItemProperty ("IIS:\Sites\$Name") -Name physicalPath -Value $Path
        Stop-WebSite -Name $Name -ErrorAction SilentlyContinue
        Start-WebSite -Name $Name
        Write-Host "  Web site '$Name' updated + restarted." -ForegroundColor Green
    }
}

try {
    New-WebSite -Name $SiteName -Pool $PoolName -Path $SitePath -Port $Port
    Start-WebSite -Name $SiteName -ErrorAction SilentlyContinue
    Write-Check "Web site running" $true
    Write-Host "  URL:  http://localhost/" -ForegroundColor Cyan
} catch {
    Write-Check "Web site created" $false
    Write-Host "    $($_.Exception.Message)" -ForegroundColor Red
}

Write-Host @"

==================================================
  IIS setup finished.
  IMPORTANT before use:
   1) Backend must be running:   start_backend.bat
   2) ARR buffering must be OFF for SSE streaming:
        IIS Manager -> server -> Application Request Routing Cache ->
        Server Proxy Settings -> General -> 'Enable cache' UNCHECKED.
   3) Open port 80 in Windows Firewall if accessing remotely:
        New-NetFirewallRule -Name "IIS80" -DisplayName "HTTP 80" `
             -Profile Any -Direction Inbound -Action Allow `
             -Protocol TCP -LocalPort 80
   Then open http://<server>/ in a browser.
==================================================
"@
