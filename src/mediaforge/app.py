"""MediaForge v2 Composition Root — wires Infrastructure, Application, and Presentation."""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from mediaforge import __version__
from mediaforge.application import (
    AnalyzerService,
    BridgeService,
    DiagnosticsService,
    DuplicateService,
    LibraryService,
    QueueEngine,
    SettingsService,
)
from mediaforge.infrastructure.engine import BinaryResolver, ThumbnailFetcher, YtDlpAnalyzer
from mediaforge.infrastructure.logging import setup_logging
from mediaforge.infrastructure.persistence import DatabaseManager, DownloadRepository
from mediaforge.infrastructure.platform import PlatformOps, SingleInstanceGuard
from mediaforge.infrastructure.storage import AppPaths, CacheStore, ProfileStore, SettingsStore
from mediaforge.presentation.shell import MainWindow
from mediaforge.presentation.theme import ThemeManager

logger = logging.getLogger("mediaforge.app")


@dataclass(slots=True)
class ApplicationContext:
    """Holds all wired application singletons for clean lifecycle and testability."""

    paths: AppPaths
    db: DatabaseManager
    settings_service: SettingsService
    queue_engine: QueueEngine
    analyzer_service: AnalyzerService
    library_service: LibraryService
    diagnostics_service: DiagnosticsService
    bridge_service: BridgeService
    theme_manager: ThemeManager
    window: MainWindow

    def restore_on_startup(self) -> int:
        """Recover interrupted jobs from SQLite and notify window."""
        restored = self.queue_engine.restore_persisted_queue()
        self.window.notify_restored_queue(restored)
        return restored

    def shutdown(self) -> None:
        """Gracefully terminate all background pools and save UI state."""
        self.window.shutdown_services()


def _resolve_icon_path(app_dir: Path) -> Path | None:
    candidates = [
        Path(getattr(sys, "_MEIPASS", "")) / "resources" / "icons" / "app_icon.ico",
        app_dir / "resources" / "icons" / "app_icon.ico",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def build_application_context(
    *,
    paths: AppPaths | None = None,
    app: QApplication | None = None,
    enable_console_log: bool = True,
    install_excepthook: bool = False,
) -> ApplicationContext:
    """Assemble the complete dependency graph cleanly (also used by bootstrap tests)."""
    resolved_paths = paths or AppPaths.resolve()
    setup_logging(
        resolved_paths.logs_dir,
        console=enable_console_log,
        install_excepthook=install_excepthook,
        app_version=__version__,
    )

    # Infrastructure
    settings_store = SettingsStore(resolved_paths)
    profile_store = ProfileStore(resolved_paths)
    cache_store = CacheStore(resolved_paths)

    db = DatabaseManager(resolved_paths.db_path)
    db.initialize()
    repository = DownloadRepository(db)

    binary_resolver = BinaryResolver(resolved_paths, settings_store)
    analyzer_adapter = YtDlpAnalyzer(cache_store)
    thumbnail_fetcher = ThumbnailFetcher(cache_store)

    # Application
    settings_service = SettingsService(
        resolved_paths,
        settings_store,
        profile_store,
        cache_store,
    )
    duplicate_service = DuplicateService(repository)
    queue_engine = QueueEngine(
        repository=repository,
        settings=settings_store,
        binary_resolver=binary_resolver,
        duplicate_service=duplicate_service,
    )
    analyzer_service = AnalyzerService(
        analyzer=analyzer_adapter,
        binary_resolver=binary_resolver,
        duplicate_service=duplicate_service,
        active_queue_ids_provider=lambda: {
            j.media_id for j in queue_engine.jobs if j.status.is_active
        },
    )
    library_service = LibraryService(
        repository=repository,
        thumbnail_fetcher=thumbnail_fetcher,
    )
    diagnostics_service = DiagnosticsService(
        paths=resolved_paths,
        settings=settings_store,
        db=db,
        binary_resolver=binary_resolver,
        cache_store=cache_store,
        active_workers_check=queue_engine.has_active_workers,
    )
    bridge_service = BridgeService(
        settings_store=settings_store,
        profile_store=profile_store,
        settings_service=settings_service,
        queue_engine=queue_engine,
        analyzer_adapter=analyzer_adapter,
        binary_resolver=binary_resolver,
        app_version=__version__,
    )

    # Presentation
    theme_manager = ThemeManager(settings_service.get_theme_name())
    theme_manager.apply(settings_service.get_theme_name(), app=app)

    window = MainWindow(
        queue_engine=queue_engine,
        analyzer_service=analyzer_service,
        library_service=library_service,
        diagnostics_service=diagnostics_service,
        settings_service=settings_service,
        theme_manager=theme_manager,
        bridge_service=bridge_service,
    )

    return ApplicationContext(
        paths=resolved_paths,
        db=db,
        settings_service=settings_service,
        queue_engine=queue_engine,
        analyzer_service=analyzer_service,
        library_service=library_service,
        diagnostics_service=diagnostics_service,
        bridge_service=bridge_service,
        theme_manager=theme_manager,
        window=window,
    )


def main() -> int:
    """GUI entry point for `python -m mediaforge` and `mediaforge` CLI script."""
    PlatformOps.set_app_user_model_id("mediaforge.desktop.v2")
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("MediaForge")
    app.setApplicationVersion(__version__)

    guard = SingleInstanceGuard("MediaForge_v2_Instance")
    cli_url = next(
        (arg.strip() for arg in sys.argv[1:] if arg.strip().startswith(("http://", "https://"))),
        "",
    )
    if not guard.try_acquire(cli_url or "FOCUS"):
        logger.info("Secondary instance detected; forwarded payload and exiting.")
        return 0

    paths = AppPaths.resolve()
    icon_path = _resolve_icon_path(paths.app_dir)
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))

    ctx = build_application_context(
        paths=paths,
        app=app,
        enable_console_log=not getattr(sys, "frozen", False),
        install_excepthook=True,
    )
    guard.message_received.connect(
        lambda msg: ctx.window.bring_to_front(
            msg if msg.startswith(("http://", "https://")) else ""
        )
    )
    app.aboutToQuit.connect(guard.release)
    app.aboutToQuit.connect(ctx.shutdown)

    ctx.restore_on_startup()
    ctx.bridge_service.start_if_enabled()
    ctx.window.show()
    ctx.window.schedule_startup_diagnostics()

    logger.info("MediaForge v%s GUI started", __version__)
    return int(app.exec())
