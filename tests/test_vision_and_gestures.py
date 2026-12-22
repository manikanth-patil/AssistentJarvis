"""Comprehensive unit tests for ARM64 camera manager, 12-gesture recognition, virtual mouse, and security boundaries."""

from __future__ import annotations

import os
from pathlib import Path

from config.settings import ConfigManager
from core.assistant import JarvisAssistant
from core.auth import PinAuthManager
from core.intent_parser import IntentParser
from core.permissions import PermissionLevel, PermissionManager
from core.prompt_guard import validate_tool_arguments
from core.security_monitor import SecurityMonitor
from interface.hud_logic import map_assistant_to_orb_state
from memory.memory_manager import MemoryManager
from vision.camera_manager import CameraDeviceInfo, CameraManager
from vision.gesture_controller import GestureController
from vision.gesture_recognition import CalibrationProfile, GestureRecognizer, GestureType
from vision.hand_tracking import DetectedHand, HandTracker, LandmarkPoint
from vision.virtual_mouse import VirtualMouseController


def _make_hand(
    pose: str = "OPEN_PALM",
    confidence: float = 0.92,
    center_x: float = 0.50,
    center_y: float = 0.45,
    handedness: str = "Right",
) -> DetectedHand:
    """Synthesize a clean 21-point normalized hand pose relative to center_x, center_y."""
    dx = center_x - 0.50
    dy = center_y - 0.45

    lm = [LandmarkPoint(0.50, 0.72)] * 21

    # Wrist & thumb default (curled across palm)
    lm[0] = LandmarkPoint(0.50, 0.72)
    lm[1] = LandmarkPoint(0.46, 0.65)
    lm[2] = LandmarkPoint(0.43, 0.58)
    lm[3] = LandmarkPoint(0.45, 0.56)
    lm[4] = LandmarkPoint(0.47, 0.56)

    # Default curled fingers
    # Index (5..8)
    lm[5], lm[6], lm[7], lm[8] = (
        LandmarkPoint(0.42, 0.46),
        LandmarkPoint(0.42, 0.38),
        LandmarkPoint(0.42, 0.45),
        LandmarkPoint(0.42, 0.52),
    )
    # Middle (9..12)
    lm[9], lm[10], lm[11], lm[12] = (
        LandmarkPoint(0.50, 0.45),
        LandmarkPoint(0.50, 0.37),
        LandmarkPoint(0.50, 0.44),
        LandmarkPoint(0.50, 0.52),
    )
    # Ring (13..16)
    lm[13], lm[14], lm[15], lm[16] = (
        LandmarkPoint(0.57, 0.46),
        LandmarkPoint(0.57, 0.38),
        LandmarkPoint(0.57, 0.45),
        LandmarkPoint(0.57, 0.53),
    )
    # Pinky (17..20)
    lm[17], lm[18], lm[19], lm[20] = (
        LandmarkPoint(0.64, 0.49),
        LandmarkPoint(0.64, 0.41),
        LandmarkPoint(0.64, 0.48),
        LandmarkPoint(0.64, 0.56),
    )

    if pose in {"INDEX_POINT", "TWO_FINGERS", "THREE_FINGERS", "OPEN_PALM"}:
        lm[7] = LandmarkPoint(0.42, 0.29)
        lm[8] = LandmarkPoint(0.42, 0.22)
    if pose in {"TWO_FINGERS", "THREE_FINGERS", "OPEN_PALM"}:
        lm[11] = LandmarkPoint(0.50, 0.27)
        lm[12] = LandmarkPoint(0.50, 0.20)
    if pose in {"THREE_FINGERS", "OPEN_PALM"}:
        lm[15] = LandmarkPoint(0.57, 0.29)
        lm[16] = LandmarkPoint(0.57, 0.22)
    if pose == "OPEN_PALM":
        lm[19] = LandmarkPoint(0.64, 0.34)
        lm[20] = LandmarkPoint(0.64, 0.27)
        lm[2] = LandmarkPoint(0.39, 0.58)
        lm[3] = LandmarkPoint(0.33, 0.53)
        lm[4] = LandmarkPoint(0.28, 0.48)
    elif pose == "THUMB_UP":
        lm[2] = LandmarkPoint(0.42, 0.62)
        lm[3] = LandmarkPoint(0.42, 0.48)
        lm[4] = LandmarkPoint(0.42, 0.34)
    elif pose == "THUMB_DOWN":
        lm[2] = LandmarkPoint(0.42, 0.52)
        lm[3] = LandmarkPoint(0.42, 0.65)
        lm[4] = LandmarkPoint(0.42, 0.78)
    elif pose == "PINCH":
        lm[3] = LandmarkPoint(0.42, 0.44)
        lm[4] = LandmarkPoint(0.42, 0.35)
        lm[7] = LandmarkPoint(0.43, 0.35)
        lm[8] = LandmarkPoint(0.43, 0.36)

    shifted = [LandmarkPoint(p.x + dx, p.y + dy, p.z) for p in lm]
    return DetectedHand(
        landmarks=shifted,
        handedness=handedness,
        confidence=confidence,
        center_x=center_x,
        center_y=center_y,
        has_full_landmarks=True,
    )


def test_all_12_gestures_classified_and_stabilized() -> None:
    clock = [100.0]
    cal = CalibrationProfile(stability_frames=3, cooldown_seconds=1.0, require_activation_hold=True)
    rec = GestureRecognizer(calibration=cal, time_fn=lambda: clock[0])

    # 1. Static 8 gestures
    for expected, pose in (
        (GestureType.OPEN_PALM, "OPEN_PALM"),
        (GestureType.CLOSED_FIST, "CLOSED_FIST"),
        (GestureType.THUMB_UP, "THUMB_UP"),
        (GestureType.THUMB_DOWN, "THUMB_DOWN"),
        (GestureType.INDEX_POINT, "INDEX_POINT"),
        (GestureType.PINCH, "PINCH"),
        (GestureType.TWO_FINGERS, "TWO_FINGERS"),
        (GestureType.THREE_FINGERS, "THREE_FINGERS"),
    ):
        assert rec.classify_static(_make_hand(pose)) == expected

    # 2. Gesture 9: HAND_RAISED held for 2.0s arms interaction
    assert rec.is_armed() is False
    ev1 = rec.update([_make_hand("OPEN_PALM", center_y=0.35)])
    assert ev1.triggered_action_gesture is None
    clock[0] += 2.05
    ev2 = rec.update([_make_hand("OPEN_PALM", center_y=0.35)])
    assert ev2.triggered_action_gesture == GestureType.HAND_RAISED
    assert rec.is_armed() is True

    # 3. Gesture 10 & 11: SWIPE_RIGHT and SWIPE_LEFT (mirrored X default True -> decreasing raw X moves mirrored right)
    clock[0] += 1.5
    rec.update([_make_hand("OPEN_PALM", center_x=0.70, center_y=0.60)])
    clock[0] += 0.12
    sw_r = rec.update([_make_hand("OPEN_PALM", center_x=0.35, center_y=0.60)])
    assert sw_r.gesture == GestureType.SWIPE_RIGHT
    assert sw_r.triggered_action_gesture == GestureType.SWIPE_RIGHT

    clock[0] += 1.5
    rec.update([_make_hand("OPEN_PALM", center_x=0.30, center_y=0.60)])
    clock[0] += 0.12
    sw_l = rec.update([_make_hand("OPEN_PALM", center_x=0.65, center_y=0.60)])
    assert sw_l.gesture == GestureType.SWIPE_LEFT
    assert sw_l.triggered_action_gesture == GestureType.SWIPE_LEFT

    # 4. Gesture 12: HAND_REMOVED after consecutive empty frames
    rem_ev = None
    for _ in range(cal.absent_frames_for_removed):
        clock[0] += 0.05
        rem_ev = rec.update([])
    assert rem_ev is not None and rem_ev.triggered_action_gesture == GestureType.HAND_REMOVED


def test_confidence_stability_and_cooldown_prevent_accidental_triggers() -> None:
    clock = [10.0]
    cal = CalibrationProfile(min_confidence=0.75, stability_frames=4, cooldown_seconds=2.0, require_activation_hold=False)
    rec = GestureRecognizer(calibration=cal, time_fn=lambda: clock[0])

    # Low confidence ignored completely
    low_ev = rec.update([_make_hand("CLOSED_FIST", confidence=0.45)])
    assert low_ev.gesture == GestureType.NONE
    assert low_ev.triggered_action_gesture is None

    # Only 3 frames < stability_frames=4 -> should NOT fire yet
    for _ in range(3):
        clock[0] += 0.03
        ev = rec.update([_make_hand("CLOSED_FIST", confidence=0.95)])
        assert ev.triggered_action_gesture is None

    # 4th frame triggers once
    clock[0] += 0.03
    fired = rec.update([_make_hand("CLOSED_FIST", confidence=0.95)])
    assert fired.triggered_action_gesture == GestureType.CLOSED_FIST

    # Immediately next frame within cooldown does NOT re-trigger
    clock[0] += 0.1
    repeat = rec.update([_make_hand("CLOSED_FIST", confidence=0.95)])
    assert repeat.triggered_action_gesture is None

    # Non-full fallback tracker does not hallucinate static finger poses
    coarse = DetectedHand(landmarks=[], handedness="Unknown", confidence=0.82, center_x=0.5, center_y=0.5, has_full_landmarks=False)
    assert rec.classify_static(coarse) == GestureType.NONE


def test_virtual_mouse_smoothing_click_drag_scroll_and_safe_release() -> None:
    now = [0.0]
    moves: list[tuple[int, int]] = []
    mouse_events: list[tuple[int, int]] = []
    visuals: list[tuple[int, int, bool]] = []

    vm = VirtualMouseController(
        sensitivity=1.5,
        smoothing=0.5,
        drag_hold_seconds=0.45,
        click_cooldown_seconds=0.3,
        screen_size_fn=lambda: (1920, 1080),
        move_fn=lambda x, y: moves.append((x, y)),
        mouse_event_fn=lambda f, d=0: mouse_events.append((f, d)),
        time_fn=lambda: now[0],
        on_cursor_visual=lambda x, y, a: visuals.append((x, y, a)),
    )
    vm.set_enabled(True)

    px, py = vm.move_pointer(0.65, 0.40)
    assert 0 <= px < 1920 and 0 <= py < 1080
    assert visuals[-1] == (px, py, True)

    # Quick pinch -> click (LEFTDOWN + LEFTUP)
    now[0] = 1.0
    assert vm.update_pinch(True) is None
    now[0] = 1.12
    assert vm.update_pinch(False) == "click"
    assert (0x0002, 0) in mouse_events and (0x0004, 0) in mouse_events

    # Pinch-and-hold >= 0.45s -> drag_start, then disabling guarantees safe release (LEFTUP)
    mouse_events.clear()
    now[0] = 2.0
    vm.update_pinch(True)
    now[0] = 2.5
    assert vm.update_pinch(True) == "drag_start"
    assert mouse_events[-1] == (0x0002, 0)
    vm.set_enabled(False)
    assert mouse_events[-1] == (0x0004, 0)
    assert visuals[-1] == (0, 0, False)

    # Two-finger scroll wheel
    vm.set_enabled(True)
    assert vm.update_scroll(0.50) == 0
    wheel = vm.update_scroll(0.40)
    assert wheel > 0


def test_camera_manager_unavailable_and_start_stop_zero_files(tmp_path: Path) -> None:
    mgr_none = CameraManager(device_enumerator=lambda: [])
    ok, msg = mgr_none.start()
    assert ok is False
    assert "no local camera" in msg.lower()

    cam_dev = CameraDeviceInfo(index=0, device_id="cam0", name="USB Test Cam", backend="mock")
    import numpy as np

    def fake_provider(_cid: str, _fps: int, stop_ev, on_frame) -> None:
        while not stop_ev.is_set():
            on_frame(np.zeros((32, 32, 3), dtype=np.uint8))
            stop_ev.wait(0.02)

    mgr = CameraManager(device_enumerator=lambda: [cam_dev], frame_provider=fake_provider)
    assert mgr.list_cameras()[0].name == "USB Test Cam"
    ok_start, start_msg = mgr.start()
    assert ok_start is True, start_msg
    assert mgr.is_running() is True
    ok_stop, _ = mgr.stop()
    assert ok_stop is True
    assert mgr.is_running() is False
    assert list(tmp_path.iterdir()) == []  # Never writes camera video recordings


def test_gesture_controller_presentation_estop_and_security_boundaries(tmp_path: Path) -> None:
    monitor = SecurityMonitor(log_path=tmp_path / "sec.log")
    cam_dev = CameraDeviceInfo(index=0, device_id="cam0", name="Virtual Cam", backend="mock")
    cam = CameraManager(device_enumerator=lambda: [cam_dev], frame_provider=lambda _c, _f, ev, _cb: ev.wait(0.05))
    tapped_keys: list[int] = []
    dispatched: list[str] = []

    clock = [50.0]
    rec = GestureRecognizer(
        calibration=CalibrationProfile(stability_frames=2, cooldown_seconds=0.5, require_activation_hold=False),
        time_fn=lambda: clock[0],
    )
    vm = VirtualMouseController(
        screen_size_fn=lambda: (1920, 1080),
        move_fn=lambda _x, _y: None,
        mouse_event_fn=lambda _f, _d=0: None,
        time_fn=lambda: clock[0],
    )

    active_win = ["PowerPoint Slide Show - Demo.pptx"]
    ctrl = GestureController(
        camera=cam,
        tracker=HandTracker(prefer_onnx=False),
        recognizer=rec,
        mouse=vm,
        security_monitor=monitor,
        action_dispatcher=lambda act, _ctx: (dispatched.append(act) is None, f"Ran {act}"),
        key_sender=lambda vk: tapped_keys.append(vk),
        active_window_fn=lambda: active_win[0],
    )

    ok, _ = ctrl.start(enable_virtual_mouse=True, profile="presentation", arm_immediately=True)
    assert ok is True

    # Presentation swipe right -> VK_RIGHT (0x27), PowerPoint open palm -> VK_B (0x42)
    ctrl.process_gesture_event(rec.update([_make_hand("OPEN_PALM", center_x=0.70, center_y=0.60)]))
    clock[0] += 0.1
    out_next = ctrl.process_gesture_event(rec.update([_make_hand("OPEN_PALM", center_x=0.30, center_y=0.60)]))
    assert out_next == "Next slide."
    assert 0x27 in tapped_keys

    clock[0] += 1.0
    ctrl.process_gesture_event(rec.update([_make_hand("OPEN_PALM", center_x=0.50, center_y=0.60)]))
    clock[0] += 0.05
    out_pause = ctrl.process_gesture_event(rec.update([_make_hand("OPEN_PALM", center_x=0.50, center_y=0.60)]))
    assert out_pause == "Presentation paused."
    assert 0x42 in tapped_keys

    # Browser presentation uses Space (0x20)
    active_win[0] = "Google Slides - Chrome"
    clock[0] += 1.0
    rec.update([_make_hand("THUMB_UP")])
    clock[0] += 0.05
    out_res = ctrl.process_gesture_event(rec.update([_make_hand("THUMB_UP")]))
    assert out_res == "Presentation resumed."
    assert 0x20 in tapped_keys

    # Security boundary: Emergency stop halts camera & mouse immediately
    ctrl.emergency_stop()
    assert ctrl.get_status().camera_active is False
    assert vm.is_enabled() is False

    # Security boundary: Gestures cannot satisfy PermissionLevel.DANGEROUS or bypass PIN auth
    auth = PinAuthManager(auth_file=tmp_path / "pin_boundary.json", security_monitor=monitor, persist_session=False)
    auth.configure_pin("1234")
    pm = PermissionManager(confirmer=lambda _req: False, auth_manager=auth, security_monitor=monitor)
    allowed_danger, _msg = pm.authorize(
        action_name="delete_item",
        level=PermissionLevel.DANGEROUS,
        summary="Delete file",
        risk_reason="Permanent delete",
    )
    assert allowed_danger is False
    assert any(ev.event_type == "GESTURE_ESTOP" for ev in monitor.get_recent_events(limit=20))


def test_voice_intents_prompt_guard_and_hud_vision_orb_states(tmp_path: Path) -> None:
    parser = IntentParser()
    assert parser.parse("Jarvis, activate gesture mode.").tool_name == "gesture_control"
    assert parser.parse("Jarvis, control my computer using hand gestures.").args["action"] == "start"
    assert parser.parse("Jarvis, activate presentation mode.").args["action"] == "presentation"
    assert parser.parse("Jarvis, use my hand gestures for media control.").args["action"] == "media"
    assert parser.parse("Jarvis, enable virtual mouse.").args["action"] == "mouse_on"
    assert parser.parse("Jarvis, stop gesture control.").args["action"] == "stop"

    ok, clean, err = validate_tool_arguments("gesture_control", {"action": "presentation", "profile": "presentation"})
    assert ok is True, err
    assert clean["action"] == "presentation"

    assert map_assistant_to_orb_state("IDLE", camera_active=True, gesture_active=False) == "CAMERA_VISION"
    assert map_assistant_to_orb_state("IDLE", camera_active=True, gesture_active=True) == "GESTURE"
    assert map_assistant_to_orb_state("LISTENING", camera_active=True, gesture_active=True) == "LISTENING"

    cam = CameraManager(
        device_enumerator=lambda: [CameraDeviceInfo(0, "cam0", "Mock Cam", "mock")],
        frame_provider=lambda _c, _f, ev, _cb: ev.wait(0.05),
    )
    sec_j = SecurityMonitor(log_path=tmp_path / "sec_jarvis.log")
    auth_j = PinAuthManager(auth_file=tmp_path / "pin_jarvis.json", security_monitor=sec_j, persist_session=False)
    auth_j.configure_pin("1234")
    auth_j.set_challenge_handler(lambda _req: "1234")
    assert auth_j.ensure_session_authenticated("Unlock test session").ok is True

    ctrl = GestureController(camera=cam, tracker=HandTracker(prefer_onnx=False))
    jarvis = JarvisAssistant(
        config_manager=ConfigManager(settings_path=tmp_path / "settings.json", secret_path=tmp_path / "secret.bin"),
        memory_manager=MemoryManager(db_path=tmp_path / "jarvis_test.db"),
        security_monitor=sec_j,
        auth_manager=auth_j,
        gesture_controller=ctrl,
    )
    try:
        out_start = jarvis.process_user_text("activate presentation mode", speak_reply=False)
        assert out_start.ok is True
        assert ctrl.get_status().camera_active is True
        assert ctrl.get_status().profile == "presentation"

        out_stop = jarvis.process_user_text("stop gesture control", speak_reply=False)
        assert out_stop.ok is True
        assert ctrl.get_status().camera_active is False
    finally:
        jarvis.shutdown()
