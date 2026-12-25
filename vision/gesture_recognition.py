"""12-gesture recognition with temporal smoothing, stability checks, cooldowns & calibration."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
import math
import time
from typing import Callable, Deque, Optional, Tuple

from vision.hand_tracking import DetectedHand, LandmarkPoint


class GestureType(str, Enum):
    NONE = "NONE"
    OPEN_PALM = "OPEN_PALM"
    CLOSED_FIST = "CLOSED_FIST"
    THUMB_UP = "THUMB_UP"
    THUMB_DOWN = "THUMB_DOWN"
    INDEX_POINT = "INDEX_POINT"
    PINCH = "PINCH"
    TWO_FINGERS = "TWO_FINGERS"
    THREE_FINGERS = "THREE_FINGERS"
    SWIPE_LEFT = "SWIPE_LEFT"
    SWIPE_RIGHT = "SWIPE_RIGHT"
    HAND_RAISED = "HAND_RAISED"
    HAND_REMOVED = "HAND_REMOVED"


@dataclass
class CalibrationProfile:
    """User-adjustable thresholds and spatial calibration for reliable gesture detection."""

    mirror_x: bool = True
    min_confidence: float = 0.72
    pinch_threshold: float = 0.34        # normalized to wrist->middle_mcp palm length
    pinch_release_threshold: float = 0.46
    stability_frames: int = 4
    cooldown_seconds: float = 1.4
    swipe_delta_x: float = 0.19
    swipe_window_seconds: float = 0.45
    activation_hold_seconds: float = 2.0
    raised_hand_max_y: float = 0.48
    absent_frames_for_removed: int = 6
    require_activation_hold: bool = True


@dataclass
class GestureEvent:
    """Stabilized classification output emitted for each processed frame."""

    gesture: GestureType
    triggered_action_gesture: Optional[GestureType]  # Set only on stabilized discrete triggers
    confidence: float
    handedness: str
    pointer_xy: Tuple[float, float]
    scroll_anchor_y: float
    pinching: bool
    interaction_armed: bool
    activation_progress: float  # 0.0 .. 1.0 during 2s raised-hand hold


def _dist(a: LandmarkPoint, b: LandmarkPoint) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def _finger_extended(lm: list[LandmarkPoint], mcp: int, pip: int, tip: int) -> bool:
    """Scale-invariant extension check: tip significantly farther from wrist(0) than PIP joint."""
    wrist = lm[0]
    d_tip = _dist(wrist, lm[tip])
    d_pip = _dist(wrist, lm[pip])
    d_mcp = _dist(wrist, lm[mcp])
    return d_tip > (d_pip * 1.12) and d_tip > (d_mcp * 1.25)


class GestureRecognizer:
    """Classifies 21-point landmarks into 12 stabilized gestures with noise & accidental-trigger rejection."""

    def __init__(
        self,
        calibration: Optional[CalibrationProfile] = None,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.calibration = calibration or CalibrationProfile()
        self._time = time_fn

        self._history: Deque[GestureType] = deque(maxlen=max(2, self.calibration.stability_frames))
        self._motion_trail: Deque[tuple[float, float]] = deque(maxlen=16)  # (timestamp, mirrored_x)
        self._last_cooldowns: dict[GestureType, float] = {}

        self._pinching = False
        self._had_hand = False
        self._absent_count = 0
        self._armed = not self.calibration.require_activation_hold
        self._raised_since: Optional[float] = None
        self._smooth_x = 0.5
        self._smooth_y = 0.5

    def set_armed(self, armed: bool) -> None:
        self._armed = bool(armed)
        if not armed:
            self._raised_since = None

    def is_armed(self) -> bool:
        return self._armed

    def reset(self) -> None:
        self._history.clear()
        self._motion_trail.clear()
        self._pinching = False
        self._absent_count = 0
        self._raised_since = None

    def classify_static(self, hand: DetectedHand) -> GestureType:
        """Classify single-frame hand pose from normalized 21 landmarks (deterministic math)."""
        if hand.confidence < self.calibration.min_confidence:
            return GestureType.NONE
        if not hand.has_full_landmarks or len(hand.landmarks) < 21:
            return GestureType.NONE

        lm = hand.landmarks
        palm_len = max(0.04, _dist(lm[0], lm[9]))  # wrist -> middle_mcp scale anchor

        idx_up = _finger_extended(lm, 5, 6, 8)
        mid_up = _finger_extended(lm, 9, 10, 12)
        ring_up = _finger_extended(lm, 13, 14, 16)
        pinky_up = _finger_extended(lm, 17, 18, 20)
        thumb_ext = _dist(lm[4], lm[5]) > (palm_len * 0.48) and _dist(lm[4], lm[17]) > (palm_len * 0.72)

        # Pinch check with hysteresis: never treat a curled closed fist or thumb up/down as a pinch
        pinch_dist = _dist(lm[4], lm[8]) / palm_len
        index_raised_for_pinch = _dist(lm[0], lm[8]) > (_dist(lm[0], lm[5]) * 1.12)
        can_pinch = idx_up or mid_up or ring_up or pinky_up or index_raised_for_pinch
        if self._pinching:
            is_pinch = can_pinch and (pinch_dist < self.calibration.pinch_release_threshold)
        else:
            is_pinch = can_pinch and (pinch_dist < self.calibration.pinch_threshold)
        self._pinching = is_pinch
        if is_pinch:
            return GestureType.PINCH

        # Thumbs Up / Thumbs Down when 4 fingers are curled
        if not idx_up and not mid_up and not ring_up and not pinky_up:
            thumb_dy = lm[4].y - lm[2].y
            if thumb_dy < -(palm_len * 0.38) and lm[4].y < lm[5].y:
                return GestureType.THUMB_UP
            if thumb_dy > (palm_len * 0.38) and lm[4].y > lm[5].y:
                return GestureType.THUMB_DOWN
            return GestureType.CLOSED_FIST

        if idx_up and not mid_up and not ring_up and not pinky_up:
            return GestureType.INDEX_POINT
        if idx_up and mid_up and not ring_up and not pinky_up:
            return GestureType.TWO_FINGERS
        if idx_up and mid_up and ring_up and not pinky_up:
            return GestureType.THREE_FINGERS
        if idx_up and mid_up and ring_up and pinky_up and thumb_ext:
            return GestureType.OPEN_PALM
        if idx_up and mid_up and ring_up and pinky_up:
            return GestureType.OPEN_PALM
        return GestureType.NONE

    def update(self, hands: list[DetectedHand]) -> GestureEvent:
        """Consume a frame's hand detections, apply smoothing/stability/cooldowns, and emit GestureEvent."""
        now = self._time()
        cal = self.calibration

        if not hands:
            self._absent_count += 1
            self._raised_since = None
            self._pinching = False
            self._history.clear()
            triggered = None
            if self._had_hand and self._absent_count == cal.absent_frames_for_removed:
                self._had_hand = False
                triggered = GestureType.HAND_REMOVED
            return GestureEvent(
                gesture=GestureType.HAND_REMOVED if triggered else GestureType.NONE,
                triggered_action_gesture=triggered,
                confidence=0.0,
                handedness="Unknown",
                pointer_xy=(self._smooth_x, self._smooth_y),
                scroll_anchor_y=self._smooth_y,
                pinching=False,
                interaction_armed=self._armed,
                activation_progress=0.0,
            )

        self._absent_count = 0
        self._had_hand = True
        hand = hands[0]

        if hand.confidence < cal.min_confidence:
            return GestureEvent(
                gesture=GestureType.NONE,
                triggered_action_gesture=None,
                confidence=hand.confidence,
                handedness=hand.handedness,
                pointer_xy=(self._smooth_x, self._smooth_y),
                scroll_anchor_y=self._smooth_y,
                pinching=False,
                interaction_armed=self._armed,
                activation_progress=0.0,
            )

        # Pointer coordinates (use index_tip(8) when full landmarks present, else centroid)
        raw_px = hand.landmarks[8].x if len(hand.landmarks) >= 9 else hand.center_x
        raw_py = hand.landmarks[8].y if len(hand.landmarks) >= 9 else hand.center_y
        if cal.mirror_x:
            raw_px = 1.0 - raw_px
        self._smooth_x = self._smooth_x * 0.45 + raw_px * 0.55
        self._smooth_y = self._smooth_y * 0.45 + raw_py * 0.55

        # Track horizontal swipe trail even on coarse contour fallback
        cx_mirrored = (1.0 - hand.center_x) if cal.mirror_x else hand.center_x
        self._motion_trail.append((now, cx_mirrored))
        swipe_gesture = self._detect_swipe(now)

        static_g = swipe_gesture if swipe_gesture is not None else self.classify_static(hand)

        # Check 2-second raised hand hold for arming gesture interaction
        act_progress = 1.0 if self._armed else 0.0
        raised_triggered: Optional[GestureType] = None
        if static_g == GestureType.OPEN_PALM and hand.center_y <= cal.raised_hand_max_y:
            if self._raised_since is None:
                self._raised_since = now
            held = now - self._raised_since
            act_progress = min(1.0, held / max(0.2, cal.activation_hold_seconds))
            if held >= cal.activation_hold_seconds and not self._armed:
                self._armed = True
                raised_triggered = GestureType.HAND_RAISED
        else:
            self._raised_since = None

        if raised_triggered is not None:
            self._last_cooldowns[GestureType.HAND_RAISED] = now
            return GestureEvent(
                gesture=GestureType.HAND_RAISED,
                triggered_action_gesture=GestureType.HAND_RAISED,
                confidence=hand.confidence,
                handedness=hand.handedness,
                pointer_xy=(self._smooth_x, self._smooth_y),
                scroll_anchor_y=self._smooth_y,
                pinching=False,
                interaction_armed=self._armed,
                activation_progress=1.0,
            )

        # Stability window: require N matching consecutive frames (or swipe edge)
        triggered: Optional[GestureType] = None
        if swipe_gesture is not None:
            if self._armed and self._cooldown_elapsed(swipe_gesture, now):
                triggered = swipe_gesture
                self._last_cooldowns[swipe_gesture] = now
                self._motion_trail.clear()
                self._history.clear()
        else:
            self._history.append(static_g)
            need = max(1, cal.stability_frames)
            if (
                static_g not in {GestureType.NONE, GestureType.INDEX_POINT, GestureType.TWO_FINGERS}
                and len(self._history) >= need
                and all(g == static_g for g in list(self._history)[-need:])
            ):
                if self._armed and self._cooldown_elapsed(static_g, now):
                    triggered = static_g
                    self._last_cooldowns[static_g] = now

        stable_pose = static_g if (len(self._history) >= 2 and self._history[-1] == self._history[-2]) else static_g
        return GestureEvent(
            gesture=stable_pose,
            triggered_action_gesture=triggered,
            confidence=hand.confidence,
            handedness=hand.handedness,
            pointer_xy=(self._smooth_x, self._smooth_y),
            scroll_anchor_y=self._smooth_y,
            pinching=self._pinching,
            interaction_armed=self._armed,
            activation_progress=round(act_progress, 2),
        )

    def _cooldown_elapsed(self, gesture: GestureType, now: float) -> bool:
        prev = self._last_cooldowns.get(gesture, -9999.0)
        return (now - prev) >= self.calibration.cooldown_seconds

    def _detect_swipe(self, now: float) -> Optional[GestureType]:
        window = self.calibration.swipe_window_seconds
        recent = [(t, x) for t, x in self._motion_trail if (now - t) <= window]
        if len(recent) < 2 or recent[-1][0] <= recent[0][0]:
            return None
        dx = recent[-1][1] - recent[0][1]
        if dx >= self.calibration.swipe_delta_x:
            return GestureType.SWIPE_RIGHT
        if dx <= -self.calibration.swipe_delta_x:
            return GestureType.SWIPE_LEFT
        return None
