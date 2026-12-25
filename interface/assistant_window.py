"""Minimal futuristic background-first floating JARVIS assistant window with camera/gesture UX."""

from __future__ import annotations

import threading
from typing import Optional

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from core.assistant import JarvisAssistant
from core.auth import AuthRequest
from core.nexus_events import AutomationTaskRecord
from core.permissions import PermissionLevel, PermissionRequest
from interface.hud_widgets import AudioWaveformWidget
from interface.orb import JarvisOrbWidget
from interface.settings import SettingsDialog
from interface.theme import (
    THEME,
    detect_windows_reduce_motion,
    get_performance_profile,
    hud_button_qss,
    hud_chip_qss,
    hud_dialog_qss,
    hud_scrollbar_qss,
    map_assistant_to_orb_state,
    spatial_input_qss,
)
from vision.gesture_controller import GestureControllerStatus


class _AssistantBridge(QObject):
    """Thread-safe Qt signal bridge between background voice, vision, and automation workers."""

    stateChanged = Signal(str)
    messageAdded = Signal(str, str)
    statusNoteChanged = Signal(str)
    rmsUpdated = Signal(float)
    confirmRequested = Signal(object, object)
    authRequested = Signal(object, object)
    telemetryDirty = Signal()
    taskUpdated = Signal(object)
    visibilityRequested = Signal(bool)
    sysAudioUpdated = Signal(object)
    gestureUpdated = Signal(object)
    cursorUpdated = Signal(int, int, bool)
    gestureConfirmDecision = Signal(bool)
    uiModeRequested = Signal(str)
    sysTelemetryReady = Signal(dict)


def _create_tray_icon() -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor(THEME.bg_void))
    p.setPen(QPen(QColor(THEME.cyan_soft), 2.5))
    p.drawEllipse(6, 6, 52, 52)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(THEME.cyan))
    p.drawEllipse(21, 21, 22, 22)
    p.end()
    return QIcon(pixmap)


class _GestureCursorOverlay(QWidget):
    """Click-through glowing visual reticle indicating active virtual mouse camera pointer."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedSize(34, 34)

    def move_to(self, px: int, py: int, active: bool) -> None:
        if not active:
            if self.isVisible():
                self.hide()
            return
        self.move(px - self.width() // 2, py - self.height() // 2)
        if not self.isVisible():
            self.show()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = QRectF(3.0, 3.0, 28.0, 28.0)
        glow = QRadialGradient(c.center(), 14.0)
        glow.setColorAt(0.0, QColor(0, 229, 255, 190))
        glow.setColorAt(0.6, QColor(57, 255, 136, 70))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(c)
        p.setPen(QPen(QColor(THEME.cyan), 1.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(9, 9, 16, 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(15, 15, 4, 4)


class _LiveActivityCard(QWidget):
    """Minimal translucent section displaying live backend automation execution progress."""

    pauseToggled = Signal(bool)
    cancelClicked = Signal()
    dismissClicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._is_paused = False
        self._is_running = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self._heading = QLabel("CURRENT TASK")
        self._heading.setStyleSheet(
            f"color: {THEME.cyan_soft}; font-family: {THEME.font_ui}; font-size: 10px; font-weight: 700; letter-spacing: 0.9px;"
        )
        hdr.addWidget(self._heading)

        self._status_pill = QLabel("Running")
        self._status_pill.setStyleSheet(hud_chip_qss(THEME.cyan_soft, THEME.cyan_soft))
        hdr.addWidget(self._status_pill)
        hdr.addStretch(1)

        self._pause_btn = QPushButton("Pause")
        self._pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pause_btn.setStyleSheet(hud_button_qss(THEME.bg_panel_elevated, THEME.amber))
        self._pause_btn.clicked.connect(lambda: self.pauseToggled.emit(not self._is_paused))
        hdr.addWidget(self._pause_btn)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.setStyleSheet(hud_button_qss(THEME.bg_danger, THEME.red))
        self._cancel_btn.clicked.connect(self.cancelClicked.emit)
        hdr.addWidget(self._cancel_btn)

        self._dismiss_btn = QPushButton("×")
        self._dismiss_btn.setFixedWidth(24)
        self._dismiss_btn.setToolTip("Dismiss completed task")
        self._dismiss_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._dismiss_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {THEME.text_muted}; border: none; font-size: 14px; font-weight: bold; }}"
            "QPushButton:hover { color: #FFFFFF; }"
        )
        self._dismiss_btn.clicked.connect(self.dismissClicked.emit)
        hdr.addWidget(self._dismiss_btn)
        root.addLayout(hdr)

        self._cmd_lbl = QLabel("")
        self._cmd_lbl.setWordWrap(True)
        self._cmd_lbl.setStyleSheet(f"color: {THEME.text_primary}; font-family: {THEME.font_ui}; font-size: 12px; font-weight: 600;")
        root.addWidget(self._cmd_lbl)

        self._op_lbl = QLabel("")
        self._op_lbl.setWordWrap(True)
        self._op_lbl.setStyleSheet(f"color: {THEME.text_muted}; font-family: {THEME.font_ui}; font-size: 11px;")
        root.addWidget(self._op_lbl)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setFixedHeight(4)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(
            "QProgressBar { background: rgba(255, 255, 255, 0.08); border: none; border-radius: 2px; }"
            f"QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {THEME.electric_blue}, stop:1 {THEME.cyan}); border-radius: 2px; }}"
        )
        root.addWidget(self._progress)

        self._prog_anim = QPropertyAnimation(self._progress, b"value", self)
        self._prog_anim.setDuration(180)
        self._prog_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._activity = QPlainTextEdit()
        self._activity.setReadOnly(True)
        self._activity.setMaximumHeight(74)
        self._activity.setStyleSheet(
            f"QPlainTextEdit {{ background: rgba(6, 9, 15, 0.55); color: {THEME.text_muted}; "
            f"border: 1px solid rgba(255, 255, 255, 0.05); border-radius: 8px; padding: 5px; "
            f"font-family: {THEME.font_ui}; font-size: 11px; }}" + hud_scrollbar_qss()
        )
        root.addWidget(self._activity)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(255, 255, 255, 16), 1.0))
        p.setBrush(QColor(15, 21, 32, 200))
        p.drawRoundedRect(r, 12.0, 12.0)

    def render_task(self, rec: AutomationTaskRecord) -> None:
        self._is_paused = rec.paused or rec.status == "PAUSED"
        self._is_running = rec.status in {"RUNNING", "PAUSED"}

        if rec.status == "PAUSED":
            self._heading.setText("TASK PAUSED")
            self._status_pill.setText(f"Paused · {rec.progress_pct}%")
            self._status_pill.setStyleSheet(hud_chip_qss(THEME.amber, THEME.amber))
            self._pause_btn.setText("Resume")
        elif rec.status == "RUNNING":
            self._heading.setText("EXECUTING AUTOMATION")
            self._status_pill.setText(f"{rec.progress_pct}%")
            self._status_pill.setStyleSheet(hud_chip_qss(THEME.cyan_soft, THEME.cyan_soft))
            self._pause_btn.setText("Pause")
        elif rec.status == "COMPLETED":
            self._heading.setText("TASK COMPLETE")
            self._status_pill.setText("Done")
            self._status_pill.setStyleSheet(hud_chip_qss(THEME.green, THEME.green))
        elif rec.status == "CANCELLED":
            self._heading.setText("TASK STOPPED")
            self._status_pill.setText("Cancelled")
            self._status_pill.setStyleSheet(hud_chip_qss(THEME.amber, THEME.amber))
        else:
            self._heading.setText("TASK ATTENTION")
            self._status_pill.setText("Failed")
            self._status_pill.setStyleSheet(hud_chip_qss(THEME.red, THEME.red))

        self._cmd_lbl.setText(rec.command_text or rec.title)
        self._op_lbl.setText(f"{rec.stage} — {rec.current_operation}")

        self._pause_btn.setVisible(self._is_running)
        self._cancel_btn.setVisible(self._is_running)
        self._dismiss_btn.setVisible(not self._is_running)

        target = max(0, min(100, int(rec.progress_pct)))
        if self._prog_anim.state() == QPropertyAnimation.State.Running:
            self._prog_anim.stop()
        self._prog_anim.setStartValue(self._progress.value())
        self._prog_anim.setEndValue(target)
        self._prog_anim.start()

        lines: list[str] = []
        for sub in rec.completed_subtasks:
            lines.append(f"✓ {sub}")
        for sub in rec.pending_subtasks[:3]:
            lines.append(f"○ {sub}")
        for err in rec.errors:
            lines.append(f"! {err}")
        if not lines:
            lines = list(rec.logs[-4:])
        self._activity.setPlainText("\n".join(lines))


class JarvisFloatingWindow(QWidget):
    """Minimal obsidian-glass floating JARVIS assistant window with orb hero, tray, and vision UX."""

    def __init__(self, assistant: JarvisAssistant, start_minimized: bool = False) -> None:
        super().__init__()
        self._assistant = assistant
        self._force_quit = False
        self._raw_assistant_state = "IDLE"
        self._camera_active = False
        self._gesture_active = False
        self._immersive_mode = bool(getattr(self._assistant.settings, "immersive_mode", False))
        self._drag_offset: Optional[QPoint] = None
        self._bridge = _AssistantBridge(self)
        self._cursor_overlay = _GestureCursorOverlay()
        self._active_confirm_box: Optional[QMessageBox] = None

        self.setWindowTitle("JARVIS")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(400, 520)
        self.resize(470, 660)

        rm = (
            self._assistant.settings.reduce_motion
            if self._assistant.settings.reduce_motion is not None
            else detect_windows_reduce_motion()
        )
        self._profile = get_performance_profile(self._assistant.settings.performance_mode, reduce_motion=rm)

        self._build_ui()
        self._connect_signals()
        self._setup_tray()

        self._wave_timer = QTimer(self)
        self._wave_timer.setInterval(max(30, self._profile.interval_ms))
        self._wave_timer.timeout.connect(self._tick_wave)
        self._wave_timer.start()

        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(2000)
        self._telemetry_timer.timeout.connect(self._poll_system_telemetry)
        self._telemetry_timer.start()

        self._refresh_header_indicators()
        self._poll_system_telemetry()
        self._assistant.start_background_voice()
        self._sync_orb_state()

        if start_minimized:
            QTimer.singleShot(50, lambda: self._apply_window_visibility(False))
        else:
            if self._immersive_mode:
                QTimer.singleShot(40, lambda: self._apply_ui_mode("immersive"))
            if not self._assistant.auth.is_pin_configured():
                QTimer.singleShot(200, self._prompt_first_run_pin)
            else:
                QTimer.singleShot(220, self._prompt_startup_unlock)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 16)
        outer.setSpacing(12)

        # ── 1. TOP MINIMAL BAR (Brand + Camera Live Indicator + Status + Window Controls) ──
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        brand = QLabel("JARVIS")
        brand.setStyleSheet(
            f"color: {THEME.text_primary}; font-family: {THEME.font_ui}; font-size: 14px; font-weight: 700; letter-spacing: 2.2px;"
        )
        brand_col.addWidget(brand)
        self._state_subtitle = QLabel("Standby")
        self._state_subtitle.setStyleSheet(
            f"color: {THEME.cyan_soft}; font-family: {THEME.font_ui}; font-size: 11px;"
        )
        brand_col.addWidget(self._state_subtitle)
        top_bar.addLayout(brand_col)
        top_bar.addStretch(1)

        # Unmistakable Camera Active Indicator
        self._camera_live_pill = QPushButton("● CAMERA LIVE")
        self._camera_live_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._camera_live_pill.setToolTip("Local camera active for gesture vision — click to stop")
        self._camera_live_pill.setStyleSheet(self._mini_pill_qss("#F43F5E", bg="rgba(120, 14, 42, 200)"))
        self._camera_live_pill.clicked.connect(self._stop_camera_immediately)
        self._camera_live_pill.hide()
        top_bar.addWidget(self._camera_live_pill)

        # Compact System Audio pill (visible when capturing)
        self._sys_audio_pill = QLabel("Audio In")
        self._sys_audio_pill.setStyleSheet(hud_chip_qss("#38BDF8", "#38BDF8"))
        self._sys_audio_pill.hide()
        top_bar.addWidget(self._sys_audio_pill)

        # Compact Mic pill
        self._mic_pill = QLabel("Mic")
        self._mic_pill.setStyleSheet(hud_chip_qss(THEME.green, THEME.green))
        top_bar.addWidget(self._mic_pill)

        # Session Lock/Unlock pill
        self._lock_pill = QPushButton("Session")
        self._lock_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lock_pill.setStyleSheet(hud_chip_qss(THEME.green, THEME.green))
        self._lock_pill.clicked.connect(self._toggle_session_lock)
        top_bar.addWidget(self._lock_pill)

        # Normal Floating <-> Immersive Holographic Mode toggle (also F11 & voice)
        self._mode_btn = QPushButton("Immersive")
        self._mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mode_btn.setToolTip("Switch between Normal Floating Mode and Immersive Holographic Fullscreen (F11)")
        self._mode_btn.setStyleSheet(self._mini_pill_qss(THEME.cyan_soft))
        self._mode_btn.clicked.connect(lambda: self._apply_ui_mode("toggle"))
        top_bar.addWidget(self._mode_btn)

        min_btn = QPushButton("—")
        min_btn.setFixedSize(28, 28)
        min_btn.setToolTip("Minimize to System Tray")
        min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        min_btn.setStyleSheet(self._win_ctrl_qss())
        min_btn.clicked.connect(lambda: self._apply_window_visibility(False))
        top_bar.addWidget(min_btn)

        exit_btn = QPushButton("×")
        exit_btn.setFixedSize(28, 28)
        exit_btn.setToolTip("Exit JARVIS")
        exit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        exit_btn.setStyleSheet(self._win_ctrl_qss(hover_bg="rgba(255, 61, 61, 90)"))
        exit_btn.clicked.connect(self._quit_application)
        top_bar.addWidget(exit_btn)

        outer.addLayout(top_bar)

        # ── 2. CENTRAL HERO: ANIMATED JARVIS ORB + FLUID WAVE + GESTURE FEEDBACK ──
        hero_col = QVBoxLayout()
        hero_col.setSpacing(6)

        self.orb = JarvisOrbWidget(
            self._profile,
            use_opengl=bool(getattr(self._assistant.settings, "use_gpu_opengl", True)),
        )
        self.orb.set_graphics_quality(str(getattr(self._assistant.settings, "graphics_quality", "High") or "High"))
        self.orb.set_immersive_mode(self._immersive_mode)
        self.orb.setMinimumSize(250, 250)
        hero_col.addWidget(self.orb, 1)

        self._wave = AudioWaveformWidget()
        self._wave.setFixedHeight(38)
        self._wave.set_reduce_motion(self._profile.reduce_motion)
        hero_col.addWidget(self._wave)

        # Sleek inline Gesture Vision telemetry bar (only shown while camera is active)
        self._gesture_bar = QWidget()
        g_row = QHBoxLayout(self._gesture_bar)
        g_row.setContentsMargins(10, 4, 10, 4)
        g_row.setSpacing(8)
        self._gesture_status_lbl = QLabel("Vision ready")
        self._gesture_status_lbl.setStyleSheet(
            f"color: #E2E8F0; font-family: {THEME.font_ui}; font-size: 11px; font-weight: 500;"
        )
        g_row.addWidget(self._gesture_status_lbl, 1)

        self._disable_mouse_btn = QPushButton("Disable Mouse")
        self._disable_mouse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._disable_mouse_btn.setStyleSheet(self._mini_pill_qss(THEME.amber, bg="rgba(68, 46, 8, 185)"))
        self._disable_mouse_btn.clicked.connect(self._disable_virtual_mouse_now)
        self._disable_mouse_btn.hide()
        g_row.addWidget(self._disable_mouse_btn)

        self._gesture_bar.setStyleSheet(
            "QWidget { background: rgba(18, 25, 42, 0.76); border: 1px solid rgba(168, 85, 247, 0.35); border-radius: 10px; }"
        )
        self._gesture_bar.hide()
        hero_col.addWidget(self._gesture_bar)

        outer.addLayout(hero_col, 3)

        # ── 3. COMPACT INFORMATION AREA (Command + Response + Live Task) ──
        info_card = QWidget()
        info_lay = QVBoxLayout(info_card)
        info_lay.setContentsMargins(14, 12, 14, 12)
        info_lay.setSpacing(6)
        info_card.setStyleSheet(
            "QWidget#InfoGlass { background: rgba(14, 20, 32, 0.76); border: 1px solid rgba(255, 255, 255, 0.07); border-radius: 14px; }"
        )
        info_card.setObjectName("InfoGlass")

        self._command_lbl = QLabel("Say \"Jarvis\" or type a command below.")
        self._command_lbl.setWordWrap(True)
        self._command_lbl.setStyleSheet(
            f"color: {THEME.text_muted}; font-family: {THEME.font_ui}; font-size: 11px;"
        )
        info_lay.addWidget(self._command_lbl)

        resp_scroll = QScrollArea()
        resp_scroll.setWidgetResizable(True)
        resp_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        resp_scroll.setMaximumHeight(92)
        resp_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }" + hud_scrollbar_qss())

        self._reply_lbl = QLabel("Standing by, sir.")
        self._reply_lbl.setWordWrap(True)
        self._reply_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._reply_lbl.setStyleSheet(
            f"color: {THEME.text_primary}; font-family: {THEME.font_ui}; font-size: 13px; font-weight: 500;"
        )
        resp_scroll.setWidget(self._reply_lbl)
        info_lay.addWidget(resp_scroll)

        self._activity_card = _LiveActivityCard()
        self._activity_card.hide()
        info_lay.addWidget(self._activity_card)

        outer.addWidget(info_card)

        # ── 4. MINIMAL INPUT & 5 ESSENTIAL CONTROLS ──
        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        self._cmd_input = QLineEdit()
        self._cmd_input.setPlaceholderText("Ask JARVIS anything or give a command…")
        self._cmd_input.setStyleSheet(spatial_input_qss())
        self._cmd_input.returnPressed.connect(self._submit_text_command)
        input_row.addWidget(self._cmd_input, 1)

        send_btn = QPushButton("Send")
        send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        send_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.cyan))
        send_btn.clicked.connect(self._submit_text_command)
        input_row.addWidget(send_btn)
        outer.addLayout(input_row)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)

        self._mic_btn = QPushButton("Mic")
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setToolTip("Push to Talk (Right-click to pause/resume mic)")
        self._mic_btn.setStyleSheet(self._ctrl_qss(THEME.cyan_soft))
        self._mic_btn.clicked.connect(self._on_mic_clicked)
        self._mic_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._mic_btn.customContextMenuRequested.connect(lambda _pos: self._toggle_mic_pause())
        ctrl_row.addWidget(self._mic_btn, 1)

        self._camera_btn = QPushButton("Camera")
        self._camera_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._camera_btn.setToolTip("Local Camera Hand Gestures & Virtual Mouse")
        self._camera_btn.setStyleSheet(self._ctrl_qss(THEME.electric_blue))
        self._camera_btn.clicked.connect(self._open_camera_menu)
        ctrl_row.addWidget(self._camera_btn, 1)

        self._sys_audio_btn = QPushButton("System Audio")
        self._sys_audio_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sys_audio_btn.setToolTip("Toggle Windows system audio listening (WASAPI)")
        self._sys_audio_btn.setStyleSheet(self._ctrl_qss(THEME.electric_blue))
        self._sys_audio_btn.clicked.connect(self._toggle_system_audio)
        ctrl_row.addWidget(self._sys_audio_btn, 1)

        self._settings_btn = QPushButton("Settings")
        self._settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._settings_btn.setStyleSheet(self._ctrl_qss(THEME.cyan_soft))
        self._settings_btn.clicked.connect(self._open_settings)
        ctrl_row.addWidget(self._settings_btn, 1)

        self._stop_btn = QPushButton("Stop")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.setToolTip("Emergency Stop — Halt Voice, Camera & Automation")
        self._stop_btn.setStyleSheet(self._ctrl_qss(THEME.red, bg="rgba(75, 18, 28, 200)"))
        self._stop_btn.clicked.connect(self._on_emergency_button)
        ctrl_row.addWidget(self._stop_btn, 1)

        size_grip = QSizeGrip(self)
        size_grip.setFixedSize(12, 12)
        ctrl_row.addWidget(size_grip, 0, Qt.AlignmentFlag.AlignBottom)

        outer.addLayout(ctrl_row)

        QShortcut(QKeySequence("Ctrl+K"), self, activated=lambda: self._cmd_input.setFocus())
        QShortcut(QKeySequence("Ctrl+Space"), self, activated=self._assistant.trigger_manual_listen)
        QShortcut(QKeySequence("F11"), self, activated=lambda: self._apply_ui_mode("toggle"))
        QShortcut(QKeySequence("Escape"), self, activated=self._on_escape_shortcut)

    def _win_ctrl_qss(self, hover_bg: str = "rgba(255, 255, 255, 36)") -> str:
        return (
            f"QPushButton {{ background: rgba(255, 255, 255, 16); color: {THEME.text_primary}; "
            "border: 1px solid rgba(255, 255, 255, 32); border-radius: 14px; font-size: 13px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {hover_bg}; border-color: rgba(255, 255, 255, 90); }}"
        )

    def _ctrl_qss(self, accent: str, bg: str = "rgba(18, 26, 40, 218)") -> str:
        return (
            f"QPushButton {{ background: {bg}; color: {THEME.text_primary}; "
            f"border: 1px solid rgba(255, 255, 255, 28); border-radius: 11px; padding: 7px 8px; "
            f"font-family: {THEME.font_ui}; font-size: 11px; font-weight: bold; }}"
            f"QPushButton:hover {{ border-color: {accent}; background: rgba(24, 36, 56, 245); }}"
        )

    def _mini_pill_qss(self, accent: str, bg: str = "rgba(15, 22, 34, 185)") -> str:
        return (
            f"QPushButton {{ background: {bg}; color: {accent}; "
            f"border: 1px solid {accent}; border-radius: 10px; padding: 3px 9px; "
            f"font-family: {THEME.font_ui}; font-size: 10px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: rgba(255, 255, 255, 30); }}"
        )

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)

        bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QColor(9, 13, 21, 246))
        bg.setColorAt(0.55, QColor(6, 9, 15, 248))
        bg.setColorAt(1.0, QColor(11, 17, 29, 246))
        p.setPen(QPen(QColor(255, 255, 255, 24), 1.1))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 22.0, 22.0)

        glow = QRadialGradient(rect.center().x(), rect.top() + rect.height() * 0.30, rect.width() * 0.62)
        if self._camera_active:
            glow.setColorAt(0.0, QColor(168, 85, 247, 28))
        else:
            glow.setColorAt(0.0, QColor(0, 229, 255, 20))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawRoundedRect(rect, 22.0, 22.0)

        top_col = QColor(168, 85, 247, 85) if self._camera_active else QColor(0, 229, 255, 65)
        p.setPen(QPen(top_col, 1.2))
        p.drawLine(int(rect.left()) + 28, int(rect.top()) + 1, int(rect.right()) - 28, int(rect.top()) + 1)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < self.height() * 0.72:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def _connect_signals(self) -> None:
        self._bridge.stateChanged.connect(self._on_state_changed)
        self._bridge.messageAdded.connect(self._on_message_added)
        self._bridge.statusNoteChanged.connect(self._on_status_note)
        self._bridge.rmsUpdated.connect(self._on_rms_updated)
        self._bridge.confirmRequested.connect(self._handle_confirm_dialog)
        self._bridge.authRequested.connect(self._handle_auth_dialog)
        self._bridge.telemetryDirty.connect(self._refresh_header_indicators)
        self._bridge.taskUpdated.connect(self._on_task_updated)
        self._bridge.visibilityRequested.connect(self._apply_window_visibility)
        self._bridge.sysAudioUpdated.connect(self._on_sys_audio_status)
        self._bridge.gestureUpdated.connect(self._on_gesture_status)
        self._bridge.cursorUpdated.connect(self._cursor_overlay.move_to)
        self._bridge.gestureConfirmDecision.connect(self._apply_gesture_confirm_decision)
        self._bridge.uiModeRequested.connect(self._apply_ui_mode)
        self._bridge.sysTelemetryReady.connect(self.orb.set_system_telemetry)

        self._assistant.event_bus.subscribe(lambda rec: self._bridge.taskUpdated.emit(rec))
        self._assistant.system_audio.add_status_listener(lambda st: self._bridge.sysAudioUpdated.emit(st))
        self._assistant.gesture.mouse._on_cursor_visual = (
            lambda px, py, active: self._bridge.cursorUpdated.emit(px, py, active)
        )

        self._activity_card.pauseToggled.connect(self._on_task_pause_toggled)
        self._activity_card.cancelClicked.connect(self._on_task_cancel_clicked)
        self._activity_card.dismissClicked.connect(self._activity_card.hide)

        self._assistant.bind_ui_callbacks(
            on_state=lambda s: self._bridge.stateChanged.emit(s),
            on_message=lambda r, t: self._bridge.messageAdded.emit(r, t),
            on_status_note=lambda n: self._bridge.statusNoteChanged.emit(n),
            on_confirmer=self._ask_user_confirmation_threadsafe,
            on_rms=lambda r: self._bridge.rmsUpdated.emit(r),
            on_auth_challenge=self._ask_auth_challenge_threadsafe,
            on_visibility_change=lambda show: self._bridge.visibilityRequested.emit(show),
            on_gesture_status=lambda st: self._bridge.gestureUpdated.emit(st),
            on_ui_mode_change=lambda m: self._bridge.uiModeRequested.emit(m),
        )

    def _tick_wave(self) -> None:
        if self.isVisible():
            self._wave.step()

    def _sync_orb_state(self) -> None:
        is_locked = self._assistant.auth.is_pin_configured() and not self._assistant.auth.is_session_unlocked()
        eff = map_assistant_to_orb_state(
            self._raw_assistant_state,
            is_locked=is_locked,
            emergency_stopped=self._assistant.security_monitor.is_emergency_stopped(),
            camera_active=self._camera_active,
            gesture_active=self._gesture_active,
        )
        self.orb.set_state(eff)
        self._wave.set_state(eff)

        sub_map = {
            "IDLE": "Standby",
            "LISTENING": "Listening…",
            "THINKING": "Thinking…",
            "EXECUTING": "Executing…",
            "SPEAKING": "Speaking…",
            "CAMERA_VISION": "Camera Vision",
            "GESTURE": "Gesture Active",
            "CONFIRM": "Confirmation Needed",
            "ERROR": "Attention Required",
            "LOCKED": "Session Locked",
            "EMERGENCY_STOP": "Emergency Stop",
        }
        self._state_subtitle.setText(sub_map.get(eff, eff.title()))

    def _on_state_changed(self, state: str) -> None:
        self._raw_assistant_state = state
        self._sync_orb_state()
        self._refresh_header_indicators()

    def _on_message_added(self, role: str, text: str) -> None:
        clean = " ".join(text.strip().split())
        if role == "user":
            self._command_lbl.setText(f"You: “{clean}”")
            self._reply_lbl.setText("Thinking…")
        else:
            shown = text.strip()
            if len(shown) > 650:
                shown = shown[:647] + "…"
            self._reply_lbl.setText(shown)

    def _on_status_note(self, note: str) -> None:
        if not self._assistant.event_bus.has_active_task():
            self._command_lbl.setText(note)

    def _on_rms_updated(self, rms: float) -> None:
        self.orb.set_rms(rms)
        self._wave.set_rms(rms)

    def _on_task_updated(self, rec: AutomationTaskRecord) -> None:
        self._activity_card.show()
        self._activity_card.render_task(rec)
        if rec.status in {"RUNNING", "PAUSED"}:
            self._command_lbl.setText(f"{rec.stage}: {rec.current_operation}")
            self.orb.set_task_progress(rec.progress_pct, rec.current_operation)
        else:
            self.orb.set_task_progress(None)

    def _poll_system_telemetry(self) -> None:
        if not self.isVisible() or self.isMinimized():
            return

        def worker() -> None:
            try:
                snap = self._assistant.system_monitor.collect(max_processes=3)
                payload = {
                    "cpu_percent": snap.cpu_percent,
                    "ram_percent": snap.ram_percent,
                    "disk_percent": snap.disk_percent,
                    "battery_percent": snap.battery_percent,
                    "net_up_kbps": snap.net_up_kbps,
                    "net_down_kbps": snap.net_down_kbps,
                }
                self._bridge.sysTelemetryReady.emit(payload)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True, name="jarvis-holo-telemetry").start()

    def _apply_ui_mode(self, mode: str) -> None:
        norm = (mode or "toggle").strip().lower()
        target_immersive = (not self._immersive_mode) if norm == "toggle" else (norm == "immersive")
        self._immersive_mode = target_immersive
        self.orb.set_immersive_mode(target_immersive)
        if target_immersive:
            self._mode_btn.setText("Floating")
            self.showFullScreen()
        else:
            self._mode_btn.setText("Immersive")
            self.showNormal()
            self.resize(470, 660)
        self._poll_system_telemetry()

    def _on_sys_audio_status(self, st) -> None:
        active = bool(getattr(st, "enabled", False))
        if active:
            cls_txt = getattr(st, "classification", "Audio")
            self._sys_audio_pill.setText(f"Audio: {cls_txt}")
            self._sys_audio_pill.show()
            self._sys_audio_btn.setText("Audio: ON")
            self._sys_audio_btn.setStyleSheet(self._ctrl_qss("#38BDF8", bg="rgba(12, 48, 72, 218)"))
        else:
            self._sys_audio_pill.hide()
            self._sys_audio_btn.setText("System Audio")
            self._sys_audio_btn.setStyleSheet(self._ctrl_qss(THEME.electric_blue))

    def _on_gesture_status(self, st: GestureControllerStatus) -> None:
        was_cam = self._camera_active
        self._camera_active = bool(st.camera_active)
        self._gesture_active = bool(st.camera_active and st.gesture_text and st.gesture_text != "No hand")

        if st.camera_active:
            self._camera_live_pill.show()
            self._camera_btn.setText("Camera: ON")
            self._camera_btn.setStyleSheet(self._ctrl_qss("#A855F7", bg="rgba(60, 22, 92, 220)"))
            self._gesture_bar.show()

            pose = st.gesture_text or "Scanning"
            conf = f"{int(round(st.confidence * 100))}%" if st.confidence > 0 else "—"
            armed = "Armed" if st.interaction_armed else "Raise hand 2s to arm"
            vm = "Mouse ON" if st.virtual_mouse_active else "Mouse OFF"
            parts = [f"{pose} ({conf})", st.profile.title(), armed, vm]
            if st.last_action:
                parts.append(st.last_action)
            self._gesture_status_lbl.setText(" · ".join(parts))
            self._disable_mouse_btn.setVisible(st.virtual_mouse_active)
        else:
            self._camera_live_pill.hide()
            self._camera_btn.setText("Camera")
            self._camera_btn.setStyleSheet(self._ctrl_qss(THEME.electric_blue))
            self._gesture_bar.hide()
            self._disable_mouse_btn.hide()
            self._cursor_overlay.move_to(0, 0, False)

        if was_cam != self._camera_active:
            self.update()
        self._sync_orb_state()

    def _on_task_pause_toggled(self, paused: bool) -> None:
        if paused:
            self._assistant.event_bus.request_pause()
        else:
            self._assistant.event_bus.request_resume()

    def _on_task_cancel_clicked(self) -> None:
        self._assistant.event_bus.request_cancel()

    def _on_escape_shortcut(self) -> None:
        if self._assistant.gesture.mouse.is_enabled():
            self._disable_virtual_mouse_now()
            return
        self._on_task_cancel_clicked()

    def _submit_text_command(self) -> None:
        text = self._cmd_input.text().strip()
        if not text:
            return
        self._cmd_input.clear()

        def worker() -> None:
            self._assistant.process_user_text(text, speak_reply=True, from_voice=False)
            self._bridge.telemetryDirty.emit()

        threading.Thread(target=worker, daemon=True, name="jarvis-text-cmd").start()

    def _on_mic_clicked(self) -> None:
        self._assistant.trigger_manual_listen()

    def _toggle_mic_pause(self) -> None:
        paused = not self._assistant.audio.is_paused()
        self._assistant.pause_listening(paused)
        self._refresh_header_indicators()

    def _toggle_system_audio(self) -> None:
        st = self._assistant.get_system_audio_status()
        cmd = "stop listening to system audio" if st.enabled else "listen to system audio"
        threading.Thread(
            target=lambda: self._assistant.process_user_text(cmd, speak_reply=False, from_voice=False),
            daemon=True,
            name="jarvis-sys-audio-toggle",
        ).start()

    def _open_camera_menu(self) -> None:
        st = self._assistant.gesture.get_status()
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background: {THEME.bg_panel}; color: {THEME.text_primary}; "
            f"border: 1px solid {THEME.border_subtle}; border-radius: 10px; padding: 6px; font-family: {THEME.font_ui}; }}"
            f"QMenu::item {{ padding: 6px 14px; border-radius: 6px; }}"
            f"QMenu::item:selected {{ background: rgba(0, 229, 255, 0.18); }}"
        )

        if st.camera_active:
            stop_act = menu.addAction("Stop Camera & Gestures")
            stop_act.triggered.connect(self._stop_camera_immediately)
        else:
            start_act = menu.addAction("Start Gesture Control (Default)")
            start_act.triggered.connect(lambda: self._start_camera_mode("default", False))

        vm_label = "Disable Virtual Mouse" if st.virtual_mouse_active else "Enable Virtual Mouse"
        vm_act = menu.addAction(vm_label)
        vm_act.triggered.connect(lambda: self._toggle_virtual_mouse(not st.virtual_mouse_active))

        pres_act = menu.addAction("Presentation Mode (Slides)")
        pres_act.triggered.connect(lambda: self._start_camera_mode("presentation", False))

        media_act = menu.addAction("Media Control Mode")
        media_act.triggered.connect(lambda: self._start_camera_mode("media", False))

        recal_act = menu.addAction("Recalibrate Pointer Sensitivity")
        recal_act.triggered.connect(self._recalibrate_virtual_mouse)

        menu.exec(self._camera_btn.mapToGlobal(QPoint(0, -menu.sizeHint().height())))

    def _start_camera_mode(self, profile: str, mouse_on: bool) -> None:
        def worker() -> None:
            ok, msg = self._assistant.gesture.start(
                enable_virtual_mouse=mouse_on,
                profile=profile,
                arm_immediately=True,
            )
            if not ok:
                self._bridge.messageAdded.emit("assistant", msg)
            else:
                self._bridge.statusNoteChanged.emit(msg)
            self._bridge.gestureUpdated.emit(self._assistant.gesture.get_status())

        threading.Thread(target=worker, daemon=True, name="jarvis-camera-start").start()

    def _stop_camera_immediately(self) -> None:
        _, msg = self._assistant.gesture.stop()
        self._bridge.statusNoteChanged.emit(msg)
        self._on_gesture_status(self._assistant.gesture.get_status())

    def _toggle_virtual_mouse(self, enable: bool) -> None:
        st = self._assistant.gesture.get_status()
        if enable and not st.camera_active:
            self._start_camera_mode(st.profile, True)
            return
        ok, msg = self._assistant.gesture.set_virtual_mouse_enabled(enable)
        self._bridge.statusNoteChanged.emit(msg if ok else msg)
        self._on_gesture_status(self._assistant.gesture.get_status())

    def _disable_virtual_mouse_now(self) -> None:
        self._assistant.gesture.set_virtual_mouse_enabled(False)
        self._cursor_overlay.move_to(0, 0, False)
        self._on_gesture_status(self._assistant.gesture.get_status())

    def _recalibrate_virtual_mouse(self) -> None:
        self._assistant.gesture.mouse.recalibrate(
            sensitivity=float(self._assistant.settings.mouse_sensitivity),
            smoothing=float(self._assistant.settings.mouse_smoothing),
        )
        self._bridge.statusNoteChanged.emit("Virtual mouse pointer recalibrated.")

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self._assistant, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            rm = (
                self._assistant.settings.reduce_motion
                if self._assistant.settings.reduce_motion is not None
                else detect_windows_reduce_motion()
            )
            self._profile = get_performance_profile(self._assistant.settings.performance_mode, reduce_motion=rm)
            self.orb.set_performance_profile(self._profile)
            self.orb.set_graphics_quality(str(getattr(self._assistant.settings, "graphics_quality", "High") or "High"))
            self.orb.set_use_opengl(bool(getattr(self._assistant.settings, "use_gpu_opengl", True)))
            self._wave.set_reduce_motion(self._profile.reduce_motion)
            self._wave_timer.setInterval(max(30, self._profile.interval_ms))
            self._refresh_header_indicators()
            self._on_gesture_status(self._assistant.gesture.get_status())

    def _prompt_first_run_pin(self) -> None:
        if self._assistant.auth.is_pin_configured():
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Create JARVIS Session PIN")
        dlg.setStyleSheet(hud_dialog_qss())
        lay = QVBoxLayout(dlg)

        note = QLabel(
            "Create a PIN (4+ characters) to unlock JARVIS once per session.\n"
            "Forgot later? Delete data\\auth_pin.json while JARVIS is closed."
        )
        note.setWordWrap(True)
        lay.addWidget(note)

        pin_edit = QLineEdit()
        pin_edit.setEchoMode(QLineEdit.EchoMode.Password)
        pin_edit.setPlaceholderText("New Application PIN")
        lay.addWidget(pin_edit)

        err_lbl = QLabel("")
        err_lbl.setStyleSheet(f"color: {THEME.red}; font-size: 11px;")
        lay.addWidget(err_lbl)

        btns = QHBoxLayout()
        skip_btn = QPushButton("Later")
        skip_btn.setStyleSheet(hud_button_qss(THEME.bg_panel_elevated, THEME.amber))
        skip_btn.clicked.connect(dlg.reject)
        create_btn = QPushButton("Create PIN")
        create_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.cyan_soft))

        def do_create() -> None:
            ok, msg = self._assistant.auth.configure_pin(pin_edit.text())
            if ok:
                dlg.accept()
            else:
                err_lbl.setText(msg)

        create_btn.clicked.connect(do_create)
        pin_edit.returnPressed.connect(do_create)
        btns.addWidget(skip_btn)
        btns.addWidget(create_btn)
        lay.addLayout(btns)
        dlg.exec()
        self._refresh_header_indicators()

    def _prompt_startup_unlock(self) -> None:
        if self._assistant.auth.is_pin_configured() and not self._assistant.auth.is_session_unlocked():
            self._assistant.authenticate_session_once("Unlock JARVIS for this desktop session")
            self._refresh_header_indicators()

    def _refresh_header_indicators(self) -> None:
        audio = self._assistant.get_audio_status()
        if audio.paused:
            self._mic_pill.setText("Mic Paused")
            self._mic_pill.setStyleSheet(hud_chip_qss(THEME.amber, THEME.amber))
            self._mic_btn.setText("Mic (Paused)")
        elif audio.input_available:
            self._mic_pill.setText("Mic Live")
            self._mic_pill.setStyleSheet(hud_chip_qss(THEME.green, THEME.green))
            self._mic_btn.setText("Mic")
        else:
            self._mic_pill.setText("Typed")
            self._mic_pill.setStyleSheet(hud_chip_qss(THEME.text_muted, THEME.text_muted))
            self._mic_btn.setText("Mic (N/A)")

        if not self._assistant.auth.is_pin_configured():
            self._lock_pill.setText("No PIN")
            self._lock_pill.setStyleSheet(self._mini_pill_qss(THEME.amber))
        elif self._assistant.auth.is_session_unlocked():
            self._lock_pill.setText("Unlocked")
            self._lock_pill.setStyleSheet(self._mini_pill_qss(THEME.green))
        else:
            self._lock_pill.setText("Locked")
            self._lock_pill.setStyleSheet(self._mini_pill_qss(THEME.red))

        if self._assistant.security_monitor.is_emergency_stopped():
            self._stop_btn.setText("Reset Stop")
            self._stop_btn.setStyleSheet(self._ctrl_qss(THEME.amber, bg=THEME.bg_warn))
        else:
            self._stop_btn.setText("Stop")
            self._stop_btn.setStyleSheet(self._ctrl_qss(THEME.red, bg="rgba(75, 18, 28, 200)"))

        self._on_sys_audio_status(self._assistant.get_system_audio_status())
        g_st = self._assistant.gesture.get_status()
        self._on_gesture_status(g_st)
        self.orb.set_status_flags(
            mic_live=(audio.input_available and not audio.paused),
            camera_live=bool(g_st.camera_active),
            gesture_label=g_st.gesture_text if g_st.camera_active else "",
            ai_status=("Gemini Ready" if self._assistant.config.has_api_key() else "Offline Mode"),
            auth_unlocked=(not self._assistant.auth.is_pin_configured() or self._assistant.auth.is_session_unlocked()),
            conn_online=self._assistant.config.has_api_key(),
        )

    def _on_emergency_button(self) -> None:
        if self._assistant.security_monitor.is_emergency_stopped():
            ok, msg = self._assistant.reset_emergency_stop()
            if not ok:
                QMessageBox.warning(self, "Emergency Stop", msg)
        else:
            self._assistant.emergency_stop("User triggered Emergency Stop.")
        self._refresh_header_indicators()

    def _toggle_session_lock(self) -> None:
        if not self._assistant.auth.is_pin_configured():
            self._prompt_first_run_pin()
        elif self._assistant.auth.is_session_unlocked():
            self._assistant.auth.lock_session()
        else:
            ok, msg = self._assistant.authenticate_session_once("Unlock JARVIS session")
            if not ok:
                QMessageBox.warning(self, "Authentication", msg)
        self._refresh_header_indicators()

    def _ask_auth_challenge_threadsafe(self, request: AuthRequest) -> str | None:
        if threading.current_thread() is threading.main_thread():
            return self._show_pin_dialog(request)
        holder: dict = {"token": None, "event": threading.Event()}
        self._bridge.authRequested.emit(request, holder)
        holder["event"].wait(timeout=60.0)
        self._bridge.telemetryDirty.emit()
        return holder["token"]

    def _handle_auth_dialog(self, request: AuthRequest, holder: dict) -> None:
        try:
            self.orb.set_state("CONFIRM")
            holder["token"] = self._show_pin_dialog(request)
        finally:
            self._refresh_header_indicators()
            holder["event"].set()

    def _show_pin_dialog(self, request: AuthRequest) -> str | None:
        dlg = QDialog(self)
        dlg.setWindowTitle("JARVIS Session Authentication")
        dlg.setStyleSheet(hud_dialog_qss())
        layout = QVBoxLayout(dlg)

        info = QLabel(request.reason)
        info.setWordWrap(True)
        layout.addWidget(info)

        rem_sec = self._assistant.auth.lockout_remaining_seconds()
        status_txt = (
            f"Locked out for {int(rem_sec) + 1}s due to failed attempts."
            if rem_sec > 0
            else f"Attempts remaining: {self._assistant.auth.remaining_attempts()}"
        )
        status_lbl = QLabel(status_txt)
        status_lbl.setStyleSheet(f"color: {THEME.amber}; font-size: 11px;")
        layout.addWidget(status_lbl)

        pin_edit = QLineEdit()
        pin_edit.setEchoMode(QLineEdit.EchoMode.Password)
        pin_edit.setPlaceholderText("Enter Application PIN")
        layout.addWidget(pin_edit)

        result = {"val": None}
        btns = QHBoxLayout()
        if request.allow_windows_hello:
            hello_btn = QPushButton("Windows Hello")
            hello_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.electric_blue))
            hello_btn.clicked.connect(lambda: (result.__setitem__("val", "__WINDOWS_HELLO__"), dlg.accept()))
            btns.addWidget(hello_btn)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setStyleSheet(hud_button_qss(THEME.bg_panel_elevated, THEME.amber))
        cancel_btn.clicked.connect(dlg.reject)
        ok_btn = QPushButton("Unlock")
        ok_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.cyan_soft))
        ok_btn.clicked.connect(lambda: (result.__setitem__("val", pin_edit.text()), dlg.accept()))
        pin_edit.returnPressed.connect(ok_btn.click)
        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)
        layout.addLayout(btns)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            return result["val"]
        return None

    def _ask_user_confirmation_threadsafe(self, request: PermissionRequest) -> bool:
        if threading.current_thread() is threading.main_thread():
            return self._show_confirm_box(request)
        holder = {"approved": False, "event": threading.Event()}
        self._bridge.confirmRequested.emit(request, holder)
        holder["event"].wait(timeout=60.0)
        return bool(holder["approved"])

    def _handle_confirm_dialog(self, request: PermissionRequest, holder: dict) -> None:
        # Eligible non-dangerous confirmations may accept THUMB_UP/THUMB_DOWN gestures; dangerous ops NEVER do.
        eligible_for_gesture = request.level not in {PermissionLevel.DANGEROUS, PermissionLevel.PROTECTED}
        if eligible_for_gesture:
            self._assistant.gesture.set_pending_confirm_handler(
                lambda approved: self._bridge.gestureConfirmDecision.emit(bool(approved))
            )
        try:
            self.orb.set_state("CONFIRM")
            holder["approved"] = self._show_confirm_box(request, allow_gesture=eligible_for_gesture)
        finally:
            self._assistant.gesture.set_pending_confirm_handler(None)
            self._refresh_header_indicators()
            self._sync_orb_state()
            holder["event"].set()

    def _apply_gesture_confirm_decision(self, approved: bool) -> None:
        box = self._active_confirm_box
        if box is not None and box.isVisible():
            btn = box.button(QMessageBox.StandardButton.Yes if approved else QMessageBox.StandardButton.No)
            if btn is not None:
                btn.click()

    def _show_confirm_box(self, request: PermissionRequest, allow_gesture: bool = False) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Confirm Action")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setStyleSheet(hud_dialog_qss())
        box.setText(f"Confirm operation: {request.summary}")
        hint = "\n\n(Thumb Up = Yes, Thumb Down = No)" if allow_gesture and self._camera_active else ""
        box.setInformativeText(f"Reason: {request.risk_reason}\nDetails: {request.args_preview}{hint}")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        self._active_confirm_box = box
        try:
            return box.exec() == QMessageBox.StandardButton.Yes
        finally:
            self._active_confirm_box = None

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return
        self._tray = QSystemTrayIcon(_create_tray_icon(), self)
        self._tray.setToolTip("JARVIS AI Assistant (Background Voice Active)")
        menu = QMenu()

        show_act = QAction("Show JARVIS", self)
        show_act.triggered.connect(lambda: self._apply_window_visibility(True))
        mode_act = QAction("Toggle Immersive Holographic Mode", self)
        mode_act.triggered.connect(lambda: (self._apply_window_visibility(True), self._apply_ui_mode("toggle")))
        ptt_act = QAction("Push to Talk", self)
        ptt_act.triggered.connect(self._assistant.trigger_manual_listen)
        cam_act = QAction("Stop Camera & Gestures", self)
        cam_act.triggered.connect(self._stop_camera_immediately)
        pause_act = QAction("Pause / Resume Mic", self)
        pause_act.triggered.connect(self._toggle_mic_pause)
        lock_act = QAction("Lock / Unlock Session", self)
        lock_act.triggered.connect(self._toggle_session_lock)
        estop_act = QAction("Emergency Stop", self)
        estop_act.triggered.connect(self._on_emergency_button)
        settings_act = QAction("Settings", self)
        settings_act.triggered.connect(self._open_settings)
        quit_act = QAction("Exit JARVIS", self)
        quit_act.triggered.connect(self._quit_application)

        for act in (show_act, mode_act, ptt_act, cam_act, pause_act, lock_act, estop_act, settings_act):
            menu.addAction(act)
        menu.addSeparator()
        menu.addAction(quit_act)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(
            lambda reason: self._apply_window_visibility(True)
            if reason in {QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.Trigger}
            else None
        )
        self._tray.show()

    def _apply_window_visibility(self, show: bool) -> None:
        """Minimize to tray or restore smoothly while keeping session unlocked & services active."""
        if show:
            self.orb.set_animations_active(True)
            if not self._telemetry_timer.isActive():
                self._telemetry_timer.start()
            if self._immersive_mode:
                self.showFullScreen()
            else:
                self.showNormal()
            self.raise_()
            self.activateWindow()
            self._cmd_input.setFocus()
            self._refresh_header_indicators()
        else:
            self.orb.set_animations_active(False)
            if self._telemetry_timer.isActive():
                self._telemetry_timer.stop()
            self.hide()
            if self._tray is not None:
                self._tray.showMessage(
                    "JARVIS",
                    "Running in background tray. Say 'Jarvis, show yourself' anytime.",
                    QSystemTrayIcon.MessageIcon.Information,
                    2400,
                )

    def _quit_application(self) -> None:
        self._force_quit = True
        self._wave_timer.stop()
        self._telemetry_timer.stop()
        self.orb.cleanup()
        self._cursor_overlay.hide()
        self._assistant.shutdown()
        if self._tray:
            self._tray.hide()
        QApplication.quit()

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            active = not self.isMinimized() and self.isVisible()
            self.orb.set_animations_active(active)
            if active and not self._telemetry_timer.isActive():
                self._telemetry_timer.start()
            elif not active and self._telemetry_timer.isActive():
                self._telemetry_timer.stop()
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        if not self._force_quit and self._assistant.settings.minimize_to_tray and self._tray is not None:
            event.ignore()
            self._apply_window_visibility(False)
            return
        self._wave_timer.stop()
        self._telemetry_timer.stop()
        self.orb.cleanup()
        self._cursor_overlay.hide()
        self._assistant.shutdown()
        super().closeEvent(event)
