"""Unit & UI integration tests for 3D holographic math, GPU/fallback core, radial gauges & voice mode switch."""

from __future__ import annotations

from pathlib import Path

import pytest

from config.settings import ConfigManager
from core.assistant import JarvisAssistant
from core.auth import PinAuthManager
from core.intent_parser import IntentParser
from core.prompt_guard import validate_tool_arguments
from core.security_monitor import SecurityMonitor
from interface.holo_math import (
    DEFAULT_HOLO_RINGS,
    HoloParticleEngine,
    build_hud_gauges,
    get_holo_quality_preset,
    project_point,
    rotate_xyz,
)
from memory.memory_manager import MemoryManager


def test_3d_projection_quality_presets_and_particles() -> None:
    rx, ry, rz = rotate_xyz(100.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    assert (rx, ry, rz) == (100.0, 0.0, 0.0)

    near = project_point(50.0, 0.0, -120.0, 200.0, 200.0)
    far = project_point(50.0, 0.0, 120.0, 200.0, 200.0)
    assert near.scale > far.scale
    assert near.depth_alpha > far.depth_alpha

    p_high = get_holo_quality_preset("Ultra", performance_mode="High", reduce_motion=False)
    p_low = get_holo_quality_preset("High", performance_mode="Battery saver", reduce_motion=False)
    p_rm = get_holo_quality_preset("Ultra", performance_mode="High", reduce_motion=True)
    assert p_high.particle_count > p_low.particle_count > p_rm.particle_count
    assert p_rm.enable_bloom is False

    eng = HoloParticleEngine()
    pts = eng.sample_orbit_particles(40, 80.0, 0.5, 1.0, 0.1, 200.0, 200.0, 0.1, 0.05)
    assert len(pts) == 40
    streams = eng.sample_energy_streams(12, 80.0, 0.4, True, 200.0, 200.0, 0.0, 0.0)
    assert len(streams) == 12
    assert len(DEFAULT_HOLO_RINGS) == 4

    # Real telemetry vs honest N/A gauges
    na_gauges = build_hud_gauges(None)
    assert all(g.value_text == "N/A" for g in na_gauges)
    live_gauges = build_hud_gauges({"cpu_percent": 42.0, "ram_percent": 88.0, "disk_percent": 61.0, "battery_percent": 15.0, "net_down_kbps": 120.0, "net_up_kbps": 20.0})
    assert live_gauges[0].value_text == "42%"
    assert live_gauges[1].accent_role == "amber"
    assert live_gauges[3].accent_role == "red"


def test_voice_ui_mode_switching_and_prompt_guard(tmp_path: Path) -> None:
    parser = IntentParser()
    p_imm = parser.parse("Jarvis, switch to immersive holographic mode.")
    p_flt = parser.parse("Jarvis, return to floating mode.")
    assert p_imm.tool_name == "ui_mode_control" and p_imm.args["mode"] == "immersive"
    assert p_flt.tool_name == "ui_mode_control" and p_flt.args["mode"] == "floating"

    ok, clean, err = validate_tool_arguments("ui_mode_control", {"mode": "immersive"})
    assert ok is True and clean["mode"] == "immersive", err

    seen_modes: list[str] = []
    sec = SecurityMonitor(log_path=tmp_path / "sec.log")
    auth = PinAuthManager(auth_file=tmp_path / "pin.json", security_monitor=sec)
    jarvis = JarvisAssistant(
        config_manager=ConfigManager(settings_path=tmp_path / "s.json", secret_path=tmp_path / "sec.bin"),
        memory_manager=MemoryManager(db_path=tmp_path / "m.db"),
        security_monitor=sec,
        auth_manager=auth,
    )
    jarvis.bind_ui_callbacks(on_ui_mode_change=seen_modes.append)
    try:
        out1 = jarvis.process_user_text("enter fullscreen mode", speak_reply=False)
        out2 = jarvis.process_user_text("compact mode", speak_reply=False)
        assert out1.ok is True and out2.ok is True
        assert seen_modes == ["immersive", "floating"]
    finally:
        jarvis.shutdown()


def test_orb_widget_fallback_states_and_cleanup() -> None:
    PySide6 = pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from interface.orb import JarvisOrbWidget, HoloCore3DWidget

    assert HoloCore3DWidget is JarvisOrbWidget
    app = QApplication.instance() or QApplication([])
    orb = JarvisOrbWidget(use_opengl=False)
    try:
        assert orb.active_renderer_backend == "software_fallback"
        for st in ("IDLE", "LISTENING", "THINKING", "EXECUTING", "SPEAKING", "CAMERA_VISION", "GESTURE", "ERROR", "LOCKED", "EMERGENCY_STOP"):
            orb.set_state(st)
            orb.set_rms(0.4)
        orb.set_task_progress(65, "Organizing files")
        orb.set_immersive_mode(True)
        orb.set_graphics_quality("Low")
        orb.set_system_telemetry({"cpu_percent": 31.0, "ram_percent": 52.0})
        orb.resize(420, 420)
        orb._canvas.resize(420, 420)
        orb._canvas.repaint()
    finally:
        orb.cleanup()
        app.processEvents()
