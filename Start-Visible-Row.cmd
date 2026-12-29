@echo off
setlocal
cd /d "%~dp0"
if exist "runtime\python.exe" (
  "runtime\python.exe" -X utf8 notifications.py --row
) else if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -X utf8 notifications.py --row
) else (
  py -3.11 -X utf8 notifications.py --row
)
if errorlevel 1 pause
