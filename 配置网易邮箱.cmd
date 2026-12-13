@echo off
setlocal
cd /d "%~dp0"
python -c "import imapclient, win32cred, tkinter" >nul 2>nul
if not errorlevel 1 (
    python -X utf8 "netease-mail\scripts\setup_mail.pyw"
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -X utf8 "netease-mail\scripts\setup_mail.pyw"
) else (
    echo Please install the Python dependencies first.
    pause
    exit /b 1
)
if errorlevel 1 pause
