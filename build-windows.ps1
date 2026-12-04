# Builds "dist\PRO Replay Player.exe" (one file, no console window).
# Needs Python 3.10+:  py -m pip install -r requirements.txt pyinstaller
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$work = Join-Path $env:TEMP 'pro-replay-player-build'
py -m PyInstaller --noconfirm --onefile --windowed --name "PRO Replay Player" `
    --icon "$PSScriptRoot\icon.ico" `
    --add-data "$PSScriptRoot\seek_widget.lua;." --add-data "$PSScriptRoot\icon.png;." `
    --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick `
    --exclude-module PySide6.Qt3DCore --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtPdf `
    --workpath $work --specpath $work --distpath "$PSScriptRoot\dist" main.py
