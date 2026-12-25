"""Unified QSS stylesheet compiler driven strictly by ThemeTokens."""

from __future__ import annotations

from mediaforge.presentation.theme.icons import ensure_svg_asset
from mediaforge.presentation.theme.tokens import ThemeTokens


def build_stylesheet(t: ThemeTokens) -> str:
    """Compile a full-application QSS stylesheet from `ThemeTokens`."""
    chevron_down_url = ensure_svg_asset("chevron_down", color=t.text_secondary)
    chevron_up_url = ensure_svg_asset("chevron_up", color=t.text_secondary)
    check_url = ensure_svg_asset("check", color=t.text_on_accent)

    return f"""
/* ===== Global Base ===== */
* {{
    font-family: {t.font_family};
    font-size: {t.font_size_md}px;
    outline: none;
}}

QMainWindow, QDialog {{
    background-color: {t.bg_canvas};
    color: {t.text_primary};
}}

QWidget {{
    background-color: transparent;
    color: {t.text_primary};
}}

QWidget[surface="canvas"],
QStackedWidget,
QScrollArea > QWidget > QWidget {{
    background-color: {t.bg_canvas};
    color: {t.text_primary};
}}

QScrollArea {{
    border: none;
    background-color: transparent;
}}

QLabel {{
    color: {t.text_primary};
    background-color: transparent;
}}

QLabel[role="title"] {{
    font-size: {t.font_size_xl}px;
    font-weight: 700;
    color: {t.text_primary};
}}

QLabel[role="section"] {{
    font-size: {t.font_size_lg}px;
    font-weight: 600;
    color: {t.text_primary};
}}

QLabel[role="subtitle"] {{
    font-size: {t.font_size_sm}px;
    color: {t.text_secondary};
}}

QLabel[role="muted"] {{
    font-size: {t.font_size_xs}px;
    color: {t.text_muted};
}}

QLabel[role="mono"] {{
    font-family: {t.font_mono};
    font-size: {t.font_size_xs}px;
    color: {t.text_secondary};
}}

QLabel[chip="kbd"] {{
    background-color: {t.bg_elevated};
    color: {t.text_secondary};
    border: 1px solid {t.border_default};
    border-radius: 5px;
    padding: 2px 7px;
    font-family: {t.font_mono};
    font-size: {t.font_size_xs}px;
    font-weight: 600;
}}

/* ===== Containers, Cards & Drop Zone ===== */
QFrame[surface="sidebar"] {{
    background-color: {t.bg_sidebar};
    border-right: 1px solid {t.border_subtle};
}}

QFrame[surface="card"] {{
    background-color: {t.bg_surface};
    border: 1px solid {t.border_subtle};
    border-radius: {t.radius_lg}px;
}}

QFrame[surface="elevated"] {{
    background-color: {t.bg_elevated};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_md}px;
}}

QFrame[surface="segmented_bar"] {{
    background-color: {t.bg_surface};
    border: 1px solid {t.border_subtle};
    border-radius: {t.radius_md}px;
}}

QFrame[surface="dropzone"] {{
    background-color: {t.bg_surface};
    border: 1.5px dashed {t.border_default};
    border-radius: {t.radius_xl}px;
}}

QFrame[surface="dropzone"]:hover,
QFrame[surface="dropzone"][drag_active="true"] {{
    background-color: {t.accent_subtle};
    border: 1.5px dashed {t.accent};
}}

QFrame[surface="banner"] {{
    background-color: {t.accent_subtle};
    border: 1px solid {t.accent};
    border-radius: {t.radius_md}px;
}}

QFrame[surface="divider"] {{
    background-color: {t.border_subtle};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}

/* ===== Buttons ===== */
QPushButton {{
    background-color: {t.bg_elevated};
    color: {t.text_primary};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_sm}px;
    padding: 6px 14px;
    font-weight: 500;
}}

QToolButton {{
    background-color: {t.bg_elevated};
    color: {t.text_primary};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_sm}px;
    padding: 4px;
    font-weight: 500;
}}

QToolButton[icon_only="true"] {{
    padding: 0px;
}}

QPushButton:hover, QToolButton:hover {{
    background-color: {t.bg_hover};
    border-color: {t.border_focus};
}}

QPushButton:pressed, QToolButton:pressed {{
    background-color: {t.bg_selected};
}}

QPushButton:disabled, QToolButton:disabled {{
    background-color: {t.bg_surface};
    color: {t.text_muted};
    border-color: {t.border_subtle};
}}

QPushButton[variant="primary"] {{
    background-color: {t.accent};
    color: {t.text_on_accent};
    border: 1px solid {t.accent};
    font-weight: 600;
}}

QPushButton[variant="primary"]:hover {{
    background-color: {t.accent_hover};
    border-color: {t.accent_hover};
}}

QPushButton[variant="primary"]:disabled {{
    background-color: {t.muted_badge};
    border-color: {t.muted_badge};
    color: {t.text_muted};
}}

QPushButton[variant="secondary"] {{
    background-color: {t.bg_elevated};
    color: {t.text_primary};
    border: 1px solid {t.border_default};
}}

QPushButton[variant="ghost"], QToolButton[variant="ghost"] {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {t.text_secondary};
}}

QPushButton[variant="ghost"]:hover, QToolButton[variant="ghost"]:hover {{
    background-color: {t.bg_hover};
    color: {t.text_primary};
    border-color: {t.border_subtle};
}}

QPushButton[variant="subtle_danger"] {{
    background-color: {t.bg_surface};
    color: {t.text_secondary};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_sm}px;
    padding: 6px 13px;
}}

QPushButton[variant="subtle_danger"]:hover {{
    background-color: {t.danger_subtle};
    color: {t.danger};
    border-color: {t.danger};
}}

QPushButton[variant="danger"] {{
    background-color: {t.danger};
    color: {t.text_on_accent};
    border: 1px solid {t.danger};
    font-weight: 600;
}}

QPushButton[variant="danger"]:hover {{
    background-color: {t.danger_hover};
    border-color: {t.danger_hover};
}}

QPushButton[variant="danger"]:disabled {{
    background-color: {t.bg_surface};
    color: {t.text_muted};
    border-color: {t.border_subtle};
    font-weight: 500;
}}

/* Segmented Toggle Buttons */
QPushButton[segmented="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {t.radius_sm}px;
    padding: 5px 12px;
    color: {t.text_secondary};
    font-weight: 500;
}}

QPushButton[segmented="true"]:hover {{
    color: {t.text_primary};
    background-color: {t.bg_hover};
}}

QPushButton[segmented="true"]:checked {{
    background-color: {t.accent_subtle};
    color: {t.accent};
    border: 1px solid {t.accent};
    font-weight: 600;
}}

/* Sidebar Nav Item */
QPushButton[nav="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {t.radius_md}px;
    padding: 9px 12px;
    text-align: left;
    color: {t.text_secondary};
    font-weight: 500;
}}

QPushButton[nav="true"]:hover {{
    background-color: {t.bg_hover};
    color: {t.text_primary};
}}

QPushButton[nav="true"][active="true"] {{
    background-color: {t.bg_selected};
    color: {t.text_primary};
    border: 1px solid {t.border_default};
    font-weight: 600;
}}

/* ===== Inputs & ComboBox ===== */
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{
    background-color: {t.bg_input};
    color: {t.text_primary};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_sm}px;
    padding: 6px 10px;
    selection-background-color: {t.accent};
    selection-color: {t.text_on_accent};
}}

QComboBox {{
    padding-right: 28px;
}}

QSpinBox {{
    padding-right: 26px;
}}

QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    width: 22px;
    border: none;
    background-color: transparent;
}}

QSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: {t.radius_sm}px;
    border-left: 1px solid {t.border_subtle};
}}

QSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: {t.radius_sm}px;
    border-left: 1px solid {t.border_subtle};
}}

QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background-color: {t.bg_hover};
}}

QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{
    background-color: {t.bg_selected};
}}

QSpinBox::up-arrow {{
    image: url("{chevron_up_url}");
    width: 11px;
    height: 11px;
}}

QSpinBox::down-arrow {{
    image: url("{chevron_down_url}");
    width: 11px;
    height: 11px;
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {{
    border-color: {t.border_focus};
}}

QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
    background-color: {t.bg_surface};
    color: {t.text_muted};
    border-color: {t.border_subtle};
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 24px;
    border: none;
    background: transparent;
}}

QComboBox::down-arrow {{
    image: url("{chevron_down_url}");
    width: 14px;
    height: 14px;
}}

QComboBox QAbstractItemView {{
    background-color: {t.bg_elevated};
    color: {t.text_primary};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_sm}px;
    selection-background-color: {t.bg_selected};
    selection-color: {t.text_primary};
    padding: 4px;
}}

/* ===== Tabs & Lists ===== */
QTabWidget::pane {{
    background-color: {t.bg_surface};
    border: 1px solid {t.border_subtle};
    border-radius: {t.radius_md}px;
    padding: 8px;
}}

QTabBar::tab {{
    background-color: {t.bg_elevated};
    color: {t.text_secondary};
    border: 1px solid {t.border_subtle};
    border-bottom: none;
    border-top-left-radius: {t.radius_sm}px;
    border-top-right-radius: {t.radius_sm}px;
    padding: 7px 14px;
    margin-right: 3px;
}}

QTabBar::tab:selected {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    font-weight: 600;
}}

QListWidget {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: 1px solid {t.border_subtle};
    border-radius: {t.radius_lg}px;
    padding: 6px;
}}

QListWidget::item {{
    padding: 8px 12px;
    border-radius: {t.radius_sm}px;
    color: {t.text_secondary};
}}

QListWidget::item:hover:!selected {{
    background-color: {t.bg_hover};
    color: {t.text_primary};
}}

QListWidget::item:selected,
QListWidget::item:selected:hover,
QListWidget::item:selected:!active {{
    background-color: {t.accent_subtle};
    color: {t.text_primary};
    font-weight: 600;
}}

QListWidget[role="settings_nav"]::item {{
    padding: 9px 12px;
    margin: 1px 0px;
    border-left: 3px solid transparent;
    border-top-right-radius: {t.radius_sm}px;
    border-bottom-right-radius: {t.radius_sm}px;
    border-top-left-radius: 2px;
    border-bottom-left-radius: 2px;
    color: {t.text_secondary};
}}

QListWidget[role="settings_nav"]::item:hover:!selected {{
    background-color: {t.bg_hover};
    color: {t.text_primary};
    border-left: 3px solid transparent;
}}

QListWidget[role="settings_nav"]::item:selected,
QListWidget[role="settings_nav"]::item:selected:hover,
QListWidget[role="settings_nav"]::item:selected:!active {{
    background-color: {t.accent_subtle};
    color: {t.text_primary};
    border-left: 3px solid {t.accent};
    font-weight: 600;
}}

/* ===== CheckBox ===== */
QCheckBox {{
    spacing: 8px;
    color: {t.text_primary};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {t.border_default};
    background-color: {t.bg_input};
}}

QCheckBox::indicator:hover {{
    border-color: {t.border_focus};
}}

QCheckBox::indicator:checked {{
    background-color: {t.accent};
    border-color: {t.accent};
    image: url("{check_url}");
}}

/* ===== ProgressBar ===== */
QProgressBar {{
    background-color: {t.bg_elevated};
    border: none;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
}}

QProgressBar::chunk {{
    background-color: {t.accent};
    border-radius: 3px;
}}

/* ===== ListView & ScrollArea ===== */
QListView, QListView::viewport {{
    background-color: {t.bg_canvas};
    color: {t.text_primary};
    border: none;
}}

QListView[surface="card"], QListView[surface="card"]::viewport {{
    background-color: {t.bg_surface};
    border: 1px solid {t.border_subtle};
    border-radius: {t.radius_lg}px;
}}

/* ===== Slim Modern Scrollbars ===== */
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {t.border_default};
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {t.text_muted};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background: {t.border_default};
    border-radius: 4px;
    min-width: 28px;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: none;
    width: 0px;
}}

/* ===== Menu, Splitter & ToolTip ===== */
QMenu {{
    background-color: {t.bg_elevated};
    color: {t.text_primary};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_md}px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 14px;
    border-radius: 4px;
}}

QMenu::item:selected {{
    background-color: {t.bg_selected};
}}

QSplitter::handle {{
    background-color: {t.border_subtle};
}}

QToolTip {{
    background-color: {t.bg_elevated};
    color: {t.text_primary};
    border: 1px solid {t.border_default};
    border-radius: {t.radius_sm}px;
    padding: 5px 9px;
    font-size: {t.font_size_xs}px;
}}

/* ===== Status Pills ===== */
QLabel[pill="neutral"] {{
    background-color: {t.muted_badge};
    color: {t.text_secondary};
    border-radius: 9px;
    padding: 2px 8px;
    font-size: {t.font_size_xs}px;
    font-weight: 600;
}}

QLabel[pill="accent"] {{
    background-color: {t.accent_subtle};
    color: {t.accent};
    border-radius: 9px;
    padding: 2px 8px;
    font-size: {t.font_size_xs}px;
    font-weight: 600;
}}

QLabel[pill="success"] {{
    background-color: {t.success_subtle};
    color: {t.success};
    border-radius: 9px;
    padding: 2px 8px;
    font-size: {t.font_size_xs}px;
    font-weight: 600;
}}

QLabel[pill="warning"] {{
    background-color: {t.warning_subtle};
    color: {t.warning};
    border-radius: 9px;
    padding: 2px 8px;
    font-size: {t.font_size_xs}px;
    font-weight: 600;
}}

QLabel[pill="danger"] {{
    background-color: {t.danger_subtle};
    color: {t.danger};
    border-radius: 9px;
    padding: 2px 8px;
    font-size: {t.font_size_xs}px;
    font-weight: 600;
}}

QLabel[pill="info"] {{
    background-color: {t.info_subtle};
    color: {t.info};
    border-radius: 9px;
    padding: 2px 8px;
    font-size: {t.font_size_xs}px;
    font-weight: 600;
}}
"""
