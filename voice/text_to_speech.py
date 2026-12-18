"""Local offline Text-to-Speech engine for JARVIS Desktop with interruption support."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
from typing import Callable, List, Optional

from voice.audio_manager import AudioManager

logger = logging.getLogger("jarvis.voice.tts")


@dataclass
class VoiceProfile:
    id: str
    name: str


class TextToSpeechEngine:
    """Interruptible local TTS supporting pyttsx3/SAPI5, Windows System.Speech, and optional Piper."""

    def __init__(
        self,
        audio_manager: AudioManager,
        preferred_engine: str = "auto",
        voice_name: str = "",
        rate: int = 185,
        volume: float = 0.92,
        piper_model_path: str = "",
    ) -> None:
        self.audio_manager = audio_manager
        self.preferred_engine = preferred_engine
        self.voice_name = voice_name
        self.rate = max(100, min(320, rate))
        self.volume = max(0.0, min(1.0, volume))
        self.piper_model_path = piper_model_path

        self._queue: queue.Queue[Optional[tuple[str, Optional[Callable[[], None]]]]] = queue.Queue()
        self._stop_requested = threading.Event()
        self._active_proc: Optional[subprocess.Popen[str]] = None
        self._pyttsx3_engine = None
        self._worker = threading.Thread(target=self._worker_loop, name="JarvisTtsWorker", daemon=True)
        self._worker.start()

    def update_config(
        self,
        preferred_engine: Optional[str] = None,
        voice_name: Optional[str] = None,
        rate: Optional[int] = None,
        volume: Optional[float] = None,
        piper_model_path: Optional[str] = None,
    ) -> None:
        if preferred_engine is not None:
            self.preferred_engine = preferred_engine
        if voice_name is not None:
            self.voice_name = voice_name
        if rate is not None:
            self.rate = max(100, min(320, rate))
        if volume is not None:
            self.volume = max(0.0, min(1.0, volume))
        if piper_model_path is not None:
            self.piper_model_path = piper_model_path

    def list_voices(self) -> List[VoiceProfile]:
        try:
            import pyttsx3

            engine = pyttsx3.init()
            voices = engine.getProperty("voices") or []
            profiles = [VoiceProfile(id=str(v.id), name=str(v.name)) for v in voices]
            try:
                engine.stop()
            except Exception:
                pass
            return profiles
        except Exception:
            if os.name == "nt":
                return self._list_windows_sapi_voices()
            return []

    @staticmethod
    def _list_windows_sapi_voices() -> List[VoiceProfile]:
        ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if not Path(ps_exe).exists():
            ps_exe = shutil.which("powershell.exe") or "powershell.exe"
        cmd = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }"
        )
        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            res = subprocess.run([ps_exe, "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=8, creationflags=creationflags)
            return [VoiceProfile(id=line.strip(), name=line.strip()) for line in res.stdout.splitlines() if line.strip()]
        except Exception:
            return []

    def speak(self, text: str, on_done: Optional[Callable[[], None]] = None, interrupt: bool = True) -> None:
        cleaned = text.strip()
        if not cleaned:
            if on_done:
                on_done()
            return
        if interrupt:
            self.stop()
        self._stop_requested.clear()
        self._queue.put((cleaned, on_done))

    def stop(self) -> None:
        """Interrupt active speech immediately and clear pending utterances."""
        self._stop_requested.set()
        while not self._queue.empty():
            try:
                item = self._queue.get_nowait()
                if item and item[1]:
                    item[1]()
            except queue.Empty:
                break

        proc = self._active_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

        eng = self._pyttsx3_engine
        if eng is not None:
            try:
                eng.stop()
            except Exception:
                pass
        self.audio_manager.set_speaking(False)

    def shutdown(self) -> None:
        self.stop()
        self._queue.put(None)

    def _worker_loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                break
            text, on_done = item
            if self._stop_requested.is_set():
                if on_done:
                    on_done()
                continue

            self.audio_manager.set_speaking(True)
            try:
                if self.preferred_engine == "none":
                    pass
                elif (
                    self.preferred_engine in ("auto", "piper")
                    and self.piper_model_path
                    and Path(self.piper_model_path).exists()
                    and self._speak_piper(text)
                ):
                    pass
                elif not self._speak_windows_sapi(text):
                    self._speak_pyttsx3(text)
            except Exception as exc:
                logger.warning("TTS playback error: %s", exc)
            finally:
                self.audio_manager.set_speaking(False)
                if on_done:
                    try:
                        on_done()
                    except Exception:
                        pass

    def _speak_piper(self, text: str) -> bool:
        try:
            import numpy as np
            import sounddevice as sd
            from piper.voice import PiperVoice

            voice = PiperVoice.load(self.piper_model_path)
            chunks = []
            for audio_bytes in voice.synthesize_stream_raw(text):
                if self._stop_requested.is_set():
                    return True
                chunks.append(np.frombuffer(audio_bytes, dtype=np.int16))
            if chunks:
                audio = np.concatenate(chunks)
                audio = (audio.astype(np.float32) * self.volume).astype(np.int16)
                sd.play(audio, samplerate=voice.config.sample_rate)
                sd.wait()
            return True
        except Exception as exc:
            logger.debug("Piper TTS unavailable (%s); using Windows SAPI.", exc)
            return False

    def _speak_windows_sapi(self, text: str) -> bool:
        if os.name != "nt":
            return False
        ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if not Path(ps_exe).exists():
            ps_exe = shutil.which("powershell.exe") or ""
        if not ps_exe:
            return False

        # Map 100..320 WPM into SAPI Rate (-10..10, 185 WPM -> 0)
        sapi_rate = max(-10, min(10, int(round((self.rate - 185) / 15))))
        sapi_vol = max(0, min(100, int(round(self.volume * 100))))

        # Pass spoken text and voice name via child environment variables to eliminate command interpolation.
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = {sapi_rate}; "
            f"$s.Volume = {sapi_vol}; "
            "if ($env:JARVIS_TTS_VOICE) { try { $s.SelectVoice($env:JARVIS_TTS_VOICE) } catch {} }; "
            "$s.Speak($env:JARVIS_TTS_TEXT); "
            "$s.Dispose()"
        )
        env = os.environ.copy()
        env["JARVIS_TTS_TEXT"] = text[:4000]
        env["JARVIS_TTS_VOICE"] = self.voice_name.strip()[:120]

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._active_proc = subprocess.Popen(
                [ps_exe, "-NoProfile", "-Command", script],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            self._active_proc.wait()
            return self._active_proc.returncode == 0
        except Exception:
            return False
        finally:
            self._active_proc = None

    def _speak_pyttsx3(self, text: str) -> None:
        try:
            import pyttsx3

            engine = pyttsx3.init()
            self._pyttsx3_engine = engine
            engine.setProperty("rate", self.rate)
            engine.setProperty("volume", self.volume)
            if self.voice_name:
                for v in engine.getProperty("voices") or []:
                    if self.voice_name.lower() in str(v.name).lower():
                        engine.setProperty("voice", v.id)
                        break
            engine.say(text)
            engine.runAndWait()
        except Exception as exc:
            logger.warning("pyttsx3 fallback failed: %s", exc)
        finally:
            self._pyttsx3_engine = None
