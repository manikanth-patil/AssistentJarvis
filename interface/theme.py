"""Qt HUD theme helpers and centralized QSS builders referencing THEME constants."""

from __future__ import annotations

from interface.hud_logic import (
    NEXUS_SCREENS,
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
    "NEXUS_SCREENS",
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
    "hud_scrollbar_qss",
    "hud_tabs_qss",
    "hud_slider_qss",
    "hud_dialog_qss",
    "spatial_input_qss",
]


def _hex_rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return hex_color
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    a255 = max(0, min(255, int(round(alpha * 255))))
    return f"rgba({r}, {g}, {b}, {a255})"


def hud_button_qss(bg: str, accent: str, theme: HudTheme = THEME) -> str:
    """Build sleek spatial pill QPushButton stylesheet using visual depth over hard borders."""
    border_soft = _hex_rgba(accent, 0.32)
    hover_bg = _hex_rgba(accent, 0.22)
    hover_border = _hex_rgba(accent, 0.72)
    return (
        f"QPushButton {{ background-color: {bg}; color: {theme.text_primary}; "
        f"border: 1px solid {border_soft}; border-radius: 10px; padding: 7px 14px; "
        f"font-family: {theme.font_ui}; font-size: 12px; font-weight: 600; }}"
        f"QPushButton:hover {{ background-color: {hover_bg}; border-color: {hover_border}; color: #FFFFFF; }}"
        f"QPushButton:pressed {{ background-color: {theme.bg_panel_elevated}; color: {accent}; }}"
        f"QPushButton:disabled {{ background-color: {theme.bg_input}; color: {theme.text_muted}; border-color: {theme.border_subtle}; }}"
    )


def hud_chip_qss(accent: str = THEME.border_subtle, text: str = THEME.text_primary, theme: HudTheme = THEME) -> str:
    """Build minimalist translucent pill chip stylesheet."""
    tint = _hex_rgba(accent, 0.14) if accent != theme.border_subtle else "rgba(255, 255, 255, 0.05)"
    rim = _hex_rgba(accent, 0.28) if accent != theme.border_subtle else "rgba(255, 255, 255, 0.09)"
    return (
        f"background-color: {tint}; color: {text}; "
        f"border: 1px solid {rim}; border-radius: 11px; padding: 4px 10px; "
        f"font-family: {theme.font_ui}; font-size: 11px; font-weight: 600;"
    )


def hud_scrollbar_qss(theme: HudTheme = THEME) -> str:
    """Minimal translucent spatial scrollbar."""
    return (
        "QScrollBar:vertical { background: transparent; width: 6px; margin: 2px; border-radius: 3px; }"
        "QScrollBar::handle:vertical { background: rgba(255, 255, 255, 0.14); min-height: 28px; border-radius: 3px; }"
        f"QScrollBar::handle:vertical:hover {{ background: {_hex_rgba(theme.cyan_soft, 0.55)}; }}"
        "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
        "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
    )


def hud_tabs_qss(theme: HudTheme = THEME) -> str:
    """Sleek segmented glass tab bar."""
    return (
        f"QTabWidget::pane {{ border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 14px; "
        f"background-color: {theme.bg_panel}; top: 4px; padding: 6px; }}"
        f"QTabBar::tab {{ background: transparent; color: {theme.text_muted}; "
        f"border: 1px solid transparent; padding: 8px 16px; margin-right: 6px; border-radius: 10px; "
        f"font-family: {theme.font_ui}; font-size: 12px; font-weight: 600; }}"
        f"QTabBar::tab:hover {{ color: {theme.text_primary}; background: rgba(255, 255, 255, 0.04); }}"
        f"QTabBar::tab:selected {{ background: {_hex_rgba(theme.cyan_soft, 0.16)}; color: {theme.text_primary}; "
        f"border: 1px solid {_hex_rgba(theme.cyan_soft, 0.35)}; }}"
    )


def hud_slider_qss(theme: HudTheme = THEME) -> str:
    """Clean continuous Vision-style slider."""
    return (
        "QSlider::groove:horizontal { height: 4px; background: rgba(255, 255, 255, 0.10); border: none; border-radius: 2px; }"
        f"QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {theme.electric_blue}, stop:1 {theme.cyan}); border-radius: 2px; }}"
        f"QSlider::handle:horizontal {{ background: #FFFFFF; border: 2px solid {theme.cyan_soft}; "
        "width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}"
    )


def spatial_input_qss(radius: int = 12, theme: HudTheme = THEME) -> str:
    """Frosted obsidian text input styling."""
    return (
        f"QLineEdit {{ background-color: rgba(10, 14, 22, 0.85); color: {theme.text_primary}; "
        f"border: 1px solid rgba(255, 255, 255, 0.10); border-radius: {radius}px; padding: 10px 16px; "
        f"font-family: {theme.font_ui}; font-size: 13px; }} "
        f"QLineEdit:focus {{ border: 1px solid {_hex_rgba(theme.cyan_soft, 0.65)}; background-color: rgba(14, 20, 32, 0.95); }}"
    )


def hud_dialog_qss(theme: HudTheme = THEME) -> str:
    """Unified dark graphite modal / QMessageBox stylesheet."""
    return (
        f"QDialog, QMessageBox {{ background-color: {theme.bg_void}; color: {theme.text_primary}; font-family: {theme.font_ui}; }}"
        f"QLabel {{ color: {theme.text_primary}; font-family: {theme.font_ui}; font-size: 12px; }}"
        f"QGroupBox {{ background-color: {theme.bg_panel}; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 14px; margin-top: 14px; "
        f"padding: 14px; color: {theme.text_primary}; font-family: {theme.font_ui}; font-size: 13px; font-weight: 600; }}"
        f"QGroupBox::title {{ subcontrol-origin: margin; left: 14px; padding: 0 8px; color: {theme.cyan_soft}; }}"
        f"QLineEdit, QComboBox, QListWidget {{ background-color: {theme.bg_input}; color: {theme.text_primary}; "
        f"border: 1px solid rgba(255, 255, 255, 0.10); border-radius: 9px; padding: 7px 10px; font-size: 12px; }}"
        f"QLineEdit:focus, QComboBox:focus {{ border: 1px solid {_hex_rgba(theme.cyan_soft, 0.6)}; }}"
        + hud_button_qss(theme.bg_button, theme.cyan_soft, theme)
        + hud_scrollbar_qss(theme)
        + hud_slider_qss(theme)
    )
