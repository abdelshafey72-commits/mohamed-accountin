# One-time setup for Hisab on Windows: autostart in background + desktop and Start Menu icons.
$ErrorActionPreference = 'Stop'
try {
    $root     = Split-Path -Parent $MyInvocation.MyCommand.Path
    $shell    = New-Object -ComObject WScript.Shell
    $startup  = [Environment]::GetFolderPath('Startup')
    $desktop  = [Environment]::GetFolderPath('Desktop')
    $programs = [Environment]::GetFolderPath('Programs')
    $bat      = Join-Path $root 'start-windows.bat'
    $vbs      = Join-Path $root 'run-hidden.vbs'

    if (-not (Test-Path $bat)) { throw "start-windows.bat not found in $root" }

    # Hidden launcher (UTF-16 so folder names with Arabic letters work)
    $line = 'CreateObject("WScript.Shell").Run """' + $bat + '"" --background", 0, False'
    Set-Content -Path $vbs -Value $line -Encoding Unicode

    # Remove launcher from the previous version, if any
    Remove-Item (Join-Path $startup 'Hisab.vbs') -ErrorAction SilentlyContinue

    # 1) Autostart with Windows
    $lnk = $shell.CreateShortcut((Join-Path $startup 'Hisab.lnk'))
    $lnk.TargetPath = Join-Path $env:WINDIR 'System32\wscript.exe'
    $lnk.Arguments = '"' + $vbs + '"'
    $lnk.WorkingDirectory = $root
    $lnk.Save()

    # 2) Desktop + Start Menu icons that open the program in the browser
    $made = @()
    $dirs = @($desktop, (Join-Path $env:USERPROFILE 'Desktop'), $programs) | Select-Object -Unique
    foreach ($dir in $dirs) {
        if ($dir -and (Test-Path $dir)) {
            $p = Join-Path $dir 'Hisab Accounting.url'
            $u = $shell.CreateShortcut($p)
            $u.TargetPath = 'http://localhost:8000'
            $u.Save()
            if (Test-Path $p) { $made += $p }
        }
    }

    Write-Host ''
    Write-Host 'Starting the program in the background (first run may take 1-2 minutes)...'
    Start-Process (Join-Path $env:WINDIR 'System32\wscript.exe') -ArgumentList ('"' + $vbs + '"')
    Start-Sleep -Seconds 10
    Start-Process 'http://localhost:8000'

    Write-Host ''
    Write-Host 'DONE. Icons created at:' -ForegroundColor Green
    $made | ForEach-Object { Write-Host "  $_" }
    Write-Host 'The program now starts automatically with Windows.'
    Write-Host 'If the browser shows "can not connect", wait one minute and refresh (first run installs packages).'
}
catch {
    Write-Host ''
    Write-Host ('ERROR: ' + $_.Exception.Message) -ForegroundColor Red
    Write-Host 'Please send a screenshot of this window.'
}
