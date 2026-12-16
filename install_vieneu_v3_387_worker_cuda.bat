@echo off
setlocal
call "%~dp0install_vieneu_v3_worker_cuda.bat" 3.8.7
exit /b %errorlevel%
