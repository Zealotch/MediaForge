"""Tests for ThemeTokens, QSS stylesheet, ThemeManager, SVG icons, and ToastManager."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QWidget

from mediaforge.presentation.theme import (
    DARK_TOKENS,
    LIGHT_TOKENS,
    SVG_ICONS,
    ThemeManager,
    build_stylesheet,
    clear_icon_cache,
    ensure_svg_asset,
    render_svg_icon,
    render_svg_pixmap,
)
from mediaforge.presentation.widgets import ToastManager


def test_dark_and_light_stylesheets_generate_distinct_qss() -> None:
    dark_qss = build_stylesheet(DARK_TOKENS)
    light_qss = build_stylesheet(LIGHT_TOKENS)

    assert DARK_TOKENS.bg_canvas in dark_qss
    assert LIGHT_TOKENS.bg_canvas in light_qss
    assert dark_qss != light_qss
    for selector in (
        "QMainWindow",
        'QPushButton[variant="primary"]',
        'QPushButton[variant="subtle_danger"]',
        "QScrollBar:vertical",
        "QComboBox::down-arrow",
        "QSpinBox::up-arrow",
        "QSpinBox::down-arrow",
        "QScrollArea",
        'QListWidget[role="settings_nav"]::item:selected',
        "QListView::viewport",
    ):
        assert selector in dark_qss

    chevron_path = ensure_svg_asset("chevron_down", color=DARK_TOKENS.text_secondary)
    chevron_up_path = ensure_svg_asset("chevron_up", color=DARK_TOKENS.text_secondary)
    assert chevron_path.endswith(".svg")
    assert chevron_up_path.endswith(".svg")


@pytest.mark.ui
def test_svg_icon_registry_renders_at_1x_and_2x_hidpi(qtbot: Any) -> None:
    clear_icon_cache()
    for name in SVG_ICONS:
        pm_1x = render_svg_pixmap(name, color=DARK_TOKENS.text_primary, size=18, dpr=1.0)
        pm_2x = render_svg_pixmap(name, color=DARK_TOKENS.accent, size=18, dpr=2.0)
        assert not pm_1x.isNull()
        assert pm_1x.width() == 18
        assert pm_1x.devicePixelRatio() == 1.0

        assert not pm_2x.isNull()
        assert pm_2x.width() == 36
        assert pm_2x.devicePixelRatio() == 2.0

    icon = render_svg_icon("download", color=DARK_TOKENS.accent, size=18, dpr=2.0)
    assert not icon.isNull()


@pytest.mark.ui
def test_theme_manager_toggle_and_toast_manager_no_signal_leak(qtbot: Any) -> None:
    tm = ThemeManager("dark")
    received: list[str] = []
    tm.theme_applied.connect(lambda t: received.append(t.name))

    tm.toggle()
    assert tm.theme_name == "light"
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    assert app.palette().color(QPalette.ColorRole.Window).name().lower() == (
        LIGHT_TOKENS.bg_canvas.lower()
    )

    tm.toggle()
    assert tm.theme_name == "dark"
    assert app.palette().color(QPalette.ColorRole.Window).name().lower() == (
        DARK_TOKENS.bg_canvas.lower()
    )
    assert received == ["light", "dark"]

    host = QWidget()
    host.resize(640, 480)
    qtbot.addWidget(host)
    host.show()

    toasts = ToastManager(host, tm)
    toasts.show_toast("First notification", level="success", duration_ms=420)
    toasts.show_toast("Second notification", level="info", duration_ms=500)

    assert toasts.is_showing is True
    assert toasts.pending_count == 1
    expected_x = max(20, (host.width() - toasts.banner.width()) // 2)
    expected_y = max(20, host.height() - toasts.banner.height() - 20)
    assert abs(toasts.banner.x() - expected_x) <= 1
    assert abs(toasts.banner.y() - expected_y) <= 1

    # Wait until first toast finishes fading out and second toast starts showing
    qtbot.waitUntil(lambda: toasts.pending_count == 0 and toasts.is_showing, timeout=2500)
    # Second toast must stay visible right after fade-in (proves zero v1 finished-signal leak!)
    qtbot.wait(220)
    assert toasts.is_showing is True

    # Eventually second toast dismisses cleanly
    qtbot.waitUntil(lambda: not toasts.is_showing, timeout=2500)
