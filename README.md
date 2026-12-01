# YT Downloader Pro

A modern, modular desktop YouTube Video, Playlist, and Audio Downloader built with **Python 3.11+**, **PySide6**, **yt-dlp**, **FFmpeg**, **Pydantic**, and **SQLite**.

> **Responsible Use & Terms of Service Notice:**  
> This application is intended strictly for downloading content where you hold appropriate rights or permission (e.g., your own uploads, Creative Commons, or authorized educational materials). It does not circumvent DRM or access restrictions. Always respect YouTube's Terms of Service and applicable copyright laws.

---

## Features

- **Modern Dark Dashboard (PySide6):** Responsive sidebar navigation (`Home`, `Video Downloader`, `Playlist Downloader`, `Audio Downloader`, `Download History`, `Settings`, `About`) with `dark` and `midnight` themes.
- **Video Downloader:** Strict YouTube URL validation, live metadata & thumbnail preview, **verified-only** quality selection (`Best available`, `360p`, `480p`, `720p`, `1080p`, `1440p`, `2160p` when provided by the source), container selection (`mp4`, `mkv`, `webm`), and automatic FFmpeg merging.
- **Playlist Downloader:** Flat metadata preview with thumbnails, video durations, explicit detection of private/deleted/unavailable videos, lazy-loaded video browsing for large playlists, Select All / Deselect All, individual video queuing into the Download Manager, and safe folder structure (`%(playlist_title)s/%(playlist_index)s - %(title)s.%(ext)s`).
- **Preloaded Featured Playlist:** Includes **DSA Learning Playlist** configured in `app/config.py` and persisted in SQLite (`featured_playlists`), accessible from both the Home dashboard and Playlist Downloader.
- **Audio Downloader:** Extracts and converts audio to **MP3**, **M4A**, or **WAV** with bitrate selection (`best`, `320`, `192`, `128`) into a dedicated `Audio/` subfolder via FFmpeg.
- **Centralized Download Task Manager:** Concurrent worker queue (`QThreadPool` + Qt signals/slots), thumbnails, duration/format/quality badges, real-time percentage, speed, ETA, real Pause/Resume (with `.part` partial-file preservation and restart verification), checkbox bulk selection (`Pause Selected`, `Resume Selected`, `Cancel Selected`, `Delete Selected`), and explicit two-option deletion confirmation (history-only vs. disk file removal).
- **SQLite Persistence & Settings:** Tracks `download_tasks`, `download_history`, `download_settings`, and `featured_playlists` using parameterized queries, with Pydantic validation before saving settings.

---

## Project Architecture

```text
YtVideos/
├── main.py                      # Application entry point
├── requirements.txt             # Dependencies
├── README.md                    # Documentation
├── .gitignore
├── app/
│   ├── config.py                # Pydantic settings, featured playlists, logging, FFmpeg lookup
│   ├── validators.py            # URL validation, filename sanitization, path traversal guards
│   ├── error_handler.py         # Structured exception mapping to user-friendly messages
│   ├── progress.py              # yt-dlp progress & postprocessor hook adapters
│   ├── downloader.py            # Core yt-dlp Python API wrapper for video metadata & download
│   ├── playlist.py              # Playlist extraction & selective folder downloads
│   ├── audio.py                 # MP3 / M4A / WAV audio extraction via FFmpeg
│   ├── database.py              # Thread-safe SQLite manager (history, settings, featured playlists)
│   └── manager.py               # Centralized QThreadPool download queue manager
├── ui/
│   ├── theme.py                 # Dark/Midnight QSS styles & SVG icon renderer
│   ├── main_window.py           # Sidebar shell & stacked views
│   ├── home_page.py             # Dashboard home, stats, shortcuts, featured playlist card
│   ├── download_page.py         # Single video downloader UI
│   ├── playlist_page.py         # Playlist & featured playlist UI
│   ├── audio_page.py            # Audio extractor UI
│   ├── history_page.py          # Active queue & SQLite history UI
│   ├── settings_page.py         # Validated settings form
│   ├── about_page.py            # Diagnostics & compliance notice
│   └── components/              # Reusable cards & async thumbnail loader
├── assets/                      # SVG icons and app logo
├── downloads/                   # Default output directory
├── tests/                       # Automated pytest suite
└── scripts/                     # PyInstaller packaging scripts
```

---

## Installation Instructions

### 1. Prerequisites
- **Python 3.11+** (tested on Python 3.12)
- **FFmpeg** (required for HD stream merging and MP3/M4A/WAV audio conversion)
- *(Recommended)* **Node.js** or **Deno** on `PATH` for full yt-dlp JavaScript signature extraction support.

### 2. Install FFmpeg

- **Windows:**
  ```powershell
  winget install Gyan.FFmpeg
  ```
  Or download from https://ffmpeg.org/download.html, extract `ffmpeg.exe`, and add its `bin` folder to your Windows `PATH` (or set the path directly in **Settings -> FFmpeg Executable**).

- **Linux (Ubuntu / Debian):**
  ```bash
  sudo apt update && sudo apt install -y ffmpeg
  ```

- **macOS (Homebrew):**
  ```bash
  brew install ffmpeg
  ```

Verify FFmpeg installation:
```bash
ffmpeg -version
```

### 3. Set Up Virtual Environment & Dependencies

```bash
python -m venv .venv
```

- **Windows (PowerShell):**
  ```powershell
  .\.venv\Scripts\Activate.ps1
  pip install -r requirements.txt
  ```

- **Linux / macOS:**
  ```bash
  source .venv/bin/activate
  pip install -r requirements.txt
  ```

---

## Running the Application

- **Windows:**
  ```powershell
  .\.venv\Scripts\python.exe main.py
  ```

- **Linux:**
  ```bash
  ./.venv/bin/python main.py
  ```

- **macOS:**
  ```bash
  ./.venv/bin/python main.py
  ```

---

## Testing Instructions

Run the complete automated test suite (`pytest`):

- **Windows:**
  ```powershell
  .\.venv\Scripts\pytest.exe -v
  ```

- **Linux / macOS:**
  ```bash
  ./.venv/bin/pytest -v
  ```

---

## Packaging Instructions

### Windows Executable (`.exe`)
Run the included PyInstaller script:
```powershell
.\scripts\build_windows.ps1
```
Output executable: `dist\YT-Downloader-Pro\YT-Downloader-Pro.exe`

### Linux Application Bundle
```bash
chmod +x scripts/build_linux.sh
./scripts/build_linux.sh
```
Output binary: `dist/YT-Downloader-Pro/YT-Downloader-Pro`

### macOS Application Bundle (`.app`)
On macOS, run PyInstaller inside your activated virtual environment:
```bash
pyinstaller --noconfirm --clean --windowed \
  --name "YT-Downloader-Pro" \
  --add-data "assets:assets" \
  --exclude-module "PySide6.QtWebEngine" \
  --exclude-module "PySide6.QtWebEngineCore" \
  --exclude-module "PySide6.QtWebEngineWidgets" \
  --exclude-module "PySide6.QtPdf" \
  --hidden-import "yt_dlp" \
  --hidden-import "pydantic" \
  main.py
```
This produces `dist/YT-Downloader-Pro.app`. Ensure `ffmpeg` is installed on the target macOS system (e.g., via Homebrew) or placed beside the executable.
