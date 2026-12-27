@echo off
setlocal
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
".venv\Scripts\python.exe" -B -E -s -X utf8 -m life_engine.control stop
set result=%errorlevel%
pause
exit /b %result%
