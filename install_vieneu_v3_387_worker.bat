@echo off
setlocal
cd /d "%~dp0engines\vieneu_v3_387_worker"
if errorlevel 1 exit /b 1
uv sync --frozen --inexact
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" synthesize.py --describe
exit /b %errorlevel%
