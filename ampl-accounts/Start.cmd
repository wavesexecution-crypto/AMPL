@echo off
title AMPL Accounts - localhost 5189
cd /d "%~dp0"
python -u launch.py
if errorlevel 1 pause
