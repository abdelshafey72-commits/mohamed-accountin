@echo off
rem Start Hisab. Use "start-windows.bat --background" to run without opening the browser (used by autostart).
cd /d "%~dp0"
title Hisab - Accounting
where python >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Install Python 3.11+ from https://www.python.org/downloads/
  echo IMPORTANT: tick "Add python.exe to PATH" during installation.
  if not "%~1"=="--background" pause
  exit /b 1
)
if not exist .venv (
  echo First run: preparing the program, please wait...
  python -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -q --disable-pip-version-check -r requirements.txt
if "%~1"=="--background" goto run
echo.
echo The program is running at http://localhost:8000
echo Keep this window open. Close it to stop the program.
start "" cmd /c "timeout /t 5 >nul & start http://localhost:8000"
:run
python -m uvicorn app.main:app --port 8000
if not "%~1"=="--background" pause
