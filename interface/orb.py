"""Next-generation 3D-inspired Volumetric AI Energy Sphere built with allocation-light PySide6 QPainter."""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from interface.theme import ORB_STATES, THEME, PerformanceProfile, get_performance_profile


class JarvisOrbWidget(QWidget):
    """Volumetric layered glass & plasma AI core reacting smoothly to state and audio RMS."""

    clicked = Signal()
    frameTicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(220, 220)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._state = "IDLE"
        self._rms = 0.0
        self._smooth_energy = 0.18
        self._phase = 0.0
        self._profile: PerformanceProfile = get_performance_profile("Balanced", reduce_motion=False)
        self._animations_enabled = True

        # Pre-allocate state colors & labels once (zero per-frame string/color churn)
        self._state_styles: Dict[str, Tuple[QColor, QColor, QColor, str]] = {}
        self._init_styles()

        # Pre-allocated 3D orbital particle field: (radius_mult, tilt_rad, base_az_rad, speed_mult, dot_r)
        self._particles: List[Tuple[float, float, float, float, float]] = [
            (
                0.88 + (i % 5) * 0.09,
                math.radians(-62 + (i * 29) % 124),
                math.radians((i * 47) % 360),
                0.45 + (i % 4) * 0.25,
                1.4 + (i % 3) * 0.75,
            )
            for i in range(22)
        ]

        self._state_font = QFont("Segoe UI", 11, QFont.Weight.DemiBold)
        self._state_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)

        self._timer = QTimer(self)
        self._timer.setInterval(self._profile.interval_ms)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _init_styles(self) -> None:
        defs = {
            "IDLE": (THEME.cyan_soft, THEME.electric_blue, THEME.indigo_soft, "Standby"),
            "LISTENING": (THEME.green, THEME.cyan, THEME.electric_blue, "Listening"),
            "THINKING": (THEME.electric_blue, THEME.cyan, THEME.indigo_soft, "Thinking"),
            "EXECUTING": (THEME.cyan, THEME.green, THEME.electric_blue, "Executing"),
            "SPEAKING": (THEME.cyan, THEME.electric_blue, THEME.cyan_soft, "Speaking"),
            "CAMERA_VISION": ("#A855F7", THEME.cyan_soft, THEME.electric_blue, "Camera Vision"),
            "GESTURE": (THEME.green, THEME.cyan, "#818CF8", "Gesture Active"),
            "CONFIRM": (THEME.amber, THEME.electric_blue, THEME.cyan_soft, "Confirm Required"),
            "ERROR": (THEME.amber, THEME.red, THEME.amber, "Attention"),
            "LOCKED": (THEME.red, "#7A1624", "#3D0A14", "Session Locked"),
            "EMERGENCY_STOP": (THEME.red, THEME.amber, THEME.red, "Emergency Stop"),
        }
        for state in ORB_STATES:
            p_hex, s_hex, t_hex, label = defs[state]
            self._state_styles[state] = (QColor(p_hex), QColor(s_hex), QColor(t_hex), label)

    def set_state(self, state: str) -> None:
        norm = state.strip().upper()
        self._state = norm if norm in self._state_styles else "IDLE"
        self.update()

    def set_rms(self, rms: float) -> None:
        self._rms = max(0.0, min(1.0, float(rms) * 6.0))

    def set_performance_profile(self, profile: PerformanceProfile) -> None:
        self._profile = profile
        self._timer.setInterval(profile.interval_ms)
        self.update()

    def set_animations_active(self, active: bool) -> None:
        self._animations_enabled = active
        if active and not self._timer.isActive():
            self._timer.start()
        elif not active and self._timer.isActive():
            self._timer.stop()

    def _tick(self) -> None:
        if not self._animations_enabled:
            return
        dt_scale = 30.0 / max(1, self._profile.fps)
        base_step = 1.4 * dt_scale
        if self._state in {"THINKING", "EXECUTING"}:
            base_step *= 2.3
        elif self._state in {"LISTENING", "SPEAKING", "EMERGENCY_STOP", "GESTURE"}:
            base_step *= 1.65
        elif self._state == "CAMERA_VISION":
            base_step *= 1.25
        elif self._state == "LOCKED":
            base_step *= 0.25

        if self._profile.reduce_motion:
            base_step = 0.0

        self._phase = (self._phase + base_step) % 3600.0
        if self._state != "LISTENING":
            self._rms *= 0.85

        # Smooth energy interpolation avoids abrupt state jumps
        pulse = 0.5 + 0.5 * math.sin(math.radians(self._phase * 2.1))
        if self._state == "LOCKED":
            target_e = 0.10
        elif self._state == "EMERGENCY_STOP":
            target_e = 0.88 if int(self._phase / 16.0) % 2 == 0 else 0.30
        elif self._state == "ERROR":
            target_e = 0.68 if int(self._phase / 14.0) % 3 != 0 else 0.26
        elif self._state == "LISTENING":
            target_e = max(0.28, min(1.0, self._rms if self._rms > 0.04 else 0.28 + 0.32 * pulse))
        elif self._state == "SPEAKING":
            target_e = 0.32 + 0.56 * pulse
        elif self._state in {"THINKING", "EXECUTING"}:
            target_e = 0.45 + 0.35 * pulse
        elif self._state in {"CAMERA_VISION", "GESTURE"}:
            target_e = 0.38 + 0.32 * pulse
        else:
            target_e = 0.16 + 0.14 * pulse

        self._smooth_energy = self._smooth_energy * 0.80 + target_e * 0.20
        self.frameTicked.emit()
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = float(self.width()), float(self.height())
        size = min(w, h)
        cx, cy = w / 2.0, h / 2.0 - 14.0
        center = QPointF(cx, cy)

        primary, secondary, tertiary, label = self._state_styles.get(self._state, self._state_styles["IDLE"])
        energy = self._smooth_energy
        phase_rad = math.radians(self._phase)
        sphere_r = max(48.0, size * 0.28 * (1.0 + 0.055 * energy))

        # 1. Atmospheric Ambient Lighting Aura
        if self._profile.show_bloom:
            aura_r = sphere_r * (1.95 + 0.25 * energy)
            aura = QRadialGradient(center, aura_r)
            c1 = QColor(primary)
            c1.setAlpha(int(48 + 70 * energy))
            c2 = QColor(tertiary)
            c2.setAlpha(int(22 + 34 * energy))
            aura.setColorAt(0.0, c1)
            aura.setColorAt(0.45, c2)
            aura.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(aura)
            painter.drawEllipse(center, aura_r, aura_r)

        # 2. Dark 3D Obsidian/Sapphire Volumetric Sphere Base
        shell_grad = QRadialGradient(
            QPointF(cx - sphere_r * 0.28, cy - sphere_r * 0.30),
            sphere_r * 1.25,
        )
        c_hi = QColor(secondary)
        c_hi.setAlpha(95)
        c_mid = QColor(12, 22, 42, 225)
        c_edge = QColor(primary)
        c_edge.setAlpha(int(50 + 55 * energy))
        shell_grad.setColorAt(0.0, c_hi)
        shell_grad.setColorAt(0.58, c_mid)
        shell_grad.setColorAt(0.92, QColor(8, 12, 22, 240))
        shell_grad.setColorAt(1.0, c_edge)

        painter.setPen(QPen(QColor(255, 255, 255, 28), 1.1))
        painter.setBrush(shell_grad)
        painter.drawEllipse(center, sphere_r, sphere_r)

        # 3. Fluid Translucent Energy Ribbons (Tilted 3D Shells)
        if self._state != "LOCKED" and not self._profile.reduce_motion:
            ribbon_defs = (
                (-26.0, 0.36, 1.0, primary, 1.8),
                (34.0, 0.44, -1.25, secondary, 1.5),
                (78.0, 0.31, 0.82, tertiary, 1.3),
            )
            for idx, (tilt_deg, y_scale, spd, rcol, stroke_w) in enumerate(ribbon_defs):
                painter.save()
                painter.translate(cx, cy)
                painter.rotate(tilt_deg + math.sin(phase_rad * 0.4 + idx) * 6.0)
                painter.scale(1.0, y_scale)
                rr = sphere_r * (1.14 + idx * 0.06 + 0.06 * energy)

                sweep = QConicalGradient(0.0, 0.0, (self._phase * spd + idx * 120.0) % 360.0)
                c_bright = QColor(rcol)
                c_bright.setAlpha(int(120 + 100 * energy))
                c_fade = QColor(rcol)
                c_fade.setAlpha(14)
                sweep.setColorAt(0.0, c_bright)
                sweep.setColorAt(0.28, c_fade)
                sweep.setColorAt(0.55, c_bright)
                sweep.setColorAt(0.82, c_fade)
                sweep.setColorAt(1.0, c_bright)

                painter.setPen(QPen(sweep, stroke_w / max(0.25, y_scale * 0.75)))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(0.0, 0.0), rr, rr)
                painter.restore()

        # 4. Organic Fluid Plasma Core inside Sphere
        core_r = sphere_r * (0.42 + 0.22 * energy)
        lobes = 5 if self._state in {"LISTENING", "SPEAKING"} else 3
        morph_amp = 0.0 if (self._profile.reduce_motion or self._state == "LOCKED") else (0.06 + 0.14 * energy)
        steps = 40
        core_path = QPainterPath()
        for i in range(steps + 1):
            ang = (i / steps) * math.pi * 2.0
            wave = math.sin(ang * lobes + phase_rad * 2.4) * math.cos(ang * 2.0 - phase_rad * 1.5)
            rad = core_r * (1.0 + morph_amp * wave)
            pt = QPointF(cx + rad * math.cos(ang), cy + rad * math.sin(ang))
            if i == 0:
                core_path.moveTo(pt)
            else:
                core_path.lineTo(pt)

        plasma = QRadialGradient(center, core_r * 1.25)
        white_hot = QColor(240, 252, 255, int(195 + 55 * energy))
        p_col = QColor(primary)
        p_col.setAlpha(int(175 + 65 * energy))
        s_col = QColor(secondary)
        s_col.setAlpha(0)
        plasma.setColorAt(0.0, white_hot)
        plasma.setColorAt(0.45, p_col)
        plasma.setColorAt(1.0, s_col)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(plasma)
        painter.drawPath(core_path)

        # Specular glass sheen on upper-left quadrant for tactile 3D lens finish
        sheen = QRadialGradient(
            QPointF(cx - sphere_r * 0.34, cy - sphere_r * 0.36),
            sphere_r * 0.55,
        )
        sheen.setColorAt(0.0, QColor(255, 255, 255, 58))
        sheen.setColorAt(0.55, QColor(255, 255, 255, 10))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(sheen)
        painter.drawEllipse(center, sphere_r * 0.96, sphere_r * 0.96)

        # 4b. Vision Optical Scan / Gesture Reticle Layer
        if self._state in {"CAMERA_VISION", "GESTURE"} and not self._profile.reduce_motion:
            accent_ring = QColor(primary)
            accent_ring.setAlpha(135)
            painter.setPen(QPen(accent_ring, 1.4, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            reticle_r = sphere_r * (1.06 + 0.04 * math.sin(phase_rad * 2.0))
            painter.drawEllipse(center, reticle_r, reticle_r)
            if self._state == "CAMERA_VISION":
                scan_y = cy + math.sin(phase_rad * 1.8) * (sphere_r * 0.65)
                scan_span = math.sqrt(max(0.0, (sphere_r * 0.88) ** 2 - (scan_y - cy) ** 2))
                scan_col = QColor("#C084FC")
                scan_col.setAlpha(175)
                painter.setPen(QPen(scan_col, 1.8))
                painter.drawLine(QPointF(cx - scan_span, scan_y), QPointF(cx + scan_span, scan_y))

        # 5. Soft 3D Orbital Bokeh Particles (capped & disabled in Battery Saver / Reduce Motion)
        if self._profile.show_ticks and not self._profile.reduce_motion and self._state != "LOCKED":
            painter.setPen(Qt.PenStyle.NoPen)
            for r_mult, tilt_r, base_az, spd, dot_r in self._particles:
                az = base_az + phase_rad * spd * (1.7 if self._state in {"THINKING", "EXECUTING"} else 0.75)
                ox = sphere_r * r_mult * math.cos(az)
                oy_flat = sphere_r * r_mult * math.sin(az)
                py = oy_flat * math.sin(tilt_r)
                pz = oy_flat * math.cos(tilt_r)
                depth = 0.5 + 0.5 * (pz / max(1.0, sphere_r * r_mult))  # 0 (back) .. 1 (front)
                alpha = int((35 + 145 * depth) * (0.55 + 0.45 * energy))
                pc = QColor(primary if depth > 0.5 else secondary)
                pc.setAlpha(max(20, min(230, alpha)))
                painter.setBrush(pc)
                painter.drawEllipse(QPointF(cx + ox, cy + py * 0.72), dot_r * (0.7 + 0.4 * depth), dot_r * (0.7 + 0.4 * depth))

        # 6. Clean Spatial State Pill beneath the sphere
        pill_w, pill_h = 158.0, 26.0
        pill_y = min(h - 32.0, cy + sphere_r * 1.24 + 12.0)
        pill_rect = QRectF(cx - pill_w / 2.0, pill_y, pill_w, pill_h)
        pill_rim = QColor(primary)
        pill_rim.setAlpha(90)
        painter.setPen(QPen(pill_rim, 1.0))
        painter.setBrush(QColor(14, 19, 29, 205))
        painter.drawRoundedRect(pill_rect, 13.0, 13.0)

        dot_c = QColor(primary)
        dot_c.setAlpha(240)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot_c)
        painter.drawEllipse(QPointF(pill_rect.left() + 14.0, pill_rect.center().y()), 3.5, 3.5)

        painter.setPen(QColor(THEME.text_primary))
        painter.setFont(self._state_font)
        painter.drawText(pill_rect.adjusted(16, 0, -6, 0), Qt.AlignmentFlag.AlignCenter, label)
