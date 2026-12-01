@echo off
setlocal
cd /d "%~dp0"
if exist ".runtime\python.exe" (
 ".runtime\python.exe" -m backend.manage init
 if errorlevel 1 goto fail
 echo Bundled Python is ready. Run setup-admin.bat, configure-bot.bat, then start.bat.
 pause
 exit /b 0
)
where py >nul 2>nul
if errorlevel 1 (
 echo Install Python 3.12 or newer from https://www.python.org/downloads/windows/
 pause
 exit /b 1
)
py -3 -c "import sys; assert sys.version_info >= (3,12)" 2>nul
if errorlevel 1 goto fail
py -3 -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install -r requirements-lock.txt
if errorlevel 1 goto fail
".venv\Scripts\python.exe" scripts\assets.py
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m backend.manage init
if errorlevel 1 goto fail
echo Installation complete. Run setup-admin.bat, configure-bot.bat, then start.bat.
pause
exit /b 0
:fail
echo Installation failed. Check Python version and Internet access. You can rerun install.bat.
pause
exit /b 1
