@echo off
setlocal
cd /d "%~dp0"
if exist "runtime\python.exe" (
  "runtime\python.exe" demo.py --open
) else (
  py -3.11 demo.py --open
)
if errorlevel 1 pause
