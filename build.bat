@echo off
setlocal

:: Create venv if it doesn't exist
if not exist ".venv" (
    python -m venv .venv
)

:: Activate venv
call .venv\Scripts\activate.bat

:: Install pyinstaller if not already installed
pip show pyinstaller >nul 2>&1
if errorlevel 1 (
    echo Installing pyinstaller...
    pip install pyinstaller
)

:: Change to project directory
cd /d "%~dp0"


:: Run pyinstaller
pyinstaller --onefile "main.py"

pause
