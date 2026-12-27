@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Python environment missing. See README.md.
    pause
    exit /b 1
)
chcp 65001 >nul
".venv\Scripts\python.exe" -B -E -s -X utf8 -m life_engine.safeguard --menu
set "result=%errorlevel%"
pause
exit /b %result%
