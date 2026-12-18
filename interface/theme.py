"""Qt HUD theme helpers and centralized QSS builders referencing THEME constants."""

from __future__ import annotations

from interface.hud_logic import (
    ORB_STATES,
    SIMULATOR_STATES,
    THEME,
    HudTheme,
    PerformanceProfile,
    build_boot_lines,
    detect_windows_reduce_motion,
    get_performance_profile,
    load_theme,
    map_assistant_to_orb_state,
)

__all__ = [
    "THEME",
    "HudTheme",
    "ORB_STATES",
    "SIMULATOR_STATES",
    "PerformanceProfile",
    "build_boot_lines",
    "detect_windows_reduce_motion",
    "get_performance_profile",
    "load_theme",
    "map_assistant_to_orb_state",
    "hud_button_qss",
    "hud_chip_qss",
]


def hud_button_qss(bg: str, accent: str, theme: HudTheme = THEME) -> str:
    """Build consistent neon-bordered QPushButton stylesheet from theme tokens."""
    return (
        f"QPushButton {{ background-color: {bg}; color: {theme.text_primary}; "
        f"border: 1px solid {accent}; border-radius: 6px; padding: 7px 11px; "
        f"font-family: Consolas; font-size: 11px; font-weight: bold; }}"
        f"QPushButton:hover {{ background-color: {accent}; color: {theme.bg_void}; }}"
    )


def hud_chip_qss(accent: str = THEME.border_subtle, text: str = THEME.text_primary, theme: HudTheme = THEME) -> str:
    """Build status chip QLabel stylesheet from theme tokens."""
    return (
        f"background-color: {theme.bg_panel_elevated}; color: {text}; "
        f"border: 1px solid {accent}; border-radius: 4px; padding: 3px 8px; "
        "font-family: Consolas; font-size: 11px;"
    )
