@echo off
setlocal
REM ============================================================
REM  health_check.bat  -  full system health check
REM  Tests: Python, Python packages, SQL Server, BGE-M3, GPU/CUDA,
REM         Embedding, ChromaDB, Backend, API health.
REM  Optionally pass extra args through to scripts\health_check.py.
REM
REM  NOTE: the "Backend" and "API" checks need the backend running.
REM        Start it first with start_backend.bat.
REM ============================================================

set "ROOT=%~dp0"
set "PYEXE=%ROOT%bachend\.venv\Scripts\python.exe"

if not exist "%PYEXE%" (
    echo [ERROR] Virtual environment not found at bachend\.venv
    echo         Create it with deploy_backend.bat, or manually:
    echo             python -m venv bachend\.venv
    echo             bachend\.venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

"%PYEXE%" "%ROOT%scripts\health_check.py" %*
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="0" (
    echo [OK] All components passed.
) else (
    echo [FAIL] One or more components failed - see FAIL lines above for details.
    echo        Check the specific component message to find where the problem is.
)
echo.
pause
endlocal
exit /b %RC%
