"""Animated HUD conversation feed with typewriter assistant reveal, user slide-in, and typed command bar."""

from __future__ import annotations

import datetime
from typing import Optional

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from interface.theme import THEME, PerformanceProfile, get_performance_profile, hud_button_qss


class _MessageCard(QFrame):
    """Single user or JARVIS message card with optional slide-in / typewriter reveal."""

    def __init__(
        self,
        role: str,
        text: str,
        animate_typewriter: bool = False,
        animate_slide_in: bool = False,
        on_reveal_tick=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._full_text = text
        self._reveal_pos = 0
        self._on_reveal_tick = on_reveal_tick
        is_user = role.lower() == "user"
        border = THEME.electric_blue if is_user else THEME.cyan
        bg = THEME.bg_panel_elevated if is_user else THEME.bg_panel
        sender_label = "USER // COMMAND" if is_user else "JARVIS // RESPONSE"
        sender_color = THEME.electric_blue if is_user else THEME.cyan
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")

        self.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 1px solid {border}; border-radius: 8px; padding: 6px; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        header = QLabel(f"{sender_label}   •   {timestamp}")
        header.setStyleSheet(f"color: {sender_color}; font-family: Consolas; font-size: 10px; font-weight: bold; border: none;")
        layout.addWidget(header)

        self._body = QLabel("" if animate_typewriter else text)
        self._body.setWordWrap(True)
        self._body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._body.setStyleSheet(f"color: {THEME.text_primary}; font-family: 'Segoe UI'; font-size: 13px; border: none;")
        layout.addWidget(self._body)

        self._type_timer: Optional[QTimer] = None
        if animate_typewriter and not is_user and len(text) > 0:
            self._type_timer = QTimer(self)
            self._type_timer.setInterval(20)
            self._type_timer.timeout.connect(self._step_typewriter)
            self._type_timer.start()

        self._anim: Optional[QPropertyAnimation] = None
        if animate_slide_in and is_user:
            eff = QGraphicsOpacityEffect(self)
            self.setGraphicsEffect(eff)
            anim = QPropertyAnimation(eff, b"opacity", self)
            anim.setDuration(220)
            anim.setStartValue(0.15)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.start()
            self._anim = anim

    def _step_typewriter(self) -> None:
        chunk = max(2, min(8, len(self._full_text) // 35 + 1))
        self._reveal_pos = min(len(self._full_text), self._reveal_pos + chunk)
        self._body.setText(self._full_text[: self._reveal_pos])
        if self._on_reveal_tick:
            self._on_reveal_tick()
        if self._reveal_pos >= len(self._full_text) and self._type_timer is not None:
            self._type_timer.stop()

    def finish_immediately(self) -> None:
        if self._type_timer is not None and self._type_timer.isActive():
            self._type_timer.stop()
        self._body.setText(self._full_text)


class ConversationView(QWidget):
    """Scrollable sci-fi conversation stream and always-available typed command bar."""

    commandSubmitted = Signal(str)
    voiceTriggered = Signal()
    stopSpeechTriggered = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._profile: PerformanceProfile = get_performance_profile("Balanced", reduce_motion=False)
        self._cards: list[_MessageCard] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet(
            f"QScrollArea {{ background-color: {THEME.bg_void}; border: 1px solid {THEME.border_subtle}; border-radius: 8px; }}"
        )

        self._container = QWidget()
        self._container.setStyleSheet("background: transparent;")
        self._stream_layout = QVBoxLayout(self._container)
        self._stream_layout.setContentsMargins(12, 12, 12, 12)
        self._stream_layout.setSpacing(10)
        self._stream_layout.addStretch(1)
        self._scroll.setWidget(self._container)
        root.addWidget(self._scroll, 1)

        input_bar = QHBoxLayout()
        input_bar.setSpacing(8)

        self._input = QLineEdit()
        self._input.setPlaceholderText("Type a command or question (works even without a microphone)...")
        self._input.returnPressed.connect(self._on_submit)
        self._input.setStyleSheet(
            f"QLineEdit {{ background-color: {THEME.bg_input}; color: {THEME.text_primary}; "
            f"border: 1px solid {THEME.border_subtle}; border-radius: 6px; padding: 10px 12px; "
            f"font-family: 'Segoe UI'; font-size: 13px; }} "
            f"QLineEdit:focus {{ border: 1px solid {THEME.cyan}; }}"
        )
        input_bar.addWidget(self._input, 1)

        self._mic_btn = QPushButton("Push to Talk")
        self._mic_btn.setToolTip("Capture voice command")
        self._mic_btn.clicked.connect(self.voiceTriggered.emit)
        self._mic_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.green))
        input_bar.addWidget(self._mic_btn)

        self._stop_btn = QPushButton("Mute TTS")
        self._stop_btn.setToolTip("Interrupt current speech")
        self._stop_btn.clicked.connect(self.stopSpeechTriggered.emit)
        self._stop_btn.setStyleSheet(hud_button_qss(THEME.bg_danger, THEME.red))
        input_bar.addWidget(self._stop_btn)

        self._send_btn = QPushButton("Execute")
        self._send_btn.clicked.connect(self._on_submit)
        self._send_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.cyan))
        input_bar.addWidget(self._send_btn)

        root.addLayout(input_bar)

    def set_performance_profile(self, profile: PerformanceProfile) -> None:
        self._profile = profile
        if not profile.enable_typewriter:
            self.finish_all_animations()

    def finish_all_animations(self) -> None:
        for card in self._cards[-5:]:
            card.finish_immediately()

    def focus_input(self) -> None:
        self._input.setFocus()

    def add_message(self, role: str, text: str, animate: bool = True) -> None:
        """Append a styled chat card and scroll to the bottom."""
        if not text.strip():
            return
        card = _MessageCard(
            role=role,
            text=text,
            animate_typewriter=animate and self._profile.enable_typewriter,
            animate_slide_in=animate and self._profile.enable_slide_in,
            on_reveal_tick=self._scroll_to_bottom,
            parent=self._container,
        )
        self._cards.append(card)
        insert_idx = max(0, self._stream_layout.count() - 1)
        self._stream_layout.insertWidget(insert_idx, card)
        QTimer.singleShot(40, self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> None:
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_submit(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()
        self.commandSubmitted.emit(text)
