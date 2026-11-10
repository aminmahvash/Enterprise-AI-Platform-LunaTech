@echo off
setlocal
cd /d "%~dp0"
set "TEXT2SQL_ENABLED=1"
set "PYTHONUTF8=1"
if not defined TEXT2SQL_PYTHON set "TEXT2SQL_PYTHON=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%TEXT2SQL_PYTHON%" (
    echo Set TEXT2SQL_PYTHON to an existing Python with the repository dependencies.
    exit /b 1
)
if "%~1"=="--provision" (
    "%TEXT2SQL_PYTHON%" backend\run_text2sql_18006.py --provision
    exit /b
)
if not exist ".runtime-18006\budget.sqlite3" (
    echo Missing budget. Provision once with launcher-18006.bat --provision.
    exit /b 1
)
if not exist "frontend\dist\index.html" (
    echo Build this worktree's frontend with npm run build before launching.
    exit /b 1
)
"%TEXT2SQL_PYTHON%" backend\run_text2sql_18006.py
exit /b
