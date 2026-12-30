@echo off
cd /d "%~dp0"
python accounts.py
if errorlevel 1 pause
