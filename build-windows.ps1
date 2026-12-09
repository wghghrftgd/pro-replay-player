# Builds "dist\PRO Replay Player.exe" (one file, no console window).
# Needs Python 3.10+:  py -m pip install -r requirements.txt pyinstaller
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$work = Join-Path $env:TEMP 'pro-replay-player-build'
# BAR-Rewind (GPL-2.0, a program of its own; build it with ..\bar-rewind\tools\dist_pro.py and copy
# dist\pro\windows\bar-rewind here). Shipped inside when present.
$extra = @()
if (Test-Path "$PSScriptRoot\bar-rewind\LICENSE") { $extra = @('--add-data', "$PSScriptRoot\bar-rewind;bar-rewind") }
py -m PyInstaller --noconfirm --onefile --windowed --name "PRO Replay Player" `
    --icon "$PSScriptRoot\icon.ico" `
    --add-data "$PSScriptRoot\seek_widget.lua;." --add-data "$PSScriptRoot\icon.png;." `
    --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick `
    --exclude-module PySide6.Qt3DCore --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtPdf `
    @extra --workpath $work --specpath $work --distpath "$PSScriptRoot\dist" main.py
