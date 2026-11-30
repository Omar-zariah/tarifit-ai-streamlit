@echo off
setlocal
cd /d "%~dp0"
echo This will schedule source DISCOVERY ONLY every day at 18:00 on this Windows PC.
echo It does not download books or train the model, and requires the PC to be turned on.
echo Use Windows Task Scheduler to remove this task later if needed.
choice /m "Create the daily Tarifit data search task"
if errorlevel 2 exit /b 0
if not exist ".venv\Scripts\python.exe" (
  echo Start start_windows.cmd once before scheduling.
  pause
  exit /b 1
)
rem Create a small standalone runner to avoid nested quote parsing by schtasks.
> "%~dp0daily_search_runner.cmd" echo @echo off
>> "%~dp0daily_search_runner.cmd" echo cd /d "%%~dp0"
>> "%~dp0daily_search_runner.cmd" echo "%%~dp0.venv\Scripts\python.exe" "%%~dp0search_now.py" ^>^> "%%~dp0daily_search.log" 2^>^&1
schtasks /Create /F /SC DAILY /ST 18:00 /TN "Tarifit_AI_Source_Discovery" /TR "\"%~dp0daily_search_runner.cmd\""
if errorlevel 1 (
 echo Task Scheduler command failed. Search can always be started manually.
) else (
 echo Scheduled. New candidate links will appear in Tarifit AI when it is opened.
)
pause
