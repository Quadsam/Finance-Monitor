@echo off
setlocal
cd /d "%~dp0"
py -3 -V >nul 2>&1
if errorlevel 1 goto fallback
py -3 -I -B localhost.py
goto finish
:fallback
python -V >nul 2>&1
if errorlevel 1 goto missing
python -I -B localhost.py
goto finish
:missing
echo Install Python 3.10 or newer first.
pause
exit /b 1
:finish
if errorlevel 1 pause
