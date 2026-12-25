@echo off
setlocal
cd /d "%~dp0"

"%~dp0python\python.exe" "%~dp0app\app.py" --open
if errorlevel 1 (
    echo.
    echo Server stopped with an error.
    pause
    exit /b 1
)
