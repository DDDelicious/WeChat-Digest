@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -STA -Command "Add-Type -AssemblyName System.Windows.Forms; $box = New-Object System.Windows.Forms.OpenFileDialog; $box.Title = 'Choose a WeChat Digest message store (not a WeChat database)'; $box.Filter = 'WeChat Digest (*.sqlite3)|*.sqlite3'; if ($box.ShowDialog() -eq 'OK') { & '.\runtime\python.exe' 'workspace.py' $box.FileName '--open'; exit $LASTEXITCODE }"
if errorlevel 1 pause
