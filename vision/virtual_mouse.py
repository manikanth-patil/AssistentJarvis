"""Optional camera-controlled Windows virtual mouse (smooth pointer, pinch click/drag, 2-finger scroll)."""

from __future__ import annotations

import ctypes
import logging
import os
import time
from typing import Callable, Optional, Tuple

logger = logging.getLogger("jarvis.vision.virtual_mouse")

_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_WHEEL = 0x0800


def _default_screen_size() -> Tuple[int, int]:
    if os.name == "nt":
        try:
            u = ctypes.windll.user32
            return max(640, int(u.GetSystemMetrics(0))), max(480, int(u.GetSystemMetrics(1)))
        except Exception:
            pass
    return 1920, 1080


def _default_move(x: int, y: int) -> None:
    if os.name == "nt":
        ctypes.windll.user32.SetCursorPos(int(x), int(y))


def _default_mouse_event(flags: int, data: int = 0) -> None:
    if os.name == "nt":
        ctypes.windll.user32.mouse_event(int(flags), 0, 0, int(data), 0)


class VirtualMouseController:
    """Translates calibrated index/pinch/two-finger landmarks into safe smoothed Windows pointer events."""

    def __init__(
        self,
        sensitivity: float = 1.25,
        smoothing: float = 0.65,
        drag_hold_seconds: float = 0.45,
        click_cooldown_seconds: float = 0.35,
        screen_size_fn: Callable[[], Tuple[int, int]] = _default_screen_size,
        move_fn: Callable[[int, int], None] = _default_move,
        mouse_event_fn: Callable[[int, int], None] = _default_mouse_event,
        time_fn: Callable[[], float] = time.monotonic,
        on_cursor_visual: Optional[Callable[[int, int, bool], None]] = None,
    ) -> None:
        self.sensitivity = max(0.4, min(3.0, float(sensitivity)))
        self.smoothing = max(0.1, min(0.92, float(smoothing)))
        self.drag_hold_seconds = max(0.15, float(drag_hold_seconds))
        self.click_cooldown_seconds = max(0.15, float(click_cooldown_seconds))

        self._screen_size = screen_size_fn
        self._move = move_fn
        self._mouse_ev = mouse_event_fn
        self._time = time_fn
        self._on_cursor_visual = on_cursor_visual

        self._enabled = False
        self._paused = False
        self._cur_x = 0.5
        self._cur_y = 0.5
        self._pinch_started_at: Optional[float] = None
        self._dragging = False
        self._last_click_at = -999.0
        self._last_scroll_y: Optional[float] = None

    def set_enabled(self, enabled: bool) -> None:
        if not enabled:
            self.release_drag_safely()
            self._last_scroll_y = None
        self._enabled = bool(enabled)
        if not enabled and self._on_cursor_visual:
            self._on_cursor_visual(0, 0, False)

    def is_enabled(self) -> bool:
        return self._enabled

    def set_paused(self, paused: bool) -> None:
        if paused:
            self.release_drag_safely()
            self._last_scroll_y = None
        self._paused = bool(paused)

    def is_paused(self) -> bool:
        return self._paused

    def recalibrate(self, sensitivity: Optional[float] = None, smoothing: Optional[float] = None) -> None:
        if sensitivity is not None:
            self.sensitivity = max(0.4, min(3.0, float(sensitivity)))
        if smoothing is not None:
            self.smoothing = max(0.1, min(0.92, float(smoothing)))
        self._cur_x, self._cur_y = 0.5, 0.5

    def release_drag_safely(self) -> None:
        """Guarantee left mouse button is released if hand disappears or mouse stops."""
        if self._dragging:
            self._mouse_ev(_MOUSEEVENTF_LEFTUP, 0)
            self._dragging = False
        self._pinch_started_at = None

    def move_pointer(self, norm_x: float, norm_y: float) -> Tuple[int, int]:
        """Smooth normalized hand coordinates inside calibrated ROI [0.15..0.85] to screen pixels."""
        if not self._enabled or self._paused:
            return int(self._cur_x), int(self._cur_y)

        # Map inner comfortable ROI [0.15, 0.85] around center scaled by sensitivity
        half_span = 0.35 / self.sensitivity
        rx = (norm_x - 0.5) / max(0.1, half_span * 2.0) + 0.5
        ry = (norm_y - 0.5) / max(0.1, half_span * 2.0) + 0.5
        tx = max(0.0, min(1.0, rx))
        ty = max(0.0, min(1.0, ry))

        alpha = 1.0 - self.smoothing
        self._cur_x = self._cur_x + (tx - self._cur_x) * alpha
        self._cur_y = self._cur_y + (ty - self._cur_y) * alpha

        sw, sh = self._screen_size()
        px = max(0, min(sw - 1, int(round(self._cur_x * (sw - 1)))))
        py = max(0, min(sh - 1, int(round(self._cur_y * (sh - 1)))))
        self._move(px, py)
        if self._on_cursor_visual:
            self._on_cursor_visual(px, py, True)
        return px, py

    def update_pinch(self, is_pinching: bool) -> Optional[str]:
        """Handle controlled pinch-click (quick) vs pinch-and-hold drag."""
        if not self._enabled or self._paused:
            self.release_drag_safely()
            return None

        now = self._time()
        if is_pinching:
            if self._pinch_started_at is None:
                self._pinch_started_at = now
                return None
            if not self._dragging and (now - self._pinch_started_at) >= self.drag_hold_seconds:
                self._mouse_ev(_MOUSEEVENTF_LEFTDOWN, 0)
                self._dragging = True
                return "drag_start"
            return "dragging" if self._dragging else None

        # Pinch released
        if self._pinch_started_at is None:
            return None
        held_dur = now - self._pinch_started_at
        self._pinch_started_at = None
        if self._dragging:
            self._mouse_ev(_MOUSEEVENTF_LEFTUP, 0)
            self._dragging = False
            return "drag_end"
        if held_dur < self.drag_hold_seconds and (now - self._last_click_at) >= self.click_cooldown_seconds:
            self._mouse_ev(_MOUSEEVENTF_LEFTDOWN, 0)
            self._mouse_ev(_MOUSEEVENTF_LEFTUP, 0)
            self._last_click_at = now
            return "click"
        return None

    def update_scroll(self, norm_y: float) -> int:
        """Scroll vertically based on two-finger movement delta (returns wheel delta)."""
        if not self._enabled or self._paused:
            self._last_scroll_y = None
            return 0
        if self._last_scroll_y is None:
            self._last_scroll_y = norm_y
            return 0
        dy = norm_y - self._last_scroll_y
        if abs(dy) < 0.018:
            return 0
        self._last_scroll_y = norm_y
        wheel_delta = int(round(-dy * 900.0 * self.sensitivity))
        if wheel_delta != 0:
            self._mouse_ev(_MOUSEEVENTF_WHEEL, wheel_delta)
        return wheel_delta

    def reset_scroll_anchor(self) -> None:
        self._last_scroll_y = None
