@echo off
setlocal
cd /d "%~dp0"
echo ===================================================
echo LunaTech Enterprise AI - Local Owner Launcher
echo ===================================================
if exist "%~dp0backend\run_owner_pilot.py" (
    "%~dp0backend\.venv\Scripts\python.exe" -B "%~dp0backend\run_owner_pilot.py" %*
) else (
    call "%~dp0start_local.bat" %*
)
set "EXIT_CODE=%errorlevel%"
if %EXIT_CODE% neq 0 (
    echo.
    echo Launcher exited with code: %EXIT_CODE%
    pause
)
exit /b %EXIT_CODE%
