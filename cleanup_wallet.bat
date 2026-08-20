@echo off
REM Thin wrapper. All logic lives in coin-groomer.py (dry-run unless --broadcast).
cd /d "%~dp0"
python --version >nul 2>&1
IF %ERRORLEVEL% NEQ 0 (
    echo Python is not installed or not on PATH.
    echo Install Python 3 from https://www.python.org/downloads/ and re-run.
    pause
    exit /b 1
)
python -m pip install -q -r requirements.txt
python coin-groomer.py %*
pause
