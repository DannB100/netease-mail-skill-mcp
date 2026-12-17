@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -X utf8 "netease-mail\scripts\attachment_manager.py"
) else (
    python -X utf8 "netease-mail\scripts\attachment_manager.py"
)
if errorlevel 1 pause
