@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
".venv\Scripts\python.exe" -B -E -s -X utf8 -m life_engine.control start --offline
set result=%errorlevel%
if not "%result%"=="0" pause
exit /b %result%
