"""Real Windows hardware integration tests for microphone capture & WASAPI loopback.

These tests intentionally touch actual Windows audio endpoints rather than mocks.
Run directly on Windows 11 ARM64 with: pytest -v tests/test_windows_audio_integration.py
"""

from __future__ import annotations

import os
import time

import pytest

from automation.ui_automation import WindowsUiAutomator
from automation.windows_control import WindowsController
from voice.audio_manager import AudioManager
from voice.system_audio import SystemAudioListener


@pytest.mark.skipif(os.name != "nt", reason="Windows WASAPI & microphone integration requires Windows.")
def test_real_windows_microphone_probe() -> None:
    audio = AudioManager()
    devices = audio.list_input_devices()
    assert len(devices) >= 1, "No Windows microphone input device detected."
    ok, name = audio.probe_microphone()
    assert ok is True, name
    assert len(name) > 0


@pytest.mark.skipif(os.name != "nt", reason="Windows WASAPI loopback integration requires Windows.")
def test_real_windows_wasapi_loopback_start_capture_stop() -> None:
    listener = SystemAudioListener(max_buffer_seconds=5.0)
    ok_probe, msg_probe = listener.probe_loopback_endpoint()
    assert ok_probe is True, msg_probe

    ok_start, msg_start = listener.enable()
    assert ok_start is True, msg_start
    time.sleep(0.6)
    st = listener.get_status()
    assert st.enabled is True
    assert st.backend == "windows_wasapi_loopback"

    ok_stop, _ = listener.disable()
    assert ok_stop is True
    assert listener.is_enabled() is False
    assert listener.get_recent_pcm() == b""


@pytest.mark.skipif(os.name != "nt", reason="Windows UI Automation / SMTC requires Windows.")
def test_real_windows_screenshot_smtc_and_ui_controls() -> None:
    wc = WindowsController()
    ok_png, png_bytes, msg, w, h = wc.capture_screenshot_bytes()
    assert ok_png is True, msg
    assert png_bytes.startswith(b"\x89PNG") and w > 0 and h > 0

    media_res = wc.get_active_media_session()
    assert media_res.ok is True

    uia = WindowsUiAutomator(windows=wc)
    # In headless CI sessions without an active desktop focus, UIA may cleanly report NO_FOCUS
    res = uia.list_active_controls(max_items=10)
    assert isinstance(res.ok, bool) and bool(res.message)
