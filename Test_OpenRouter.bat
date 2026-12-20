@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
 echo Run Start.bat once first.
 pause
 exit /b 1
)
.venv\Scripts\python.exe -m services.router_check --start
pause
