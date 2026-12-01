@echo off
cd /d "%~dp0"
call scripts\runtime.bat
"%INDIA_PYTHON%" -m backend.manage configure-bot
pause
