@echo off
cd /d "%~dp0"
start "" pythonw.exe monitor_health.py
python dashboard.py
if errorlevel 1 pause
