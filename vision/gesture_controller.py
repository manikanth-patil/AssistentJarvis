"""High-level gesture orchestrator with configurable mappings, Presentation Mode & security auditing."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import logging
import os
import threading
import time
from typing import Callable, Dict, Optional, Tuple

from core.security_monitor import SecurityMonitor
from vision.camera_manager import CameraManager
from vision.gesture_recognition import CalibrationProfile, GestureEvent, GestureRecognizer, GestureType
from vision.hand_tracking import HandTracker
from vision.virtual_mouse import VirtualMouseController

logger = logging.getLogger("jarvis.vision.controller")

_VK_LEFT = 0x25
_VK_RIGHT = 0x27
_VK_SPACE = 0x20
_VK_B = 0x42
_KEYEVENTF_KEYUP = 0x0002


DEFAULT_GESTURE_MAPPINGS: Dict[str, str] = {
    GestureType.OPEN_PALM.value: "pause_interaction",
    GestureType.CLOSED_FIST.value: "stop_current_task",
    GestureType.THUMB_UP.value: "confirm_pending",
    GestureType.THUMB_DOWN.value: "cancel_pending",
    GestureType.INDEX_POINT.value: "virtual_mouse",
    GestureType.PINCH.value: "mouse_click",
    GestureType.TWO_FINGERS.value: "vertical_scroll",
    GestureType.SWIPE_LEFT.value: "previous_media",
    GestureType.SWIPE_RIGHT.value: "next_media",
    GestureType.THREE_FINGERS.value: "show_desktop",
    GestureType.HAND_RAISED.value: "enable_interaction",
    GestureType.HAND_REMOVED.value: "pause_virtual_mouse",
}

PRESENTATION_GESTURE_MAPPINGS: Dict[str, str] = {
    GestureType.SWIPE_RIGHT.value: "next_slide",
    GestureType.SWIPE_LEFT.value: "previous_slide",
    GestureType.OPEN_PALM.value: "pause_presentation",
    GestureType.THUMB_UP.value: "resume_presentation",
    GestureType.CLOSED_FIST.value: "stop_current_task",
    GestureType.HAND_RAISED.value: "enable_interaction",
    GestureType.HAND_REMOVED.value: "pause_virtual_mouse",
}


@dataclass
class GestureControllerStatus:
    camera_active: bool
    camera_name: str
    tracker_backend: str
    supports_full_landmarks: bool
    profile: str
    gesture_text: str
    confidence: float
    handedness: str
    interaction_armed: bool
    virtual_mouse_active: bool
    presentation_paused: bool
    last_action: str


def _active_window_title() -> str:
    if os.name != "nt":
        return ""
    try:
        u = ctypes.windll.user32
        hwnd = int(u.GetForegroundWindow())
        if not hwnd:
            return ""
        n = int(u.GetWindowTextLengthW(hwnd))
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value.strip()
    except Exception:
        return ""


def _tap_key(vk_code: int) -> None:
    if os.name == "nt":
        u = ctypes.windll.user32
        u.keybd_event(vk_code, 0, 0, 0)
        u.keybd_event(vk_code, 0, _KEYEVENTF_KEYUP, 0)


class GestureController:
    """Connects CameraManager -> HandTracker -> GestureRecognizer -> VirtualMouse / Safe Actions."""

    def __init__(
        self,
        camera: Optional[CameraManager] = None,
        tracker: Optional[HandTracker] = None,
        recognizer: Optional[GestureRecognizer] = None,
        mouse: Optional[VirtualMouseController] = None,
        security_monitor: Optional[SecurityMonitor] = None,
        action_dispatcher: Optional[Callable[[str, str], Tuple[bool, str]]] = None,
        key_sender: Callable[[int], None] = _tap_key,
        active_window_fn: Callable[[], str] = _active_window_title,
        on_status: Optional[Callable[[GestureControllerStatus], None]] = None,
        custom_mappings: Optional[Dict[str, str]] = None,
    ) -> None:
        self.camera = camera or CameraManager()
        self.tracker = tracker or HandTracker()
        self.recognizer = recognizer or GestureRecognizer()
        self.mouse = mouse or VirtualMouseController()
        self._monitor = security_monitor
        self._dispatch = action_dispatcher
        self._tap_key = key_sender
        self._active_window_title = active_window_fn
        self._on_status = on_status

        self._lock = threading.Lock()
        self._profile = "default"  # default | media | presentation
        self._mappings: Dict[str, str] = dict(custom_mappings or DEFAULT_GESTURE_MAPPINGS)
        self._gestures_enabled = True
        self._presentation_paused = False
        self._last_action = "Ready"
        self._last_gesture = GestureType.NONE
        self._last_conf = 0.0
        self._last_hand = "Unknown"
        self._pending_confirm_cb: Optional[Callable[[bool], bool]] = None

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def set_status_callback(self, cb: Optional[Callable[[GestureControllerStatus], None]]) -> None:
        self._on_status = cb

    def set_action_dispatcher(self, dispatcher: Callable[[str, str], Tuple[bool, str]]) -> None:
        self._dispatch = dispatcher

    def set_pending_confirm_handler(self, handler: Optional[Callable[[bool], bool]]) -> None:
        """Register an eligible non-dangerous pending prompt callback (approve True / cancel False)."""
        with self._lock:
            self._pending_confirm_cb = handler

    def set_profile(self, profile: str) -> Tuple[bool, str]:
        norm = profile.strip().lower()
        if norm not in {"default", "media", "presentation"}:
            return False, f"Unknown gesture profile '{profile}'. Use default, media, or presentation."
        with self._lock:
            self._profile = norm
            if norm == "presentation":
                self._mappings = dict(PRESENTATION_GESTURE_MAPPINGS)
                self.mouse.set_enabled(False)
            else:
                self._mappings = dict(DEFAULT_GESTURE_MAPPINGS)
            self._presentation_paused = False
        self._emit_status()
        return True, f"Gesture profile set to {norm}."

    def set_virtual_mouse_enabled(self, enabled: bool) -> Tuple[bool, str]:
        self.mouse.set_enabled(enabled)
        if enabled:
            self.recognizer.set_armed(True)
        self._emit_status()
        return True, "Virtual mouse control enabled." if enabled else "Virtual mouse control disabled."

    def start(self, enable_virtual_mouse: bool = False, profile: str = "default", arm_immediately: bool = True) -> Tuple[bool, str]:
        """Explicitly start local camera capture and gesture processing loop."""
        self.set_profile(profile)
        ok, msg = self.camera.start()
        if not ok:
            return False, msg

        self.recognizer.reset()
        self.recognizer.set_armed(arm_immediately)
        self.mouse.set_enabled(enable_virtual_mouse)
        self._stop_event.clear()
        if not (self._thread and self._thread.is_alive()):
            self._thread = threading.Thread(target=self._loop, name="JarvisGestureLoop", daemon=True)
            self._thread.start()

        if self._monitor:
            self._monitor.record("GESTURE_CAMERA_STARTED", f"Camera gesture mode active (profile={profile}, mouse={enable_virtual_mouse}).")
        self._emit_status()
        note = "" if self.tracker.supports_full_landmarks else " (Lightweight motion mode: add hand_landmark.onnx for finger poses)."
        return True, f"Gesture control activated ({profile} mode).{note}"

    def stop(self) -> Tuple[bool, str]:
        """Immediately stop camera, disable virtual mouse, and clear buffers."""
        self._stop_event.set()
        self.mouse.set_enabled(False)
        self.camera.stop()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        with self._lock:
            self._last_gesture = GestureType.NONE
            self._last_action = "Camera stopped"
        if self._monitor:
            self._monitor.record("GESTURE_CAMERA_STOPPED", "Camera and gesture recognition stopped.")
        self._emit_status()
        return True, "Gesture control and camera stopped."

    def emergency_stop(self) -> None:
        self.mouse.release_drag_safely()
        self.stop()
        if self._monitor:
            self._monitor.record("GESTURE_ESTOP", "Emergency stop halted camera and gesture control.", severity="WARNING")

    def get_status(self) -> GestureControllerStatus:
        with self._lock:
            return GestureControllerStatus(
                camera_active=self.camera.is_running(),
                camera_name=self.camera.get_active_device_name(),
                tracker_backend=self.tracker.active_backend,
                supports_full_landmarks=self.tracker.supports_full_landmarks,
                profile=self._profile,
                gesture_text=self._last_gesture.value.replace("_", " ").title(),
                confidence=self._last_conf,
                handedness=self._last_hand,
                interaction_armed=self.recognizer.is_armed(),
                virtual_mouse_active=self.mouse.is_enabled() and not self.mouse.is_paused(),
                presentation_paused=self._presentation_paused,
                last_action=self._last_action,
            )

    def _emit_status(self) -> None:
        if self._on_status is not None:
            try:
                self._on_status(self.get_status())
            except Exception:
                pass

    def _loop(self) -> None:
        last_seq = -1
        while not self._stop_event.is_set() and self.camera.is_running():
            seq, frame = self.camera.get_latest_frame()
            if frame is None or seq == last_seq:
                time.sleep(0.03)
                continue
            last_seq = seq
            hands = self.tracker.process_frame(frame)
            ev = self.recognizer.update(hands)
            self.process_gesture_event(ev)
            time.sleep(0.02)

    def process_gesture_event(self, ev: GestureEvent) -> Optional[str]:
        """Execute virtual mouse tracking and stabilized discrete actions cleanly (testable directly)."""
        with self._lock:
            self._last_gesture = ev.gesture
            self._last_conf = ev.confidence
            self._last_hand = ev.handedness
            profile = self._profile
            mappings = dict(self._mappings)

        # Continuous virtual mouse & 2-finger vertical scrolling
        if self.mouse.is_enabled() and ev.interaction_armed:
            if ev.gesture in {GestureType.INDEX_POINT, GestureType.PINCH}:
                self.mouse.move_pointer(*ev.pointer_xy)
                pinch_act = self.mouse.update_pinch(ev.pinching)
                if pinch_act:
                    self._record_action(f"Mouse {pinch_act}")
                self.mouse.reset_scroll_anchor()
            elif ev.gesture == GestureType.TWO_FINGERS:
                self.mouse.update_pinch(False)
                delta = self.mouse.update_scroll(ev.scroll_anchor_y)
                if delta != 0:
                    self._record_action("Scrolling")
            else:
                self.mouse.update_pinch(False)
                self.mouse.reset_scroll_anchor()

        trig = ev.triggered_action_gesture
        if trig is None:
            self._emit_status()
            return None

        action_key = mappings.get(trig.value)
        if not action_key:
            self._emit_status()
            return None

        outcome = self._execute_mapped_action(trig, action_key, profile)
        self._emit_status()
        return outcome

    def _record_action(self, desc: str) -> None:
        with self._lock:
            self._last_action = desc

    def _execute_mapped_action(self, gesture: GestureType, action_key: str, profile: str) -> str:
        """Route gesture intent safely; NEVER bypasses auth or destructive confirmation."""
        if self._monitor:
            self._monitor.record("GESTURE_ACTION", f"Gesture {gesture.value} -> {action_key} (profile={profile})")

        if action_key == "enable_interaction":
            self.recognizer.set_armed(True)
            self.mouse.set_paused(False)
            self._record_action("Gesture interaction armed")
            return "Gesture interaction armed."

        if action_key == "pause_virtual_mouse":
            self.mouse.set_paused(True)
            self._record_action("Hand removed — mouse paused")
            return "Hand removed from view; virtual mouse paused."

        if action_key == "virtual_mouse":
            self.mouse.set_enabled(True)
            self._record_action("Virtual mouse enabled")
            return "Virtual mouse enabled."

        if action_key in {"confirm_pending", "cancel_pending"}:
            with self._lock:
                cb = self._pending_confirm_cb
                self._pending_confirm_cb = None
            approved = action_key == "confirm_pending"
            if cb is not None:
                cb(approved)
                res = "Confirmed pending action via gesture." if approved else "Cancelled pending action via gesture."
                self._record_action(res)
                return res
            return "No eligible pending confirmation prompt."

        # Context-aware Presentation Mode
        if action_key in {"next_slide", "previous_slide", "pause_presentation", "resume_presentation"}:
            win = self._active_window_title().lower()
            if action_key == "next_slide":
                self._tap_key(_VK_RIGHT)
                self._record_action(f"Next slide ({win or 'active window'})")
                return "Next slide."
            if action_key == "previous_slide":
                self._tap_key(_VK_LEFT)
                self._record_action(f"Previous slide ({win or 'active window'})")
                return "Previous slide."
            if action_key == "pause_presentation":
                self._presentation_paused = True
                if "powerpoint" in win:
                    self._tap_key(_VK_B)
                else:
                    self._tap_key(_VK_SPACE)
                self._record_action("Presentation paused")
                return "Presentation paused."
            if action_key == "resume_presentation":
                self._presentation_paused = False
                if "powerpoint" in win:
                    self._tap_key(_VK_B)
                else:
                    self._tap_key(_VK_SPACE)
                self._record_action("Presentation resumed")
                return "Presentation resumed."

        # Delegate system/assistant tools strictly through untrusted-safe action_dispatcher (never bypassing PermissionManager!)
        if self._dispatch is not None:
            ok, msg = self._dispatch(action_key, gesture.value)
            self._record_action(msg)
            return msg
        return f"Triggered {action_key}"
