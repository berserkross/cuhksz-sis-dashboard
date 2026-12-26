@echo off
setlocal
cd /d "%~dp0"
python -B scripts\launch.py
if errorlevel 1 pause
