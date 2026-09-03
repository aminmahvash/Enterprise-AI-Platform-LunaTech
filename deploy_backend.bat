@echo off
setlocal enabledelayedexpansion
REM ============================================================
REM  deploy_backend.bat  -  prepare the backend on a Windows Server
REM
REM  Run this from the project root (the folder that contains
REM  requirements.txt and bachend\), e.g.:
REM       cd C:\ai-platform
REM       deploy_backend.bat
REM
REM  Steps:
REM   1) Create the project path / runtime folders
REM   2) Create a Python virtual environment
REM   3) Install dependencies
REM   4) Prepare the backend (runtime dirs)
REM   5) Create .env from .env.example ONLY if .env is missing
REM   6) Verify the install
REM  No secrets/keys are written by this script.
REM ============================================================

set "ROOT=%~dp0"
echo Project root: %ROOT%

REM ---------------------------------------------------------
REM  0) Locate Python
REM ---------------------------------------------------------
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] python not found on PATH.
    echo         Install Python 3.10+ from https://www.python.org
    echo         and tick "Add python.exe to PATH", then re-run.
    pause
    exit /b 1
)
python --version
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required.
    pause
    exit /b 1
)

REM ---------------------------------------------------------
REM  1) Create the project path / runtime folders
REM ---------------------------------------------------------
echo.
echo [1/6] Creating runtime folders ...
if not exist "%ROOT%bachend"  mkdir "%ROOT%bachend"
if not exist "%ROOT%data"         mkdir "%ROOT%data"
if not exist "%ROOT%data\logs"    mkdir "%ROOT%data\logs"
if not exist "%ROOT%data\vectorstore" mkdir "%ROOT%data\vectorstore"
if not exist "%ROOT%storage\uploads"  mkdir "%ROOT%storage\uploads"
echo       data\logs, data\vectorstore, storage\uploads ready.

REM ---------------------------------------------------------
REM  2) Create the Python virtual environment
REM ---------------------------------------------------------
echo.
echo [2/6] Creating virtual environment (bachend\.venv) ...
if exist "%ROOT%bachend\.venv" (
    echo       .venv already exists; keeping it.
) else (
    python -m venv "%ROOT%bachend\.venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create the virtual environment.
        pause
        exit /b 1
    )
    echo       .venv created.
)

set "PIP=%ROOT%bachend\.venv\Scripts\pip.exe"
set "PYEXE=%ROOT%bachend\.venv\Scripts\python.exe"
if not exist "%PIP%" (
    echo [ERROR] pip not found in bachend\.venv\Scripts.
    pause
    exit /b 1
)

REM ---------------------------------------------------------
REM  3) Install dependencies
REM ---------------------------------------------------------
echo.
echo [3/6] Installing dependencies from requirements.txt ...
"%PIP%" install --upgrade pip
"%PIP%" install -r "%ROOT%requirements.txt"
if errorlevel 1 (
    echo [ERROR] Dependency installation failed (pip install -r requirements.txt).
    echo         Inspect the pip output above for the failing package.
    pause
    exit /b 1
)
echo       Dependencies installed.

REM ---------------------------------------------------------
REM  4) Prepare the backend (config check + embedding model note)
REM ---------------------------------------------------------
echo.
echo [4/6] Preparing backend ...
pushd "%ROOT%bachend"
"%PYEXE%" -c "import fastapi,uvicorn,pydantic_settings,chromadb,sentence_transformers,pyodbc; print('      Core imports OK.')"
if errorlevel 1 (
    echo [ERROR] A core backend import failed. See output above.
    popd
    pause
    exit /b 1
)
popd
echo       Backend ready.

REM ---------------------------------------------------------
REM  5) Create .env from .env.example ONLY if missing
REM ---------------------------------------------------------
echo.
echo [5/6] Ensuring .env ...
if exist "%ROOT%.env" (
    echo       .env already exists; left unchanged.
) else (
    if exist "%ROOT%.env.example" (
        copy /y "%ROOT%.env.example" "%ROOT%.env" >nul
        echo       .env created from .env.example - EDIT IT to set your
        echo       SQL_HOST / SQL_USERNAME / SQL_PASSWORD and any API keys.
    ) else (
        echo [ERROR] .env.example not found. Cannot create .env.
        pause
        exit /b 1
    )
)

REM ---------------------------------------------------------
REM  6) Verify the whole install
REM ---------------------------------------------------------
echo.
echo [6/6] Verifying install ...
pushd "%ROOT%bachend"
"%PYEXE%" -c "from app.core.config import get_settings; s=get_settings(); print('      Settings OK. data_dir=%s' % s.data_dir); print('      embedding_provider=%s model=%s' % (s.embedding_provider, s.local_embedding_model))"
set "VERIFY_RC=%ERRORLEVEL%"
popd

if not "%VERIFY_RC%"=="0" (
    echo.
    echo Backend deployment preparation: FAILED
    echo Reason: settings / config import failed. Review the error above.
    pause
    exit /b 1
)

echo.
echo Backend deployment preparation: SUCCESS
echo ------------------------------------------------------------
echo   Next:
echo     1) Edit .env (SQL_HOST, SQL_USERNAME, SQL_PASSWORD, keys).
echo     2) Verify the health of every component: health_check.bat
echo     3) Build the frontend:                      build_frontend.bat
echo     4) Start the backend:                       start_backend.bat
echo ------------------------------------------------------------
echo.
pause
endlocal
