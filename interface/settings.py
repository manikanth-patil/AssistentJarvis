"""Settings dialog for API key security, PIN auth, approved folders, voice setup, and audit logs."""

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
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core.assistant import JarvisAssistant
from interface.theme import THEME, detect_windows_reduce_motion


class SettingsDialog(QDialog):
    """Modal configuration and security center for JARVIS Desktop."""

    def __init__(self, assistant: JarvisAssistant, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._assistant = assistant
        self.setWindowTitle("JARVIS Configuration, Security & Memory")
        self.resize(680, 760)
        self.setStyleSheet(
            f"""
            QDialog {{ background-color: {THEME.bg_void}; color: {THEME.text_primary}; font-family: 'Segoe UI'; }}
            QGroupBox {{
                border: 1px solid {THEME.border_subtle};
                border-radius: 8px;
                margin-top: 12px;
                padding: 10px;
                color: {THEME.cyan};
                font-weight: bold;
            }}
            QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; }}
            QLineEdit, QComboBox, QListWidget {{
                background-color: {THEME.bg_input};
                color: {THEME.text_primary};
                border: 1px solid {THEME.border_subtle};
                border-radius: 5px;
                padding: 6px;
            }}
            QPushButton {{
                background-color: {THEME.bg_button};
                color: {THEME.text_primary};
                border: 1px solid {THEME.cyan};
                border-radius: 5px;
                padding: 6px 12px;
            }}
            QPushButton:hover {{ background-color: {THEME.cyan}; color: {THEME.bg_void}; }}
            """
        )

        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        root = QVBoxLayout(content)
        settings = self._assistant.settings

        # 1. Authentication & Security Controls
        sec_group = QGroupBox("Security, PIN Authentication & Windows Hello")
        sec_form = QFormLayout(sec_group)

        pin_status_text = "Configured (salted scrypt hash)" if self._assistant.auth.is_pin_configured() else "Not configured (Required for restricted/dangerous tools)"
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

        self._req_pin_check = QCheckBox("Require active PIN session for restricted actions")
        self._req_pin_check.setChecked(settings.require_pin_for_restricted)
        sec_form.addRow(self._req_pin_check)

        reset_note = QLabel("To reset a forgotten PIN, close JARVIS and delete data\\auth_pin.json.")
        reset_note.setStyleSheet(f"color: {THEME.text_muted}; font-size: 11px;")
        sec_form.addRow("PIN Recovery:", reset_note)
        root.addWidget(sec_group)

        # 2. Gemini API & Security (Windows DPAPI)
        ai_group = QGroupBox("Gemini AI Brain (DPAPI Encrypted Key)")
        ai_form = QFormLayout(ai_group)

        self._api_status = QLabel("Configured (encrypted via Windows DPAPI)" if self._assistant.config.has_api_key() else "Not set")
        ai_form.addRow("Key Status:", self._api_status)

        key_row = QHBoxLayout()
        self._api_key_input = QLineEdit()
        self._api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key_input.setPlaceholderText("Enter new Gemini API key (leave blank to keep existing)")
        key_row.addWidget(self._api_key_input, 1)

        remove_key_btn = QPushButton("Remove Key")
        remove_key_btn.clicked.connect(self._remove_api_key)
        key_row.addWidget(remove_key_btn)
        ai_form.addRow("Gemini API Key:", key_row)

        self._model_combo = QComboBox()
        self._model_combo.setEditable(True)
        for model_name in ("gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"):
            self._model_combo.addItem(model_name)
        self._model_combo.setCurrentText(settings.gemini_model)
        ai_form.addRow("Gemini Model:", self._model_combo)
        root.addWidget(ai_group)

        # 3. Voice & Wake Word Configuration
        voice_group = QGroupBox("Voice, Wake Word & Audio")
        voice_form = QFormLayout(voice_group)

        self._wake_check = QCheckBox("Enable continuous 'Jarvis' wake-word detection")
        self._wake_check.setChecked(settings.wake_word_enabled)
        voice_form.addRow(self._wake_check)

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
        root.addWidget(voice_group)

        # 4. Approved Folders, Projects & Background Startup
        sys_group = QGroupBox("Approved File Roots, Projects & Background Behavior")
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
        self._projects_input.setPlaceholderText("Project directories separated by ; (must be inside approved directories)")
        proj_row.addWidget(self._projects_input, 1)
        add_dir_btn = QPushButton("Add Project Root")
        add_dir_btn.clicked.connect(self._browse_project_dir)
        proj_row.addWidget(add_dir_btn)
        sys_layout.addLayout(proj_row)

        self._tray_check = QCheckBox("Minimize to system tray when closing window")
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
        root.addWidget(sys_group)

        # 5. Long-Term Memory Management
        mem_group = QGroupBox("Stored SQLite Memories (Inspect / Delete)")
        mem_layout = QVBoxLayout(mem_group)
        self._memory_list = QListWidget()
        self._refresh_memory_list()
        mem_layout.addWidget(self._memory_list)

        mem_btns = QHBoxLayout()
        del_mem_btn = QPushButton("Delete Selected Memory")
        del_mem_btn.clicked.connect(self._delete_selected_memory)
        refresh_mem_btn = QPushButton("Refresh")
        refresh_mem_btn.clicked.connect(self._refresh_memory_list)
        mem_btns.addWidget(del_mem_btn)
        mem_btns.addWidget(refresh_mem_btn)
        mem_btns.addStretch(1)
        mem_layout.addLayout(mem_btns)
        root.addWidget(mem_group)

        # 6. Recent Security Event Log
        audit_group = QGroupBox("Security Audit Events (Latest 25)")
        audit_layout = QVBoxLayout(audit_group)
        self._audit_list = QListWidget()
        self._refresh_audit_list()
        audit_layout.addWidget(self._audit_list)
        root.addWidget(audit_group)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel_btn = QPushButton("Cancel")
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
            gemini_model=self._model_combo.currentText().strip() or "gemini-2.5-flash",
            wake_word_enabled=self._wake_check.isChecked(),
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
            reduce_motion=self._reduce_motion_check.isChecked(),
        )
        note = self._assistant.reload_settings(updated, apply_startup=startup_changed)
        if note:
            QMessageBox.information(self, "Windows Startup / Settings", note)
        self.accept()
