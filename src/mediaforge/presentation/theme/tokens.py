"""Semantic design tokens for Dark (default) and Light MediaForge themes."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ThemeTokens:
    """Complete semantic color, spacing, radius, and typography token set."""

    name: str  # "dark" | "light"

    # Surfaces
    bg_canvas: str
    bg_sidebar: str
    bg_surface: str
    bg_elevated: str
    bg_hover: str
    bg_selected: str
    bg_input: str

    # Borders
    border_subtle: str
    border_default: str
    border_focus: str

    # Text
    text_primary: str
    text_secondary: str
    text_muted: str
    text_on_accent: str

    # Accent & Semantic Status
    accent: str
    accent_hover: str
    accent_subtle: str
    success: str
    success_subtle: str
    warning: str
    warning_subtle: str
    danger: str
    danger_hover: str
    danger_subtle: str
    info: str
    info_subtle: str
    paused: str
    muted_badge: str

    # Spacing scale (px)
    space_xs: int = 4
    space_sm: int = 8
    space_md: int = 12
    space_lg: int = 16
    space_xl: int = 20
    space_2xl: int = 24

    # Radii (px)
    radius_sm: int = 6
    radius_md: int = 8
    radius_lg: int = 10
    radius_xl: int = 12

    # Typography
    font_family: str = '"Segoe UI Variable", "Segoe UI", "Inter", sans-serif'
    font_mono: str = '"Cascadia Mono", "Consolas", monospace'
    font_size_xs: int = 11
    font_size_sm: int = 12
    font_size_md: int = 13
    font_size_lg: int = 15
    font_size_xl: int = 18
    font_size_2xl: int = 22


DARK_TOKENS = ThemeTokens(
    name="dark",
    bg_canvas="#0D1117",
    bg_sidebar="#131822",
    bg_surface="#161C28",
    bg_elevated="#1F2737",
    bg_hover="#252F42",
    bg_selected="#24314A",
    bg_input="#111620",
    border_subtle="#263042",
    border_default="#334155",
    border_focus="#5E81F4",
    text_primary="#F1F5F9",
    text_secondary="#94A3B8",
    text_muted="#64748B",
    text_on_accent="#FFFFFF",
    accent="#5E81F4",
    accent_hover="#7090FA",
    accent_subtle="#1D2A4A",
    success="#22C55E",
    success_subtle="#132B1D",
    warning="#F59E0B",
    warning_subtle="#2E220D",
    danger="#EF4444",
    danger_hover="#F87171",
    danger_subtle="#2F161A",
    info="#38BDF8",
    info_subtle="#122736",
    paused="#A78BFA",
    muted_badge="#263042",
)

LIGHT_TOKENS = ThemeTokens(
    name="light",
    bg_canvas="#F5F7FB",
    bg_sidebar="#EDF1F7",
    bg_surface="#FFFFFF",
    bg_elevated="#F1F5F9",
    bg_hover="#E2E8F0",
    bg_selected="#DCE6FA",
    bg_input="#FFFFFF",
    border_subtle="#E2E8F0",
    border_default="#CBD5E1",
    border_focus="#4361EE",
    text_primary="#0F172A",
    text_secondary="#475569",
    text_muted="#64748B",
    text_on_accent="#FFFFFF",
    accent="#4361EE",
    accent_hover="#3451D1",
    accent_subtle="#E6ECFD",
    success="#16A34A",
    success_subtle="#DCFCE7",
    warning="#D97706",
    warning_subtle="#FEF3C7",
    danger="#DC2626",
    danger_hover="#B91C1C",
    danger_subtle="#FEE2E2",
    info="#0284C7",
    info_subtle="#E0F2FE",
    paused="#7C3AED",
    muted_badge="#E2E8F0",
)


def get_tokens(theme_name: str) -> ThemeTokens:
    """Resolve `ThemeTokens` by theme name (`'light'` or `'dark'`)."""
    return LIGHT_TOKENS if theme_name.strip().lower() == "light" else DARK_TOKENS
