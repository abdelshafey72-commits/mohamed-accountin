# Stop Hisab and remove autostart + icons. Data in the "data" folder is kept.
$startup  = [Environment]::GetFolderPath('Startup')
$programs = [Environment]::GetFolderPath('Programs')
foreach ($p in @((Join-Path $startup 'Hisab.lnk'), (Join-Path $startup 'Hisab.vbs'),
                 (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Hisab Accounting.url'),
                 (Join-Path $env:USERPROFILE 'Desktop\Hisab Accounting.url'),
                 (Join-Path $programs 'Hisab Accounting.url'))) {
    Remove-Item $p -ErrorAction SilentlyContinue
}
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*uvicorn app.main:app*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Write-Host 'Autostart and icons removed, program stopped. Your data is kept.'
