@echo off
setlocal EnableExtensions
chcp 65001 >nul

cd /d "%~dp0"

set "PYEXE=%~dp0backend\.venv\Scripts\python.exe"
set /a FAILED=0

if not exist "%PYEXE%" (
    echo [FAIL] Virtual environment not found: %PYEXE%
    exit /b 1
)

echo ===================================================
echo [1/4] CHECKING PYTHON SYNTAX AND COMPILATION
echo ===================================================
"%PYEXE%" -m compileall backend\app
call :RECORD_RESULT "compileall" %ERRORLEVEL%

echo.
echo ===================================================
echo [2/4] CORE ACCEPTANCE, CONTEXT AND GATE D TESTS
echo ===================================================

"%PYEXE%" backend\test_offline_guard.py
call :RECORD_RESULT "test_offline_guard" %ERRORLEVEL%

"%PYEXE%" backend\test_phase3_package4_qa.py
call :RECORD_RESULT "test_phase3_package4_qa" %ERRORLEVEL%

"%PYEXE%" backend\test_context_followup.py
call :RECORD_RESULT "test_context_followup" %ERRORLEVEL%

"%PYEXE%" backend\test_acceptance_ordinal.py
call :RECORD_RESULT "test_acceptance_ordinal" %ERRORLEVEL%

"%PYEXE%" backend\test_cross_customer_ordinal.py
call :RECORD_RESULT "test_cross_customer_ordinal" %ERRORLEVEL%

"%PYEXE%" backend\test_ticket_context_patch.py
call :RECORD_RESULT "test_ticket_context_patch" %ERRORLEVEL%

echo.
echo ===================================================
echo [3/4] PHASE 3 PIPELINE AND SYSTEM INTEGRATION TESTS
echo ===================================================

"%PYEXE%" backend\test_phase3_closure.py
call :RECORD_RESULT "test_phase3_closure" %ERRORLEVEL%

"%PYEXE%" backend\test_phase3_corrective.py
call :RECORD_RESULT "test_phase3_corrective" %ERRORLEVEL%

"%PYEXE%" backend\test_phase3_reopened.py
call :RECORD_RESULT "test_phase3_reopened" %ERRORLEVEL%

"%PYEXE%" backend\test_phase3_verify.py
call :RECORD_RESULT "test_phase3_verify" %ERRORLEVEL%

"%PYEXE%" backend\test_phase3_session.py
call :RECORD_RESULT "test_phase3_session" %ERRORLEVEL%

"%PYEXE%" backend\test_phase3_stream.py
call :RECORD_RESULT "test_phase3_stream" %ERRORLEVEL%

"%PYEXE%" backend\test_phase3_errors.py
call :RECORD_RESULT "test_phase3_errors" %ERRORLEVEL%

"%PYEXE%" backend\test_phase3_resources.py
call :RECORD_RESULT "test_phase3_resources" %ERRORLEVEL%

echo.
echo ===================================================
echo [4/4] ROUTING, COVERAGE AND PARSER TESTS
echo ===================================================

"%PYEXE%" backend\test_coverage_guard.py
call :RECORD_RESULT "test_coverage_guard" %ERRORLEVEL%

"%PYEXE%" backend\test_router_fixes.py
call :RECORD_RESULT "test_router_fixes" %ERRORLEVEL%

"%PYEXE%" backend\test_routing_safety.py
call :RECORD_RESULT "test_routing_safety" %ERRORLEVEL%

"%PYEXE%" backend\test_route.py
call :RECORD_RESULT "test_route" %ERRORLEVEL%

"%PYEXE%" backend\test_resolve.py
call :RECORD_RESULT "test_resolve" %ERRORLEVEL%

"%PYEXE%" backend\test_extract.py
call :RECORD_RESULT "test_extract" %ERRORLEVEL%

"%PYEXE%" backend\test_colloquial.py
call :RECORD_RESULT "test_colloquial" %ERRORLEVEL%

"%PYEXE%" backend\test_opportunity_routing.py
call :RECORD_RESULT "test_opportunity_routing" %ERRORLEVEL%

"%PYEXE%" backend\test_incident_conversation.py
call :RECORD_RESULT "test_incident_conversation" %ERRORLEVEL%

"%PYEXE%" backend\test_incident_date_range.py
call :RECORD_RESULT "test_incident_date_range" %ERRORLEVEL%

echo.
echo ===================================================
echo GIT INTEGRITY CHECKS
echo ===================================================
git diff --check
call :RECORD_RESULT "git diff --check" %ERRORLEVEL%

echo.
if %FAILED% EQU 0 (
    echo [SUMMARY] ALL CHECKS PASSED - ZERO FAILURES
    exit /b 0
)

echo [SUMMARY] RUN FINISHED WITH %FAILED% FAILED TEST SUITES
exit /b 1

:RECORD_RESULT
set "LABEL=%~1"
set "CODE=%~2"
if "%CODE%"=="0" (
    echo [PASS] %LABEL%
) else (
    echo [FAIL] %LABEL% - Exit code: %CODE%
    set /a FAILED+=1
)
exit /b 0