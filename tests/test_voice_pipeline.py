"""Tests for voice audio guards, WAV framing, STT validation, and end-to-end wake-word flow."""

import json
import time

from ai.gemini_client import GeminiClient
from core.assistant import JarvisAssistant
from core.auth import PinAuthManager
from core.security_monitor import SecurityMonitor
from config.settings import ConfigManager
from memory.memory_manager import MemoryManager
from voice.audio_manager import AudioManager
from voice.speech_recognition import SpeechRecognizer, TranscriptionResult
from voice.wake_word import WakeWordEngine


class _FakeWakeWord:
    active_engine_name = "mock_wake"

    def start(self):
        return "mock_wake"

    def stop(self):
        pass


class _FakeSTT:
    def __init__(self, audio_manager, reply_text="check battery"):
        self.audio_manager = audio_manager
        self.preferred_engine = "mock"
        self.whisper_model_size = "tiny.en"
        self.active_engine = "mock"
        self._reply_text = reply_text

    def listen_and_transcribe(self, max_duration_sec=8.0, on_rms=None):
        return TranscriptionResult(ok=True, text=self._reply_text, engine="mock")


class _FakeTTS:
    def __init__(self, audio_manager):
        self.audio_manager = audio_manager
        self.spoken = []

    def update_config(self, **_kwargs):
        pass

    def list_voices(self):
        return []

    def speak(self, text, on_done=None, interrupt=True):
        self.audio_manager.set_speaking(True)
        self.spoken.append(text)
        self.audio_manager.set_speaking(False)
        if on_done:
            on_done()

    def stop(self):
        pass

    def shutdown(self):
        pass


def test_audio_wav_and_self_trigger_cooldown():
    audio = AudioManager()
    wav_data = AudioManager.pcm_to_wav_bytes(b"\x00\x01" * 160, sample_rate=16000)
    assert wav_data[:4] == b"RIFF"
    assert wav_data[8:12] == b"WAVE"

    audio.set_speaking(True)
    assert audio.is_speaking_or_cooling_down(1.3) is True
    audio.set_speaking(False)
    assert audio.is_speaking_or_cooling_down(1.3) is True

    wake = WakeWordEngine(audio_manager=audio, on_wake=lambda _w: None)
    assert wake._can_trigger() is False  # Blocked while TTS recently spoke.


def test_stt_empty_audio_handling():
    audio = AudioManager()
    stt = SpeechRecognizer(audio_manager=audio, preferred_engine="windows_sapi")
    empty = stt.transcribe_pcm(b"")
    assert empty.ok is False


def test_end_to_end_wake_word_to_tts_pipeline(tmp_path):
    cfg = ConfigManager(settings_path=tmp_path / "settings.json", secret_path=tmp_path / "key.dpapi")
    mem = MemoryManager(db_path=tmp_path / "jarvis.db")
    audio = AudioManager()
    fake_tts = _FakeTTS(audio)
    fake_stt = _FakeSTT(audio, reply_text="thank you")
    gemini = GeminiClient(
        api_key_provider=lambda: "TEST",
        transport=lambda _u, _h, _p, _t: (200, json.dumps({"candidates": []})),
    )

    assistant = JarvisAssistant(
        config_manager=cfg,
        memory_manager=mem,
        gemini_client=gemini,
        audio_manager=audio,
        wake_word_engine=_FakeWakeWord(),
        speech_recognizer=fake_stt,
        tts_engine=fake_tts,
        security_monitor=SecurityMonitor(log_path=tmp_path / "sec.log"),
        auth_manager=PinAuthManager(auth_file=tmp_path / "auth.json"),
    )

    events = []
    assistant.bind_ui_callbacks(
        on_state=lambda s: events.append(("state", s)),
        on_message=lambda r, m: events.append(("msg", r, m)),
    )

    assistant._on_wake_word_detected("Jarvis")
    deadline = time.monotonic() + 3.0
    while len(fake_tts.spoken) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)

    assert fake_tts.spoken[0] == "Yes, sir?"
    assert fake_tts.spoken[1] == "You're welcome, sir."
    assistant.shutdown()
