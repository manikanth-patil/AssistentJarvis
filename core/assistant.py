"""Top-level JARVIS Desktop coordinator binding auth, security monitoring, voice, AI, tools, and memory."""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

from ai.conversation import ConversationBuffer
from ai.gemini_client import GeminiClient
from automation.applications import ApplicationController
from automation.browser import BrowserController
from automation.developer_tools import DeveloperTools
from automation.files import FileManager
from automation.windows_control import WindowsController
from config.settings import ConfigManager, JarvisSettings
from core.auth import AuthRequest, PinAuthManager
from core.automation_engine import AutomationEngine
from core.context_manager import ContextManager
from core.intent_parser import IntentParser, strip_wake_prefix
from core.nexus_events import NexusEventBus
from core.permissions import PermissionManager, PermissionRequest
from core.proactive import ProactiveMonitor
from core.security_monitor import SecurityMonitor
from core.system_monitor import SystemMonitorService
from core.task_planner import ExecutionOutcome, TaskPlanner
from core.tool_manager import ToolManager
from core.workflow_engine import WorkflowEngine
from memory.memory_manager import MemoryManager
from voice.audio_manager import AudioManager, AudioStatus
from voice.speech_recognition import SpeechRecognizer
from voice.system_audio import SystemAudioListener, SystemAudioStatus
from voice.text_to_speech import TextToSpeechEngine
from voice.wake_word import WakeWordEngine
from vision.gesture_controller import GestureController, GestureControllerStatus

logger = logging.getLogger("jarvis.core.assistant")

_STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_STARTUP_APP_NAME = "JarvisDesktopAssistant"


def set_windows_startup(enabled: bool, script_path: Optional[Path] = None) -> tuple[bool, str]:
    """Enable or disable automatic launch on Windows login via HKCU Run registry key."""
    try:
        import winreg
    except ImportError:
        return False, "Windows startup registry integration is only available on Windows."

    target = script_path or (Path(__file__).resolve().parent.parent / "main.py")
    python_exe = Path(sys.executable)
    pythonw = python_exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else python_exe
    command = f'"{runner}" "{target}" --minimized'

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, _STARTUP_APP_NAME, 0, winreg.REG_SZ, command)
                return True, "Configured JARVIS to start automatically with Windows."
            try:
                winreg.DeleteValue(key, _STARTUP_APP_NAME)
            except FileNotFoundError:
                pass
            return True, "Removed JARVIS from Windows startup."
    except OSError as exc:
        return False, f"Could not update Windows startup entry: {exc}"


class JarvisAssistant:
    """Hardened central coordinator for text/voice interactions, auth, emergency stop, and shutdown."""

    def __init__(
        self,
        config_manager: Optional[ConfigManager] = None,
        memory_manager: Optional[MemoryManager] = None,
        gemini_client: Optional[GeminiClient] = None,
        audio_manager: Optional[AudioManager] = None,
        wake_word_engine: Optional[WakeWordEngine] = None,
        speech_recognizer: Optional[SpeechRecognizer] = None,
        tts_engine: Optional[TextToSpeechEngine] = None,
        app_controller: Optional[ApplicationController] = None,
        file_manager: Optional[FileManager] = None,
        windows_controller: Optional[WindowsController] = None,
        browser_controller: Optional[BrowserController] = None,
        security_monitor: Optional[SecurityMonitor] = None,
        auth_manager: Optional[PinAuthManager] = None,
        system_audio_listener: Optional[SystemAudioListener] = None,
        gesture_controller: Optional[GestureController] = None,
    ) -> None:
        self.config = config_manager or ConfigManager()
        self.settings: JarvisSettings = self.config.load_settings()
        self.memory = memory_manager or MemoryManager()
        self.security_monitor = security_monitor or SecurityMonitor()
        self.event_bus = NexusEventBus()
        self.system_monitor = SystemMonitorService()
        self.auth = auth_manager or PinAuthManager(
            security_monitor=self.security_monitor,
            reauth_ttl_seconds=self.settings.restricted_reauth_ttl_seconds,
            windows_hello_enabled=self.settings.windows_hello_enabled,
        )

        self.conversation = ConversationBuffer(max_turns=20)
        self._load_recent_history_into_buffer()

        self.permissions = PermissionManager(
            auth_manager=self.auth,
            security_monitor=self.security_monitor,
            require_auth_for_restricted=self.settings.require_pin_for_restricted,
        )
        self.gemini = gemini_client or GeminiClient(
            api_key_provider=self.config.get_api_key,
            model=self.settings.gemini_model,
        )

        self.audio = audio_manager or AudioManager(input_device_index=self.settings.mic_device_index)
        self.system_audio = system_audio_listener or SystemAudioListener(
            max_buffer_seconds=float(self.settings.system_audio_buffer_seconds)
        )
        self._startup_warnings: list[str] = []

        if tts_engine is not None:
            self.tts = tts_engine
        else:
            try:
                self.tts = TextToSpeechEngine(
                    audio_manager=self.audio,
                    preferred_engine=self.settings.tts_engine,
                    voice_name=self.settings.tts_voice,
                    rate=self.settings.tts_rate,
                    volume=self.settings.tts_volume,
                    piper_model_path=self.settings.piper_model_path,
                )
            except Exception as exc:
                logger.warning("TTS init degraded cleanly: %s", exc)
                self._startup_warnings.append(f"TTS unavailable: {exc}")
                self.tts = TextToSpeechEngine(audio_manager=self.audio, preferred_engine="none")

        if speech_recognizer is not None:
            self.stt = speech_recognizer
        else:
            try:
                self.stt = SpeechRecognizer(
                    audio_manager=self.audio,
                    preferred_engine=self.settings.stt_engine,
                    whisper_model_size=self.settings.whisper_model_size,
                    language=self.settings.speech_locale,
                )
            except Exception as exc:
                logger.warning("Speech recognition init degraded cleanly: %s", exc)
                self._startup_warnings.append(f"STT unavailable: {exc}")
                self.stt = SpeechRecognizer(audio_manager=self.audio, preferred_engine="windows_sapi", language=self.settings.speech_locale)

        if wake_word_engine is not None:
            self.wake_word = wake_word_engine
        else:
            try:
                self.wake_word = WakeWordEngine(
                    audio_manager=self.audio,
                    on_wake=self._on_wake_word_detected,
                    engine_preference=self.settings.wake_word_engine,
                    threshold=self.settings.wake_word_threshold,
                    on_status=self._emit_status_note,
                )
            except Exception as exc:
                logger.warning("Wake-word init degraded cleanly: %s", exc)
                self._startup_warnings.append(f"Wake-word unavailable: {exc}")
                self.wake_word = WakeWordEngine(
                    audio_manager=self.audio,
                    on_wake=self._on_wake_word_detected,
                    engine_preference="disabled",
                )

        self.apps = app_controller or ApplicationController()
        self.files = file_manager or FileManager(
            approved_dirs_provider=lambda: self.settings.approved_directories,
            security_monitor=self.security_monitor,
        )
        self.windows = windows_controller or WindowsController()
        self.browser = browser_controller or BrowserController(
            gemini_client=self.gemini,
            security_monitor=self.security_monitor,
        )
        self.dev_tools = DeveloperTools(
            project_dirs_provider=lambda: self.settings.project_directories,
            app_controller=self.apps,
            file_manager=self.files,
            gemini_client=self.gemini,
            security_monitor=self.security_monitor,
        )
        self.automation = AutomationEngine(
            windows=self.windows,
            apps=self.apps,
            dev_tools=self.dev_tools,
            security_monitor=self.security_monitor,
            on_reminder_fire=self._on_reminder_triggered,
        )
        self.automation.set_stop_system_audio_callback(self.system_audio.disable)
        self.proactive = ProactiveMonitor(
            memory=self.memory,
            on_suggestion=self._on_proactive_suggestion,
            enabled=self.settings.proactive_enabled,
        )
        self.proactive.start()
        self.gesture = gesture_controller or GestureController(security_monitor=self.security_monitor)
        self._apply_gesture_settings(self.settings)
        self.gesture.set_action_dispatcher(self._dispatch_gesture_action)

        self.tools = ToolManager(
            permissions=self.permissions,
            apps=self.apps,
            files=self.files,
            windows=self.windows,
            browser=self.browser,
            dev_tools=self.dev_tools,
            memory=self.memory,
            security_monitor=self.security_monitor,
            automation_engine=self.automation,
            event_bus=self.event_bus,
            on_visibility_change=self._emit_visibility_change,
            on_lock_session=self.auth.lock_session,
            system_audio=self.system_audio,
            gemini_client=self.gemini,
            speech_recognizer=self.stt,
            on_mic_pause=self.pause_listening,
            gesture_controller=self.gesture,
            system_monitor_service=self.system_monitor,
            on_ui_mode_change=self._emit_ui_mode_change,
        )
        self.workflow_engine = WorkflowEngine(tool_manager=self.tools, event_bus=self.event_bus)
        self.context = ContextManager()
        self.planner = TaskPlanner(
            intent_parser=IntentParser(),
            tool_manager=self.tools,
            gemini_client=self.gemini,
            memory_manager=self.memory,
            conversation=self.conversation,
            user_title=self.settings.user_title,
            security_monitor=self.security_monitor,
            event_bus=self.event_bus,
            context_manager=self.context,
        )

        self._state = "IDLE"
        self._busy_lock = threading.Lock()
        self._state_listener: Optional[Callable[[str], None]] = None
        self._message_listener: Optional[Callable[[str, str], None]] = None
        self._status_note_listener: Optional[Callable[[str], None]] = None
        self._rms_listener: Optional[Callable[[float], None]] = None
        self._visibility_listener: Optional[Callable[[bool], None]] = None
        self._ui_mode_listener: Optional[Callable[[str], None]] = None

    def _load_recent_history_into_buffer(self) -> None:
        for msg in self.memory.get_recent_messages(limit=16):
            self.conversation.add_turn(msg.role, msg.content)

    def bind_ui_callbacks(
        self,
        on_state: Optional[Callable[[str], None]] = None,
        on_message: Optional[Callable[[str, str], None]] = None,
        on_status_note: Optional[Callable[[str], None]] = None,
        on_confirmer: Optional[Callable[[PermissionRequest], bool]] = None,
        on_rms: Optional[Callable[[float], None]] = None,
        on_auth_challenge: Optional[Callable[[AuthRequest], Optional[str]]] = None,
        on_visibility_change: Optional[Callable[[bool], None]] = None,
        on_gesture_status: Optional[Callable[[GestureControllerStatus], None]] = None,
        on_ui_mode_change: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Attach UI observers, confirmation prompt, visibility control, and PIN challenge handler."""
        self._state_listener = on_state
        self._message_listener = on_message
        self._status_note_listener = on_status_note
        self._rms_listener = on_rms
        if on_visibility_change is not None:
            self._visibility_listener = on_visibility_change
        if on_ui_mode_change is not None:
            self._ui_mode_listener = on_ui_mode_change
        if on_confirmer is not None:
            self.permissions.set_confirmer(on_confirmer)
        if on_auth_challenge is not None:
            self.auth.set_challenge_handler(on_auth_challenge)
        if on_gesture_status is not None:
            self.gesture.set_status_callback(on_gesture_status)

    def _emit_visibility_change(self, show: bool) -> None:
        if self._visibility_listener:
            self._visibility_listener(show)

    def _emit_ui_mode_change(self, mode: str) -> None:
        if self._ui_mode_listener:
            self._ui_mode_listener(mode)

    def authenticate_session_once(self, reason: str = "Unlock JARVIS Desktop session") -> tuple[bool, str]:
        """Prompt for PIN once on startup/session begin without affecting subsequent normal commands."""
        res = self.auth.ensure_session_authenticated(reason=reason)
        return res.ok, res.message

    def _set_state(self, state: str) -> None:
        self._state = state
        if self._state_listener:
            self._state_listener(state)

    def _emit_message(self, role: str, text: str) -> None:
        if self._message_listener:
            self._message_listener(role, text)

    def _emit_status_note(self, text: str) -> None:
        if self._status_note_listener:
            self._status_note_listener(text)

    def _apply_gesture_settings(self, cfg: JarvisSettings) -> None:
        if getattr(cfg, "camera_id", ""):
            self.gesture.camera.select_camera(cfg.camera_id)
        self.gesture.recognizer.calibration.min_confidence = float(getattr(cfg, "gesture_min_confidence", 0.72))
        self.gesture.recognizer.calibration.mirror_x = bool(getattr(cfg, "gesture_mirror_x", True))
        self.gesture.recognizer.calibration.require_activation_hold = bool(getattr(cfg, "gesture_require_raise_hold", True))
        self.gesture.mouse.recalibrate(
            sensitivity=float(getattr(cfg, "mouse_sensitivity", 1.25)),
            smoothing=float(getattr(cfg, "mouse_smoothing", 0.65)),
        )
        self.gesture.set_profile(str(getattr(cfg, "gesture_profile", "default") or "default"))
        if self.gesture.get_status().camera_active:
            self.gesture.set_virtual_mouse_enabled(bool(getattr(cfg, "virtual_mouse_enabled", False)))

    def _dispatch_gesture_action(self, action_key: str, _gesture_name: str) -> tuple[bool, str]:
        """Execute gesture actions strictly through security-checked tools and session state."""
        if self.security_monitor.is_emergency_stopped():
            return False, "Blocked: Emergency stop active."
        if action_key == "pause_interaction":
            self.pause_listening(True)
            self.event_bus.request_pause()
            self._emit_status_note("Interaction paused by hand gesture")
            return True, "Paused microphone and active automation."
        if action_key == "stop_current_task":
            self.event_bus.request_cancel()
            self.tts.stop()
            self._emit_status_note("Current task stopped by closed-fist gesture")
            return True, "Stopped active task / speech."
        if action_key == "previous_media":
            res = self.tools.execute("media_control", {"action": "previous"}, instruction="Gesture: previous media")
            return res.ok, res.message
        if action_key == "next_media":
            res = self.tools.execute("media_control", {"action": "next"}, instruction="Gesture: next media")
            return res.ok, res.message
        if action_key == "show_desktop":
            res = self.tools.execute("show_desktop", {}, instruction="Gesture: show desktop")
            return res.ok, res.message
        return False, f"Unmapped gesture action '{action_key}'"

    def emergency_stop(self, reason: str = "User triggered Emergency Stop.") -> None:
        """Immediately halt wake-word listening, mic capture, TTS output, camera gestures, timers, and lock automation."""
        self.security_monitor.trigger_emergency_stop(reason)
        self.event_bus.request_cancel()
        self.automation.cancel_all_reminders()
        self.gesture.emergency_stop()
        self.wake_word.stop()
        self.audio.set_paused(True)
        self.tts.stop()
        self.auth.lock_session()
        self._set_state("ERROR")
        self._emit_status_note("EMERGENCY STOP ENGAGED - Automation & Voice Halted")
        self._emit_message("assistant", "Emergency stop engaged. Voice listening and computer automation are halted.")

    def _on_reminder_triggered(self, label: str) -> None:
        note = f"Reminder, {self.settings.user_title}: {label}"
        self._emit_message("assistant", note)
        self._emit_status_note(f"Reminder: {label}")
        self.tts.speak(note, on_done=lambda: self._set_state("IDLE"), interrupt=False)

    def reset_emergency_stop(self) -> tuple[bool, str]:
        """Clear emergency stop only after fresh authentication."""
        if self.auth.is_pin_configured():
            res = self.auth.require_authentication("Reset JARVIS Emergency Stop", force_fresh=True)
            if not res.ok:
                return False, res.message
        self.security_monitor.clear_emergency_stop()
        self.audio.set_paused(False)
        if self.settings.wake_word_enabled:
            self.start_background_voice()
        self._set_state("IDLE")
        self._emit_status_note("Emergency stop cleared; systems standing by.")
        return True, "Emergency stop cleared."

    def start_background_voice(self) -> str:
        """Start wake-word listener gracefully; degrade to typed/push-to-talk if unavailable."""
        if self.security_monitor.is_emergency_stopped():
            self._emit_status_note("Emergency stop active (voice disabled)")
            return "emergency_stopped"
        if not self.settings.wake_word_enabled:
            self._emit_status_note("Push-to-talk / typed mode (wake word off)")
            return "disabled"
        try:
            ok, mic_name = self.audio.probe_microphone()
        except Exception as exc:
            logger.warning("Microphone probe failed: %s", exc)
            self._emit_status_note("Typed mode active (microphone unavailable)")
            return "no_mic"
        if not ok:
            self._emit_status_note(f"Typed mode active ({mic_name})")
            return "no_mic"
        try:
            engine = self.wake_word.start()
        except Exception as exc:
            logger.warning("Wake-word start failed: %s", exc)
            self._emit_status_note("Push-to-talk / typed mode (wake word unavailable)")
            return "unavailable"
        if engine in {"unavailable", "stopped"}:
            self._emit_status_note("Push-to-talk / typed mode (no wake engine)")
        else:
            self._emit_status_note(f"Wake word active ({engine})")
        return engine

    def get_startup_diagnostics(self) -> dict[str, object]:
        """Collect real local subsystem status for boot sequence and telemetry."""
        try:
            mic_ok, mic_name = self.audio.probe_microphone()
        except Exception as exc:
            mic_ok, mic_name = False, str(exc)
        return {
            "pin_configured": self.auth.is_pin_configured(),
            "session_unlocked": self.auth.is_session_unlocked(),
            "mic_ok": mic_ok,
            "mic_name": mic_name,
            "wake_engine": getattr(self.wake_word, "active_engine_name", "stopped"),
            "stt_engine": getattr(self.stt, "active_engine", "windows_sapi"),
            "gemini_ready": self.config.has_api_key(),
            "security_log": str(getattr(self.security_monitor, "_log_path", "")),
            "warnings": list(self._startup_warnings),
        }

    def pause_listening(self, paused: bool) -> None:
        """Pause or resume microphone capture and wake-word monitoring."""
        if not paused and self.security_monitor.is_emergency_stopped():
            self._emit_status_note("Reset Emergency Stop before resuming microphone.")
            return
        self.audio.set_paused(paused)
        self._emit_status_note("Microphone paused" if paused else f"Listening ({self.wake_word.active_engine_name})")

    def stop_speaking(self) -> None:
        """Interrupt active speech output if supported by the TTS engine."""
        self.tts.stop()
        if self._state == "SPEAKING":
            self._set_state("IDLE")

    def process_user_text(self, text: str, speak_reply: bool = True, from_voice: bool = False) -> ExecutionOutcome:
        """Handle a text command or transcribed voice query synchronously."""
        cleaned = text.strip()
        if not cleaned:
            return ExecutionOutcome(reply="", ok=True)

        norm_cmd = strip_wake_prefix(cleaned).lower().strip(" .?!")
        if norm_cmd in {"emergency stop", "kill switch", "stop all automation", "halt everything"}:
            self.emergency_stop("Triggered via command.")
            return ExecutionOutcome(reply="Emergency stop engaged. Voice and automation halted.", ok=True)

        if self.security_monitor.is_emergency_stopped():
            msg = "Emergency stop is active. Reset Emergency Stop (requires authentication) before continuing."
            self._emit_message("assistant", msg)
            return ExecutionOutcome(reply=msg, ok=False)

        self._emit_message("user", cleaned)
        self.memory.save_message("user", cleaned)

        self._set_state("THINKING")
        self._emit_status_note("Processing request...")
        try:
            outcome = self.planner.handle_instruction(cleaned, from_voice=from_voice, on_state=self._set_state)
        except Exception as exc:
            logger.exception("Unhandled error processing user command: %s", cleaned[:120])
            outcome = ExecutionOutcome(
                reply=f"Error processing command ({type(exc).__name__}): {exc}",
                ok=False,
            )

        reply_text = outcome.reply.strip() if outcome.reply else "Done, sir."
        self.conversation.add_turn("user", cleaned)
        self.conversation.add_turn("assistant", reply_text)
        self.memory.save_message("assistant", reply_text)
        self._emit_message("assistant", reply_text)
        self._emit_status_note("Ready" if outcome.ok else f"Error: {reply_text[:80]}")

        if speak_reply and reply_text:
            self._set_state("SPEAKING")
            try:
                self.tts.speak(
                    reply_text,
                    on_done=lambda: self._set_state("IDLE" if outcome.ok else "ERROR"),
                    interrupt=True,
                )
            except Exception as exc:
                logger.exception("TTS playback failed after command")
                self._set_state("IDLE" if outcome.ok else "ERROR")
        else:
            self._set_state("IDLE" if outcome.ok else "ERROR")
        return outcome

    def _on_proactive_suggestion(self, suggestion: str) -> None:
        self._emit_status_note(suggestion)
        self._emit_message("assistant", suggestion)

    def trigger_manual_listen(self) -> None:
        """Capture one spoken command on demand, immediately interrupting TTS playback if active."""
        if self.security_monitor.is_emergency_stopped():
            self._emit_status_note("Emergency stop is active. Reset it first.")
            return
        if self._state == "SPEAKING" or self.audio.is_speaking_or_cooling_down(0.4):
            self.tts.stop()
        threading.Thread(target=self._listen_and_respond_flow, args=(False,), daemon=True).start()

    def _on_wake_word_detected(self, phrase: str) -> None:
        if self.security_monitor.is_emergency_stopped():
            return
        logger.info("Wake word triggered (%s)", phrase)
        threading.Thread(target=self._listen_and_respond_flow, args=(True,), daemon=True).start()

    def _listen_and_respond_flow(self, from_wake_word: bool) -> None:
        if self.security_monitor.is_emergency_stopped():
            return
        if not self._busy_lock.acquire(blocking=False):
            return
        try:
            if from_wake_word:
                ack_done = threading.Event()
                self._set_state("SPEAKING")
                wake_ack = f"Yes, {self.settings.user_title or 'sir'}?"
                self._emit_message("assistant", wake_ack)
                self.tts.speak(wake_ack, on_done=ack_done.set, interrupt=True)
                ack_done.wait(timeout=3.5)

            self._set_state("LISTENING")
            self._emit_status_note("Listening for command…")
            stt_res = self.stt.listen_and_transcribe(max_duration_sec=8.0, on_rms=self._rms_listener)
            if not stt_res.ok or not stt_res.text:
                msg = stt_res.error or "I didn't catch that. Please try speaking again."
                self._emit_status_note(msg)
                if not from_wake_word:
                    self._emit_message("assistant", msg)
                    self._set_state("SPEAKING")
                    self.tts.speak(msg, on_done=lambda: self._set_state("IDLE"), interrupt=True)
                else:
                    self._set_state("IDLE")
                return

            self._emit_status_note(f"Heard: “{stt_res.text}”")
            self.process_user_text(stt_res.text, speak_reply=True, from_voice=True)
        except Exception as exc:
            logger.exception("Voice listen/respond cycle failed")
            self._emit_status_note(f"Voice error ({type(exc).__name__}): {exc}")
            self._emit_message("assistant", f"Voice pipeline error ({type(exc).__name__}): {exc}")
            self._set_state("IDLE")
        finally:
            self._busy_lock.release()

    def reload_settings(self, updated: JarvisSettings, apply_startup: bool = False) -> Optional[str]:
        """Persist updated settings after reauthentication for security-sensitive fields."""
        security_changed = (
            updated.approved_directories != self.settings.approved_directories
            or updated.windows_hello_enabled != self.settings.windows_hello_enabled
            or updated.require_pin_for_restricted != self.settings.require_pin_for_restricted
            or updated.restricted_reauth_ttl_seconds != self.settings.restricted_reauth_ttl_seconds
            or apply_startup
        )
        if security_changed and self.auth.is_pin_configured():
            res = self.auth.require_authentication("Modify JARVIS security settings", force_fresh=True)
            if not res.ok:
                self.security_monitor.record("SETTINGS_DENIED", f"Blocked unauthenticated settings update: {res.message}", severity="WARNING")
                return f"Settings update blocked: {res.message}"

        self.settings = updated
        self.config.save_settings(updated)
        self.gemini.model = updated.gemini_model
        self.auth.reauth_ttl_seconds = max(0, int(updated.restricted_reauth_ttl_seconds))
        self.auth.windows_hello_enabled = bool(updated.windows_hello_enabled)
        self.permissions.require_auth_for_restricted = bool(updated.require_pin_for_restricted)

        self.tts.update_config(
            preferred_engine=updated.tts_engine,
            voice_name=updated.tts_voice,
            rate=updated.tts_rate,
            volume=updated.tts_volume,
            piper_model_path=updated.piper_model_path,
        )
        self.audio.set_input_device(updated.mic_device_index)
        self.stt.preferred_engine = updated.stt_engine
        self.stt.whisper_model_size = updated.whisper_model_size
        self._apply_gesture_settings(updated)

        if updated.wake_word_enabled and not self.audio.is_paused() and not self.security_monitor.is_emergency_stopped():
            self.wake_word.start()
        elif not updated.wake_word_enabled:
            self.wake_word.stop()

        self.security_monitor.record("SETTINGS_UPDATED", "JARVIS settings saved.")
        if apply_startup:
            _, note = set_windows_startup(updated.start_with_windows)
            return note
        return None

    def get_audio_status(self) -> AudioStatus:
        return self.audio.get_status()

    def get_system_audio_status(self) -> SystemAudioStatus:
        return self.system_audio.get_status()

    def shutdown(self) -> None:
        """Cleanly cancel active tasks/reminders and stop proactive, camera, system-audio, wake-word, and TTS threads."""
        self.event_bus.request_cancel()
        self.proactive.stop()
        self.automation.cancel_all_reminders()
        self.gesture.stop()
        self.system_audio.disable()
        self.wake_word.stop()
        self.tts.shutdown()
