@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment not found. Follow the README setup instructions first.
  pause
  exit /b 1
)
echo Keep this window running to collect the conversations saved in the workspace.
".venv\Scripts\python.exe" collector.py --configured
pause
