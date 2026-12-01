#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

PYINSTALLER="${PROJECT_ROOT}/.venv/bin/pyinstaller"
if [[ ! -x "$PYINSTALLER" ]]; then
  PYINSTALLER="pyinstaller"
fi

"$PYINSTALLER" \
  --noconfirm \
  --clean \
  --windowed \
  --name "YT-Downloader-Pro" \
  --add-data "assets:assets" \
  --exclude-module "PySide6.QtWebEngine" \
  --exclude-module "PySide6.QtWebEngineCore" \
  --exclude-module "PySide6.QtWebEngineWidgets" \
  --exclude-module "PySide6.QtPdf" \
  --hidden-import "yt_dlp" \
  --hidden-import "pydantic" \
  main.py

echo "Build completed. Output available in dist/YT-Downloader-Pro/"
