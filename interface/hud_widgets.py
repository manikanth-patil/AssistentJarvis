"""Spatial OS surfaces: frosted graphite cards, atmospheric obsidian backdrop, fluid wave & boot splash."""

from __future__ import annotations

import math
from typing import List

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from interface.theme import THEME


class HudPanel(QFrame):
    """Minimal frosted-graphite spatial glass surface using depth and hairline rim light instead of hard borders."""

    def __init__(self, accent_hex: str = THEME.cyan, show_scanlines: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._accent = QColor(accent_hex)
        self._elevated = show_scanlines  # Reuse flag cleanly as subtle top specular emphasis without scanlines

        rim = QColor(255, 255, 255, 20)
        self._border_pen = QPen(rim, 1.0)
        spec_c = QColor(self._accent)
        spec_c.setAlpha(48 if self._elevated else 24)
        self._spec_pen = QPen(spec_c, 1.0)

        self.setStyleSheet("HudPanel { background: transparent; border: none; }")

    def set_scanlines_enabled(self, enabled: bool) -> None:
        self._elevated = enabled
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0.0, QColor(20, 26, 38, 222 if self._elevated else 205))
        grad.setColorAt(1.0, QColor(11, 15, 23, 230))

        painter.setPen(self._border_pen)
        painter.setBrush(grad)
        painter.drawRoundedRect(r, 16.0, 16.0)

        # Delicate Vision-OS top glass specular highlight
        painter.setPen(self._spec_pen)
        painter.drawLine(QPointF(r.left() + 20.0, r.top() + 0.5), QPointF(r.right() - 20.0, r.top() + 0.5))


SpatialSurface = HudPanel


class HudGridBackdrop(QWidget):
    """Deep obsidian canvas with subtle atmospheric ambient illumination (zero CAD grids)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ambient_enabled = True

    def set_grid_enabled(self, enabled: bool) -> None:
        self._ambient_enabled = enabled
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(THEME.bg_void))
        if not self._ambient_enabled:
            return
        w, h = float(self.width()), float(self.height())

        # Controlled deep sapphire glow upper-left
        g1 = QRadialGradient(QPointF(w * 0.32, h * 0.28), max(w, h) * 0.52)
        g1.setColorAt(0.0, QColor(41, 121, 255, 24))
        g1.setColorAt(0.55, QColor(16, 40, 82, 10))
        g1.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(self.rect(), g1)

        # Soft cyan ambient fill toward center-right spatial plane
        g2 = QRadialGradient(QPointF(w * 0.65, h * 0.62), max(w, h) * 0.45)
        g2.setColorAt(0.0, QColor(0, 229, 255, 14))
        g2.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(self.rect(), g2)


class AudioWaveformWidget(QWidget):
    """Fluid Vision-style dual-ribbon harmonic audio wave reacting smoothly to RMS & state."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(44)
        self._state = "IDLE"
        self._rms = 0.0
        self._smooth_amp = 0.14
        self._phase = 0.0
        self._reduced = False

        self._colors = {
            "IDLE": QColor(THEME.cyan_soft),
            "LISTENING": QColor(THEME.green),
            "THINKING": QColor(THEME.electric_blue),
            "EXECUTING": QColor(THEME.electric_blue),
            "SPEAKING": QColor(THEME.cyan),
            "CAMERA_VISION": QColor("#A855F7"),
            "GESTURE": QColor(THEME.green),
            "CONFIRM": QColor(THEME.amber),
            "ERROR": QColor(THEME.amber),
            "LOCKED": QColor(THEME.red),
            "EMERGENCY_STOP": QColor(THEME.red),
        }

    def set_state(self, state: str) -> None:
        self._state = state.upper() if state.upper() in self._colors else "IDLE"
        self.update()

    def set_rms(self, rms: float) -> None:
        self._rms = max(0.0, min(1.0, float(rms) * 6.0))

    def set_reduce_motion(self, reduced: bool) -> None:
        self._reduced = reduced
        self.update()

    def step(self) -> None:
        """Advance smooth wave envelope cleanly on parent timer."""
        if self._reduced or self._state == "LOCKED":
            return
        self._phase = (self._phase + 0.16) % (math.pi * 40.0)
        if self._state == "LISTENING":
            target = max(0.20, min(1.0, 0.20 + self._rms * 0.95))
        elif self._state == "SPEAKING":
            target = 0.36 + 0.42 * (0.5 + 0.5 * math.sin(self._phase * 1.4))
        elif self._state in {"THINKING", "EXECUTING"}:
            target = 0.32 + 0.18 * math.sin(self._phase * 1.1)
        elif self._state in {"ERROR", "EMERGENCY_STOP"}:
            target = 0.35
        else:
            target = 0.11 + 0.04 * math.sin(self._phase * 0.4)
        self._smooth_amp = self._smooth_amp * 0.72 + target * 0.28
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        mid_y = h / 2.0
        col = QColor(self._colors.get(self._state, self._colors["IDLE"]))

        if self._reduced or self._state == "LOCKED":
            c = QColor(col)
            c.setAlpha(110)
            painter.setPen(QPen(c, 1.5))
            painter.drawLine(QPointF(16.0, mid_y), QPointF(w - 16.0, mid_y))
            return

        # Draw 2 layered harmonic fluid curves tapered smoothly at edges
        samples = 48
        x0, x1 = 12.0, max(24.0, w - 12.0)
        span = x1 - x0
        max_h = (h * 0.40) * self._smooth_amp

        for layer_idx, (freq, speed, alpha, width) in enumerate(
            ((2.6, 1.0, 65, 4.0), (2.6, 1.0, 210, 1.8), (3.9, -1.35, 130, 1.3))
        ):
            path = QPainterPath()
            for i in range(samples + 1):
                t = i / samples
                x = x0 + span * t
                envelope = math.sin(t * math.pi) ** 1.6  # Smooth zero-pinched ends
                y_off = math.sin(t * math.pi * freq * 2.0 + self._phase * speed + layer_idx * 0.9) * max_h * envelope
                pt = QPointF(x, mid_y + y_off)
                if i == 0:
                    path.moveTo(pt)
                else:
                    path.lineTo(pt)
            c = QColor(col if layer_idx != 2 else THEME.electric_blue)
            c.setAlpha(alpha)
            painter.setPen(QPen(c, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)


class HudTelemetryBar(QWidget):
    """Minimal spatial system telemetry strip (CPU, Memory, Power)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(44)
        self._cpu = 0.0
        self._ram = 0.0
        self._pwr = 100.0
        self._font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        self._track = QColor(255, 255, 255, 18)

    def update_metrics(self, cpu_pct: float, ram_pct: float, power_pct: float) -> None:
        self._cpu = max(0.0, min(100.0, cpu_pct))
        self._ram = max(0.0, min(100.0, ram_pct))
        self._pwr = max(0.0, min(100.0, power_pct))
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(self._font)
        w = float(self.width())
        col_w = max(72.0, (w - 24.0) / 3.0)

        items = (
            ("CPU", self._cpu, THEME.cyan_soft if self._cpu < 80 else THEME.amber),
            ("Memory", self._ram, THEME.electric_blue if self._ram < 85 else THEME.amber),
            ("Power", self._pwr, THEME.green if self._pwr > 25 else THEME.red),
        )
        for idx, (label, val, hex_col) in enumerate(items):
            x0 = 6.0 + idx * (col_w + 6.0)
            painter.setPen(QColor(THEME.text_muted))
            painter.drawText(QRectF(x0, 2, col_w - 6, 16), Qt.AlignmentFlag.AlignLeft, f"{label}  {int(round(val))}%")

            bar_rect = QRectF(x0, 22, col_w - 10, 4)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._track)
            painter.drawRoundedRect(bar_rect, 2.0, 2.0)

            fill_w = max(4.0, bar_rect.width() * (val / 100.0))
            painter.setBrush(QColor(hex_col))
            painter.drawRoundedRect(QRectF(x0, 22, fill_w, 4), 2.0, 2.0)


class BootSequenceOverlay(QFrame):
    """Smooth Vision-style spatial startup splash showing genuine diagnostic readiness; click to enter."""

    completed = Signal()

    def __init__(self, lines: List[str], reduce_motion: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._lines = lines
        self._line_idx = 0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(f"BootSequenceOverlay {{ background-color: {THEME.bg_void}; border: none; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(64, 48, 64, 48)
        layout.setSpacing(14)
        layout.addStretch(2)

        title = QLabel("J A R V I S")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            f"color: {THEME.text_primary}; font-family: {THEME.font_ui}; font-size: 34px; font-weight: 300; letter-spacing: 12px;"
        )
        layout.addWidget(title)

        sub = QLabel("Personal Spatial Intelligence")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet(f"color: {THEME.cyan_soft}; font-family: {THEME.font_ui}; font-size: 13px; font-weight: 500;")
        layout.addWidget(sub)

        self._terminal_lbl = QLabel("")
        self._terminal_lbl.setWordWrap(True)
        self._terminal_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._terminal_lbl.setStyleSheet(
            f"color: {THEME.text_muted}; font-family: {THEME.font_ui}; font-size: 12px; "
            "background-color: rgba(18, 24, 36, 0.72); border: 1px solid rgba(255, 255, 255, 0.07); "
            "border-radius: 14px; padding: 18px 24px;"
        )
        layout.addWidget(self._terminal_lbl)

        hint = QLabel("Click anywhere to enter workspace")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet(f"color: rgba(140, 159, 182, 0.65); font-family: {THEME.font_ui}; font-size: 11px;")
        layout.addWidget(hint)
        layout.addStretch(2)

        self._timer = QTimer(self)
        if reduce_motion:
            self._terminal_lbl.setText("\n".join(self._lines))
            self._timer.singleShot(450, self.finish)
        else:
            self._timer.setInterval(230)
            self._timer.timeout.connect(self._advance)
            self._timer.start()

    def _advance(self) -> None:
        if self._line_idx < len(self._lines):
            self._line_idx += 1
            self._terminal_lbl.setText("\n".join(self._lines[: self._line_idx]))
            return
        self._timer.stop()
        QTimer.singleShot(250, self.finish)

    def finish(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
        self.hide()
        self.completed.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.finish()
        super().mousePressEvent(event)
