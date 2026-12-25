"""Queued, leak-free overlay toast notifications anchored to the host window."""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QWidget,
)

from mediaforge.presentation.theme.icons import render_svg_icon, render_svg_pixmap
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.theme.tokens import ThemeTokens


class ToastBanner(QFrame):
    """Single themed toast card with leak-free fade animation."""

    closed = Signal()

    def __init__(self, theme_manager: ThemeManager, parent: QWidget) -> None:
        super().__init__(parent)
        self._theme = theme_manager
        self._fading_out = False
        self._level = "info"

        self.setObjectName("ToastBanner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(260)
        self.setMaximumWidth(420)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 10, 10)
        layout.setSpacing(10)

        self._lbl_icon = QLabel(self)
        self._lbl_icon.setFixedSize(18, 18)

        self._lbl_message = QLabel(self)
        self._lbl_message.setWordWrap(True)

        self._btn_close = QToolButton(self)
        self._btn_close.setProperty("variant", "ghost")
        self._btn_close.setProperty("icon_only", True)
        self._btn_close.setFixedSize(24, 24)
        self._btn_close.clicked.connect(self.fade_out)

        layout.addWidget(self._lbl_icon)
        layout.addWidget(self._lbl_message, stretch=1)
        layout.addWidget(self._btn_close)

        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity)

        # Single permanent connection — eliminates v1 signal leak on repeated hides!
        self._anim = QPropertyAnimation(self._opacity, b"opacity", self)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._anim.finished.connect(self._on_anim_finished)

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self.fade_out)

        self._theme.theme_applied.connect(self._apply_tokens)
        self.hide()

    def present(self, message: str, *, level: str = "info", duration_ms: int = 3200) -> None:
        self._level = level.lower()
        self._fading_out = False
        self._lbl_message.setText(message)
        self._apply_tokens(self._theme.tokens)
        self.adjustSize()

        self._anim.stop()
        self._dismiss_timer.stop()

        self._opacity.setOpacity(0.0)
        self.show()
        self.raise_()

        self._anim.setDuration(180)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

        self._dismiss_timer.start(max(400, duration_ms))

    def fade_out(self) -> None:
        if self._fading_out or not self.isVisible():
            return
        self._dismiss_timer.stop()
        self._fading_out = True
        self._anim.stop()
        self._anim.setDuration(160)
        self._anim.setStartValue(self._opacity.opacity())
        self._anim.setEndValue(0.0)
        self._anim.start()

    def _on_anim_finished(self) -> None:
        if self._fading_out:
            self._fading_out = False
            self.hide()
            self.closed.emit()

    def _apply_tokens(self, t: ThemeTokens) -> None:
        level_map = {
            "success": (t.success_subtle, t.success, "check"),
            "warning": (t.warning_subtle, t.warning, "alert"),
            "error": (t.danger_subtle, t.danger, "alert"),
            "info": (t.bg_elevated, t.accent, "info"),
        }
        bg, border, icon_name = level_map.get(self._level, level_map["info"])
        self.setStyleSheet(
            f"#ToastBanner {{ background-color: {bg}; border: 1px solid {border}; "
            f"border-radius: {t.radius_md}px; }}"
        )
        self._lbl_icon.setPixmap(render_svg_pixmap(icon_name, color=border, size=18))
        self._btn_close.setIcon(render_svg_icon("close", color=t.text_secondary, size=14))


class ToastManager(QObject):
    """Queues and positions non-overlapping toast banners at the bottom-center of a window."""

    def __init__(self, host: QWidget, theme_manager: ThemeManager) -> None:
        super().__init__(host)
        self._host = host
        self._banner = ToastBanner(theme_manager, host)
        self._banner.closed.connect(self._on_banner_closed)
        self._queue: deque[tuple[str, str, int]] = deque()
        self._showing = False
        host.installEventFilter(self)

    @property
    def banner(self) -> ToastBanner:
        return self._banner

    @property
    def is_showing(self) -> bool:
        return self._showing

    @property
    def pending_count(self) -> int:
        return len(self._queue)

    def show_toast(self, message: str, *, level: str = "info", duration_ms: int = 3200) -> None:
        if not message.strip():
            return
        self._queue.append((message.strip(), level, duration_ms))
        if not self._showing:
            self._show_next()

    def dismiss_current(self) -> None:
        if self._showing:
            self._banner.fade_out()

    def _show_next(self) -> None:
        if not self._queue:
            self._showing = False
            return
        msg, level, duration_ms = self._queue.popleft()
        self._showing = True
        self._banner.present(msg, level=level, duration_ms=duration_ms)
        self._reposition()

    def _on_banner_closed(self) -> None:
        self._showing = False
        self._show_next()

    def _reposition(self) -> None:
        margin = 20
        self._banner.adjustSize()
        x = max(margin, (self._host.width() - self._banner.width()) // 2)
        y = max(margin, self._host.height() - self._banner.height() - margin)
        self._banner.move(x, y)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self._host and event.type() == QEvent.Type.Resize and self._showing:
            self._reposition()
        return super().eventFilter(watched, event)
