"""Application-layer bridge orchestrating LocalBridgeServer and Qt main-thread dispatch."""

from __future__ import annotations

import hashlib
import logging
import secrets
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, SignalInstance

from mediaforge.application.job_factory import JobFactory
from mediaforge.application.queue_engine import QueueEngine
from mediaforge.application.settings_service import SettingsService
from mediaforge.domain.models.enums import MediaType
from mediaforge.domain.models.media import MediaInfo
from mediaforge.domain.models.profile import DownloadProfile
from mediaforge.infrastructure.bridge.local_server import LocalBridgeServer
from mediaforge.infrastructure.engine.binary_resolver import BinaryResolver
from mediaforge.infrastructure.engine.command_builder import ResolvedBinaries
from mediaforge.infrastructure.engine.ytdlp_analyzer import YtDlpAnalyzer
from mediaforge.infrastructure.storage.profile_store import ProfileStore
from mediaforge.infrastructure.storage.settings_store import SettingsStore

logger = logging.getLogger("mediaforge.application.bridge_service")


class _EnqueueAnalyzeTask(QRunnable):
    """Background metadata probe for browser-enqueued URLs (non-blocking)."""

    def __init__(
        self,
        url: str,
        profile: DownloadProfile,
        auto_start: bool,
        analyzer: YtDlpAnalyzer,
        binary_resolver: BinaryResolver,
        callback: SignalInstance,
    ) -> None:
        super().__init__()
        self._url = url
        self._profile = profile
        self._auto_start = auto_start
        self._analyzer = analyzer
        self._binary_resolver = binary_resolver
        self._callback = callback

    def run(self) -> None:
        info: MediaInfo | None = None
        try:
            ytdlp_path, _ = self._binary_resolver.resolve("yt-dlp", setting_key="ytdlp")
            ffmpeg_path, _ = self._binary_resolver.resolve("ffmpeg", setting_key="ffmpeg")
            js_path, _ = self._binary_resolver.resolve_js_runtime()
            if ytdlp_path is not None:
                binaries = ResolvedBinaries(
                    ytdlp=ytdlp_path,
                    ffmpeg=ffmpeg_path,
                    js_runtime=js_path,
                )
                info = self._analyzer.analyze(self._url, binaries, use_cache=True, timeout_s=30.0)
        except Exception as exc:
            logger.debug("Browser enqueue quick analyze fell back to raw URL (%s)", exc)

        if info is None:
            digest = hashlib.sha1(self._url.encode("utf-8")).hexdigest()[:12]
            info = MediaInfo(
                media_id=f"web_{digest}",
                title=self._url,
                url=self._url,
            )

        self._callback.emit(info, self._profile, self._auto_start)


class BridgeService(QObject):
    """Coordinates the loopback HTTP bridge server with Qt signals and QueueEngine."""

    open_url_requested = Signal(str)
    enqueue_requested = Signal(str, str, str, bool)
    status_changed = Signal(bool, int)
    notification_requested = Signal(str, str)
    _analyze_completed = Signal(object, object, bool)

    def __init__(
        self,
        *,
        settings_store: SettingsStore,
        profile_store: ProfileStore,
        settings_service: SettingsService,
        queue_engine: QueueEngine,
        analyzer_adapter: YtDlpAnalyzer,
        binary_resolver: BinaryResolver,
        app_version: str,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings_store
        self._profiles = profile_store
        self._settings_service = settings_service
        self._queue = queue_engine
        self._analyzer = analyzer_adapter
        self._binary_resolver = binary_resolver
        self._app_version = app_version

        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)

        self._server = LocalBridgeServer(
            token_provider=self.get_token,
            profiles_provider=self._list_profile_summaries,
            on_enqueue=self._on_http_enqueue,
            on_open=self._on_http_open,
            app_version=app_version,
        )

        self.enqueue_requested.connect(self._handle_enqueue)
        self._analyze_completed.connect(self._finalize_enqueue)

    @property
    def is_running(self) -> bool:
        return self._server.is_running

    @property
    def port(self) -> int:
        if self._server.is_running:
            return self._server.port
        return int(self._settings.get("bridge", "port", 47821))

    def get_token(self) -> str:
        return str(self._settings.get("bridge", "token", "") or "")

    def ensure_token(self) -> str:
        token = self.get_token()
        if not token:
            token = secrets.token_hex(16)
            self._settings.set("bridge", "token", token)
        return token

    def regenerate_token(self) -> str:
        token = secrets.token_hex(16)
        self._settings.set("bridge", "token", token)
        return token

    def _list_profile_summaries(self) -> list[dict[str, str]]:
        return [
            {"name": p.name, "media_type": p.media_type.value.lower()}
            for p in self._profiles.list_profiles()
        ]

    def _on_http_enqueue(
        self,
        url: str,
        profile_name: str | None,
        media_type: str | None,
        auto_start: bool,
    ) -> None:
        self.enqueue_requested.emit(
            url,
            profile_name or "",
            media_type or "",
            auto_start,
        )

    def _on_http_open(self, url: str) -> None:
        self.open_url_requested.emit(url)

    def start_if_enabled(self) -> None:
        if not bool(self._settings.get("bridge", "enabled", False)):
            self.status_changed.emit(False, self.port)
            return
        self.ensure_token()
        target_port = int(self._settings.get("bridge", "port", 47821))
        try:
            bound = self._server.start(target_port)
            self.status_changed.emit(True, bound)
        except OSError as exc:
            logger.warning("Failed to start local bridge on port %d: %s", target_port, exc)
            self.status_changed.emit(False, target_port)

    def apply_settings(self, enabled: bool, port: int) -> tuple[bool, str]:
        """Persist bridge settings and start/stop the server cleanly."""
        clamped_port = max(1024, min(65535, int(port)))
        self._server.stop()
        if enabled:
            self.ensure_token()
        self._settings.update_category("bridge", {"enabled": bool(enabled), "port": clamped_port})
        if not enabled:
            self.status_changed.emit(False, clamped_port)
            return True, "Local bridge stopped."
        try:
            bound = self._server.start(clamped_port)
            self.status_changed.emit(True, bound)
            return True, f"Local bridge running on 127.0.0.1:{bound}."
        except OSError as exc:
            logger.warning("Failed to bind local bridge on port %d: %s", clamped_port, exc)
            self.status_changed.emit(False, clamped_port)
            return False, f"Could not bind port {clamped_port}: {exc}"

    def _resolve_profile(self, profile_name: str, media_type: str) -> DownloadProfile:
        profiles = self._profiles.list_profiles()
        if profile_name:
            needle = profile_name.strip().lower()
            for p in profiles:
                if p.name.lower() == needle:
                    return p
        if media_type:
            mt_needle = media_type.strip().lower()
            for p in profiles:
                if p.media_type.value.lower() == mt_needle:
                    return p
        default_name = str(self._settings.get("quick_download", "default_profile", "")).lower()
        if default_name:
            for p in profiles:
                if p.name.lower() == default_name:
                    return p
        if profiles:
            return profiles[0]
        return DownloadProfile(name="Music M4A", media_type=MediaType.AUDIO, audio_format="m4a")

    def _handle_enqueue(
        self,
        url: str,
        profile_name: str,
        media_type: str,
        auto_start: bool,
    ) -> None:
        profile = self._resolve_profile(profile_name, media_type)
        task = _EnqueueAnalyzeTask(
            url=url,
            profile=profile,
            auto_start=auto_start,
            analyzer=self._analyzer,
            binary_resolver=self._binary_resolver,
            callback=self._analyze_completed,
        )
        self._pool.start(task)

    def _finalize_enqueue(self, info_obj: object, profile_obj: object, auto_start: bool) -> None:
        if not isinstance(info_obj, MediaInfo) or not isinstance(profile_obj, DownloadProfile):
            return
        job = JobFactory.from_profile_for_media(
            info_obj,
            profile_obj,
            settings=self._settings_service,
        )
        self._queue.enqueue_jobs([job])
        if auto_start:
            self._queue.start()
        self.notification_requested.emit("MediaForge", f"Queued from Browser: {job.title}")

    def shutdown(self) -> None:
        """Stop the HTTP bridge and wait briefly for background enqueue tasks."""
        self._server.stop()
        self._pool.waitForDone(2000)

    def to_status_dict(self) -> dict[str, Any]:
        return {"running": self.is_running, "port": self.port}
