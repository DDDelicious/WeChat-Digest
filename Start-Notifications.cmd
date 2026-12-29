@echo off
setlocal
cd /d "%~dp0"
if exist "runtime\python.exe" (
  "runtime\python.exe" -X utf8 notifications.py
) else if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -X utf8 notifications.py
) else (
  py -3.11 -X utf8 notifications.py
)
if errorlevel 1 pause
