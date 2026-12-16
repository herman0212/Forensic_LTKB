@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHON=%CD%\.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo [Forensic_LTKB] Missing .venv\Scripts\python.exe. Run setup.bat first.
    goto :failed
)
"%PYTHON%" -c "import sys; print('Python', sys.version.split()[0])"
if errorlevel 1 (
    echo [Forensic_LTKB] The virtual environment cannot start. Run setup.bat or repair Python.
    goto :failed
)
"%PYTHON%" -c "import PySide6, matplotlib, reportlab; from PIL import Image; from core.exiftool import executable_path, version; from main import active_model; print('ExifTool', version(executable_path())); models=[active_model(name) for name in ('V1','IF-V2','IF-V3')]; print('Models and SHA-256 receipts:', ', '.join(model['name'] for model in models))"
if errorlevel 1 (
    echo [Forensic_LTKB] Dependency, ExifTool or model check failed. See the error above.
    goto :failed
)
if /i "%~1"=="--check" exit /b 0
"%PYTHON%" "%CD%\main.py"
if errorlevel 1 (
    echo [Forensic_LTKB] The GUI could not start. See the error above.
    goto :failed
)
exit /b 0

:failed
if /i not "%~1"=="--check" pause
exit /b 1
