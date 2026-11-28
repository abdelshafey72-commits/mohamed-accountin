@echo off
rem Stop the background program and remove autostart + desktop icon. Your data is NOT deleted.
for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')"`) do set "DESKTOP=%%D"
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Hisab.vbs" 2>nul
del "%DESKTOP%\Hisab Accounting.url" 2>nul
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*uvicorn app.main:app*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo Autostart and desktop icon removed, program stopped. Your data in the "data" folder is kept.
pause
