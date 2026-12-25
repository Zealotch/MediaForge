"""Live theme manager synchronizing QPalette + compiled QSS + delegate notifications."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from mediaforge.presentation.theme.stylesheet import build_stylesheet
from mediaforge.presentation.theme.tokens import ThemeTokens, get_tokens


def build_palette(t: ThemeTokens) -> QPalette:
    """Build a complete QPalette synchronized with `ThemeTokens` (prevents OS palette bleed)."""
    palette = QPalette()

    window = QColor(t.bg_canvas)
    window_text = QColor(t.text_primary)
    base = QColor(t.bg_surface)
    alt_base = QColor(t.bg_elevated)
    text = QColor(t.text_primary)
    muted = QColor(t.text_muted)
    button = QColor(t.bg_elevated)
    button_text = QColor(t.text_primary)
    highlight = QColor(t.accent)
    highlighted_text = QColor(t.text_on_accent)
    tooltip_base = QColor(t.bg_elevated)
    tooltip_text = QColor(t.text_primary)
    mid = QColor(t.border_default)
    dark = QColor(t.border_subtle)

    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        palette.setColor(group, QPalette.ColorRole.Window, window)
        palette.setColor(group, QPalette.ColorRole.WindowText, window_text)
        palette.setColor(group, QPalette.ColorRole.Base, base)
        palette.setColor(group, QPalette.ColorRole.AlternateBase, alt_base)
        palette.setColor(group, QPalette.ColorRole.Text, text)
        palette.setColor(group, QPalette.ColorRole.Button, button)
        palette.setColor(group, QPalette.ColorRole.ButtonText, button_text)
        palette.setColor(group, QPalette.ColorRole.Highlight, highlight)
        palette.setColor(group, QPalette.ColorRole.HighlightedText, highlighted_text)
        palette.setColor(group, QPalette.ColorRole.PlaceholderText, muted)
        palette.setColor(group, QPalette.ColorRole.ToolTipBase, tooltip_base)
        palette.setColor(group, QPalette.ColorRole.ToolTipText, tooltip_text)
        palette.setColor(group, QPalette.ColorRole.Mid, mid)
        palette.setColor(group, QPalette.ColorRole.Dark, dark)

    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window, window)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, muted)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, base)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, muted)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, base)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, muted)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.PlaceholderText, muted)

    return palette


class ThemeManager(QObject):
    """Applies Fusion-safe QPalette + compiled QSS to QApplication and emits `theme_applied`."""

    theme_applied = Signal(object)  # ThemeTokens

    def __init__(self, initial_theme: str = "dark", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tokens = get_tokens(initial_theme)

    @property
    def tokens(self) -> ThemeTokens:
        return self._tokens

    @property
    def theme_name(self) -> str:
        return self._tokens.name

    def apply(self, theme_name: str, app: QApplication | None = None) -> ThemeTokens:
        """Synchronize QPalette + QSS on QApplication and broadcast updated `ThemeTokens`."""
        self._tokens = get_tokens(theme_name)
        palette = build_palette(self._tokens)
        qss = build_stylesheet(self._tokens)

        target_app = app or QApplication.instance()
        if isinstance(target_app, QApplication):
            target_app.setStyle("Fusion")
            target_app.setPalette(palette)
            target_app.setStyleSheet(qss)

        self.theme_applied.emit(self._tokens)
        return self._tokens

    def apply_theme(self, theme_name: str, app: QApplication | None = None) -> ThemeTokens:
        """Alias for `apply()`."""
        return self.apply(theme_name, app=app)

    def toggle(self, app: QApplication | None = None) -> ThemeTokens:
        """Toggle between dark and light themes."""
        next_theme = "light" if self._tokens.name == "dark" else "dark"
        return self.apply(next_theme, app=app)
