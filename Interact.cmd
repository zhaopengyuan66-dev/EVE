@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Python environment missing. See README.md.
    pause
    exit /b 1
)
if /i "%~1"=="--demo" (
    "%PY%" -B -E -s -X utf8 -m life_engine.desktop --demo
) else (
    "%PY%" -B -E -s -X utf8 -m life_engine.desktop --port COM3
)
if errorlevel 1 pause
