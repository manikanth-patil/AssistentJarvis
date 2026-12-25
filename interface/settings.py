"""Tabbed neon Settings & Security Control Center for JARVIS Desktop."""

from __future__ import annotations

from dataclasses import replace
from typing import List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.assistant import JarvisAssistant
from interface.theme import (
    THEME,
    detect_windows_reduce_motion,
    hud_button_qss,
    hud_dialog_qss,
    hud_tabs_qss,
)


class SettingsDialog(QDialog):
    """Tabbed configuration, security, memory, and audit center for JARVIS Desktop."""

    def __init__(self, assistant: JarvisAssistant, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._assistant = assistant
        self.setWindowTitle("J.A.R.V.I.S. // Configuration, Security & Memory")
        self.resize(700, 560)
        self.setStyleSheet(hud_dialog_qss() + hud_tabs_qss())

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(10)

        tabs = QTabWidget()
        settings = self._assistant.settings

        # TAB 1: Security & PIN
        sec_tab = QWidget()
        sec_tab_lay = QVBoxLayout(sec_tab)
        sec_group = QGroupBox("Authentication, Application PIN & Windows Hello")
        sec_form = QFormLayout(sec_group)

        pin_status_text = (
            "Configured (salted scrypt hash)"
            if self._assistant.auth.is_pin_configured()
            else "Not configured (Required for restricted/dangerous tools)"
        )
        self._pin_status = QLabel(pin_status_text)
        sec_form.addRow("PIN Status:", self._pin_status)

        self._cur_pin_input = QLineEdit()
        self._cur_pin_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._cur_pin_input.setPlaceholderText("Current PIN (only needed to change existing PIN)")
        sec_form.addRow("Current PIN:", self._cur_pin_input)

        pin_row = QHBoxLayout()
        self._new_pin_input = QLineEdit()
        self._new_pin_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._new_pin_input.setPlaceholderText("New Application PIN (min 4 characters)")
        pin_row.addWidget(self._new_pin_input, 1)
        set_pin_btn = QPushButton("Save PIN")
        set_pin_btn.clicked.connect(self._save_pin)
        pin_row.addWidget(set_pin_btn)
        sec_form.addRow("New PIN:", pin_row)

        self._hello_check = QCheckBox("Allow Windows Hello verification where available")
        self._hello_check.setChecked(settings.windows_hello_enabled)
        sec_form.addRow(self._hello_check)

        self._req_pin_check = QCheckBox("Require once-per-session PIN unlock for desktop operations")
        self._req_pin_check.setChecked(settings.require_pin_for_restricted)
        sec_form.addRow(self._req_pin_check)

        reset_note = QLabel("To reset a forgotten PIN, close JARVIS and delete data\\auth_pin.json.")
        reset_note.setStyleSheet(f"color: {THEME.text_muted}; font-size: 11px;")
        sec_form.addRow("PIN Recovery:", reset_note)
        sec_tab_lay.addWidget(sec_group)
        sec_tab_lay.addStretch(1)
        tabs.addTab(sec_tab, "Security & PIN")

        # TAB 2: AI Brain
        ai_tab = QWidget()
        ai_tab_lay = QVBoxLayout(ai_tab)
        ai_group = QGroupBox("Google Gemini HTTPS Integration (Windows DPAPI Encrypted)")
        ai_form = QFormLayout(ai_group)

        self._api_status = QLabel(
            "Configured (encrypted via Windows DPAPI)" if self._assistant.config.has_api_key() else "Not set"
        )
        ai_form.addRow("Key Status:", self._api_status)

        key_row = QHBoxLayout()
        self._api_key_input = QLineEdit()
        self._api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key_input.setPlaceholderText("Paste Gemini API key (leave blank to keep existing)")
        key_row.addWidget(self._api_key_input, 1)

        test_key_btn = QPushButton("Test Key")
        test_key_btn.clicked.connect(self._test_api_key)
        key_row.addWidget(test_key_btn)

        remove_key_btn = QPushButton("Remove Key")
        remove_key_btn.setStyleSheet(hud_button_qss(THEME.bg_danger, THEME.red))
        remove_key_btn.clicked.connect(self._remove_api_key)
        key_row.addWidget(remove_key_btn)
        ai_form.addRow("Gemini API Key:", key_row)

        self._model_combo = QComboBox()
        self._model_combo.setEditable(True)
        for model_name in ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-2.5-pro"):
            self._model_combo.addItem(model_name)
        self._model_combo.setCurrentText(settings.gemini_model)
        ai_form.addRow("Gemini Model:", self._model_combo)

        ai_hint = QLabel("Keys are encrypted via Windows DPAPI for your user account and never logged or committed.")
        ai_hint.setWordWrap(True)
        ai_hint.setStyleSheet(f"color: {THEME.text_muted}; font-size: 11px;")
        ai_form.addRow("", ai_hint)
        ai_tab_lay.addWidget(ai_group)
        ai_tab_lay.addStretch(1)
        tabs.addTab(ai_tab, "AI Brain")

        # TAB 3: Voice & Audio
        voice_tab = QWidget()
        voice_tab_lay = QVBoxLayout(voice_tab)
        voice_group = QGroupBox("Wake Word, Offline STT & Text-to-Speech")
        voice_form = QFormLayout(voice_group)

        self._wake_check = QCheckBox("Enable continuous 'Jarvis' wake-word detection")
        self._wake_check.setChecked(settings.wake_word_enabled)
        voice_form.addRow(self._wake_check)

        self._mic_combo = QComboBox()
        self._mic_combo.addItem("System Default Microphone", None)
        for dev in self._assistant.audio.list_input_devices():
            self._mic_combo.addItem(f"{dev['index']}: {dev['name']}", dev["index"])
        mic_idx = self._mic_combo.findData(settings.mic_device_index)
        if mic_idx >= 0:
            self._mic_combo.setCurrentIndex(mic_idx)
        voice_form.addRow("Microphone Device:", self._mic_combo)

        self._voice_combo = QComboBox()
        self._voice_combo.addItem("System Default", "")
        for vp in self._assistant.tts.list_voices():
            self._voice_combo.addItem(vp.name, vp.name)
        idx = self._voice_combo.findData(settings.tts_voice)
        if idx >= 0:
            self._voice_combo.setCurrentIndex(idx)
        voice_form.addRow("TTS Voice:", self._voice_combo)

        rate_row = QHBoxLayout()
        self._rate_slider = QSlider(Qt.Orientation.Horizontal)
        self._rate_slider.setRange(120, 260)
        self._rate_slider.setValue(int(settings.tts_rate))
        self._rate_label = QLabel(f"{settings.tts_rate} wpm")
        self._rate_slider.valueChanged.connect(lambda v: self._rate_label.setText(f"{v} wpm"))
        rate_row.addWidget(self._rate_slider, 1)
        rate_row.addWidget(self._rate_label)
        voice_form.addRow("Speaking Speed:", rate_row)

        vol_row = QHBoxLayout()
        self._vol_slider = QSlider(Qt.Orientation.Horizontal)
        self._vol_slider.setRange(10, 100)
        self._vol_slider.setValue(int(settings.tts_volume * 100))
        self._vol_label = QLabel(f"{int(settings.tts_volume * 100)}%")
        self._vol_slider.valueChanged.connect(lambda v: self._vol_label.setText(f"{v}%"))
        vol_row.addWidget(self._vol_slider, 1)
        vol_row.addWidget(self._vol_label)
        voice_form.addRow("TTS Volume:", vol_row)

        test_voice_btn = QPushButton("Preview Voice")
        test_voice_btn.clicked.connect(self._preview_voice)
        voice_form.addRow("", test_voice_btn)
        voice_tab_lay.addWidget(voice_group)
        voice_tab_lay.addStretch(1)
        tabs.addTab(voice_tab, "Voice & Audio")

        # TAB 4: Camera & Hand Gestures (Local Processing Only)
        cam_tab = QWidget()
        cam_tab_lay = QVBoxLayout(cam_tab)
        cam_group = QGroupBox("Local Camera & Hand Gesture Control (Never Recorded / Never Uploaded)")
        cam_form = QFormLayout(cam_group)

        self._cam_combo = QComboBox()
        self._cam_combo.addItem("System Default Camera", "")
        for cam in self._assistant.gesture.camera.list_cameras():
            label = f"{cam.name} [{cam.backend}]"
            self._cam_combo.addItem(label, cam.device_id)
        if settings.camera_id:
            idx = self._cam_combo.findData(settings.camera_id)
            if idx >= 0:
                self._cam_combo.setCurrentIndex(idx)
        cam_form.addRow("Camera Device:", self._cam_combo)

        self._gesture_profile_combo = QComboBox()
        self._gesture_profile_combo.addItems(["default", "media", "presentation"])
        self._gesture_profile_combo.setCurrentText(settings.gesture_profile or "default")
        cam_form.addRow("Gesture Mode Profile:", self._gesture_profile_combo)

        self._vmouse_check = QCheckBox("Enable camera virtual mouse when gesture mode starts")
        self._vmouse_check.setChecked(settings.virtual_mouse_enabled)
        cam_form.addRow(self._vmouse_check)

        self._raise_hold_check = QCheckBox("Require holding raised hand for 2.0s before arming gestures")
        self._raise_hold_check.setChecked(settings.gesture_require_raise_hold)
        cam_form.addRow(self._raise_hold_check)

        self._mirror_check = QCheckBox("Mirror camera X-axis (natural pointer movement)")
        self._mirror_check.setChecked(settings.gesture_mirror_x)
        cam_form.addRow(self._mirror_check)

        sens_row = QHBoxLayout()
        self._sens_slider = QSlider(Qt.Orientation.Horizontal)
        self._sens_slider.setRange(50, 300)
        self._sens_slider.setValue(int(round(settings.mouse_sensitivity * 100)))
        self._sens_label = QLabel(f"{settings.mouse_sensitivity:.2f}x")
        self._sens_slider.valueChanged.connect(lambda v: self._sens_label.setText(f"{v / 100.0:.2f}x"))
        sens_row.addWidget(self._sens_slider, 1)
        sens_row.addWidget(self._sens_label)
        cam_form.addRow("Cursor Sensitivity:", sens_row)

        smooth_row = QHBoxLayout()
        self._smooth_slider = QSlider(Qt.Orientation.Horizontal)
        self._smooth_slider.setRange(20, 90)
        self._smooth_slider.setValue(int(round(settings.mouse_smoothing * 100)))
        self._smooth_label = QLabel(f"{int(round(settings.mouse_smoothing * 100))}%")
        self._smooth_slider.valueChanged.connect(lambda v: self._smooth_label.setText(f"{v}%"))
        smooth_row.addWidget(self._smooth_slider, 1)
        smooth_row.addWidget(self._smooth_label)
        cam_form.addRow("Cursor Smoothing:", smooth_row)

        conf_row = QHBoxLayout()
        self._conf_slider = QSlider(Qt.Orientation.Horizontal)
        self._conf_slider.setRange(55, 95)
        self._conf_slider.setValue(int(round(settings.gesture_min_confidence * 100)))
        self._conf_label = QLabel(f"{int(round(settings.gesture_min_confidence * 100))}%")
        self._conf_slider.valueChanged.connect(lambda v: self._conf_label.setText(f"{v}%"))
        conf_row.addWidget(self._conf_slider, 1)
        conf_row.addWidget(self._conf_label)
        cam_form.addRow("Min Gesture Confidence:", conf_row)

        mapping_info = QLabel(
            "Default Gestures: Open Palm -> Pause | Closed Fist -> Stop Task | Thumb Up/Down -> Confirm/Cancel | "
            "Index -> Move Cursor | Pinch -> Click/Drag | Two Fingers -> Scroll | Three Fingers -> Desktop | "
            "Swipe Left/Right -> Prev/Next Media or Slide | Raised Hand (2s) -> Arm Gestures"
        )
        mapping_info.setWordWrap(True)
        mapping_info.setStyleSheet(f"color: {THEME.text_muted}; font-size: 11px;")
        cam_form.addRow("Mappings:", mapping_info)

        cam_tab_lay.addWidget(cam_group)
        cam_tab_lay.addStretch(1)
        tabs.addTab(cam_tab, "Camera & Gestures")

        # TAB 4: Files & Performance
        sys_tab = QWidget()
        sys_tab_lay = QVBoxLayout(sys_tab)
        sys_group = QGroupBox("Approved File Roots, Projects & HUD Performance")
        sys_layout = QVBoxLayout(sys_group)

        app_row = QHBoxLayout()
        self._approved_input = QLineEdit("; ".join(settings.approved_directories))
        self._approved_input.setPlaceholderText("Approved directories separated by ; (Desktop; Documents; Downloads)")
        app_row.addWidget(self._approved_input, 1)
        add_app_dir_btn = QPushButton("Approve Folder")
        add_app_dir_btn.clicked.connect(self._browse_approved_dir)
        app_row.addWidget(add_app_dir_btn)
        sys_layout.addLayout(app_row)

        proj_row = QHBoxLayout()
        self._projects_input = QLineEdit("; ".join(settings.project_directories))
        self._projects_input.setPlaceholderText("Project directories separated by ;")
        proj_row.addWidget(self._projects_input, 1)
        add_dir_btn = QPushButton("Add Project Root")
        add_dir_btn.clicked.connect(self._browse_project_dir)
        proj_row.addWidget(add_dir_btn)
        sys_layout.addLayout(proj_row)

        self._tray_check = QCheckBox("Run in background system tray when closing window")
        self._tray_check.setChecked(settings.minimize_to_tray)
        sys_layout.addWidget(self._tray_check)

        self._startup_check = QCheckBox("Start JARVIS automatically with Windows")
        self._startup_check.setChecked(settings.start_with_windows)
        sys_layout.addWidget(self._startup_check)

        perf_row = QHBoxLayout()
        perf_row.addWidget(QLabel("Performance Mode:"))
        self._perf_combo = QComboBox()
        self._perf_combo.addItems(["High", "Balanced", "Battery saver"])
        self._perf_combo.setCurrentText(settings.performance_mode or "Balanced")
        perf_row.addWidget(self._perf_combo, 1)
        self._reduce_motion_check = QCheckBox("Reduce motion")
        rm = settings.reduce_motion if settings.reduce_motion is not None else detect_windows_reduce_motion()
        self._reduce_motion_check.setChecked(rm)
        perf_row.addWidget(self._reduce_motion_check)
        sys_layout.addLayout(perf_row)

        gfx_row = QHBoxLayout()
        gfx_row.addWidget(QLabel("3D Graphics Quality:"))
        self._gfx_combo = QComboBox()
        self._gfx_combo.addItems(["Low", "Medium", "High", "Ultra"])
        self._gfx_combo.setCurrentText(getattr(settings, "graphics_quality", "High") or "High")
        gfx_row.addWidget(self._gfx_combo, 1)
        self._opengl_check = QCheckBox("GPU OpenGL")
        self._opengl_check.setChecked(bool(getattr(settings, "use_gpu_opengl", True)))
        gfx_row.addWidget(self._opengl_check)
        self._immersive_check = QCheckBox("Start Immersive")
        self._immersive_check.setChecked(bool(getattr(settings, "immersive_mode", False)))
        gfx_row.addWidget(self._immersive_check)
        sys_layout.addLayout(gfx_row)

        sys_tab_lay.addWidget(sys_group)
        sys_tab_lay.addStretch(1)
        tabs.addTab(sys_tab, "Files & HUD")

        # TAB 5: Memory & Security Audit
        data_tab = QWidget()
        data_tab_lay = QVBoxLayout(data_tab)

        mem_group = QGroupBox("Stored SQLite Memories (Inspect / Delete)")
        mem_layout = QVBoxLayout(mem_group)
        self._memory_list = QListWidget()
        self._refresh_memory_list()
        mem_layout.addWidget(self._memory_list)
        mem_btns = QHBoxLayout()
        del_mem_btn = QPushButton("Delete Selected Memory")
        del_mem_btn.setStyleSheet(hud_button_qss(THEME.bg_danger, THEME.red))
        del_mem_btn.clicked.connect(self._delete_selected_memory)
        refresh_mem_btn = QPushButton("Refresh")
        refresh_mem_btn.clicked.connect(self._refresh_memory_list)
        mem_btns.addWidget(del_mem_btn)
        mem_btns.addWidget(refresh_mem_btn)
        mem_btns.addStretch(1)
        mem_layout.addLayout(mem_btns)
        data_tab_lay.addWidget(mem_group, 1)

        audit_group = QGroupBox("Security Audit Events (Latest 25)")
        audit_layout = QVBoxLayout(audit_group)
        self._audit_list = QListWidget()
        self._refresh_audit_list()
        audit_layout.addWidget(self._audit_list)
        data_tab_lay.addWidget(audit_group, 1)
        tabs.addTab(data_tab, "Memory & Audit")

        outer.addWidget(tabs, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setStyleSheet(hud_button_qss(THEME.bg_panel_elevated, THEME.amber))
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save Settings")
        save_btn.clicked.connect(self._save_and_close)
        actions.addWidget(cancel_btn)
        actions.addWidget(save_btn)
        outer.addLayout(actions)

    def _save_pin(self) -> None:
        ok, msg = self._assistant.auth.configure_pin(
            new_pin=self._new_pin_input.text(),
            current_pin=self._cur_pin_input.text().strip() or None,
        )
        self._cur_pin_input.clear()
        self._new_pin_input.clear()
        if ok:
            self._pin_status.setText("Configured (salted scrypt hash)")
            QMessageBox.information(self, "PIN Configured", msg)
        else:
            QMessageBox.warning(self, "PIN Error", msg)
        self._refresh_audit_list()

    def _test_api_key(self) -> None:
        candidate = self._api_key_input.text().strip() or (self._assistant.config.get_api_key() or "")
        if not candidate:
            QMessageBox.warning(self, "Gemini Test", "Enter or save a Gemini API key first.")
            return
        model = self._model_combo.currentText().strip() or "gemini-3.5-flash-lite"
        prev_model = self._assistant.gemini.model
        self._assistant.gemini.model = model
        try:
            resp = self._assistant.gemini.generate(
                prompt="Reply with exactly: ONLINE",
                system_instruction="Respond concisely.",
                max_output_tokens=64,
                api_key_override=candidate,
            )
        finally:
            self._assistant.gemini.model = prev_model

        if resp.ok:
            self._api_status.setText(f"Verified ({model})")
            QMessageBox.information(self, "Gemini Test Passed", f"Connected to {model}.\nReply: {resp.text[:160]}")
        else:
            QMessageBox.warning(self, "Gemini Test Failed", resp.error_message or "Connection failed.")

    def _remove_api_key(self) -> None:
        if self._assistant.auth.is_pin_configured():
            res = self._assistant.auth.require_authentication("Remove Gemini API key", force_fresh=True)
            if not res.ok:
                QMessageBox.warning(self, "Authentication", res.message)
                return
        self._assistant.config.delete_api_key()
        self._api_key_input.clear()
        self._api_status.setText("Removed")

    def _preview_voice(self) -> None:
        self._assistant.tts.update_config(
            preferred_engine=self._assistant.settings.tts_engine,
            voice_name=str(self._voice_combo.currentData() or ""),
            rate=self._rate_slider.value(),
            volume=self._vol_slider.value() / 100.0,
            piper_model_path=self._assistant.settings.piper_model_path,
        )
        self._assistant.tts.speak("Systems online, sir. Security protections are active.")

    def _browse_approved_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Approve Directory for JARVIS File Access")
        if folder:
            existing = [p.strip() for p in self._approved_input.text().split(";") if p.strip()]
            if folder not in existing:
                existing.append(folder)
            self._approved_input.setText("; ".join(existing))

    def _browse_project_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Project Root Directory")
        if folder:
            existing = [p.strip() for p in self._projects_input.text().split(";") if p.strip()]
            if folder not in existing:
                existing.append(folder)
            self._projects_input.setText("; ".join(existing))

    def _refresh_memory_list(self) -> None:
        self._memory_list.clear()
        for entry in self._assistant.memory.recall(limit=50):
            item = QListWidgetItem(f"[{entry.category}] {entry.key} = {entry.value}")
            item.setData(Qt.ItemDataRole.UserRole, entry.id)
            self._memory_list.addItem(item)

    def _refresh_audit_list(self) -> None:
        self._audit_list.clear()
        for ev in reversed(self._assistant.security_monitor.get_recent_events(limit=25)):
            self._audit_list.addItem(f"[{ev.timestamp}] {ev.severity} {ev.event_type}: {ev.detail}")

    def _delete_selected_memory(self) -> None:
        item = self._memory_list.currentItem()
        if item is None:
            return
        mem_id = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(mem_id, int) and self._assistant.memory.delete_memory(mem_id):
            self._refresh_memory_list()

    def _save_and_close(self) -> None:
        new_key = self._api_key_input.text().strip()
        if new_key:
            if self._assistant.auth.is_pin_configured():
                res = self._assistant.auth.require_authentication("Update Gemini API key", force_fresh=True)
                if not res.ok:
                    QMessageBox.warning(self, "Authentication", res.message)
                    return
            try:
                self._assistant.config.set_api_key(new_key)
                self._api_status.setText("Configured (encrypted via Windows DPAPI)")
            except Exception as exc:
                QMessageBox.warning(self, "API Key Error", f"Failed to securely store API key: {exc}")
                return

        approved_dirs: List[str] = [p.strip() for p in self._approved_input.text().split(";") if p.strip()]
        proj_dirs: List[str] = [p.strip() for p in self._projects_input.text().split(";") if p.strip()]
        startup_changed = self._startup_check.isChecked() != self._assistant.settings.start_with_windows
        updated = replace(
            self._assistant.settings,
            gemini_model=self._model_combo.currentText().strip() or "gemini-3.5-flash-lite",
            wake_word_enabled=self._wake_check.isChecked(),
            mic_device_index=self._mic_combo.currentData(),
            tts_voice=str(self._voice_combo.currentData() or ""),
            tts_rate=self._rate_slider.value(),
            tts_volume=self._vol_slider.value() / 100.0,
            approved_directories=approved_dirs,
            project_directories=proj_dirs,
            minimize_to_tray=self._tray_check.isChecked(),
            start_with_windows=self._startup_check.isChecked(),
            windows_hello_enabled=self._hello_check.isChecked(),
            require_pin_for_restricted=self._req_pin_check.isChecked(),
            performance_mode=self._perf_combo.currentText(),
            graphics_quality=self._gfx_combo.currentText() or "High",
            use_gpu_opengl=self._opengl_check.isChecked(),
            immersive_mode=self._immersive_check.isChecked(),
            reduce_motion=self._reduce_motion_check.isChecked(),
            camera_id=str(self._cam_combo.currentData() or ""),
            gesture_profile=self._gesture_profile_combo.currentText() or "default",
            virtual_mouse_enabled=self._vmouse_check.isChecked(),
            gesture_require_raise_hold=self._raise_hold_check.isChecked(),
            gesture_mirror_x=self._mirror_check.isChecked(),
            mouse_sensitivity=self._sens_slider.value() / 100.0,
            mouse_smoothing=self._smooth_slider.value() / 100.0,
            gesture_min_confidence=self._conf_slider.value() / 100.0,
        )
        note = self._assistant.reload_settings(updated, apply_startup=startup_changed)
        if note:
            QMessageBox.information(self, "Windows Startup / Settings", note)
        self.accept()
