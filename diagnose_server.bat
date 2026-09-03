@echo off
setlocal
REM ============================================================
REM  Server diagnostic: find where /api/chat fails on the server.
REM  Usage:
REM    diagnose_server.bat                 connectivity + config
REM    diagnose_server.bat --stream local  also try a real Local stream
REM    diagnose_server.bat --stream cloud  also try a real Cloud stream
REM  Requires backend running (start_backend.bat) for --stream.
REM ============================================================
cd /d "%~dp0bachend"

set "PYEXE=%~dp0bachend\.venv\Scripts\python.exe"
if not exist "%PYEXE%" (
    echo [ERROR] venv not found at bachend\.venv
    pause
    exit /b 1
)

"%PYEXE%" diagnose.py %*
echo.
pause
endlocal
