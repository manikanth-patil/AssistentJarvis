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
from core.intent_parser import IntentParser, strip_wake_prefix
from core.permissions import PermissionManager, PermissionRequest
from core.security_monitor import SecurityMonitor
from core.task_planner import ExecutionOutcome, TaskPlanner
from core.tool_manager import ToolManager
from memory.memory_manager import MemoryManager
from voice.audio_manager import AudioManager, AudioStatus
from voice.speech_recognition import SpeechRecognizer
from voice.text_to_speech import TextToSpeechEngine
from voice.wake_word import WakeWordEngine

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
    ) -> None:
        self.config = config_manager or ConfigManager()
        self.settings: JarvisSettings = self.config.load_settings()
        self.memory = memory_manager or MemoryManager()
        self.security_monitor = security_monitor or SecurityMonitor()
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

        self.audio = audio_manager or AudioManager()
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
                )
            except Exception as exc:
                logger.warning("Speech recognition init degraded cleanly: %s", exc)
                self._startup_warnings.append(f"STT unavailable: {exc}")
                self.stt = SpeechRecognizer(audio_manager=self.audio, preferred_engine="windows_sapi")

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
        self.tools = ToolManager(
            permissions=self.permissions,
            apps=self.apps,
            files=self.files,
            windows=self.windows,
            browser=self.browser,
            dev_tools=self.dev_tools,
            memory=self.memory,
            security_monitor=self.security_monitor,
        )
        self.planner = TaskPlanner(
            intent_parser=IntentParser(),
            tool_manager=self.tools,
            gemini_client=self.gemini,
            memory_manager=self.memory,
            conversation=self.conversation,
            user_title=self.settings.user_title,
            security_monitor=self.security_monitor,
        )

        self._state = "IDLE"
        self._busy_lock = threading.Lock()
        self._state_listener: Optional[Callable[[str], None]] = None
        self._message_listener: Optional[Callable[[str, str], None]] = None
        self._status_note_listener: Optional[Callable[[str], None]] = None
        self._rms_listener: Optional[Callable[[float], None]] = None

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
    ) -> None:
        """Attach UI observers, confirmation prompt, and PIN challenge handler."""
        self._state_listener = on_state
        self._message_listener = on_message
        self._status_note_listener = on_status_note
        self._rms_listener = on_rms
        if on_confirmer is not None:
            self.permissions.set_confirmer(on_confirmer)
        if on_auth_challenge is not None:
            self.auth.set_challenge_handler(on_auth_challenge)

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

    def emergency_stop(self, reason: str = "User triggered Emergency Stop.") -> None:
        """Immediately halt wake-word listening, mic capture, TTS output, and lock automation."""
        self.security_monitor.trigger_emergency_stop(reason)
        self.wake_word.stop()
        self.audio.set_paused(True)
        self.tts.stop()
        self.auth.lock_session()
        self._set_state("ERROR")
        self._emit_status_note("EMERGENCY STOP ENGAGED - Automation & Voice Halted")
        self._emit_message("assistant", "Emergency stop engaged. Voice listening and computer automation are halted.")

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

    def process_user_text(self, text: str, speak_reply: bool = True) -> ExecutionOutcome:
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
        self.conversation.add_turn("user", cleaned)
        self.memory.save_message("user", cleaned)

        self._set_state("THINKING")
        outcome = self.planner.handle_instruction(cleaned)

        self.conversation.add_turn("assistant", outcome.reply)
        self.memory.save_message("assistant", outcome.reply)
        self._emit_message("assistant", outcome.reply)

        if speak_reply and outcome.reply:
            self._set_state("SPEAKING")
            self.tts.speak(
                outcome.reply,
                on_done=lambda: self._set_state("IDLE"),
                interrupt=True,
            )
        else:
            self._set_state("IDLE" if outcome.ok else "ERROR")
        return outcome

    def trigger_manual_listen(self) -> None:
        """Capture one spoken command from the microphone on demand and process it."""
        if self.security_monitor.is_emergency_stopped():
            self._emit_status_note("Emergency stop is active. Reset it first.")
            return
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
                self._emit_message("assistant", f"Yes, {self.settings.user_title}?")
                self.tts.speak(f"Yes, {self.settings.user_title}?", on_done=ack_done.set, interrupt=True)
                ack_done.wait(timeout=3.5)

            self._set_state("LISTENING")
            stt_res = self.stt.listen_and_transcribe(max_duration_sec=8.0, on_rms=self._rms_listener)
            if not stt_res.ok or not stt_res.text:
                msg = stt_res.error or "I didn't catch that, sir."
                self._emit_status_note(msg)
                self._set_state("IDLE")
                return

            self.process_user_text(stt_res.text, speak_reply=True)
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
        self.stt.preferred_engine = updated.stt_engine
        self.stt.whisper_model_size = updated.whisper_model_size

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

    def shutdown(self) -> None:
        """Cleanly stop wake-word listener and speech synthesizer threads."""
        self.wake_word.stop()
        self.tts.shutdown()
