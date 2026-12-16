@echo off
setlocal
cd /d "%~dp0"
python -X utf8 -c "import sys, tkinter, pip; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if errorlevel 1 (
    echo Install Python 3.11 or newer with pip and Tcl/Tk. Enable Add Python to PATH.
    echo Python 3.12 is recommended. Reopen this installer after installation.
    goto failed
)
set "scope=--user"
python -X utf8 -c "import sys; sys.exit(sys.prefix == sys.base_prefix)"
if not errorlevel 1 set "scope="
python -X utf8 -m pip install %scope% --only-binary=:all: --disable-pip-version-check -r requirements-skill.txt
if errorlevel 1 goto failed
python -X utf8 install_skill.py
if errorlevel 1 goto failed
pause
exit /b 0
:failed
echo Installation failed. Check the error above.
pause
exit /b 1
