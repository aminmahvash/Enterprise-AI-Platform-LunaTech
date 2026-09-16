@echo off
setlocal EnableDelayedExpansion
REM ============================================
REM  validate_backend.bat - offline regression gate
REM  - runnable from any working directory
REM  - uses backend\.venv\Scripts\python.exe only
REM  - never starts the backend, installs, or modifies data
REM ============================================
cd /d "%~dp0"
set "ROOT=%~dp0"
set "PYEXE=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%PYEXE%" (
    echo [FAIL] Virtual environment not found at backend\.venv
    echo        Create it with:  python -m venv backend\.venv
    exit /b 1
)

set "FAILED=0"

call :RUN "compileall" "%PYEXE%" -m compileall backend\app
call :RUN "test_golden" "%PYEXE%" backend\test_golden.py
call :RUN "test_router_fixes" "%PYEXE%" backend\test_router_fixes.py
call :RUN "test_coverage_guard" "%PYEXE%" backend\test_coverage_guard.py
call :RUN "test_incident_date_range" "%PYEXE%" backend\test_incident_date_range.py
call :RUN "git diff --check" git diff --check

echo.
if "%FAILED%"=="0" (
    echo VALIDATE: PASS - all checks passed
    exit /b 0
) else (
    echo VALIDATE: FAIL - %FAILED% check^(s^) failed
    exit /b 1
)

:RUN
set "LABEL=%~1"
shift
echo.
echo === %LABEL% ===
call %1 %2 %3 %4 %5 %6 %7 %8 %9
if errorlevel 1 (
    echo [%LABEL%] FAIL
    set /a FAILED+=1
) else (
    echo [%LABEL%] PASS
)
exit /b 0
