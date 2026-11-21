@echo off
setlocal
echo Experimental 18004 only. Provider acceptance is stopped on 429; do not repeat model tests yet.
"C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe" -B "%~dp0launch_b.py" open
exit /b %errorlevel%
