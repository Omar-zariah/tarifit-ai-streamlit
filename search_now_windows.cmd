@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment is missing. First start start_windows.cmd once.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" search_now.py
pause
