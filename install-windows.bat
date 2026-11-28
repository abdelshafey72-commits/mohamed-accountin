@echo off
rem One-time setup: run Hisab automatically in the background when Windows starts,
rem and add a desktop icon that opens the program in the browser.
cd /d "%~dp0"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')"`) do set "DESKTOP=%%D"

echo CreateObject("WScript.Shell").Run """%~dp0start-windows.bat"" --background", 0, False> "%STARTUP%\Hisab.vbs"

(
  echo [InternetShortcut]
  echo URL=http://localhost:8000
  echo IconIndex=0
) > "%DESKTOP%\Hisab Accounting.url"

echo Starting the program in the background (first run may take 1-2 minutes)...
wscript "%STARTUP%\Hisab.vbs"
timeout /t 8 >nul
start "" http://localhost:8000
echo.
echo Done!
echo  - The program now starts automatically with Windows (no window).
echo  - Open it anytime from the "Hisab Accounting" icon on your desktop.
echo  - To undo, run uninstall-windows.bat
pause
