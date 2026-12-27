@echo off
setlocal
cd /d "%~dp0" || exit /b 1
".venv\Scripts\python.exe" -B -E -s -X utf8 -m life_engine.physical
if errorlevel 1 pause
