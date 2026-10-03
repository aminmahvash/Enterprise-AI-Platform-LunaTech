@echo off
setlocal EnableExtensions

cd /d "%~dp0"

set "PYEXE=%~dp0backend\.venv\Scripts\python.exe"
set /a FAILED=0

if not exist "%PYEXE%" (
    echo [FAIL] Virtual environment was not found:
    echo        %PYEXE%
    echo.
    echo Create it with:
    echo        python -m venv backend\.venv
    exit /b 1
)

echo.
echo === compileall ===
"%PYEXE%" -m compileall backend\app
call :RECORD_RESULT "compileall" %ERRORLEVEL%

echo.
echo === test_golden ===
"%PYEXE%" backend\test_golden.py
call :RECORD_RESULT "test_golden" %ERRORLEVEL%

echo.
echo === test_router_fixes ===
"%PYEXE%" backend\test_router_fixes.py
call :RECORD_RESULT "test_router_fixes" %ERRORLEVEL%

echo.
echo === test_coverage_guard ===
"%PYEXE%" backend\test_coverage_guard.py
call :RECORD_RESULT "test_coverage_guard" %ERRORLEVEL%

echo.
echo === test_incident_date_range ===
"%PYEXE%" backend\test_incident_date_range.py
call :RECORD_RESULT "test_incident_date_range" %ERRORLEVEL%

echo.
echo === test_incident_conversation ===
"%PYEXE%" backend\test_incident_conversation.py
call :RECORD_RESULT "test_incident_conversation" %ERRORLEVEL%

echo.
echo === test_ticket_context_patch ===
"%PYEXE%" backend\test_ticket_context_patch.py
call :RECORD_RESULT "test_ticket_context_patch" %ERRORLEVEL%

echo.
echo === test_phase3_closure ===
"%PYEXE%" backend\test_phase3_closure.py
call :RECORD_RESULT "test_phase3_closure" %ERRORLEVEL%

echo.
echo === test_phase3_corrective ===
"%PYEXE%" backend\test_phase3_corrective.py
call :RECORD_RESULT "test_phase3_corrective" %ERRORLEVEL%

echo.
echo === test_phase3_reopened ===
"%PYEXE%" backend\test_phase3_reopened.py
call :RECORD_RESULT "test_phase3_reopened" %ERRORLEVEL%

echo.
echo === test_phase3_verify ===
"%PYEXE%" backend\test_phase3_verify.py
call :RECORD_RESULT "test_phase3_verify" %ERRORLEVEL%

echo.
echo === test_phase3_session ===
"%PYEXE%" backend\test_phase3_session.py
call :RECORD_RESULT "test_phase3_session" %ERRORLEVEL%

echo.
echo === test_phase3_stream ===
"%PYEXE%" backend\test_phase3_stream.py
call :RECORD_RESULT "test_phase3_stream" %ERRORLEVEL%

echo.
echo === test_phase3_errors ===
"%PYEXE%" backend\test_phase3_errors.py
call :RECORD_RESULT "test_phase3_errors" %ERRORLEVEL%

echo.
echo === test_phase3_resources ===
"%PYEXE%" backend\test_phase3_resources.py
call :RECORD_RESULT "test_phase3_resources" %ERRORLEVEL%

echo.
echo === test_offline_guard ===
"%PYEXE%" -m pytest -s backend\test_offline_guard.py
call :RECORD_RESULT "test_offline_guard" %ERRORLEVEL%

echo.
echo === test_phase3_package4_qa ===
"%PYEXE%" -m pytest -s backend\test_phase3_package4_qa.py
call :RECORD_RESULT "test_phase3_package4_qa" %ERRORLEVEL%

echo.
echo === test_context_followup ===
"%PYEXE%" -m pytest -s backend\test_context_followup.py
call :RECORD_RESULT "test_context_followup" %ERRORLEVEL%

echo.
echo === test_acceptance_ordinal ===
"%PYEXE%" -m pytest -s backend\test_acceptance_ordinal.py
call :RECORD_RESULT "test_acceptance_ordinal" %ERRORLEVEL%

echo.
echo === git diff --check ===
git diff --check
call :RECORD_RESULT "git diff --check" %ERRORLEVEL%

echo.
echo === git diff --cached --check ===
git diff --cached --check
call :RECORD_RESULT "git diff --cached --check" %ERRORLEVEL%

echo.
if %FAILED% EQU 0 (
    echo VALIDATE: PASS - all checks passed
    exit /b 0
)

echo VALIDATE: FAIL - %FAILED% check^(s^) failed
exit /b 1


:RECORD_RESULT
set "CHECK_LABEL=%~1"
set "CHECK_CODE=%~2"

if "%CHECK_CODE%"=="0" (
    echo [%CHECK_LABEL%] PASS
) else (
    echo [%CHECK_LABEL%] FAIL - exit code %CHECK_CODE%
    set /a FAILED+=1
)

exit /b 0