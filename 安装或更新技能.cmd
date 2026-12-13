@echo off
setlocal
cd /d "%~dp0"
python -X utf8 -m pip install --user --only-binary=:all: --disable-pip-version-check -r requirements-skill.txt
if errorlevel 1 goto failed
python -X utf8 install_skill.py
if errorlevel 1 goto failed
pause
exit /b 0
:failed
echo Installation failed. Check the error above.
pause
exit /b 1
