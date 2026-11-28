@echo off
rem One-time setup: autostart Hisab in the background + desktop icon.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-windows.ps1"
pause
