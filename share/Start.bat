@echo off
setlocal
cd /d "%~dp0"

"%~dp0python\python.exe" "%~dp0app\app.py" --open
if errorlevel 1 (
    echo.
    echo Server stopped with an error.
    echo 服务异常退出，请查看上方报错信息。
    pause
    exit /b 1
)
