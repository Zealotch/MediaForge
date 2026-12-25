# MediaForge v2 — Architecture Contract

This document is the normative architectural blueprint for MediaForge v2 (Phases 1–4).
All implementation decisions must conform to the layer boundaries, data contracts, concurrency
invariants, and UI rules defined below.

---

## 1. Core Architectural Invariants

1. **Cookie-Free Policy (Hard Security Boundary):** MediaForge NEVER uses `--cookies`,
   `--cookies-from-browser`, browser profile extraction, or automated login. Any authentication
   requirement from an upstream extractor is classified as `ErrorCategory.PERMANENT`
   (`AUTHENTICATION_REQUIRED`) with zero automatic retries.
2. **Windows-First, Linux-Ready OS Isolation:** All OS-specific behavior (process creation flags,
   process-tree termination, file manager reveal, executable suffixes, AppUserModelID, path
   resolution) lives exclusively inside `mediaforge.infrastructure.platform`. No other package may
   check `sys.platform`, `os.name`, `ctypes.windll`, or hardcode `.exe` / `explorer`.
3. **No Blocking Work on GUI Thread:** Subprocess execution, SQLite queries, network requests,
   filesystem scans (`os.path.exists` loops), and JSON parsing MUST execute off the Qt main thread.
4. **Structured Logging Only:** Production modules use `logging.getLogger("mediaforge.<module>")`.
   Raw `print()` calls are forbidden across `src/mediaforge/`.
5. **MIT-Compatible Stack:** Python 3.11+, PySide6 (LGPLv3), Pillow (HPND/MIT-CMU), platformdirs
   (MIT). No GPL-only UI libraries (e.g., PySide6-Fluent-Widgets).

---

## 2. Layer Dependency Rules

```text
presentation  ──►  application  ──►  domain
      │                 │              ▲
      └─────────────────┼──────────────┘
                        ▼
                  infrastructure ──────┘

app.py (Composition Root) wires infrastructure → application → presentation
```

| Layer | Package | MAY Import | MUST NOT Import |
| --- | --- | --- | --- |
| **Domain** | `mediaforge.domain.*` | Python stdlib pure modules (`dataclasses`, `enum`, `re`, `typing`, `datetime`, `pathlib.PurePath`) | `PySide6`, `sqlite3`, `subprocess`, `urllib`, filesystem I/O, `infrastructure`, `application`, `presentation` |
| **Infrastructure** | `mediaforge.infrastructure.*` | `domain`, stdlib I/O (`sqlite3`, `subprocess`, `pathlib`, `logging`, `urllib`), `platformdirs`, `Pillow` | `application`, `presentation`, `PySide6.QtWidgets` |
| **Application** | `mediaforge.application.*` | `domain`, `infrastructure` (via Protocols/interfaces where practical), `PySide6.QtCore` (signal bridge only) | `presentation`, `PySide6.QtWidgets`, `PySide6.QtGui` |
| **Presentation** | `mediaforge.presentation.*` | `domain` models/enums, `application` services/signals, `PySide6.*` | `infrastructure.*`, `sqlite3`, `subprocess`, direct config/JSON/filesystem mutations |
| **Composition Root** | `mediaforge.app` | All layers (sole wiring point) | Business logic, SQL, subprocess orchestration |

### Package Responsibilities
- `domain/models/`: Immutable/typed dataclasses (`MediaInfo`, `FormatInfo`, `PlaylistItem`,
  `DownloadProfile`, `JobConfigSnapshot`, `DownloadJob`, `JobStatus`, `PrecheckResult`).
- `domain/reliability/`: `ErrorCategory`, `ErrorReason`, `ErrorClassifier`, `RetryPolicy`
  (accepting config snapshot + optional `Retry-After` header), `CircuitBreaker` (with injectable
  monotonic clock).
- `domain/naming/`: Pure Windows-safe filename sanitization, template preview evaluation,
  `yt-dlp` output template compiler, `MAX_PATH` length guard.
- `infrastructure/platform/`: `PlatformAdapter` protocol + `WindowsPlatformAdapter` (v2.0) and
  `PosixPlatformAdapter` stub (Linux readiness).
- `infrastructure/persistence/`: `Database` connection manager, schema migrations (`v1 -> v4`),
  `DownloadRepository`, `sqlite3.backup()` helper.
- `infrastructure/process/`: `ManagedProcess` runner (timeout support, stdout/stderr streaming,
  guaranteed process-tree kill).
- `infrastructure/engine/`: Unified `CommandBuilder`, `YtDlpClient`, `FfmpegClient`,
  `ProgressParser`, `OutputVerifier`, `MetadataPipeline`.
- `infrastructure/storage/`: `AppPaths`, `ConfigStore`, `ProfileStore`, `AnalysisCache`,
  `ThumbnailCache` (all atomic JSON writes).
- `infrastructure/logging/`: Rotating log setup, secret/cookie redaction filter, crash hook,
  in-memory ring-buffer handler for UI log viewer.
- `application/`: `QueueEngine`, `AnalyzerService`, `LibraryService`, `DuplicateService`,
  `DiagnosticsService`, `SettingsService`.
- `presentation/`: `theme/` (tokens + QSS + SVG loader), `models/` (`QAbstractListModel`),
  `delegates/` (`QStyledItemDelegate`), `shell/` (sidebar `MainWindow` + `ToastHost`),
  `views/` (Download, Queue, History, Library, Settings, ProfileEditor), `widgets/` (reusable controls).

---

## 3. Unified Download Engine (Replacing Legacy `DownloadService` + `BatchDownloadService`)

Legacy v1 duplicated ~200 lines across `DownloadService` and `BatchDownloadService`, causing severe
drift (e.g., Batch mode emitting `--remux-video mp4` for Audio profiles and writing unwanted
`.info.json` sidecars). v2 replaces BOTH with a **single unified engine**.

### 3.1 Execution Model & Worker Pool
- **Configurable Concurrency:** `QueueEngine` manages a bounded worker pool (`max_concurrency`
  configurable from `1` to `4`, default `2`, with `1` for strict sequential mode).
- **Single Execution Path:** Every queued `DownloadJob` executes through the exact same
  `JobRunner` → `CommandBuilder` → `ManagedProcess` → `OutputVerifier` → `MetadataPipeline` flow.
  There is no separate batch-file mode that silently merges incompatible job profiles.
- **Immutable Job Snapshot:** When enqueued, a job captures a frozen `JobConfigSnapshot`
  (mode, format selector, audio format/bitrate/channels/normalization, video quality/container/
  codec/fps/prefer_remux, metadata/cover flags, storage mode, root folder, folder/filename
  templates, yt-dlp retry/fragment args). Workers NEVER read live global settings for job options.

### 3.2 Structured Progress & Output Parsing (No Fragile Regex)
- Every `yt-dlp` invocation MUST pass `--ignore-config` (preventing system or user `yt-dlp.conf`
  from injecting conflicting flags, cookies, or format overrides) and structured JSON progress:
  ```text
  --ignore-config
  --newline
  --no-quiet
  --progress-template "download:MF_PROGRESS::%(progress)j"
  --progress-template "postprocess:MF_PP::%(progress)j"
  --print "after_move:MF_FINAL::%(id)s::%(ext)s::%(filepath)s"
  ```
- `ProgressParser` parses JSON payloads after `MF_PROGRESS::` / `MF_PP::` and splits `MF_FINAL::`
  strictly by prefix. Missing/`null` numeric fields degrade cleanly to `None` instead of breaking
  regex matches on HLS/DASH fragments or `Unknown B/s`.

### 3.3 Deterministic Media, Metadata & Sidecar Pipeline
- **Audio Mode (`mode == "Audio"`):**
  - Never passes `--remux-video`, `--recode-video`, or `--merge-output-format mp4`.
  - Uses audio-only format selectors (e.g., `bestaudio[ext=m4a]/bestaudio` for M4A,
    `bestaudio[ext=opus]/bestaudio` for Opus, `bestaudio` for MP3) with `--extract-audio` and
    `--audio-format <ext>`.
- **Video Mode (`mode == "Video"`):**
  - Applies configured container (`mp4`/`mkv`/`webm`), codec preference, FPS, and `prefer_remux`
    (`--remux-video` vs. `--recode-video`). Every profile field exposed in UI MUST map to an actual
    CLI argument (zero dead settings).
- **Single-Pass Metadata & Cover Embedding:**
  - `--write-info-json` and `--write-thumbnail` are **OFF by default** (explicit advanced opt-in).
  - Metadata & cover art are embedded **once** via `yt-dlp` (`--embed-metadata`,
    `--embed-thumbnail`, plus `--parse-metadata` for playlist album/track number overrides), avoiding
    v1's double-remux conflict where FFmpeg ran a second time and duplicated cover streams.
  - Only if a post-processing rule requires FFmpeg (e.g., missing container tag fallback) does
    `FfmpegClient` run, writing to a `.mf_tmp` file and atomically replacing via `os.replace()`.
- **Output Verification (`OutputVerifier`):**
  1. Verifies `MF_FINAL` path exists and `size > 0`.
  2. Verifies actual extension matches expected profile output (e.g., `.m4a` for `Music M4A`,
     `.opus` for `Music Opus`, `.mp3` for `Music MP3`). A `.mp4` produced for an Audio/M4A job
     fails verification with `ErrorCategory.PROCESS` (`FORMAT_MISMATCH`) instead of marking Completed.
  3. Cleans up orphaned `.part`, `.ytdl`, `.mf_tmp*` files on permanent failure or cancellation.

### 3.4 Process-Tree Cancellation & Clean Shutdown
- Legacy `GenerateConsoleCtrlEvent` fails silently in `--noconsole` Windows builds.
- `WindowsPlatformAdapter` attaches each spawned `ManagedProcess` to a **Windows Job Object**
  (`CreateJobObjectW` + `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), so `cancel()` calls
  `TerminateJobObject()` (with `process.terminate()` + `taskkill /PID <pid> /T /F` fallback),
  guaranteeing that both `yt-dlp.exe` and any child `ffmpeg.exe` processes terminate immediately
  on Cancel, Stop Queue, app exit, or unexpected host crash.
- `PosixPlatformAdapter` uses `start_new_session=True` + `os.killpg(pgid, SIGTERM/SIGKILL)`.
- `MainWindow.closeEvent()` triggers `QueueEngine.shutdown(timeout_s=5.0)`, cancelling active
  timers/workers and waiting for clean process exit before accepting close.

### 3.5 Reliability State Machine
- **States:** `Waiting`, `Downloading`, `Processing`, `Retrying`, `Paused`, `Completed`, `Failed`,
  `Skipped`, `Cancelled`.
- **Transitions & Invariants:**
  - `Cancelled` is **terminal** for automatic retries (never overwritten to `Failed`).
  - `CircuitBreaker` increments ONLY on `TRANSIENT` access/rate-limit errors (`HTTP_403`,
    `HTTP_429`, network failures) and resets ONLY on actual `Completed` success (never reset by
    `PERMANENT` errors).
  - `RetryPolicy` respects `Retry-After` (capped at `300s`), exponential backoff for `403`/`429`,
    max 1 recovery attempt for `PROCESS`/`UNKNOWN`, and 0 retries for `PERMANENT`/`CANCEL`.
  - `retry_failed()` filters to retry-eligible failures by default. Attempt tracking separates
    `attempt_count` (current retry cycle counter — resets to `0` on manual Retry) from
    `total_attempts` (cumulative lifetime attempts across all retry cycles — monotonically
    increasing for audit/diagnostics).
  - Backoff timers live inside `QueueEngine` (non-blocking), emitting countdown ticks (`next_retry_at`)
    and cancelled cleanly by `stop_queue()` / `cancel_job()`.

---

## 4. SQLite Schema v4 & Persistence Architecture

### 4.1 Schema v4 (Backward-Compatible Migration from v3)
Existing v3 databases (`data/app.db`, `PRAGMA user_version = 3`) migrate in-place inside a single
transaction without data loss.

```sql
-- Migration v3 -> v4 (executed when PRAGMA user_version < 4)
ALTER TABLE downloads ADD COLUMN job_config_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE downloads ADD COLUMN error_category  TEXT NOT NULL DEFAULT '';
ALTER TABLE downloads ADD COLUMN error_detail    TEXT NOT NULL DEFAULT '';
ALTER TABLE downloads ADD COLUMN total_attempts  INTEGER NOT NULL DEFAULT 0;
ALTER TABLE downloads ADD COLUMN next_retry_at   TEXT;
ALTER TABLE downloads ADD COLUMN queue_position  INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_downloads_created_at     ON downloads(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_downloads_media_type     ON downloads(media_type);
CREATE INDEX IF NOT EXISTS idx_downloads_file_status    ON downloads(file_status);
CREATE INDEX IF NOT EXISTS idx_downloads_status_created ON downloads(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_downloads_queue_order    ON downloads(status, queue_position ASC, created_at ASC);

PRAGMA user_version = 4;
```

#### Full Target `downloads` Table (v4)
```sql
CREATE TABLE IF NOT EXISTS downloads (
    id                TEXT PRIMARY KEY,
    media_id          TEXT NOT NULL DEFAULT '',
    source_url        TEXT NOT NULL,
    title             TEXT NOT NULL DEFAULT '',
    uploader          TEXT NOT NULL DEFAULT '',
    channel           TEXT NOT NULL DEFAULT '',
    artist            TEXT NOT NULL DEFAULT '',
    album             TEXT NOT NULL DEFAULT '',
    playlist_id       TEXT NOT NULL DEFAULT '',
    playlist_title    TEXT NOT NULL DEFAULT '',
    playlist_index    INTEGER NOT NULL DEFAULT 0,
    media_type        TEXT NOT NULL DEFAULT 'Audio',
    format_id         TEXT NOT NULL DEFAULT '',
    audio_format      TEXT NOT NULL DEFAULT '',
    profile_name      TEXT NOT NULL DEFAULT 'Custom',
    file_path         TEXT NOT NULL DEFAULT '',
    file_size         INTEGER NOT NULL DEFAULT 0,
    duration          INTEGER NOT NULL DEFAULT 0,
    status            TEXT NOT NULL DEFAULT 'Waiting',
    error_message     TEXT NOT NULL DEFAULT '',
    attempt_count     INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT NOT NULL,
    started_at        TEXT,
    completed_at      TEXT,
    updated_at        TEXT NOT NULL,
    file_status       TEXT NOT NULL DEFAULT 'Unknown',
    storage_mode      TEXT NOT NULL DEFAULT 'Single Folder',
    root_folder       TEXT NOT NULL DEFAULT '',
    folder_template   TEXT NOT NULL DEFAULT '',
    filename_template TEXT NOT NULL DEFAULT '',
    job_config_json   TEXT NOT NULL DEFAULT '{}',
    error_category    TEXT NOT NULL DEFAULT '',
    error_detail      TEXT NOT NULL DEFAULT '',
    total_attempts    INTEGER NOT NULL DEFAULT 0,
    next_retry_at     TEXT,
    queue_position    INTEGER NOT NULL DEFAULT 0
);
```
*Field semantics:* `attempt_count` tracks retries within the **current retry cycle** (reset to `0`
on manual Retry), while `total_attempts` tracks **cumulative lifetime attempts** across the job's
entire history. `queue_position` provides deterministic ordering for batch-enqueued playlists and
user-initiated queue reordering via `idx_downloads_queue_order`.

### 4.2 Connection Lifecycle, Safety & Crash Recovery
- **Initialization:** `Database.initialize()` resolves `db_path` once (no per-query filesystem
  write probes), runs `PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL; PRAGMA foreign_keys = ON;`,
  and executes pending migrations atomically.
- **Runtime Connections:** Every connection sets `timeout=10.0` and `PRAGMA busy_timeout = 5000;`
  without re-running `PRAGMA journal_mode=WAL` per query. Write operations are serialized through
  a thread-safe `threading.RLock` inside `Database` to eliminate `SQLITE_BUSY` races.
- **SQL Safety:** `update_status()` validates any optional columns against an explicit `frozenset`
  allowlist (no raw `**kwargs` key interpolation).
- **Consistent Metadata Population:** `artist`, `album`, `playlist_id`, `storage_mode`,
  `root_folder`, `folder_template`, `filename_template`, and `job_config_json` are always populated
  on insert and enriched upon completion from verified `yt-dlp` metadata.
- **Safe Online Backup:** Uses Python's native `source_conn.backup(dest_conn)` API so WAL frames
  are flushed cleanly into the backup file.
- **Startup Crash Recovery:** On boot, `QueueEngine.restore_persisted_queue()`:
  1. Transitions any interrupted `Downloading`, `Processing`, or `Retrying` rows back to `Waiting`
     (marking `error_message = "Recovered after unexpected shutdown"`).
  2. Rehydrates all `Waiting` / `Paused` rows into the active queue using their persisted
     `job_config_json` snapshot so zero user configuration is lost across restarts or manual retries
     from History.

---

## 5. Configuration, Profiles & Storage Design

### 5.1 Portable vs. Standard OS Paths (`infrastructure/storage/app_paths.py`)
Resolved **once** at startup and cached in an immutable `AppPaths` dataclass:
1. **Portable Mode** (active if `<app_dir>/.portable` exists OR frozen bundle has a writable
   `<app_dir>/data` directory):
   - `data_dir = <app_dir>/data`
   - `cache_dir = <app_dir>/data/cache`
   - `log_dir = <app_dir>/data/logs`
   - `default_downloads_dir = <app_dir>/data/downloads`
2. **Standard OS Mode** (default for non-portable installs or read-only install dirs like
   `C:\Program Files`):
   - Uses `platformdirs`:
     - `data_dir = Path(user_data_dir("MediaForge", appauthor=False))`
     - `cache_dir = Path(user_cache_dir("MediaForge", appauthor=False))`
     - `log_dir = Path(user_log_dir("MediaForge", appauthor=False))`
     - `default_downloads_dir = Path.home() / "Downloads" / "MediaForge"`
3. **Binary Resolution (`BinaryResolver`):** Probes `yt-dlp` (required), `ffmpeg` (required),
   `ffprobe` (optional), and JS runtime (`deno` / `node`, optional for `yt-dlp-ejs` challenge
   solving). Resolution order per binary: custom setting → bundled `<app_dir>/bin/<exe>` →
   system `PATH` (`shutil.which`). Executable suffixes come from `PlatformOps`.

### 5.2 Atomic JSON Persistence & Config Merging
- **Atomic Writes:** All JSON stores (`config.json`, `profiles.json`, `ui_state.json`,
  `history.json`, analysis cache) write to `<target>.<pid>.tmp` in the same directory, `flush()` +
  `os.fsync()`, then `os.replace()` so power loss or crashes never produce truncated JSON.
- **Deep Merge & Typed Settings:** `ConfigStore` deep-merges loaded JSON onto `DEFAULT_CONFIG`
  recursively (preserving new nested defaults on upgrade) and validates enum values (fixing v1's
  `queue_mode` display-text corruption bug).
- **Unified Data Directory:**
  - `profiles.json` moves into `<data_dir>/profiles.json` (with automatic one-time migration from
    legacy `<app_dir>/profiles.json` if present).
  - Window geometry/state moves from Windows Registry (`QSettings("PersonalMediaDownloader", "PMD")`)
    into `<data_dir>/ui_state.json`, keeping portable installs 100% self-contained.
  - Analysis cache uses canonicalized URL keys with configurable TTL (default 30 min, max cap +
    LRU eviction) and thumbnail cache lives strictly under `AppPaths.cache_dir / "thumbnails"`.

---

## 6. UI / UX Architecture (`presentation/`)

### 6.1 Navigation Shell
- **Modern Sidebar Shell (`presentation/shell/main_window.py`):**
  - Left navigation rail (collapsible icon+label items): `Download`, `Queue` (with live active/total
    badge), `History`, `Library`, and bottom-pinned `Settings`.
  - Top contextual header / global URL quick-bar (drag-drop & clipboard paste aware) + status strip.
  - Non-blocking `ToastHost` overlay supporting queued notifications and clean signal disconnect on
    animation completion.
  - Global keyboard shortcuts (`Ctrl+Return` Analyze, `Ctrl+Shift+Return` Quick Download,
    `Ctrl+1..5` views, `Ctrl+,` Settings).

### 6.2 Custom Design Token System (Dark & Light Themes)
- **Zero GPL Libraries:** Pure PySide6 QSS compiled from structured Python token dicts
  (`ThemeTokens`: surfaces, borders, text primary/secondary/muted, accent, semantic success/warning/
  error/info, spacing scale `4/8/12/16/24`, border radii `4/6/8/12`, typography scale).
- **Theme Switching:** Instant Dark / Light / System switching persisted in `config.json` with zero
  inline hex colors scattered in widgets (widgets use Qt dynamic properties like
  `widget.setProperty("variant", "primary")` or `badge="success"`).
- **SVG Icons:** Crisp resolution-independent SVG icons in `resources/icons/` dynamically tinted to
  the active theme's foreground tokens for clean 100%–200% Windows HiDPI rendering.
- **HiDPI-Safe Layouts:** All row/card heights compute from `QFontMetrics` + layout spacing rather
  than hardcoded clipping `setFixedHeight(15)` / `setFixedWidth(80)` pixels.

### 6.3 Virtualized Model/View Architecture
All collection views replace v1's `QVBoxLayout` widget-spam with Qt Model/View:
- **Queue View:** `QueueListModel(QAbstractListModel)` + `QSortFilterProxyModel` +
  `QueueItemDelegate(QStyledItemDelegate)` — handles 1,000+ queued tracks with O(1) incremental
  `dataChanged` updates (eliminating v1's O(N²) full widget teardown on playlist enqueue).
- **Playlist View:** `PlaylistTableModel` / `PlaylistListModel` + proxy search/status filter +
  delegate checkboxes and precheck pills — instant rendering for 2,000-track playlists.
- **History View:** `HistoryListModel` + debounced (200 ms) async SQLite search/pagination + async
  background file-existence verification.
- **Library View:** `LibraryGridModel` + `QListView(IconMode)` + `LibraryCardDelegate` rendering
  real cached cover art/thumbnails asynchronously via `ThumbnailLoader` + `QPixmapCache`.

### 6.4 Signal Throttling & Responsiveness
- **Progress Throttling (~12 FPS):** `QueueEngine` coalesces raw worker progress events and flushes
  batched `jobs_progress_updated` snapshots to the presentation layer on an **80 ms** timer
  (~12.5 Hz), preventing main-thread starvation during multi-worker high-speed downloads.
- **Async Startup & Diagnostics:** Dependency checks (`yt-dlp`, `ffmpeg`, `ffprobe`), health
  diagnostics, and database backup run via background workers, never freezing window boot or
  Settings open.
