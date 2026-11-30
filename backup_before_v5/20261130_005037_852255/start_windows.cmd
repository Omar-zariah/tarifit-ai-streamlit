@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo.
echo Starting Tarifit AI v4 in this folder...
echo.
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if errorlevel 1 (
        echo ERROR: Python launcher py not found. Install Python first.
        pause
        exit /b 1
    )
    py -m venv .venv
    if errorlevel 1 (
        echo ERROR: Could not create Python virtual environment.
        pause
        exit /b 1
    )
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo ERROR: Package installation failed.
    pause
    exit /b 1
)
echo.
echo Open http://localhost:8501 in your browser.
echo If another Streamlit instance is running, stop it with Ctrl+C first.
echo.
".venv\Scripts\python.exe" -m streamlit run app.py
pause
