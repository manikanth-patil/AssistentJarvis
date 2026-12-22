"""Shared audio state, microphone diagnostics, and VAD command capture."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import io
import logging
import threading
import time
from typing import Callable, Dict, List, Optional
import wave

logger = logging.getLogger("jarvis.voice.audio")


@dataclass
class AudioStatus:
    mic_available: bool
    mic_name: str
    is_paused: bool
    is_speaking: bool
    current_rms: float
    device_index: Optional[int] = None


class AudioManager:
    """Coordinates microphone selection, TTS feedback guard, and noise-adaptive VAD capture."""

    SAMPLE_RATE = 16000
    CHANNELS = 1

    def __init__(self, input_device_index: Optional[int] = None) -> None:
        self._lock = threading.Lock()
        self._is_speaking = False
        self._last_spoke_at = 0.0
        self._is_paused = False
        self._is_capturing = False
        self._current_rms = 0.0
        self._input_device_index: Optional[int] = input_device_index
        self._capture_lock = threading.Lock()

    def set_input_device(self, device_index: Optional[int]) -> None:
        with self._lock:
            self._input_device_index = device_index

    def get_input_device(self) -> Optional[int]:
        with self._lock:
            return self._input_device_index

    def is_capturing(self) -> bool:
        with self._lock:
            return self._is_capturing

    @staticmethod
    def list_input_devices() -> List[Dict[str, object]]:
        """Enumerate available microphone input devices via sounddevice."""
        devices: List[Dict[str, object]] = []
        try:
            import sounddevice as sd

            for idx, info in enumerate(sd.query_devices()):
                if int(info.get("max_input_channels", 0)) > 0:
                    devices.append(
                        {
                            "index": idx,
                            "name": str(info.get("name", f"Input {idx}")),
                            "sample_rate": float(info.get("default_samplerate", 16000.0)),
                        }
                    )
        except Exception as exc:
            logger.debug("Input device enumeration failed: %s", exc)
        return devices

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

            dev_idx = self.get_input_device()
            info = sd.query_devices(device=dev_idx, kind="input") if dev_idx is None else sd.query_devices(device=dev_idx)
            if int(info.get("max_input_channels", 0)) <= 0:
                return False, "Selected audio device has no input channels."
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
                device_index=self._input_device_index,
            )

    def capture_command_pcm(
        self,
        max_duration_sec: float = 10.0,
        silence_duration_sec: float = 1.35,
        speech_threshold: float = 0.014,
        on_rms: Optional[Callable[[float], None]] = None,
    ) -> Optional[bytes]:
        """Record 16kHz mono PCM16 speech with adaptive ambient noise floor and pre-roll buffer."""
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
        preroll: deque[bytes] = deque(maxlen=4)  # ~250ms lead-in so first syllables aren't clipped
        noise_samples: List[float] = []
        block_size = 1024
        started_speech = False
        last_voice_time = time.monotonic()
        start_time = time.monotonic()
        dev_idx = self.get_input_device()

        with self._lock:
            self._is_capturing = True

        try:
            with sd.InputStream(
                samplerate=self.SAMPLE_RATE,
                channels=self.CHANNELS,
                dtype="int16",
                blocksize=block_size,
                device=dev_idx,
            ) as stream:
                dynamic_threshold = speech_threshold
                while (time.monotonic() - start_time) < max_duration_sec:
                    data, _overflow = stream.read(block_size)
                    pcm = data.reshape(-1)
                    norm = pcm.astype(np.float32) / 32768.0
                    rms = float(np.sqrt(np.mean(norm * norm))) if len(norm) else 0.0
                    visual_rms = min(1.0, rms * 5.0)
                    self.set_rms(visual_rms)
                    if on_rms:
                        on_rms(visual_rms)

                    # Calibrate ambient noise floor over the initial ~190ms
                    if len(noise_samples) < 3 and not started_speech:
                        noise_samples.append(rms)
                        preroll.append(pcm.tobytes())
                        if len(noise_samples) == 3:
                            floor = float(np.median(noise_samples))
                            dynamic_threshold = max(speech_threshold, min(0.11, floor * 2.2 + 0.005))
                        continue

                    raw_bytes = pcm.tobytes()
                    if not started_speech:
                        preroll.append(raw_bytes)
                        if rms >= dynamic_threshold:
                            started_speech = True
                            frames.extend(preroll)
                            last_voice_time = time.monotonic()
                    else:
                        frames.append(raw_bytes)
                        if rms >= dynamic_threshold * 0.85:
                            last_voice_time = time.monotonic()
                        elif (time.monotonic() - last_voice_time) >= silence_duration_sec:
                            break
        except Exception as exc:
            logger.warning("Command audio capture failed: %s", exc)
            return None
        finally:
            with self._lock:
                self._is_capturing = False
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
