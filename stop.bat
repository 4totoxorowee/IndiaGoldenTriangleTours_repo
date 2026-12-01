@echo off
cd /d "%~dp0"
call scripts\runtime.bat
"%INDIA_PYTHON%" scripts\stop.py
pause
