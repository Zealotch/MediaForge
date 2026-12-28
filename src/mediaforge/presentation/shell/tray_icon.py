"""System tray icon and context menu for MediaForge."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from mediaforge.presentation.theme.icons import render_svg_icon


class MediaForgeTrayIcon(QObject):
    """Wraps QSystemTrayIcon safely (no-op when system tray is unavailable)."""

    open_requested = Signal()
    pause_all_requested = Signal()
    resume_all_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._available = QSystemTrayIcon.isSystemTrayAvailable()
        self._tray: QSystemTrayIcon | None = None
        self._act_pause: QAction | None = None
        self._act_resume: QAction | None = None
        self._act_active: QAction | None = None
        self._bg_notified = False

        if not self._available:
            return

        icon = QApplication.windowIcon()
        if icon.isNull():
            icon = render_svg_icon("download", color="#3b82f6", size=32)

        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip("MediaForge")

        menu = QMenu()
        act_open = menu.addAction("Open MediaForge")
        act_open.triggered.connect(self.open_requested.emit)
        menu.addSeparator()

        self._act_pause = menu.addAction("Pause All")
        self._act_pause.triggered.connect(self.pause_all_requested.emit)

        self._act_resume = menu.addAction("Resume All")
        self._act_resume.triggered.connect(self.resume_all_requested.emit)

        self._act_active = menu.addAction("Active Downloads: 0")
        self._act_active.setEnabled(False)
        menu.addSeparator()

        act_quit = menu.addAction("Quit MediaForge")
        act_quit.triggered.connect(self.quit_requested.emit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_activated)
        tray.show()
        self._tray = tray

    @property
    def is_available(self) -> bool:
        return self._available and self._tray is not None

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.open_requested.emit()

    def update_queue_state(self, active_count: int, has_paused: bool = False) -> None:
        if self._act_active is not None:
            self._act_active.setText(f"Active Downloads: {active_count}")
        if self._act_pause is not None:
            self._act_pause.setEnabled(active_count > 0)
        if self._act_resume is not None:
            self._act_resume.setEnabled(has_paused)

    def notify(self, title: str, message: str, *, duration_ms: int = 3500) -> None:
        if self._tray is not None and self._tray.isVisible():
            self._tray.showMessage(
                title,
                message,
                QSystemTrayIcon.MessageIcon.Information,
                duration_ms,
            )

    def notify_background_once(self) -> None:
        if not self._bg_notified:
            self._bg_notified = True
            self.notify("MediaForge", "MediaForge is still running in the background.")

    def hide(self) -> None:
        if self._tray is not None:
            self._tray.hide()
