@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\pythonw.exe" (
    echo Python environment missing. See README.md.
    pause
    exit /b 1
)
start "E.V.E." ".venv\Scripts\pythonw.exe" -B -E -s -X utf8 -m life_engine.chat --live
