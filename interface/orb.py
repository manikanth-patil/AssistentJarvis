"""Animated Iron-Man-style JARVIS Arc Reactor Orb built with allocation-light PySide6 QPainter."""

from __future__ import annotations

import math
from typing import Dict, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QConicalGradient, QFont, QMouseEvent, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from interface.theme import ORB_STATES, THEME, PerformanceProfile, get_performance_profile


class JarvisOrbWidget(QWidget):
    """Sci-fi arc-reactor orb with pre-allocated pens/colors and lifecycle-aware timer."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(220, 220)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._state = "IDLE"
        self._rms = 0.0
        self._phase = 0.0
        self._profile: PerformanceProfile = get_performance_profile("Balanced", reduce_motion=False)
        self._animations_enabled = True

        # Pre-allocate colors, pens, and fonts once to keep paintEvent allocation-light.
        self._state_styles: Dict[str, Tuple[QColor, QColor, QPen, QPen, QPen, str]] = {}
        self._init_styles()
        self._label_font = QFont("Consolas", 9, QFont.Weight.Bold)
        self._label_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)

        self._timer = QTimer(self)
        self._timer.setInterval(self._profile.interval_ms)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _init_styles(self) -> None:
        defs = {
            "IDLE": (THEME.cyan, THEME.electric_blue, "STANDBY"),
            "LISTENING": (THEME.green, THEME.cyan, "LISTENING"),
            "THINKING": (THEME.electric_blue, THEME.cyan, "PROCESSING"),
            "SPEAKING": (THEME.cyan, THEME.electric_blue, "SPEAKING"),
            "CONFIRM": (THEME.amber, THEME.electric_blue, "AWAITING CONFIRM"),
            "ERROR": (THEME.amber, THEME.red, "ATTENTION / ERROR"),
            "LOCKED": (THEME.red, THEME.amber, "SESSION LOCKED"),
            "EMERGENCY_STOP": (THEME.red, THEME.red, "EMERGENCY STOP"),
        }
        for state in ORB_STATES:
            p_hex, s_hex, label = defs[state]
            primary = QColor(p_hex)
            secondary = QColor(s_hex)
            mid = QColor(primary)
            mid.setAlpha(185)
            tick_col = QColor(primary)
            tick_col.setAlpha(130)

            pen_outer = QPen(primary, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            pen_inner = QPen(mid, 2.0, Qt.PenStyle.DashLine)
            pen_tick = QPen(tick_col, 1.4)
            self._state_styles[state] = (primary, secondary, pen_outer, pen_inner, pen_tick, label)

    def set_state(self, state: str) -> None:
        """Update visual orb state cleanly."""
        norm = state.strip().upper()
        self._state = norm if norm in self._state_styles else "IDLE"
        self.update()

    def set_rms(self, rms: float) -> None:
        """Feed live microphone RMS amplitude in [0.0, 1.0]."""
        self._rms = max(0.0, min(1.0, float(rms) * 6.0))

    def set_performance_profile(self, profile: PerformanceProfile) -> None:
        """Adjust repaint cadence and visual detail budget."""
        self._profile = profile
        self._timer.setInterval(profile.interval_ms)
        self.update()

    def set_animations_active(self, active: bool) -> None:
        """Stop timer completely when window is minimized or hidden."""
        self._animations_enabled = active
        if active and not self._timer.isActive():
            self._timer.start()
        elif not active and self._timer.isActive():
            self._timer.stop()

    def _tick(self) -> None:
        if not self._animations_enabled or self._state == "LOCKED":
            return
        step = 1.6 * (30.0 / max(1, self._profile.fps))
        if self._state == "THINKING":
            step *= 2.1
        elif self._state in {"LISTENING", "SPEAKING", "EMERGENCY_STOP"}:
            step *= 1.5
        if self._profile.reduce_motion:
            step = 0.0
        self._phase = (self._phase + step) % 360.0
        if self._state != "LISTENING":
            self._rms *= 0.85
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = self.width(), self.height()
        size = min(w, h)
        cx, cy = w / 2.0, h / 2.0
        center = QPointF(cx, cy)

        primary, secondary, pen_outer, pen_inner, pen_tick, label = self._state_styles.get(
            self._state, self._state_styles["IDLE"]
        )

        pulse = 0.5 + 0.5 * math.sin(math.radians(self._phase * 2.0))
        if self._state == "LOCKED":
            energy = 0.05
            angle = 0.0
        elif self._state == "EMERGENCY_STOP":
            flash = 1.0 if int(self._phase / 18.0) % 2 == 0 else 0.25
            energy = 0.7 * flash
            angle = self._phase
        elif self._state == "ERROR":
            flicker = 0.25 if int(self._phase / 12.0) % 3 == 0 else 0.75
            energy = 0.5 * flicker
            angle = self._phase * 0.4
        elif self._state == "SPEAKING":
            energy = 0.25 + 0.55 * pulse
            angle = self._phase
        elif self._state == "LISTENING":
            energy = max(0.20, self._rms if self._rms > 0.03 else 0.25 + 0.35 * pulse)
            angle = self._phase
        else:
            energy = 0.12 * pulse
            angle = self._phase

        base_r = size * 0.36

        # Optional bloom glow
        if self._profile.show_bloom:
            glow_r = base_r * (1.20 + 0.16 * energy)
            glow = QRadialGradient(center, glow_r)
            c_glow = QColor(primary)
            c_glow.setAlpha(int(65 + 90 * energy))
            c_sec = QColor(secondary)
            c_sec.setAlpha(35)
            glow.setColorAt(0.0, c_glow)
            glow.setColorAt(0.6, c_sec)
            glow.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(center, glow_r, glow_r)

        # Perimeter tick marks
        if self._profile.show_ticks:
            painter.setPen(pen_tick)
            tick_outer = base_r * 1.09
            tick_inner = base_r * 1.02
            for deg in range(0, 360, 15):
                rad = math.radians(deg + (0.0 if self._state == "LOCKED" else angle * 0.25))
                cos_r, sin_r = math.cos(rad), math.sin(rad)
                painter.drawLine(
                    QPointF(cx + tick_inner * cos_r, cy + tick_inner * sin_r),
                    QPointF(cx + tick_outer * cos_r, cy + tick_outer * sin_r),
                )

        # Outer segmented arc ring
        outer_rect = QRectF(cx - base_r, cy - base_r, base_r * 2, base_r * 2)
        painter.setPen(pen_outer)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for idx in range(4):
            start_deg = (angle + idx * 90) * 16
            painter.drawArc(outer_rect, int(start_deg), 58 * 16)

        # Counter-rotating inner technical ring
        mid_r = base_r * 0.78
        mid_rect = QRectF(cx - mid_r, cy - mid_r, mid_r * 2, mid_r * 2)
        painter.setPen(pen_inner)
        for idx in range(3):
            start_deg = (-angle * 1.4 + idx * 120) * 16
            painter.drawArc(mid_rect, int(start_deg), 84 * 16)

        # Orbiting dots + conic scanner during THINKING
        if self._state == "THINKING":
            conic = QConicalGradient(center, -angle * 2.0)
            c_head = QColor(primary)
            c_head.setAlpha(200)
            c_tail = QColor(primary)
            c_tail.setAlpha(0)
            conic.setColorAt(0.0, c_head)
            conic.setColorAt(0.28, c_tail)
            painter.setPen(QPen(conic, 4.0))
            painter.drawEllipse(center, base_r * 0.89, base_r * 0.89)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(primary)
            for dot_idx in range(3):
                rad = math.radians(angle * 2.2 + dot_idx * 120.0)
                painter.drawEllipse(QPointF(cx + math.cos(rad) * base_r * 0.90, cy + math.sin(rad) * base_r * 0.90), 4.0, 4.0)

        # Concentric speech ripples during SPEAKING
        if self._state == "SPEAKING" and not self._profile.reduce_motion:
            ripple_phase = (self._phase % 90.0) / 90.0
            ripple_r = base_r * (0.55 + 0.55 * ripple_phase)
            c_rip = QColor(primary)
            c_rip.setAlpha(int(160 * (1.0 - ripple_phase)))
            painter.setPen(QPen(c_rip, 1.8))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, ripple_r, ripple_r)

        # Core reactor sphere
        core_r = base_r * (0.45 + 0.14 * energy)
        core_grad = QRadialGradient(center, core_r)
        core_grad.setColorAt(0.0, QColor(THEME.text_primary))
        core_grad.setColorAt(0.45, primary)
        c_edge = QColor(secondary)
        c_edge.setAlpha(185)
        core_grad.setColorAt(1.0, c_edge)
        painter.setPen(QPen(primary, 1.5))
        painter.setBrush(core_grad)
        painter.drawEllipse(center, core_r, core_r)

        # State label beneath orb
        painter.setPen(primary)
        painter.setFont(self._label_font)
        text_rect = QRectF(0, cy + base_r + 12, w, 24)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, label)
