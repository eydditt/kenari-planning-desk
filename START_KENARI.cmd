@echo off
cd /d "%~dp0"
python -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 (
    python desk.py %*
    if errorlevel 1 pause
    exit /b
)
py -3 -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 (
    py -3 desk.py %*
    if errorlevel 1 pause
    exit /b
)
echo Python 3.10 or later is required.
pause
exit /b 1
