@echo off
set "INDIA_PYTHON=%~dp0..\.runtime\python.exe"
if not exist "%INDIA_PYTHON%" set "INDIA_PYTHON=%~dp0..\.venv\Scripts\python.exe"
