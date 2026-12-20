@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3.12 -m venv .venv
if not exist .venv\Scripts\python.exe py -3.13 -m venv .venv
if not exist .venv\Scripts\python.exe python -m venv .venv
if not exist .venv\Scripts\python.exe goto fail
if not exist .venv\ready3.txt (
 .venv\Scripts\python.exe -m pip install -r requirements.txt
 if errorlevel 1 goto fail
 echo ready>.venv\ready3.txt
)
start "" /b powershell -NoProfile -Command "for ($i=0; $i -lt 180; $i++) { Start-Sleep 1; try { Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8501/api/health -TimeoutSec 1 -ErrorAction Stop | Out-Null; Start-Process http://127.0.0.1:8501; break } catch {} }"
.venv\Scripts\python.exe run.py
if errorlevel 1 goto fail
exit /b
:fail
echo Setup or startup failed. See README.md and the message above.
pause
