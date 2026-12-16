@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist ".venv\Scripts\python.exe" (
    echo [Forensic_LTKB] Run setup.bat to install the Python environment.
    exit /b 1
)
".venv\Scripts\python.exe" "main.py" %*
exit /b %errorlevel%
