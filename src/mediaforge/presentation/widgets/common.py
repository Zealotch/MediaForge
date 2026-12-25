"""Reusable presentation primitives: EmptyStateWidget, StatusPill, and ClipboardBanner."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mediaforge.presentation.theme.icons import render_svg_icon, render_svg_pixmap
from mediaforge.presentation.theme.theme_manager import ThemeManager
from mediaforge.presentation.theme.tokens import ThemeTokens


def repolish(widget: QWidget) -> None:
    """Force Qt to re-evaluate dynamic property QSS selectors on `widget`."""
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


class StatusPill(QLabel):
    """Consistent rounded status/precheck pill driven by QSS dynamic property `pill`."""

    def __init__(
        self,
        text: str = "",
        *,
        variant: str = "neutral",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.set_status(text, variant=variant)

    def set_status(self, text: str, *, variant: str = "neutral") -> None:
        self.setText(text)
        self.setProperty("pill", variant)
        repolish(self)


class EmptyStateWidget(QWidget):
    """Centered empty-state placeholder with SVG icon, heading, subtitle, and optional CTA."""

    cta_clicked = Signal()

    def __init__(
        self,
        theme_manager: ThemeManager,
        *,
        icon_name: str,
        title: str,
        subtitle: str,
        cta_label: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme_manager
        self._icon_name = icon_name

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.setContentsMargins(32, 32, 32, 32)
        outer.setSpacing(12)

        self._lbl_icon = QLabel(self)
        self._lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self._lbl_icon)

        self._lbl_title = QLabel(title, self)
        self._lbl_title.setProperty("role", "section")
        self._lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self._lbl_title)

        self._lbl_sub = QLabel(subtitle, self)
        self._lbl_sub.setProperty("role", "subtitle")
        self._lbl_sub.setWordWrap(True)
        self._lbl_sub.setMaximumWidth(440)
        self._lbl_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self._lbl_sub)

        self._btn_cta: QPushButton | None = None
        if cta_label:
            self._btn_cta = QPushButton(cta_label, self)
            self._btn_cta.setProperty("variant", "primary")
            self._btn_cta.clicked.connect(self.cta_clicked.emit)
            outer.addWidget(self._btn_cta, alignment=Qt.AlignmentFlag.AlignCenter)

        self._theme.theme_applied.connect(self._on_theme_applied)
        self._on_theme_applied(self._theme.tokens)

    def _on_theme_applied(self, tokens: ThemeTokens) -> None:
        self._lbl_icon.setPixmap(
            render_svg_pixmap(self._icon_name, color=tokens.text_muted, size=44)
        )


class ClipboardBanner(QFrame):
    """Non-intrusive slide-in bar offering to analyze a detected clipboard URL."""

    analyze_requested = Signal(str)
    dismissed = Signal()

    def __init__(self, theme_manager: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme_manager
        self._url = ""

        self.setProperty("surface", "banner")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 10, 8)
        layout.setSpacing(10)

        self._lbl_icon = QLabel(self)
        self._lbl_text = QLabel(self)
        self._lbl_text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self._btn_analyze = QPushButton("Analyze", self)
        self._btn_analyze.setProperty("variant", "primary")
        self._btn_analyze.clicked.connect(self._on_analyze)

        self._btn_dismiss = QToolButton(self)
        self._btn_dismiss.setProperty("variant", "ghost")
        self._btn_dismiss.setToolTip("Dismiss")
        self._btn_dismiss.clicked.connect(self.dismiss)

        layout.addWidget(self._lbl_icon)
        layout.addWidget(self._lbl_text, stretch=1)
        layout.addWidget(self._btn_analyze)
        layout.addWidget(self._btn_dismiss)

        self._theme.theme_applied.connect(self._on_theme_applied)
        self._on_theme_applied(self._theme.tokens)
        self.hide()

    @property
    def detected_url(self) -> str:
        return self._url

    def show_url(self, url: str) -> None:
        self._url = url.strip()
        if not self._url:
            return
        display = self._url if len(self._url) <= 72 else self._url[:69] + "..."
        self._lbl_text.setText(f"Supported URL detected in clipboard: {display}")
        self._lbl_text.setToolTip(self._url)
        self.show()

    def dismiss(self) -> None:
        self._url = ""
        self.hide()
        self.dismissed.emit()

    def _on_analyze(self) -> None:
        url = self._url
        self._url = ""
        self.hide()
        if url:
            self.analyze_requested.emit(url)

    def _on_theme_applied(self, tokens: ThemeTokens) -> None:
        self._lbl_icon.setPixmap(render_svg_pixmap("sparkles", color=tokens.accent, size=16))
        self._btn_dismiss.setIcon(render_svg_icon("close", color=tokens.text_secondary, size=14))
