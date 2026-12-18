"""Unit tests for pure-logic HUD theme loading, orb state mapping, performance profiles, and boot text."""

from interface.hud_logic import (
    ORB_STATES,
    SIMULATOR_STATES,
    THEME,
    build_boot_lines,
    get_performance_profile,
    load_theme,
    map_assistant_to_orb_state,
)


def test_theme_palette_tokens():
    theme = load_theme()
    assert theme.bg_void == "#05080D"
    assert theme.cyan == "#00E5FF"
    assert theme.electric_blue == "#2979FF"
    assert theme.amber == "#FFB300"
    assert theme.red == "#FF3D3D"
    assert theme.green == "#39FF88"

    hc = load_theme(high_contrast=True)
    assert hc.border_subtle == THEME.cyan


def test_orb_state_mapping_priority():
    assert set(SIMULATOR_STATES) == set(ORB_STATES)
    # Emergency stop overrides everything
    assert map_assistant_to_orb_state("SPEAKING", is_locked=False, emergency_stopped=True) == "EMERGENCY_STOP"
    # Active error state
    assert map_assistant_to_orb_state("ERROR", is_locked=True, emergency_stopped=False) == "ERROR"
    # Active operational states take precedence over resting lock state
    for active in ("LISTENING", "THINKING", "SPEAKING", "CONFIRM"):
        assert map_assistant_to_orb_state(active, is_locked=True, emergency_stopped=False) == active
    # Resting locked vs standby
    assert map_assistant_to_orb_state("IDLE", is_locked=True, emergency_stopped=False) == "LOCKED"
    assert map_assistant_to_orb_state("IDLE", is_locked=False, emergency_stopped=False) == "IDLE"


def test_performance_mode_selection_and_reduce_motion():
    high = get_performance_profile("High", reduce_motion=False)
    assert high.fps == 60
    assert high.interval_ms == 16
    assert high.show_bloom is True
    assert high.enable_typewriter is True

    balanced = get_performance_profile("Balanced", reduce_motion=False)
    assert balanced.fps == 30
    assert balanced.interval_ms == 33

    battery = get_performance_profile("Battery saver", reduce_motion=False)
    assert battery.fps < balanced.fps
    assert battery.show_bloom is False
    assert battery.show_scanlines is False
    assert battery.enable_typewriter is False

    reduced = get_performance_profile("High", reduce_motion=True)
    assert reduced.reduce_motion is True
    assert reduced.enable_typewriter is False
    assert reduced.enable_slide_in is False


def test_boot_lines_render_real_status():
    lines = build_boot_lines(
        {
            "pin_configured": True,
            "session_unlocked": False,
            "mic_ok": False,
            "mic_name": "No device",
            "wake_engine": "unavailable",
            "gemini_ready": False,
            "security_log": "logs/security_events.log",
        }
    )
    joined = "\n".join(lines)
    assert "PIN CONFIGURED (LOCKED)" in joined
    assert "TYPED MODE READY" in joined
    assert "NO KEY" in joined
    assert "logs/security_events.log" in joined
