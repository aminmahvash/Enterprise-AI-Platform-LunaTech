@echo off
setlocal
cd /d "%~dp0"
echo ===================================================
echo LunaTech Enterprise AI - Local Owner Launcher
echo ===================================================
if not exist "%~dp0backend\run_owner_pilot.py" (
    echo ERROR: Owner runtime is missing. No alternate runtime was started.
    exit /b 1
)
if not exist "%~dp0backend\.venv\Scripts\python.exe" (
    echo ERROR: Project Python is missing. No alternate runtime was started.
    exit /b 1
)
"%~dp0backend\.venv\Scripts\python.exe" -B "%~dp0backend\run_owner_pilot.py" %*
set "EXIT_CODE=%errorlevel%"
if %EXIT_CODE% neq 0 (
    echo.
    echo Launcher exited with code: %EXIT_CODE%
    pause
)
exit /b %EXIT_CODE%
