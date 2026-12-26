# MediaForge

Modern, open-source desktop media downloader and local library manager powered by **PySide6**, **yt-dlp**, and **FFmpeg**.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/Zealotch/MediaForge/blob/main/LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)
![Platform: Windows](https://img.shields.io/badge/Platform-Windows%20x64-0078D6.svg)
[![CI](https://github.com/Zealotch/MediaForge/actions/workflows/ci.yml/badge.svg)](https://github.com/Zealotch/MediaForge/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Zealotch/MediaForge?label=Release)](https://github.com/Zealotch/MediaForge/releases)

---

## Features

- **Modern Custom Design System:** Crisp Dark & Light themes built with pure PySide6 QSS tokens, monochrome HiDPI SVG icons, and native Windows titlebar theming.
- **Virtualized High-Scale Playlists:** Smooth 60 FPS browsing, search, status filtering, and bulk selection across 1,000+ track playlists via Qt Model/View delegates.
- **Unified Concurrent Download Engine:** Configurable 1–4 concurrent workers with real **Pause** (preserving `.part` files for `--continue`), **Resume**, **Cancel** (cleaning leftover `.part` and orphan thumbnails), and structured JSON progress streaming.
- **Resilient Reliability Engine:** Centralized error classification (`TRANSIENT`, `RATE_LIMITED`, `PROCESS`, `PERMANENT`), jittered exponential backoff, circuit-breaker protection, and startup crash recovery backed by SQLite WAL (Schema v4).
- **In-App SHA256-Verified `yt-dlp` Updater:** Built-in GitHub Releases version check (24h throttled on startup) with SHA2-256SUMS verification, active-download guard, and atomic binary replacement.
- **Smart Profiles & Naming Templates:** Built-in & customizable profiles (`Music M4A`, `Music Opus`, `Music MP3`, `Video 1080p`, etc.) with live path previews, metadata/cover art embedding, and automatic folder organization.
- **Local Library & History:** Visual cover-art grid with collapsible detail drawer, debounced search, pagination, and async missing-file verification.
- **Strictly Cookie-Free Privacy:** Never reads browser cookies, profiles, or credentials.

---

## Screenshots

**Download & Profile Workspace**

![Download Workspace](docs/screenshots/home_view.png)

| Concurrent Queue | Local Library |
| :---: | :---: |
| ![Queue View](docs/screenshots/queue.png) | ![Library View](docs/screenshots/library.png) |

---

## Quick Start

### Option 1: Portable Windows Release (Recommended)

1. Download the latest `MediaForge-v2.0.0-Windows-x64-Portable.zip` from [GitHub Releases](https://github.com/Zealotch/MediaForge/releases).
2. Verify the archive checksum against `SHA256SUMS.txt` (optional).
3. Extract anywhere and launch `MediaForge.exe` — all data, settings, and SQLite history stay self-contained in `./data/` thanks to the `.portable` marker.

### Option 2: Run from Source (Windows / PowerShell)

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

### Build Portable Bundle Locally

```powershell
.\build.ps1 -Zip
# Output:
#   dist\MediaForge-Portable-x64\MediaForge.exe
#   dist\MediaForge-v2.0.0-Windows-x64-Portable.zip
```

---

## Architecture

MediaForge v2 enforces strict 4-layer Clean Architecture verified by AST boundary tests (`tests/test_smoke.py`):

- **`domain/`** — Pure Python models, reliability state machines, and template/path sanitizers (zero Qt, zero I/O).
- **`infrastructure/`** — OS adapters (`platform/`), SQLite WAL persistence & v4 migrations, subprocess runner, `yt-dlp` command/progress/updater adapters, and atomic JSON stores.
- **`application/`** — QtCore-only orchestration services (`QueueEngine`, `AnalyzerService`, `LibraryService`, `DiagnosticsService`, `SettingsService`).
- **`presentation/`** — Pure PySide6 UI views, virtualized models, custom HiDPI delegates, and design-token theming.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the complete technical blueprint.

---

## Legal & Third-Party Credits

MediaForge is licensed under the **MIT License** — see [LICENSE](LICENSE).

MediaForge integrates and credits the following open-source projects (full notices in [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt)):

- **[PySide6](https://doc.qt.io/qtforpython-6/)** (LGPLv3) — Cross-platform Qt6 bindings for Python.
- **[yt-dlp](https://github.com/yt-dlp/yt-dlp)** (Unlicense) — Media extraction and download engine.
- **[FFmpeg](https://ffmpeg.org/)** (LGPL / GPL) — Audio/video remuxing, transcoding, and container fixups.
- **[Pillow](https://python-pillow.org/)** (MIT-CMU) & **[platformdirs](https://github.com/tox-dev/platformdirs)** (MIT).

> **Disclaimer:** MediaForge is intended for downloading and managing media you own, have permission to download, or that is freely licensed. Users are solely responsible for complying with applicable copyright laws and platform Terms of Service.
