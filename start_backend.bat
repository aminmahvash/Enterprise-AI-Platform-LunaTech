@echo off
setlocal
REM ============================================
REM  Start the FastAPI backend (Production-safe)
REM  Host: 127.0.0.1 :8000 (IIS/ARR proxies :80 -> :8000)
REM  - no reload, single worker (SSE requires 1 shared stream registry)
REM  - uses the project virtualenv's python directly
REM ============================================
cd /d "%~dp0backend"

set "PYEXE=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%PYEXE%" (
    echo [ERROR] Virtual environment not found at backend\.venv
    echo         Create it with:  python -m venv backend\.venv
    pause
    exit /b 1
)

echo Starting backend on 127.0.0.1:8000 ...
echo   - Port 8000 is bound to localhost ONLY (not exposed to the Internet).
echo   - IIS acts as the reverse proxy on :80 for ^/api^/*.
"%~dp0backend\.venv\Scripts\python.exe" run_production.py

endlocal
