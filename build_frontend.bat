@echo off
setlocal
REM ============================================
REM  Build the React frontend and ensure web.config
REM  is placed inside the output dist folder.
REM  Output: Frontend build: SUCCESS / FAILED
REM ============================================

set "ROOT=%~dp0"
set "DIST=%ROOT%frontend\dist"

cd /d "%ROOT%frontend"

echo Building frontend (npm install) ...
call npm install
if errorlevel 1 (
    echo.
    echo Frontend build: FAILED - npm install failed
    pause
    exit /b 1
)

REM Vite normally empties outDir, but remove it explicitly so an interrupted
REM previous build can never leave stale IIS assets behind.
if exist "%DIST%" (
    echo Removing previous frontend\dist ...
    rmdir /s /q "%DIST%"
    if exist "%DIST%" (
        echo.
        echo Frontend build: FAILED - could not remove previous dist
        pause
        exit /b 1
    )
)

echo.
echo Building frontend (npm run build) ...
call npm run build
if errorlevel 1 (
    echo.
    echo Frontend build: FAILED - npm run build failed
    pause
    exit /b 1
)

REM Ensure IIS web.config is copied into dist (built-in copy + explicit fallback).
if exist "public\web.config" (
    copy /y "public\web.config" "dist\web.config" >nul
)

if not exist "%DIST%\index.html" (
    echo.
    echo Frontend build: FAILED - frontend\dist index.html was not produced
    pause
    exit /b 1
)

if not exist "%DIST%\web.config" (
    echo [WARNING] web.config not found in dist. Check frontend\public\web.config
)

echo.
echo Frontend build: SUCCESS
echo Output:
echo %DIST%
echo.
echo Copy the contents of dist into the IIS site physical path (C:\ai-platform\frontend\dist).
echo.
pause
endlocal
