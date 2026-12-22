"""Pure-Python HUD theme tokens, state mapping, performance profiles, and boot diagnostics."""

from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class HudTheme:
    """Centralized Obsidian/Graphite Spatial OS palette for JARVIS."""

    bg_void: str = "#05080D"
    bg_panel: str = "#0C1018"
    bg_panel_elevated: str = "#131A26"
    bg_input: str = "#0A0E16"
    bg_button: str = "#141E2E"
    bg_danger: str = "#38121A"
    bg_warn: str = "#33220B"
    cyan: str = "#00E5FF"
    electric_blue: str = "#2979FF"
    amber: str = "#FFB300"
    red: str = "#FF3D3D"
    green: str = "#39FF88"
    text_primary: str = "#F1F6FC"
    text_muted: str = "#8C9FB6"
    border_subtle: str = "#1B2433"
    hairline_light: str = "#263246"
    cyan_soft: str = "#38BDF8"
    indigo_soft: str = "#6366F1"
    font_ui: str = "'Segoe UI Variable Display', 'Segoe UI', sans-serif"
    font_mono: str = "'Cascadia Mono', 'Consolas', monospace"


THEME = HudTheme()

ORB_STATES = (
    "IDLE",
    "LISTENING",
    "THINKING",
    "EXECUTING",
    "SPEAKING",
    "CAMERA_VISION",
    "GESTURE",
    "CONFIRM",
    "ERROR",
    "LOCKED",
    "EMERGENCY_STOP",
)

SIMULATOR_STATES = ORB_STATES

NEXUS_SCREENS = (
    ("COMMAND_CENTRE", "Command Centre"),
    ("AI_BRAIN", "AI Brain"),
    ("LIVE_AUTOMATIONS", "Automations"),
    ("WORKFLOW_STUDIO", "Workflows"),
    ("SYSTEM_MONITOR", "System Monitor"),
    ("VOICE_CENTRE", "Voice Centre"),
    ("FILE_INTELLIGENCE", "File Intelligence"),
    ("SECURITY_CENTRE", "Security"),
    ("ACTIVITY_HISTORY", "History"),
    ("SETTINGS", "Settings"),
)


@dataclass(frozen=True)
class PerformanceProfile:
    """Animation cadence and visual detail budget."""

    name: str
    fps: int
    interval_ms: int
    show_ticks: bool
    show_scanlines: bool
    show_bloom: bool
    enable_typewriter: bool
    enable_slide_in: bool
    reduce_motion: bool


def load_theme(high_contrast: bool = False) -> HudTheme:
    """Return the active HUD theme palette."""
    if high_contrast:
        return HudTheme(
            bg_void="#020408",
            bg_panel="#050B14",
            border_subtle=THEME.cyan,
            text_muted=THEME.text_primary,
        )
    return THEME


def detect_windows_reduce_motion() -> bool:
    """Read Windows client-area animation preference safely; default False if unavailable."""
    if os.name != "nt":
        return False
    try:
        enabled = ctypes.c_int(1)
        SPI_GETCLIENTAREAANIMATION = 0x1042
        ok = ctypes.windll.user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0)
        if ok:
            return enabled.value == 0
    except Exception:
        pass
    return False


def get_performance_profile(mode: str, reduce_motion: bool = False) -> PerformanceProfile:
    """Map user Performance mode + Reduce Motion toggle into concrete frame timings and effects."""
    norm = (mode or "Balanced").strip().lower()
    if reduce_motion:
        return PerformanceProfile(
            name="Reduced Motion",
            fps=4,
            interval_ms=250,
            show_ticks=True,
            show_scanlines=False,
            show_bloom=False,
            enable_typewriter=False,
            enable_slide_in=False,
            reduce_motion=True,
        )
    if norm == "high":
        return PerformanceProfile(
            name="High",
            fps=60,
            interval_ms=16,
            show_ticks=True,
            show_scanlines=True,
            show_bloom=True,
            enable_typewriter=True,
            enable_slide_in=True,
            reduce_motion=False,
        )
    if norm in {"battery", "battery saver", "low"}:
        return PerformanceProfile(
            name="Battery saver",
            fps=12,
            interval_ms=83,
            show_ticks=False,
            show_scanlines=False,
            show_bloom=False,
            enable_typewriter=False,
            enable_slide_in=False,
            reduce_motion=False,
        )
    return PerformanceProfile(
        name="Balanced",
        fps=30,
        interval_ms=33,
        show_ticks=True,
        show_scanlines=True,
        show_bloom=True,
        enable_typewriter=True,
        enable_slide_in=True,
        reduce_motion=False,
    )


def map_assistant_to_orb_state(
    assistant_state: str,
    is_locked: bool = False,
    emergency_stopped: bool = False,
    camera_active: bool = False,
    gesture_active: bool = False,
) -> str:
    """Resolve authoritative OrbVisualState from coordinator state, camera/gesture activity, PIN lock, and E-Stop."""
    if emergency_stopped:
        return "EMERGENCY_STOP"
    norm = (assistant_state or "IDLE").strip().upper()
    if norm == "ERROR":
        return "ERROR"
    if norm in {"LISTENING", "THINKING", "EXECUTING", "SPEAKING", "CONFIRM", "CAMERA_VISION", "GESTURE"}:
        return norm
    if gesture_active:
        return "GESTURE"
    if camera_active:
        return "CAMERA_VISION"
    if is_locked:
        return "LOCKED"
    return "IDLE"


def build_boot_lines(diagnostics: Dict[str, object]) -> List[str]:
    """Format terminal boot lines using real observed local subsystem checks."""
    pin_txt = "PIN CONFIGURED (LOCKED)" if diagnostics.get("pin_configured") else "PIN NOT SET (SETUP REQUIRED)"
    if diagnostics.get("session_unlocked"):
        pin_txt = "PIN VERIFIED"
    mic_txt = (
        f"ONLINE ({diagnostics.get('mic_name', 'default')})"
        if diagnostics.get("mic_ok")
        else "OFFLINE - TYPED MODE READY"
    )
    wake_txt = str(diagnostics.get("wake_engine", "stopped")).upper()
    ai_txt = "DPAPI KEY READY" if diagnostics.get("gemini_ready") else "NO KEY (OFFLINE / SETTINGS)"
    sec_log = str(diagnostics.get("security_log", "logs/security_events.log"))
    return [
        "INITIALIZING J.A.R.V.I.S. DESKTOP CORE // ARM64",
        f"[AUTH]      {pin_txt}",
        f"[AUDIO]     MICROPHONE: {mic_txt}",
        f"[WAKE]      ENGINE: {wake_txt}",
        f"[AI BRAIN]  GEMINI HTTPS: {ai_txt}",
        f"[MONITOR]   AUDIT LOG: {sec_log}",
        "ALL SAFETY BOUNDARIES ACTIVE. STANDING BY.",
    ]
