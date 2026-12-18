"""Shared audio state, microphone diagnostics, and VAD command capture."""

from __future__ import annotations

from dataclasses import dataclass
import io
import logging
import threading
import time
from typing import Callable, List, Optional
import wave

logger = logging.getLogger("jarvis.voice.audio")


@dataclass
class AudioStatus:
    mic_available: bool
    mic_name: str
    is_paused: bool
    is_speaking: bool
    current_rms: float


class AudioManager:
    """Coordinates microphone access, TTS speaking guard, and VAD recording."""

    SAMPLE_RATE = 16000
    CHANNELS = 1

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._is_speaking = False
        self._last_spoke_at = 0.0
        self._is_paused = False
        self._current_rms = 0.0
        self._capture_lock = threading.Lock()

    def set_speaking(self, speaking: bool) -> None:
        with self._lock:
            self._is_speaking = speaking
            if not speaking:
                self._last_spoke_at = time.monotonic()

    def is_speaking_or_cooling_down(self, cooldown_seconds: float = 1.3) -> bool:
        with self._lock:
            if self._is_speaking:
                return True
            return (time.monotonic() - self._last_spoke_at) < cooldown_seconds

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._is_paused = paused

    def is_paused(self) -> bool:
        with self._lock:
            return self._is_paused

    def set_rms(self, rms: float) -> None:
        with self._lock:
            self._current_rms = max(0.0, min(1.0, float(rms)))

    def get_rms(self) -> float:
        with self._lock:
            return self._current_rms

    def probe_microphone(self) -> tuple[bool, str]:
        try:
            import sounddevice as sd

            info = sd.query_devices(kind="input")
            name = str(info.get("name", "Default Microphone"))
            return True, name
        except Exception as exc:
            return False, f"Microphone unavailable: {exc}"

    def get_status(self) -> AudioStatus:
        ok, name = self.probe_microphone()
        with self._lock:
            return AudioStatus(
                mic_available=ok,
                mic_name=name,
                is_paused=self._is_paused,
                is_speaking=self._is_speaking,
                current_rms=self._current_rms,
            )

    def capture_command_pcm(
        self,
        max_duration_sec: float = 8.0,
        silence_duration_sec: float = 0.95,
        speech_threshold: float = 0.015,
        on_rms: Optional[Callable[[float], None]] = None,
    ) -> Optional[bytes]:
        """Record 16kHz mono PCM16 speech using sounddevice with simple energy endpointing."""
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError as exc:
            logger.error("sounddevice/numpy not installed: %s", exc)
            return None

        if not self._capture_lock.acquire(timeout=2.0):
            logger.warning("Microphone capture already in progress.")
            return None

        frames: List[bytes] = []
        block_size = 1024
        started_speech = False
        last_voice_time = time.monotonic()
        start_time = time.monotonic()

        try:
            with sd.InputStream(
                samplerate=self.SAMPLE_RATE,
                channels=self.CHANNELS,
                dtype="int16",
                blocksize=block_size,
            ) as stream:
                while (time.monotonic() - start_time) < max_duration_sec:
                    data, _overflow = stream.read(block_size)
                    pcm = data.reshape(-1)
                    norm = pcm.astype(np.float32) / 32768.0
                    rms = float(np.sqrt(np.mean(norm * norm))) if len(norm) else 0.0
                    visual_rms = min(1.0, rms * 5.0)
                    self.set_rms(visual_rms)
                    if on_rms:
                        on_rms(visual_rms)

                    frames.append(pcm.tobytes())

                    if rms >= speech_threshold:
                        started_speech = True
                        last_voice_time = time.monotonic()
                    elif started_speech and (time.monotonic() - last_voice_time) >= silence_duration_sec:
                        break
        except Exception as exc:
            logger.warning("Command audio capture failed: %s", exc)
            return None
        finally:
            self.set_rms(0.0)
            if on_rms:
                on_rms(0.0)
            self._capture_lock.release()

        if not frames or not started_speech:
            return None
        return b"".join(frames)

    @staticmethod
    def pcm_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        return buf.getvalue()
