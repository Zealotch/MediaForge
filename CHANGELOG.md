# Changelog

All notable changes to MediaForge are documented in this file.

## [2.2.0] - 2026-12-29

### Power Features
- **Timestamp Clipping (`--download-sections`):** Added optional `Start` and `End` timestamp inputs (`HH:MM:SS` or `MM:SS`, open-ended supported) in Download Options with inline validation and automatic `--force-keyframes-at-cuts` for video cuts.
- **SponsorBlock, Chapters & Subtitles:** Added toggles in Download Options (and configurable defaults in `Settings -> Storage & Naming`) for `--sponsorblock-remove sponsor,selfpromo,interaction`, `--embed-chapters`, and `--write-subs --write-auto-subs --sub-langs "en.*,id.*" --convert-subs srt` (with `--embed-subs` for video).
- **Smart Auto-Paste on Window Focus:** Automatically populates the URL bar when MediaForge gains focus if the clipboard holds a new HTTP/HTTPS URL and the input is empty or unchanged (configurable under `Settings -> General`).
- **Multi-URL Batch Paste:** Added a `Batch URLs` dialog (and automatic detection when pasting or dropping multiple links) to trim, filter, deduplicate, and queue 5–20+ links in one click.

### Core Optimizations & Reliability
- Added optimal SQLite WAL pragmas (`synchronous=NORMAL`, `temp_store=MEMORY`, `cache_size=-16000`) on every connection and clean `PRAGMA optimize` on shutdown.
- Fixed LRU thumbnail cache eviction in `LibraryListModel` so evicted covers can be reloaded cleanly on scroll-back without RAM growth.
- Verified `certifi` CA bundle integration in `BinaryUpdater`, `ThumbnailFetcher`, and `MediaForge.spec` for reliable SSL verification on portable Windows builds.

## [2.1.0] - 2026-12-28

### Desktop UX & Reliability
- Added Qt-native **Single-Instance Guard** (`SingleInstanceGuard` via `QLocalServer`/`QLocalSocket`) to focus the running window and forward CLI URLs cleanly.
- Added **System Tray integration** (`MediaForgeTrayIcon`) with quick actions (`Open MediaForge`, `Pause All`, `Resume All`, active download count, `Quit MediaForge`) and a `Minimize to System Tray` preference under `Settings -> General`.
- Bundled `certifi` CA certificates in the portable PyInstaller build and wired explicit `ssl.create_default_context(cafile=certifi.where())` in the in-app `yt-dlp` updater and thumbnail fetcher.
- Fixed PySide6 6.11+ `aboutToQuit` weak-reference crash on slotted `ApplicationContext` (`weakref_slot=True`).

## [2.0.0] - 2026-12-26

### Architecture & Core Engine
- Complete 4-layer architectural overhaul (`domain`, `infrastructure`, `application`, `presentation`) with AST-enforced import boundaries and strict `mypy` / `ruff` typing.
- Unified `DownloadWorker` + `YtDlpCommandBuilder` replacing legacy single/batch services with structured JSON progress streaming (`MF_PROGRESS::`, `MF_PP::`, `MF_META::`), `--ignore-config`, and automatic `--js-runtimes` forwarding (`deno`/`node`/`bun`).
- Concurrent worker pool (`QueueEngine`, 1–4 configurable workers) with true Pause (preserves `.part`), Resume, Cancel (cleans `.part` and orphan thumbnail sidecars), and atomic batch enqueue.
- SQLite WAL persistence upgraded cleanly to **Schema v4** with full `job_config_json` snapshots, deterministic `queue_position` ordering, startup crash recovery, and WAL-safe `sqlite3.backup()`.
- Reliability engine with centralized `ErrorClassifier`, jittered `RetryPolicy`, and `CircuitBreaker` countdown synchronization.
- Built-in SHA256-verified in-app `yt-dlp` updater (`BinaryUpdater` + `DiagnosticsService`) with active-download guard and 24-hour throttled startup check.

### Modern UI / UX
- Custom PySide6 QSS Design System with Dark & Light themes, synchronized `QPalette`, native Windows DWM titlebar theming, and HiDPI monochrome SVG icon registry.
- Collapsible sidebar navigation with live Queue badge, centered drop-zone empty state, virtualized 1,000+ item playlist curation with collapsible options summary bar, visual Library grid + Detail Drawer, paginated History, and full-page Settings.

### Packaging & CI
- Windows portable `--onedir --noconsole` PyInstaller bundle (`dist/MediaForge-Portable-x64/MediaForge.exe`) with embedded Windows PE Version Info, `.portable` marker, and `build.ps1 -Zip`.
- GitHub Actions CI (`ci.yml`) and automated tagged Release workflow (`release.yml`) with `SHA256SUMS.txt`.
