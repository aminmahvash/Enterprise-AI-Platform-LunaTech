@echo off
setlocal
cd /d "%~dp0"
if /I "%~1"=="gemini-test" (
    powershell.exe -NoProfile -File "%~dp0scripts\start_local.ps1" -GeminiSynthetic
) else if "%~1"=="" (
    powershell.exe -NoProfile -File "%~dp0scripts\start_local.ps1"
) else (
    powershell.exe -NoProfile -File "%~dp0scripts\start_local.ps1" -Model "%~1"
)
set "LOCAL_EXIT=%errorlevel%"
echo.
echo start_local exit code: %LOCAL_EXIT%
echo Log: %~dp0data\logs\start_local.log
pause
exit /b %LOCAL_EXIT%
