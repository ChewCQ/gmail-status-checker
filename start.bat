@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    py -3.13 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo Failed to create virtual environment. Make sure Python 3.13 is installed.
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" -c "import flask, waitress" >nul 2>nul
if errorlevel 1 (
    echo Installing dependencies...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Failed to install dependencies from requirements.txt.
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" app.py --open
if errorlevel 1 (
    echo Server exited with an error.
    pause
    exit /b 1
)
