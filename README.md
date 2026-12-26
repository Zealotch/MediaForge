<div align="center">

<h1>
  <img src="docs/assets/app_icon.png" width="44" height="44" align="absmiddle" alt="MediaForge Icon">&nbsp; MediaForge
</h1>

**Modern, open-source desktop media downloader and local library manager**<br>
Powered by **PySide6**, **yt-dlp**, and **FFmpeg** — strictly cookie-free.

[![CI](https://github.com/Zealotch/MediaForge/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Zealotch/MediaForge/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Zealotch/MediaForge?label=Release&color=3b82f6)](https://github.com/Zealotch/MediaForge/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/Zealotch/MediaForge/blob/main/LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)
![Platform: Windows x64](https://img.shields.io/badge/Platform-Windows%20x64-0078D6.svg)

<br>

### [⬇ Download Latest Windows Portable (.zip)](https://github.com/Zealotch/MediaForge/releases/latest)
<sub>Self-contained Windows x64 bundle · No Python installation required · Includes yt-dlp & FFmpeg</sub>

</div>

---

## Highlights

| Capability | Details |
| :--- | :--- |
| **Modern Desktop UI** | Custom PySide6 QSS Design System (Dark & Light modes), HiDPI monochrome SVG icons, synchronized `QPalette`, and native Windows titlebar theming. |
| **Virtualized Playlists** | Smooth 60 FPS browsing, search, status filtering, and bulk curation across **1,000+ item playlists** with collapsible options and live path preview. |
| **Concurrent Queue Engine** | Configurable 1–4 concurrent workers with real **Pause** (preserving `.part` for `--continue`), **Resume**, **Cancel** (auto-cleaning `.part` and orphan thumbnails), and structured JSON progress streaming. |
| **Built-In Reliability** | Centralized error classification, jittered exponential backoff, circuit-breaker cooldown sync, and crash-safe SQLite WAL persistence (Schema v4). |
| **In-App `yt-dlp` Updater** | One-click GitHub Releases check (24h throttled on startup) with **SHA256 verification** (`SHA2-256SUMS`), active-download guard, and atomic binary replacement. |
| **Smart Profiles & Library** | Built-in & custom profiles (`Music M4A`, `Music Opus`, `Music MP3`, `Video 1080p`), embedded metadata & cover art, automatic folder organization, and a visual cover-art Library with Detail Drawer. |
| **Cookie-Free Privacy** | Never reads browser cookies, browser profiles, or user credentials. |

---

## Screenshots

### Download & Audio Preview
<p align="center">
  <img src="docs/screenshots/home_view.png" alt="MediaForge Download Workspace" width="900">
</p>

### Download Queue
<p align="center">
  <img src="docs/screenshots/queue.png" alt="MediaForge Concurrent Download Queue" width="900">
</p>

### Local Library
<p align="center">
  <img src="docs/screenshots/library.png" alt="MediaForge Local Library" width="900">
</p>

---

## Quick Start

### Option 1: Portable Windows Release (Recommended)

No Python installation required — `yt-dlp.exe` and `ffmpeg.exe` are bundled out of the box.

1. Download **`MediaForge-v2.0.0-Windows-x64-Portable.zip`** from [**GitHub Releases**](https://github.com/Zealotch/MediaForge/releases/latest).
2. Extract the archive to any folder (e.g., `D:\Apps\MediaForge`).
3. Run **`MediaForge.exe`** — settings, profiles, and your SQLite library stay self-contained inside `./data/` via the `.portable` marker.

> [!NOTE]
> **Windows SmartScreen:** Because MediaForge is an unsigned open-source executable, Windows may show *"Windows protected your PC"* on first launch. Click **More info → Run anyway** to proceed. You can verify the ZIP integrity against **`SHA256SUMS.txt`** on the release page:
> ```powershell
> Get-FileHash .\MediaForge-v2.0.0-Windows-x64-Portable.zip -Algorithm SHA256
> ```

### Option 2: Run from Source (Windows / PowerShell)

<details>
<summary>Expand developer setup & local build instructions</summary>

```powershell
git clone https://github.com/Zealotch/MediaForge.git
cd MediaForge

python -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install -e ".[dev]"

# Download official yt-dlp.exe and ffmpeg.exe into local bin/ (gitignored)
.\scripts\fetch_binaries.ps1

# Launch MediaForge v2
.\venv\Scripts\python.exe -m mediaforge
```

#### Build Portable Bundle Locally

```powershell
.\build.ps1 -Zip
# Outputs:
#   dist\MediaForge-Portable-x64\MediaForge.exe
#   dist\MediaForge-v2.0.0-Windows-x64-Portable.zip
```

#### Run Quality Gates

```powershell
.\venv\Scripts\python.exe -m ruff check src tests
.\venv\Scripts\python.exe -m mypy src
.\venv\Scripts\python.exe -m pytest -v
```

</details>

---

## Architecture

MediaForge v2 enforces strict 4-layer Clean Architecture verified by AST boundary tests (`tests/test_smoke.py`):

- **`domain/`** — Pure Python models, reliability state machines, and template/path sanitizers (zero Qt, zero I/O).
- **`infrastructure/`** — OS adapters (`platform/`), SQLite WAL persistence & v4 migrations, subprocess runner, `yt-dlp` command/progress/updater adapters, and atomic JSON stores.
- **`application/`** — QtCore-only orchestration services (`QueueEngine`, `AnalyzerService`, `LibraryService`, `DiagnosticsService`, `SettingsService`).
- **`presentation/`** — Pure PySide6 UI views, virtualized models, custom HiDPI delegates, and design-token theming.

See [**docs/ARCHITECTURE.md**](docs/ARCHITECTURE.md) for the complete technical blueprint and [**CONTRIBUTING.md**](CONTRIBUTING.md) for contributor guidelines.

---

## Legal & Third-Party Credits

MediaForge is licensed under the **MIT License** — see [LICENSE](LICENSE).

MediaForge integrates and credits the following open-source projects (full notices in [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt)):

- **[PySide6](https://doc.qt.io/qtforpython-6/)** (LGPLv3) — Cross-platform Qt6 bindings for Python.
- **[yt-dlp](https://github.com/yt-dlp/yt-dlp)** (Unlicense) — Media extraction and download engine.
- **[FFmpeg](https://ffmpeg.org/)** (LGPL / GPL) — Audio/video remuxing, transcoding, and container fixups.
- **[Pillow](https://python-pillow.org/)** (MIT-CMU) & **[platformdirs](https://github.com/tox-dev/platformdirs)** (MIT).

> **Disclaimer:** MediaForge is intended for downloading and managing media you own, have permission to download, or that is freely licensed. Users are solely responsible for complying with applicable copyright laws and platform Terms of Service.
