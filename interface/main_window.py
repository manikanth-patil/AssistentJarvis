"""Sci-fi HUD main window, boot overlay, first-run PIN setup, tray persistence, and debug simulator."""

from __future__ import annotations

import datetime
import os
import threading
from dataclasses import replace

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedLayout,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from core.assistant import JarvisAssistant
from core.auth import AuthRequest
from core.permissions import PermissionRequest
from interface.conversation_view import ConversationView
from interface.hud_widgets import BootSequenceOverlay, HudPanel
from interface.orb import JarvisOrbWidget
from interface.settings import SettingsDialog
from interface.theme import (
    SIMULATOR_STATES,
    THEME,
    build_boot_lines,
    detect_windows_reduce_motion,
    get_performance_profile,
    hud_button_qss,
    hud_chip_qss,
    map_assistant_to_orb_state,
)


class _UiBridge(QObject):
    """Dispatch background worker callbacks safely onto the Qt main UI thread."""

    stateChanged = Signal(str)
    messageAdded = Signal(str, str)
    statusNoteChanged = Signal(str)
    rmsUpdated = Signal(float)
    confirmRequested = Signal(object, object)
    authRequested = Signal(object, object)


def _create_tray_icon() -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor(THEME.bg_void))
    p.setPen(QColor(THEME.cyan))
    p.drawEllipse(6, 6, 52, 52)
    p.setBrush(QColor(THEME.cyan))
    p.drawEllipse(20, 20, 24, 24)
    p.end()
    return QIcon(pixmap)


class JarvisMainWindow(QMainWindow):
    """Cinematic Iron Man / hacker-terminal HUD for JARVIS Desktop."""

    def __init__(self, assistant: JarvisAssistant, start_minimized: bool = False) -> None:
        super().__init__()
        self._assistant = assistant
        self._force_quit = False
        self._raw_assistant_state = "IDLE"
        self._simulator_idx = 0
        self._simulator_running = False
        self._bridge = _UiBridge(self)

        self.setWindowTitle("J.A.R.V.I.S. // Desktop AI Assistant")
        self.resize(1100, 740)
        self.setStyleSheet(f"QMainWindow {{ background-color: {THEME.bg_void}; color: {THEME.text_primary}; }}")

        reduce_motion = (
            self._assistant.settings.reduce_motion
            if self._assistant.settings.reduce_motion is not None
            else detect_windows_reduce_motion()
        )
        self._profile = get_performance_profile(self._assistant.settings.performance_mode, reduce_motion=reduce_motion)

        self._build_ui()
        self._apply_performance_profile()
        self._connect_bridge()
        self._setup_tray()
        self._populate_initial_history()

        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(10000)
        self._telemetry_timer.timeout.connect(self._refresh_telemetry)
        self._telemetry_timer.start()

        self._sim_timer = QTimer(self)
        self._sim_timer.setInterval(1600)
        self._sim_timer.timeout.connect(self._step_simulator)

        self._assistant.start_background_voice()
        self._refresh_telemetry()

        if start_minimized:
            self._boot_overlay.finish()
            QTimer.singleShot(150, self.hide)

    def _build_ui(self) -> None:
        root_host = QWidget()
        self.setCentralWidget(root_host)
        self._stack = QStackedLayout(root_host)
        self._stack.setStackingMode(QStackedLayout.StackingMode.StackAll)

        main_page = QWidget()
        outer = QVBoxLayout(main_page)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(12)

        # Top HUD status bar
        self._top_bar = HudPanel(THEME.cyan, show_scanlines=self._profile.show_scanlines)
        top_layout = QHBoxLayout(self._top_bar)
        top_layout.setContentsMargins(12, 8, 12, 8)
        top_layout.setSpacing(10)

        title = QLabel("J.A.R.V.I.S. CORE")
        title.setStyleSheet(
            f"color: {THEME.cyan}; font-family: Consolas; font-size: 15px; font-weight: bold; border: none;"
        )
        top_layout.addWidget(title)

        self._clock_chip = self._make_chip("--:--")
        self._battery_chip = self._make_chip("PWR: --")
        self._mic_chip = self._make_chip("MIC: CHECKING")
        self._auth_chip = self._make_chip("AUTH: CHECKING")
        self._ai_chip = self._make_chip("AI: --")
        top_layout.addWidget(self._clock_chip)
        top_layout.addWidget(self._battery_chip)
        top_layout.addWidget(self._mic_chip)
        top_layout.addWidget(self._auth_chip)
        top_layout.addWidget(self._ai_chip)
        top_layout.addStretch(1)

        self._perf_combo = QComboBox()
        self._perf_combo.addItems(["High", "Balanced", "Battery saver"])
        self._perf_combo.setCurrentText(self._assistant.settings.performance_mode or "Balanced")
        self._perf_combo.setToolTip("Graphics & animation performance mode")
        self._perf_combo.setStyleSheet(
            f"QComboBox {{ background-color: {THEME.bg_panel_elevated}; color: {THEME.text_primary}; "
            f"border: 1px solid {THEME.border_subtle}; border-radius: 4px; padding: 3px 8px; font-family: Consolas; font-size: 11px; }}"
        )
        self._perf_combo.currentTextChanged.connect(self._on_perf_changed)
        top_layout.addWidget(self._perf_combo)

        self._reduce_motion_cb = QCheckBox("Reduce motion")
        self._reduce_motion_cb.setChecked(self._profile.reduce_motion)
        self._reduce_motion_cb.setStyleSheet(f"color: {THEME.text_muted}; font-family: Consolas; font-size: 11px;")
        self._reduce_motion_cb.toggled.connect(self._on_reduce_motion_toggled)
        top_layout.addWidget(self._reduce_motion_cb)

        self._emergency_btn = QPushButton("EMERGENCY STOP")
        self._emergency_btn.clicked.connect(self._on_emergency_button)
        self._emergency_btn.setStyleSheet(hud_button_qss(THEME.bg_danger, THEME.red))
        top_layout.addWidget(self._emergency_btn)

        self._lock_btn = QPushButton("Unlock")
        self._lock_btn.clicked.connect(self._toggle_session_lock)
        self._lock_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.electric_blue))
        top_layout.addWidget(self._lock_btn)

        self._pause_btn = QPushButton("Pause Mic")
        self._pause_btn.clicked.connect(self._toggle_mic_pause)
        self._pause_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.cyan))
        top_layout.addWidget(self._pause_btn)

        settings_btn = QPushButton("Settings")
        settings_btn.clicked.connect(self._open_settings)
        settings_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.electric_blue))
        top_layout.addWidget(settings_btn)

        outer.addWidget(self._top_bar)

        # Body: Left Orb HUD Panel + Right Conversation Stream
        body = QHBoxLayout()
        body.setSpacing(14)

        self._left_panel = HudPanel(THEME.cyan, show_scanlines=self._profile.show_scanlines)
        self._left_panel.setFixedWidth(330)
        left_layout = QVBoxLayout(self._left_panel)
        left_layout.setContentsMargins(14, 16, 14, 14)
        left_layout.setSpacing(10)

        self._orb = JarvisOrbWidget()
        self._orb.clicked.connect(self._assistant.trigger_manual_listen)
        left_layout.addWidget(self._orb, 1)

        self._status_label = QLabel("Type below, say 'Jarvis', or click the orb.")
        self._status_label.setWordWrap(True)
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status_label.setStyleSheet(f"color: {THEME.text_muted}; font-family: Consolas; font-size: 11px; border: none;")
        left_layout.addWidget(self._status_label)

        # Debug-only State Simulator (hidden unless JARVIS_DEBUG=1)
        if os.environ.get("JARVIS_DEBUG") == "1":
            sim_panel = HudPanel(THEME.amber, show_scanlines=False)
            sim_layout = QVBoxLayout(sim_panel)
            sim_layout.setContentsMargins(8, 6, 8, 6)
            sim_layout.setSpacing(6)
            sim_title = QLabel("DEBUG // STATE SIMULATOR")
            sim_title.setStyleSheet(f"color: {THEME.amber}; font-family: Consolas; font-size: 10px; font-weight: bold; border: none;")
            sim_layout.addWidget(sim_title)
            sim_btns = QHBoxLayout()
            next_btn = QPushButton("Next State")
            next_btn.setStyleSheet(hud_button_qss(THEME.bg_warn, THEME.amber))
            next_btn.clicked.connect(self._step_simulator)
            self._auto_sim_btn = QPushButton("Auto Cycle")
            self._auto_sim_btn.setStyleSheet(hud_button_qss(THEME.bg_warn, THEME.amber))
            self._auto_sim_btn.clicked.connect(self._toggle_simulator_cycle)
            sim_btns.addWidget(next_btn)
            sim_btns.addWidget(self._auto_sim_btn)
            sim_layout.addLayout(sim_btns)
            left_layout.addWidget(sim_panel)

        quick_title = QLabel("QUICK COMMANDS")
        quick_title.setStyleSheet(f"color: {THEME.cyan}; font-family: Consolas; font-size: 10px; font-weight: bold; border: none;")
        left_layout.addWidget(quick_title)

        for label, cmd in (
            ("Check Battery & Power", "check battery"),
            ("Storage & Specs", "check available storage"),
            ("Open VS Code", "open visual studio code"),
            ("Open Chrome", "open chrome"),
        ):
            btn = QPushButton(label)
            btn.setStyleSheet(hud_button_qss(THEME.bg_panel_elevated, THEME.electric_blue))
            btn.clicked.connect(lambda _=False, c=cmd: self._submit_command(c))
            left_layout.addWidget(btn)

        body.addWidget(self._left_panel)

        self._right_panel = HudPanel(THEME.electric_blue, show_scanlines=self._profile.show_scanlines)
        right_layout = QVBoxLayout(self._right_panel)
        right_layout.setContentsMargins(10, 10, 10, 10)
        self._conversation = ConversationView()
        self._conversation.commandSubmitted.connect(self._submit_command)
        self._conversation.voiceTriggered.connect(self._assistant.trigger_manual_listen)
        self._conversation.stopSpeechTriggered.connect(self._assistant.stop_speaking)
        right_layout.addWidget(self._conversation)
        body.addWidget(self._right_panel, 1)

        outer.addLayout(body, 1)
        self._stack.addWidget(main_page)

        # Boot sequence overlay using real local subsystem checks
        boot_lines = build_boot_lines(self._assistant.get_startup_diagnostics())
        self._boot_overlay = BootSequenceOverlay(boot_lines, reduce_motion=self._profile.reduce_motion)
        self._boot_overlay.completed.connect(self._on_boot_finished)
        self._stack.addWidget(self._boot_overlay)
        self._stack.setCurrentWidget(self._boot_overlay)

    @staticmethod
    def _make_chip(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet(hud_chip_qss())
        return lbl

    def _on_boot_finished(self) -> None:
        if self._stack.count() > 0:
            self._stack.setCurrentIndex(0)
        self._conversation.focus_input()
        if not self._assistant.auth.is_pin_configured():
            QTimer.singleShot(120, self._prompt_first_run_pin)

    def _prompt_first_run_pin(self) -> None:
        """Guide new users to create an Application PIN on first launch."""
        dlg = QDialog(self)
        dlg.setWindowTitle("First-Run Setup — Create Your JARVIS PIN")
        dlg.setStyleSheet(
            f"QDialog {{ background-color: {THEME.bg_void}; color: {THEME.text_primary}; font-family: 'Segoe UI'; }} "
            f"QLineEdit {{ background-color: {THEME.bg_input}; color: {THEME.text_primary}; border: 1px solid {THEME.cyan}; padding: 6px; border-radius: 4px; }}"
        )
        layout = QVBoxLayout(dlg)
        info = QLabel(
            "Create an Application PIN (4+ characters) to protect restricted/dangerous Windows actions.\n"
            "Note: If you forget this PIN later, the ONLY way to reset it is to delete data\\auth_pin.json while JARVIS is closed."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        p1 = QLineEdit()
        p1.setEchoMode(QLineEdit.EchoMode.Password)
        p1.setPlaceholderText("New Application PIN")
        p2 = QLineEdit()
        p2.setEchoMode(QLineEdit.EchoMode.Password)
        p2.setPlaceholderText("Confirm Application PIN")
        err_lbl = QLabel("")
        err_lbl.setStyleSheet(f"color: {THEME.red};")
        layout.addWidget(p1)
        layout.addWidget(p2)
        layout.addWidget(err_lbl)

        btns = QHBoxLayout()
        skip_btn = QPushButton("Later (Restricted Locked)")
        skip_btn.setStyleSheet(hud_button_qss(THEME.bg_panel_elevated, THEME.amber))
        skip_btn.clicked.connect(dlg.reject)
        save_btn = QPushButton("Create PIN")
        save_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.cyan))

        def _commit() -> None:
            if p1.text() != p2.text():
                err_lbl.setText("PIN entries do not match.")
                return
            ok, msg = self._assistant.auth.configure_pin(p1.text())
            if not ok:
                err_lbl.setText(msg)
                return
            dlg.accept()

        save_btn.clicked.connect(_commit)
        p2.returnPressed.connect(_commit)
        btns.addWidget(skip_btn)
        btns.addWidget(save_btn)
        layout.addLayout(btns)
        dlg.exec()
        self._refresh_telemetry()

    def _connect_bridge(self) -> None:
        self._bridge.stateChanged.connect(self._on_assistant_state_changed)
        self._bridge.messageAdded.connect(lambda r, m: self._conversation.add_message(r, m, animate=True))
        self._bridge.statusNoteChanged.connect(self._status_label.setText)
        self._bridge.rmsUpdated.connect(self._orb.set_rms)
        self._bridge.confirmRequested.connect(self._handle_confirm_dialog)
        self._bridge.authRequested.connect(self._handle_auth_dialog)

        self._assistant.bind_ui_callbacks(
            on_state=self._bridge.stateChanged.emit,
            on_message=self._bridge.messageAdded.emit,
            on_status_note=self._bridge.statusNoteChanged.emit,
            on_rms=self._bridge.rmsUpdated.emit,
            on_confirmer=self._ask_user_confirmation_threadsafe,
            on_auth_challenge=self._ask_auth_challenge_threadsafe,
        )

    def _on_assistant_state_changed(self, state: str) -> None:
        self._raw_assistant_state = state
        self._sync_orb_state()

    def _sync_orb_state(self) -> None:
        if self._simulator_running:
            return
        locked = not self._assistant.auth.is_session_unlocked()
        estop = self._assistant.security_monitor.is_emergency_stopped()
        resolved = map_assistant_to_orb_state(self._raw_assistant_state, is_locked=locked, emergency_stopped=estop)
        self._orb.set_state(resolved)

    def _on_perf_changed(self, mode: str) -> None:
        self._persist_ui_pref(performance_mode=mode, reduce_motion=self._reduce_motion_cb.isChecked())

    def _on_reduce_motion_toggled(self, checked: bool) -> None:
        self._persist_ui_pref(performance_mode=self._perf_combo.currentText(), reduce_motion=checked)

    def _persist_ui_pref(self, performance_mode: str, reduce_motion: bool) -> None:
        updated = replace(self._assistant.settings, performance_mode=performance_mode, reduce_motion=reduce_motion)
        self._assistant.settings = updated
        self._assistant.config.save_settings(updated)
        self._profile = get_performance_profile(performance_mode, reduce_motion=reduce_motion)
        self._apply_performance_profile()

    def _apply_performance_profile(self) -> None:
        self._orb.set_performance_profile(self._profile)
        self._conversation.set_performance_profile(self._profile)
        self._top_bar.set_scanlines_enabled(self._profile.show_scanlines)
        self._left_panel.set_scanlines_enabled(self._profile.show_scanlines)
        self._right_panel.set_scanlines_enabled(self._profile.show_scanlines)

    def _step_simulator(self) -> None:
        state = SIMULATOR_STATES[self._simulator_idx % len(SIMULATOR_STATES)]
        self._simulator_idx += 1
        self._orb.set_state(state)
        self._status_label.setText(f"[DEBUG SIMULATOR] State: {state}")

    def _toggle_simulator_cycle(self) -> None:
        if self._sim_timer.isActive():
            self._sim_timer.stop()
            self._simulator_running = False
            self._auto_sim_btn.setText("Auto Cycle")
            self._sync_orb_state()
        else:
            self._simulator_running = True
            self._sim_timer.start()
            self._auto_sim_btn.setText("Stop Cycle")
            self._step_simulator()

    def _populate_initial_history(self) -> None:
        recent = self._assistant.memory.get_recent_messages(limit=8)
        if not recent:
            self._conversation.add_message("assistant", "JARVIS online, sir. Type a command or say 'Jarvis' when ready.", animate=False)
            return
        for msg in recent:
            self._conversation.add_message(msg.role, msg.content, animate=False)

    def _submit_command(self, text: str) -> None:
        threading.Thread(
            target=self._assistant.process_user_text,
            args=(text, True),
            daemon=True,
        ).start()

    def _toggle_mic_pause(self) -> None:
        currently_paused = self._assistant.audio.is_paused()
        new_paused = not currently_paused
        self._assistant.pause_listening(new_paused)
        self._pause_btn.setText("Resume Mic" if new_paused else "Pause Mic")
        self._refresh_telemetry()

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self._assistant, self)
        dlg.exec()
        rm = (
            self._assistant.settings.reduce_motion
            if self._assistant.settings.reduce_motion is not None
            else detect_windows_reduce_motion()
        )
        self._perf_combo.blockSignals(True)
        self._reduce_motion_cb.blockSignals(True)
        self._perf_combo.setCurrentText(self._assistant.settings.performance_mode or "Balanced")
        self._reduce_motion_cb.setChecked(rm)
        self._perf_combo.blockSignals(False)
        self._reduce_motion_cb.blockSignals(False)
        self._profile = get_performance_profile(self._assistant.settings.performance_mode, reduce_motion=rm)
        self._apply_performance_profile()
        self._refresh_telemetry()

    def _refresh_telemetry(self) -> None:
        self._clock_chip.setText(datetime.datetime.now().strftime("%a %H:%M"))
        batt = self._assistant.windows.get_battery_status()
        if batt.ok:
            short = batt.message.replace("Battery is at ", "").rstrip(".")
            self._battery_chip.setText(f"PWR: {short[:22]}")
        audio_st = self._assistant.get_audio_status()
        if audio_st.is_paused:
            self._mic_chip.setText("MIC: PAUSED")
            self._mic_chip.setStyleSheet(hud_chip_qss(THEME.amber, THEME.amber))
        elif audio_st.mic_available:
            self._mic_chip.setText("MIC: ACTIVE")
            self._mic_chip.setStyleSheet(hud_chip_qss(THEME.green, THEME.green))
        else:
            self._mic_chip.setText("MIC: TYPED MODE")
            self._mic_chip.setStyleSheet(hud_chip_qss(THEME.amber, THEME.text_muted))

        if not self._assistant.auth.is_pin_configured():
            self._auth_chip.setText("AUTH: SET PIN")
            self._auth_chip.setStyleSheet(hud_chip_qss(THEME.amber, THEME.amber))
            self._lock_btn.setText("Set PIN")
        elif self._assistant.auth.is_session_unlocked():
            self._auth_chip.setText("AUTH: UNLOCKED")
            self._auth_chip.setStyleSheet(hud_chip_qss(THEME.green, THEME.green))
            self._lock_btn.setText("Lock")
        else:
            self._auth_chip.setText("AUTH: LOCKED")
            self._auth_chip.setStyleSheet(hud_chip_qss(THEME.red, THEME.red))
            self._lock_btn.setText("Unlock")

        if self._assistant.security_monitor.is_emergency_stopped():
            self._emergency_btn.setText("RESET E-STOP")
            self._emergency_btn.setStyleSheet(hud_button_qss(THEME.bg_warn, THEME.amber))
        else:
            self._emergency_btn.setText("EMERGENCY STOP")
            self._emergency_btn.setStyleSheet(hud_button_qss(THEME.bg_danger, THEME.red))

        self._ai_chip.setText("AI: GEMINI READY" if self._assistant.config.has_api_key() else "AI: LOCAL ONLY")
        self._sync_orb_state()

    def _on_emergency_button(self) -> None:
        if self._assistant.security_monitor.is_emergency_stopped():
            ok, msg = self._assistant.reset_emergency_stop()
            if not ok:
                QMessageBox.warning(self, "Emergency Stop", msg)
        else:
            self._assistant.emergency_stop("HUD Emergency Stop button clicked.")
        self._refresh_telemetry()

    def _toggle_session_lock(self) -> None:
        if not self._assistant.auth.is_pin_configured():
            self._prompt_first_run_pin()
            return
        if self._assistant.auth.is_session_unlocked():
            self._assistant.auth.lock_session()
        else:
            res = self._assistant.auth.require_authentication("Unlock JARVIS Desktop session", force_fresh=True)
            if not res.ok:
                QMessageBox.warning(self, "Authentication", res.message)
        self._refresh_telemetry()

    def _ask_auth_challenge_threadsafe(self, request: AuthRequest) -> str | None:
        if threading.current_thread() is threading.main_thread():
            return self._show_pin_dialog(request)
        holder: dict = {"token": None, "event": threading.Event()}
        self._bridge.authRequested.emit(request, holder)
        holder["event"].wait(timeout=60.0)
        return holder["token"]

    def _handle_auth_dialog(self, request: AuthRequest, holder: dict) -> None:
        try:
            self._orb.set_state("CONFIRM")
            holder["token"] = self._show_pin_dialog(request)
        finally:
            self._sync_orb_state()
            holder["event"].set()

    def _show_pin_dialog(self, request: AuthRequest) -> str | None:
        dlg = QDialog(self)
        dlg.setWindowTitle("JARVIS Authentication Required")
        dlg.setStyleSheet(
            f"QDialog {{ background-color: {THEME.bg_void}; color: {THEME.text_primary}; font-family: 'Segoe UI'; }} "
            f"QLineEdit {{ background-color: {THEME.bg_input}; color: {THEME.text_primary}; border: 1px solid {THEME.cyan}; padding: 6px; border-radius: 4px; }}"
        )
        layout = QVBoxLayout(dlg)
        info = QLabel(f"Authentication needed:\n{request.reason}")
        info.setWordWrap(True)
        layout.addWidget(info)

        rem_sec = self._assistant.auth.lockout_remaining_seconds()
        if rem_sec > 0:
            status_txt = f"Locked out for {int(rem_sec) + 1}s due to failed attempts."
        else:
            status_txt = f"Attempts remaining before lockout: {self._assistant.auth.remaining_attempts()}"
        status_lbl = QLabel(status_txt)
        status_lbl.setStyleSheet(f"color: {THEME.amber}; font-family: Consolas; font-size: 11px;")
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
        ok_btn = QPushButton("Verify PIN")
        ok_btn.setStyleSheet(hud_button_qss(THEME.bg_button, THEME.cyan))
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
        try:
            self._orb.set_state("CONFIRM")
            holder["approved"] = self._show_confirm_box(request)
        finally:
            self._sync_orb_state()
            holder["event"].set()

    def _show_confirm_box(self, request: PermissionRequest) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("JARVIS Security Confirmation")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"[{request.level.value.upper()}] Confirm action: {request.summary}")
        box.setInformativeText(f"Reason: {request.risk_reason}\nDetails: {request.args_preview}")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return
        self._tray = QSystemTrayIcon(_create_tray_icon(), self)
        self._tray.setToolTip("JARVIS Desktop AI Assistant")
        menu = QMenu()
        show_act = QAction("Open JARVIS HUD", self)
        show_act.triggered.connect(self._restore_from_tray)
        pause_act = QAction("Toggle Mic Pause", self)
        pause_act.triggered.connect(self._toggle_mic_pause)
        estop_act = QAction("Emergency Stop", self)
        estop_act.triggered.connect(self._on_emergency_button)
        quit_act = QAction("Quit JARVIS", self)
        quit_act.triggered.connect(self._quit_application)
        menu.addAction(show_act)
        menu.addAction(pause_act)
        menu.addAction(estop_act)
        menu.addSeparator()
        menu.addAction(quit_act)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(
            lambda reason: self._restore_from_tray() if reason == QSystemTrayIcon.ActivationReason.DoubleClick else None
        )
        self._tray.show()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()
        self._orb.set_animations_active(True)
        self._telemetry_timer.start()

    def _quit_application(self) -> None:
        self._force_quit = True
        self._sim_timer.stop()
        self._telemetry_timer.stop()
        self._orb.set_animations_active(False)
        self._assistant.shutdown()
        if self._tray:
            self._tray.hide()
        QApplication.quit()

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            active = not self.isMinimized() and self.isVisible()
            self._orb.set_animations_active(active)
            if not active:
                self._conversation.finish_all_animations()
                self._telemetry_timer.stop()
                if self._sim_timer.isActive():
                    self._sim_timer.stop()
            else:
                self._telemetry_timer.start()
                if self._simulator_running:
                    self._sim_timer.start()
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        if not self._force_quit and self._assistant.settings.minimize_to_tray and self._tray is not None:
            event.ignore()
            self._orb.set_animations_active(False)
            self._conversation.finish_all_animations()
            self._telemetry_timer.stop()
            self.hide()
            self._tray.showMessage("JARVIS", "JARVIS continues listening in the background.", QSystemTrayIcon.MessageIcon.Information, 2500)
            return
        self._assistant.shutdown()
        super().closeEvent(event)
