# Build YT Downloader Pro Windows Executable (.exe) using PyInstaller
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$PyInstaller = ".\.venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $PyInstaller)) {
    $PyInstaller = "pyinstaller"
}

& $PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --name "YT-Downloader-Pro" `
    --add-data "assets;assets" `
    --exclude-module "PySide6.QtWebEngine" `
    --exclude-module "PySide6.QtWebEngineCore" `
    --exclude-module "PySide6.QtWebEngineWidgets" `
    --exclude-module "PySide6.QtPdf" `
    --hidden-import "yt_dlp" `
    --hidden-import "pydantic" `
    main.py

Write-Host "Build completed. Executable output is in dist\YT-Downloader-Pro\" -ForegroundColor Green
