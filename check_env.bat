@echo off
setlocal
cd /d "%~dp0"

if exist "python\python.exe" (
    "%~dp0python\python.exe" "%~dp0check_env.py"
    goto :done
)

if exist ".venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0check_env.py"
    goto :done
)

py -3.13 "%~dp0check_env.py" 2>nul
if not errorlevel 1 goto :done

where python >nul 2>nul
if %errorlevel% equ 0 (
    python "%~dp0check_env.py"
    goto :done
)

echo [FAIL] Python 3.13 was not found on this PC.
echo.
echo Option 1 (Easiest - no Python needed):
echo   Download Gmail-Status-Checker.zip from GitHub Releases, extract it, and double-click Start.bat.
echo.
echo Option 2 (Install Python 3.13 to run from source):
echo   Download from https://www.python.org/downloads/
echo.
echo [失败] 未在当前电脑检测到 Python 3.13。
echo   方式 1（最简单，无需安装 Python）：从 GitHub Releases 下载免安装压缩包 Gmail-Status-Checker.zip，解压后双击 Start.bat。
echo   方式 2（从源码运行）：安装 Python 3.13（https://www.python.org/downloads/）。
echo.

where winget >nul 2>nul
if %errorlevel% equ 0 (
    set /p INSTALL_PY="Install Python 3.13 now via winget? / 是否立即通过 winget 安装 Python 3.13? [y/N]: "
    if /i "%INSTALL_PY%"=="y" (
        winget install -e --id Python.Python.3.13
        echo.
        echo Please reopen check_env.bat or run start.bat after installation finishes.
        echo 安装完成后请重新双击 check_env.bat 或 start.bat。
    )
)

:done
echo.
pause
