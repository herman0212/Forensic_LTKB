@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if /i "%~1"=="--check" (
    call run.bat --check
    exit /b
)
if exist ".venv\Scripts\python.exe" goto :install
where py >nul 2>&1
if errorlevel 1 (
    python -c "import sys; assert sys.version_info[:2] == (3, 14)" && python -m venv .venv
) else (
    py -3.14 -m venv .venv
)
if errorlevel 1 exit /b 1
:install
".venv\Scripts\python.exe" -c "import sys; assert sys.version_info[:2] == (3, 14)"
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
call run.bat --check
if errorlevel 1 (
    echo [Forensic_LTKB] Check the runtime bundle and ExifTool paths in README.md.
    exit /b 1
)
exit /b 0
