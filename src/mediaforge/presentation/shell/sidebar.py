"""Collapsible modern sidebar navigation rail with live Queue badge and theme toggle."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mediaforge.presentation.theme.icons import render_svg_icon
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.theme.tokens import ThemeTokens
from mediaforge.presentation.widgets.common import StatusPill, repolish

NAV_ITEMS: tuple[tuple[str, str], ...] = (
    ("Download", "download"),
    ("Queue", "queue"),
    ("Library", "library"),
    ("History", "history"),
    ("Settings", "settings"),
)


class SidebarNav(QFrame):
    """Left navigation rail supporting expanded (~212px) and icon-only (~64px) modes."""

    page_selected = Signal(int)
    theme_toggle_requested = Signal()
    collapsed_changed = Signal(bool)

    EXPANDED_WIDTH = 212
    COLLAPSED_WIDTH = 64

    def __init__(self, theme_manager: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme_manager
        self._collapsed = False
        self._active_index = 0
        self._queue_count = 0

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("surface", "sidebar")
        self.setFixedWidth(self.EXPANDED_WIDTH)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 14, 10, 14)
        root.setSpacing(6)

        # Brand Header
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)

        self._brand_wrap = QWidget(self)
        brand_lay = QHBoxLayout(self._brand_wrap)
        brand_lay.setContentsMargins(4, 0, 0, 0)
        brand_lay.setSpacing(8)
        self._lbl_brand = QLabel("MediaForge", self._brand_wrap)
        self._lbl_brand.setProperty("role", "section")
        self._pill_ver = StatusPill("v2", variant="accent", parent=self._brand_wrap)
        brand_lay.addWidget(self._lbl_brand)
        brand_lay.addWidget(self._pill_ver)
        brand_lay.addStretch()

        self._btn_collapse = QToolButton(self)
        self._btn_collapse.setProperty("variant", "ghost")
        self._btn_collapse.setProperty("icon_only", True)
        self._btn_collapse.setToolTip("Collapse Sidebar")
        self._btn_collapse.setFixedSize(28, 28)
        self._btn_collapse.setIconSize(QSize(16, 16))
        self._btn_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_collapse.clicked.connect(self.toggle_collapsed)

        header.addWidget(self._brand_wrap, stretch=1)
        header.addWidget(self._btn_collapse, alignment=Qt.AlignmentFlag.AlignCenter)
        root.addLayout(header)
        root.addSpacing(10)

        # Navigation Buttons
        self._nav_buttons: list[QPushButton] = []

        for idx, (label, _icon_name) in enumerate(NAV_ITEMS):
            if idx == 4:
                root.addStretch()

            btn = QPushButton(label, self)
            btn.setProperty("nav", True)
            btn.setProperty("active", idx == 0)
            btn.setIconSize(QSize(18, 18))
            btn.setToolTip(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, i=idx: self.set_active_index(i, emit=True))
            self._nav_buttons.append(btn)
            root.addWidget(btn)

        # Live Queue Counter Badge anchored inside/over the Queue nav button
        self._queue_badge = StatusPill("0", variant="accent", parent=self._nav_buttons[1])
        self._queue_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._queue_badge.hide()
        self._nav_buttons[1].installEventFilter(self)

        # Divider + Theme Toggle
        div = QFrame(self)
        div.setProperty("surface", "divider")
        root.addSpacing(4)
        root.addWidget(div)
        root.addSpacing(4)

        self._btn_theme = QPushButton("Light Mode", self)
        self._btn_theme.setProperty("nav", True)
        self._btn_theme.setIconSize(QSize(18, 18))
        self._btn_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_theme.clicked.connect(self.theme_toggle_requested.emit)
        root.addWidget(self._btn_theme)

        self._theme.theme_applied.connect(self._apply_theme)
        self._apply_theme(self._theme.tokens)

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    @property
    def active_index(self) -> int:
        return self._active_index

    @property
    def queue_badge(self) -> StatusPill:
        return self._queue_badge

    @property
    def collapse_button(self) -> QToolButton:
        return self._btn_collapse

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self._nav_buttons[1] and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
        ):
            self._position_queue_badge()
        return super().eventFilter(watched, event)

    def _position_queue_badge(self) -> None:
        btn = self._nav_buttons[1]
        self._queue_badge.adjustSize()
        bw = self._queue_badge.width()
        bh = self._queue_badge.height()
        if self._collapsed:
            x = max(2, btn.width() - bw - 2)
            y = 2
        else:
            x = max(4, btn.width() - bw - 10)
            y = max(2, (btn.height() - bh) // 2)
        self._queue_badge.move(x, y)
        self._queue_badge.raise_()

    def set_active_index(self, index: int, *, emit: bool = False) -> None:
        if index < 0 or index >= len(self._nav_buttons):
            return
        self._active_index = index
        for idx, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", idx == index)
            repolish(btn)
        self._apply_theme(self._theme.tokens)
        if emit:
            self.page_selected.emit(index)

    def set_queue_badge(self, count: int) -> None:
        """Show/hide the live Queue counter pill in both expanded and collapsed modes."""
        self._queue_count = max(0, count)
        if self._queue_count > 0:
            self._queue_badge.set_status(str(self._queue_count), variant="accent")
            self._queue_badge.show()
            self._position_queue_badge()
            self._nav_buttons[1].setToolTip(f"Queue ({self._queue_count})")
        else:
            self._queue_badge.hide()
            self._nav_buttons[1].setToolTip("Queue")

    def set_queue_count(self, count: int) -> None:
        """Backwards-compatible alias for `set_queue_badge`."""
        self.set_queue_badge(count)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.setFixedWidth(self.COLLAPSED_WIDTH if collapsed else self.EXPANDED_WIDTH)
        self._brand_wrap.setVisible(not collapsed)
        self._btn_collapse.setToolTip("Expand Sidebar" if collapsed else "Collapse Sidebar")

        for idx, (label, _icon) in enumerate(NAV_ITEMS):
            self._nav_buttons[idx].setText("" if collapsed else label)

        self._queue_badge.setVisible(self._queue_count > 0)
        if self._queue_count > 0:
            self._position_queue_badge()

        self._update_theme_button_text(self._theme.tokens)
        self.collapsed_changed.emit(collapsed)

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)

    def _apply_theme(self, tokens: ThemeTokens) -> None:
        self._btn_collapse.setIcon(
            render_svg_icon(
                "sidebar_toggle",
                color=tokens.text_secondary,
                active_color=tokens.text_primary,
                size=16,
            )
        )
        for idx, (_label, icon_name) in enumerate(NAV_ITEMS):
            color = tokens.accent if idx == self._active_index else tokens.text_secondary
            self._nav_buttons[idx].setIcon(
                render_svg_icon(
                    icon_name,
                    color=color,
                    active_color=tokens.accent
                    if idx == self._active_index
                    else tokens.text_primary,
                    size=18,
                )
            )
        self._update_theme_button_text(tokens)

    def _update_theme_button_text(self, tokens: ThemeTokens) -> None:
        is_dark = tokens.name == "dark"
        icon_name = "sun" if is_dark else "moon"
        label = "Light Mode" if is_dark else "Dark Mode"
        self._btn_theme.setIcon(
            render_svg_icon(
                icon_name,
                color=tokens.text_secondary,
                active_color=tokens.text_primary,
                size=18,
            )
        )
        self._btn_theme.setText("" if self._collapsed else label)
        self._btn_theme.setToolTip(label)
