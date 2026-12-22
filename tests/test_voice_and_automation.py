"""Comprehensive mocked unit tests for audio, WASAPI loopback logic, voice, and expanded automation."""

from __future__ import annotations

import math
from pathlib import Path
import threading
import time

import numpy as np

from ai.gemini_client import GeminiClient
from automation.applications import ApplicationController
from automation.browser import BrowserController
from automation.developer_tools import DeveloperTools
from automation.files import FileManager
from automation.windows_control import WindowsController
from core.auth import PinAuthManager
from core.intent_parser import IntentParser
from core.nexus_events import NexusEventBus
from core.permissions import PermissionLevel, PermissionManager
from core.security_monitor import SecurityMonitor
from core.task_planner import TaskPlanner
from core.tool_manager import ToolManager
from ai.conversation import ConversationBuffer
from memory.memory_manager import MemoryManager
from voice.audio_manager import AudioManager
from voice.speech_recognition import SpeechRecognizer, TranscriptionResult
from voice.system_audio import SystemAudioListener, analyze_pcm16_16k, resample_to_16k_mono_pcm16
from voice.wake_word import WakeWordEngine


def _make_sine_pcm16(freq_hz: float = 440.0, seconds: float = 1.0, amp: float = 0.25) -> bytes:
    n = int(16000 * seconds)
    t = np.arange(n, dtype=np.float32) / 16000.0
    wave = amp * np.sin(2.0 * math.pi * freq_hz * t)
    return (wave * 32767.0).astype(np.int16).tobytes()


def test_resample_and_system_audio_classification() -> None:
    # 48kHz stereo float32 -> 16kHz mono int16
    t = np.arange(4800, dtype=np.float32) / 48000.0
    mono = 0.3 * np.sin(2.0 * math.pi * 440.0 * t)
    stereo = np.column_stack([mono, mono]).astype(np.float32).tobytes()
    out_pcm = resample_to_16k_mono_pcm16(stereo, src_rate=48000, channels=2, bits_per_sample=32, is_float=True)
    assert len(out_pcm) == 1600 * 2  # 0.1s * 16000Hz * 2 bytes

    # Silence detection
    silent_pcm = np.zeros(16000, dtype=np.int16).tobytes()
    res_sil = analyze_pcm16_16k(silent_pcm)
    assert res_sil.is_playing is False
    assert res_sil.classification == "silence"

    # Pure tone -> music / continuous media
    music_pcm = _make_sine_pcm16(440.0, seconds=1.2, amp=0.3)
    res_mus = analyze_pcm16_16k(music_pcm)
    assert res_mus.is_playing is True
    assert res_mus.classification == "music"
    assert "not configured locally" in res_mus.message.lower()

    # Broadband white noise -> noise
    rng = np.random.default_rng(42)
    noise = (rng.normal(0.0, 0.15, size=16000)).clip(-1.0, 1.0)
    noise_pcm = (noise * 32767.0).astype(np.int16).tobytes()
    res_noise = analyze_pcm16_16k(noise_pcm)
    assert res_noise.is_playing is True
    assert res_noise.classification == "noise"

    # Amplitude-modulated speech-band bursts -> speech
    t_s = np.arange(16000 * 2, dtype=np.float32) / 16000.0
    env = ((np.sin(2.0 * math.pi * 3.0 * t_s) > 0.1).astype(np.float32))
    speech_sig = env * 0.28 * np.sin(2.0 * math.pi * 650.0 * t_s)
    res_sp = analyze_pcm16_16k((speech_sig * 32767.0).astype(np.int16).tobytes())
    assert res_sp.is_playing is True
    assert res_sp.classification == "speech"


def test_system_audio_listener_bounded_enable_disable_and_privacy() -> None:
    tone = _make_sine_pcm16(440.0, seconds=1.0, amp=0.2)

    def mock_loopback(stop_ev: threading.Event, push_cb) -> str:
        push_cb(tone)
        stop_ev.wait(timeout=1.0)
        return "mock"

    listener = SystemAudioListener(max_buffer_seconds=4.0, stream_runner=mock_loopback)
    assert listener.is_enabled() is False

    ok, msg = listener.enable()
    assert ok is True
    assert "WASAPI loopback" in msg
    time.sleep(0.1)

    # Verify bounded RAM ring buffer caps at max_buffer_seconds (4s = 128000 bytes)
    for _ in range(8):
        listener.ingest_pcm_chunk(tone)
    assert len(listener.get_recent_pcm()) <= 4 * 16000 * 2

    analysis = listener.analyze_recent()
    assert analysis.is_playing is True
    assert analysis.classification == "music"

    ok_stop, _ = listener.disable()
    assert ok_stop is True
    assert listener.is_enabled() is False
    assert listener.get_recent_pcm() == b""


def test_wake_word_anti_feedback_and_stt_yes_no() -> None:
    audio = AudioManager()
    wake = WakeWordEngine(audio_manager=audio, on_wake=lambda _p: None, engine_preference="disabled")
    assert wake._can_trigger() is True
    assert wake._can_trigger() is False  # cooldown window active

    audio.set_speaking(True)
    wake._last_trigger_time = 0.0
    assert wake._can_trigger() is False  # never self-triggers while TTS is speaking

    audio.set_speaking(False)
    audio._last_spoke_at = 0.0
    audio._is_capturing = True
    assert wake._can_trigger() is False  # never triggers while capturing command

    assert SpeechRecognizer.interpret_yes_no("Yes, go ahead.") is True
    assert SpeechRecognizer.interpret_yes_no("Cancel") is False
    assert SpeechRecognizer.interpret_yes_no("something else") is None


def test_natural_language_intents_and_offline_execution(tmp_path: Path) -> None:
    parser = IntentParser()
    checks = [
        ("Open my browser.", "open_application"),
        ("Find my Java project.", "open_project_vscode"),
        ("How much battery do I have?", "check_battery"),
        ("Make the volume a little lower.", "adjust_volume"),
        ("Close the application I am currently using.", "close_active_window"),
        ("Take a screenshot and save it.", "take_screenshot"),
        ("Find the largest files in downloads.", "find_largest_files"),
        ("Explain the code currently in my clipboard.", "explain_clipboard_code"),
        ("Tell me what is happening on my screen.", "inspect_screen"),
        ("Jarvis, listen to the system audio.", "system_audio_control"),
        ("Jarvis, what are you hearing?", "system_audio_query"),
        ("Jarvis, summarize what the speaker is saying.", "system_audio_query"),
        ("Jarvis, stop listening to system audio.", "system_audio_control"),
        ("Jarvis, pause listening.", "mic_control"),
        ("Jarvis, resume listening.", "mic_control"),
        ("Set an alarm for 7:30 AM", "set_alarm"),
        ("Add buy milk to my to-do list", "todo_manage"),
        ("Show my to-do list", "todo_manage"),
        ("Check Wi-Fi status", "check_wifi"),
    ]
    for phrase, expected_tool in checks:
        parsed = parser.parse(phrase)
        assert parsed.kind == "tool", f"Failed on: {phrase}"
        assert parsed.tool_name == expected_tool, f"Phrase '{phrase}' mapped to '{parsed.tool_name}' instead of '{expected_tool}'"

    # Verify refusing system_audio_query when system audio listening was not explicitly enabled
    sec = SecurityMonitor(log_path=tmp_path / "sec.log")
    auth = PinAuthManager(auth_file=tmp_path / "pin.json", security_monitor=sec)
    auth.configure_pin("1111")
    mem = MemoryManager(db_path=tmp_path / "mem.db")
    fm = FileManager(approved_dirs_provider=lambda: [str(tmp_path)], security_monitor=sec)
    sys_audio = SystemAudioListener(stream_runner=lambda ev, _cb: (ev.wait(0.1), "mock")[1])

    launched = []
    apps = ApplicationController(launcher=lambda key, disp, _args: (launched.append(key), type("R", (), {"ok": True, "message": f"Opened {disp}."})())[1])
    gemini_offline = GeminiClient(api_key_provider=lambda: None)

    class _FakeStt:
        def transcribe_pcm(self, _pcm):
            return TranscriptionResult(True, "The speaker is discussing Windows ARM64 audio.", "mock")

    tools = ToolManager(
        permissions=PermissionManager(confirmer=lambda _r: True, auth_manager=auth, security_monitor=sec),
        apps=apps,
        files=fm,
        windows=WindowsController(),
        browser=BrowserController(security_monitor=sec),
        dev_tools=DeveloperTools(project_dirs_provider=lambda: [str(tmp_path)], app_controller=apps, file_manager=fm),
        memory=mem,
        security_monitor=sec,
        event_bus=NexusEventBus(),
        system_audio=sys_audio,
        gemini_client=gemini_offline,
        speech_recognizer=_FakeStt(),
    )
    planner = TaskPlanner(
        intent_parser=parser,
        tool_manager=tools,
        gemini_client=gemini_offline,
        memory_manager=mem,
        conversation=ConversationBuffer(),
        security_monitor=sec,
    )

    # Privacy check: querying before enable fails politely without silent capture
    blocked_q = planner.handle_instruction("Jarvis, what are you hearing?")
    assert blocked_q.ok is False
    assert "off" in blocked_q.reply.lower()

    # Enable -> ingest speech -> transcribe works offline without Gemini
    assert planner.handle_instruction("Jarvis, listen to the system audio").ok is True
    sys_audio.ingest_pcm_chunk(_make_sine_pcm16(550.0, seconds=1.0, amp=0.25))
    tr = planner.handle_instruction("Jarvis, transcribe audio")
    assert tr.ok is True
    assert "ARM64 audio" in tr.reply
    sys_audio.disable()

    # App launching & todos & alarms work offline
    assert planner.handle_instruction("Open my browser").ok is True
    assert launched == ["chrome"]
    assert planner.handle_instruction("Add test audio pipeline to my to-do list").ok is True
    todos_res = planner.handle_instruction("Show my to-do list")
    assert "test audio pipeline" in todos_res.reply
    assert planner.handle_instruction("Set an alarm for 11:59 PM").ok is True

    # Offline Gemini fallback for general Q&A does not crash
    ai_res = planner.handle_instruction("Explain quantum entanglement.")
    assert ai_res.ok is False
    assert "api key" in ai_res.reply.lower()


def test_expanded_file_ops_and_confirmation_gates(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    (root / "small.txt").write_text("hello jarvis audio note", encoding="utf-8")
    (root / "big.pdf").write_bytes(b"x" * 4096)
    fm = FileManager(approved_dirs_provider=lambda: [str(root)])

    ext = fm.find_files_by_extension("pdf")
    assert ext.ok is True and len(ext.items) == 1

    largest = fm.find_largest_files(top_n=2)
    assert largest.ok is True and largest.items[0].endswith("big.pdf")

    grep = fm.search_file_contents("jarvis audio")
    assert grep.ok is True and len(grep.items) == 1

    # Emergency stop blocks tool execution immediately
    sec = SecurityMonitor(log_path=tmp_path / "sec3.log")
    auth = PinAuthManager(auth_file=tmp_path / "pin3.json", security_monitor=sec)
    auth.configure_pin("1234")
    sec.trigger_emergency_stop("test stop")
    tools = ToolManager(
        permissions=PermissionManager(auth_manager=auth, security_monitor=sec),
        apps=ApplicationController(),
        files=fm,
        windows=WindowsController(),
        browser=BrowserController(security_monitor=sec),
        dev_tools=DeveloperTools(project_dirs_provider=lambda: [str(root)]),
        memory=MemoryManager(db_path=tmp_path / "mem3.db"),
        security_monitor=sec,
    )
    halted = tools.execute("open_application", {"app_name": "notepad"})
    assert halted.ok is False
    assert "emergency stop" in halted.message.lower()
