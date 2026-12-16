@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if /i "%~1"=="--check" (
    call "%CD%\run.bat" --check
    exit /b
)
call "%CD%\run.bat" --check >nul 2>&1
if not errorlevel 1 (
    echo [Forensic_LTKB] The current environment is ready.
    exit /b 0
)
set "PYTHON=%CD%\.venv\Scripts\python.exe"
if exist "%PYTHON%" (
    "%PYTHON%" -c "import sys; assert sys.version_info[:2] == (3, 14)"
    if errorlevel 1 (
        echo [Forensic_LTKB] The current .venv is broken or uses a different Python version.
        echo Restore Python 3.14 or move the current .venv before running setup again.
        goto :failed
    )
) else (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3.14 -m venv .venv
    ) else (
        python -c "import sys; assert sys.version_info[:2] == (3, 14)" && python -m venv .venv
    )
    if errorlevel 1 (
        echo [Forensic_LTKB] Install Python 3.14 and make it available as py or python.
        goto :failed
    )
)
"%PYTHON%" -m pip install -r requirements.txt
if errorlevel 1 goto :failed
call "%CD%\run.bat" --check
if errorlevel 1 (
    echo [Forensic_LTKB] Restore missing ExifTool or model files from this project.
    goto :failed
)
exit /b 0

:failed
pause
exit /b 1
