"""Real Windows 11 ARM64 hardware integration test for camera discovery & teardown.

Run directly on Windows 11 ARM64 with: pytest -v tests/test_windows_camera_integration.py
"""

from __future__ import annotations

import os
import time

import pytest

from vision.camera_manager import CameraManager
from vision.hand_tracking import HandTracker


@pytest.mark.skipif(os.name != "nt", reason="Windows camera integration requires Windows.")
def test_real_windows_camera_discovery_and_tracker_backend() -> None:
    mgr = CameraManager()
    cameras = mgr.list_cameras()

    tracker = HandTracker()
    assert tracker.backend_name in {"onnx_hand_landmark", "mediapipe_hands", "numpy_contour_fallback"}

    if not cameras:
        ok, msg = mgr.start()
        assert ok is False
        assert "no local camera" in msg.lower()
        return

    ok_start, msg_start = mgr.start(cameras[0].device_id)
    if ok_start:
        time.sleep(0.4)
        assert mgr.is_running() is True
        ok_stop, _ = mgr.stop()
        assert ok_stop is True
        assert mgr.is_running() is False
    else:
        # Permission denied or camera busy in headless session must report clean message without crashing
        assert len(msg_start) > 0
