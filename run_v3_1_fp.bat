@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
".venv\Scripts\python.exe" "scripts\analyze_v3_1_fp.py" %*
exit /b %errorlevel%
