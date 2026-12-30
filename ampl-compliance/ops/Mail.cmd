@echo off
cd /d "%~dp0"
python mail_control.py %*
if "%~1"=="" pause
