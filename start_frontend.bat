@echo off
setlocal
cd /d "%~dp0"
set "LOCAL_MODEL=qwen2.5vl:7b"
if /I "%~1"=="mock" (
    echo Mock is not part of this local launcher. Run start_local.bat.
    pause
    exit /b 2
)
if /I "%~1"=="normal" goto selected
if /I "%~1"=="local" goto selected
if not "%~1"=="" set "LOCAL_MODEL=%~1"
goto run
:selected
if not "%~2"=="" set "LOCAL_MODEL=%~2"
:run
powershell.exe -NoProfile -File "%~dp0scripts\start_local.ps1" -EnsureRunning -Model "%LOCAL_MODEL%"
set "LOCAL_EXIT=%errorlevel%"
echo.
echo Local launcher exit code: %LOCAL_EXIT%
echo Log: %~dp0data\logs\start_local.log
pause
exit /b %LOCAL_EXIT%
