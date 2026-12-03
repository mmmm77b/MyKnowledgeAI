@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" "scripts\desktop.py"
if errorlevel 1 pause
