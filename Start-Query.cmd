@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment not found. Follow the README setup instructions first.
  pause
  exit /b 1
)
echo Open the local address printed below in your browser.
".venv\Scripts\python.exe" app.py --open
pause
