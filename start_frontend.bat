@echo off
setlocal
REM ============================================
REM  Start the Vite dev server (Development only)
REM  Proxies /api -> http://127.0.0.1:8000
REM  For Production the frontend is built to dist/ and
REM  served by IIS; do NOT run this on the server.
REM ============================================
cd /d "%~dp0frontend"

if not exist "node_modules" (
    echo Installing frontend dependencies ...
    call npm install
    if errorlevel 1 ( echo [ERROR] npm install failed & pause & exit /b 1 )
)

echo Starting Vite dev server on http://localhost:5173 ...
call npm run dev

endlocal
