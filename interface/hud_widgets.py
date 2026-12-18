"""Sci-fi HUD container panel (corner brackets + optional scanlines) and skippable boot sequence."""

from __future__ import annotations

from typing import List

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from interface.theme import THEME


class HudPanel(QFrame):
    """Dark translucent HUD frame with neon corner brackets and optional subtle scanlines."""

    def __init__(self, accent_hex: str = THEME.cyan, show_scanlines: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._show_scanlines = show_scanlines
        self._accent = QColor(accent_hex)
        self._bracket_pen = QPen(self._accent, 2.0)
        scan_color = QColor(self._accent)
        scan_color.setAlpha(10)
        self._scan_pen = QPen(scan_color, 1.0)
        self.setStyleSheet(
            f"HudPanel {{ background-color: {THEME.bg_panel}; border: 1px solid {THEME.border_subtle}; border-radius: 8px; }}"
        )

    def set_scanlines_enabled(self, enabled: bool) -> None:
        self._show_scanlines = enabled
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        w, h = self.width(), self.height()

        if self._show_scanlines:
            painter.setPen(self._scan_pen)
            for y in range(4, h - 4, 6):
                painter.drawLine(4, y, w - 4, y)

        # Corner brackets (top-left, top-right, bottom-left, bottom-right)
        painter.setPen(self._bracket_pen)
        b = 12
        painter.drawLine(2, 2, 2 + b, 2)
        painter.drawLine(2, 2, 2, 2 + b)

        painter.drawLine(w - 3, 2, w - 3 - b, 2)
        painter.drawLine(w - 3, 2, w - 3, 2 + b)

        painter.drawLine(2, h - 3, 2 + b, h - 3)
        painter.drawLine(2, h - 3, 2, h - 3 - b)

        painter.drawLine(w - 3, h - 3, w - 3 - b, h - 3)
        painter.drawLine(w - 3, h - 3, w - 3, h - 3 - b)


class BootSequenceOverlay(QFrame):
    """2.2-second terminal boot sequence displaying real startup diagnostics; skippable on click."""

    completed = Signal()

    def __init__(self, lines: List[str], reduce_motion: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._lines = lines
        self._line_idx = 0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            f"BootSequenceOverlay {{ background-color: {THEME.bg_void}; border: 1px solid {THEME.cyan}; border-radius: 10px; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.setSpacing(10)
        layout.addStretch(1)

        title = QLabel("J.A.R.V.I.S. // SYSTEM INITIALIZATION")
        title.setStyleSheet(f"color: {THEME.cyan}; font-family: Consolas; font-size: 16px; font-weight: bold;")
        layout.addWidget(title)

        self._terminal_lbl = QLabel("")
        self._terminal_lbl.setWordWrap(True)
        self._terminal_lbl.setStyleSheet(f"color: {THEME.text_primary}; font-family: Consolas; font-size: 12px;")
        layout.addWidget(self._terminal_lbl)

        hint = QLabel("Click anywhere to skip boot sequence...")
        hint.setStyleSheet(f"color: {THEME.text_muted}; font-family: Consolas; font-size: 10px;")
        layout.addWidget(hint)
        layout.addStretch(1)

        self._timer = QTimer(self)
        if reduce_motion:
            self._terminal_lbl.setText("\n".join(self._lines))
            self._timer.singleShot(600, self.finish)
        else:
            self._timer.setInterval(300)
            self._timer.timeout.connect(self._advance)
            self._timer.start()

    def _advance(self) -> None:
        if self._line_idx < len(self._lines):
            self._line_idx += 1
            self._terminal_lbl.setText("\n".join(self._lines[: self._line_idx]))
            return
        self._timer.stop()
        QTimer.singleShot(350, self.finish)

    def finish(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
        self.hide()
        self.completed.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.finish()
        super().mousePressEvent(event)
