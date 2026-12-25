"""Live theme manager applying compiled QSS and notifying custom delegates."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from mediaforge.presentation.theme.stylesheet import build_stylesheet
from mediaforge.presentation.theme.tokens import ThemeTokens, get_tokens


class ThemeManager(QObject):
    """Applies Dark/Light QSS to QApplication and broadcasts `ThemeTokens` updates."""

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
        """Compile and apply `theme_name` QSS, then emit `theme_applied`."""
        self._tokens = get_tokens(theme_name)
        qss = build_stylesheet(self._tokens)
        target_app = app or QApplication.instance()
        if isinstance(target_app, QApplication):
            target_app.setStyleSheet(qss)
        self.theme_applied.emit(self._tokens)
        return self._tokens

    def toggle(self, app: QApplication | None = None) -> ThemeTokens:
        """Toggle between dark and light themes."""
        next_theme = "light" if self._tokens.name == "dark" else "dark"
        return self.apply(next_theme, app=app)
