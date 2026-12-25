"""Separate Windows WASAPI loopback system-audio listener & local acoustic analyzer.

Captures speaker/render output (YouTube, browser audio, music, movies) strictly via Windows
WASAPI loopback (never substituting the microphone), stores only a bounded rolling RAM buffer
when explicitly enabled, and requires explicit user commands before transcribing or summarizing.
"""

from __future__ import annotations

from collections import deque
import ctypes
from dataclasses import dataclass, field
import logging
import os
import threading
import time
from typing import Callable, Deque, List, Optional, Tuple

logger = logging.getLogger("jarvis.voice.system_audio")


@dataclass
class SystemAudioStatus:
    """Observable runtime state of the WASAPI loopback subsystem."""

    enabled: bool
    capturing: bool
    is_playing: bool
    classification: str  # silence | speech | music | noise
    rms: float
    dbfs: float
    buffer_seconds: float
    backend: str
    device_name: str = "Default Windows Render Output"
    last_error: str = ""
    recent_events: List[str] = field(default_factory=list)


@dataclass
class SystemAudioAnalysis:
    """Acoustic analysis result computed strictly from real captured system audio."""

    ok: bool
    is_playing: bool
    classification: str
    rms: float
    dbfs: float
    duration_seconds: float
    spectral_centroid_hz: float
    spectral_flatness: float
    message: str
    transcript: str = ""


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", ctypes.c_uint16),
        ("nChannels", ctypes.c_uint16),
        ("nSamplesPerSec", ctypes.c_uint32),
        ("nAvgBytesPerSec", ctypes.c_uint32),
        ("nBlockAlign", ctypes.c_uint16),
        ("wBitsPerSample", ctypes.c_uint16),
        ("cbSize", ctypes.c_uint16),
    ]


_CLSID_MMDeviceEnumerator = _GUID(0xBCDE0395, 0xE52F, 0x467C, (ctypes.c_ubyte * 8)(0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E))
_IID_IMMDeviceEnumerator = _GUID(0xA95664D2, 0x9614, 0x4F35, (ctypes.c_ubyte * 8)(0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6))
_IID_IAudioClient = _GUID(0x1CB9AD4C, 0xDBFA, 0x4C32, (ctypes.c_ubyte * 8)(0xB1, 0x78, 0xC2, 0xF5, 0x68, 0xA7, 0x03, 0xB2))
_IID_IAudioCaptureClient = _GUID(0xC8ADBD64, 0xE71E, 0x48A0, (ctypes.c_ubyte * 8)(0xA4, 0xDE, 0x18, 0x5C, 0x39, 0x5C, 0xD3, 0x17))

_CLSCTX_ALL = 23
_AUDCLNT_SHAREMODE_SHARED = 0
_AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
_AUDCLNT_BUFFERFLAGS_SILENT = 0x2
_WAVE_FORMAT_PCM = 1
_WAVE_FORMAT_IEEE_FLOAT = 3
_WAVE_FORMAT_EXTENSIBLE = 0xFFFE


def _com_call(ptr: ctypes.c_void_p, slot: int, restype, *argtypes):
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return fn_type(vtable[slot])


def _com_release(ptr: Optional[ctypes.c_void_p]) -> None:
    if ptr and ptr.value:
        try:
            _com_call(ptr, 2, ctypes.c_ulong)(ptr)
        except Exception:
            pass


def resample_to_16k_mono_pcm16(
    raw_bytes: bytes,
    src_rate: int,
    channels: int,
    bits_per_sample: int,
    is_float: bool,
    silent: bool = False,
    num_frames: int = 0,
) -> bytes:
    """Convert raw WASAPI render audio packets to bounded 16 kHz mono int16 PCM."""
    import numpy as np

    if silent:
        out_frames = max(1, int(round((num_frames / max(1, src_rate)) * 16000)))
        return np.zeros(out_frames, dtype=np.int16).tobytes()

    if not raw_bytes:
        return b""

    ch = max(1, int(channels))
    if is_float and bits_per_sample == 32:
        samples = np.frombuffer(raw_bytes, dtype=np.float32)
    elif bits_per_sample == 16:
        samples = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    elif bits_per_sample == 32 and not is_float:
        samples = np.frombuffer(raw_bytes, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        return b""

    usable = (len(samples) // ch) * ch
    if usable == 0:
        return b""
    samples = samples[:usable].reshape(-1, ch)
    mono = samples.mean(axis=1)

    if src_rate != 16000 and len(mono) > 1:
        target_len = max(1, int(round(len(mono) * (16000.0 / float(src_rate)))))
        x_old = np.linspace(0.0, 1.0, num=len(mono), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
        mono = np.interp(x_new, x_old, mono)

    clipped = np.clip(mono, -1.0, 1.0)
    return (clipped * 32767.0).astype(np.int16).tobytes()


def analyze_pcm16_16k(pcm_bytes: bytes) -> SystemAudioAnalysis:
    """Classify captured 16 kHz mono PCM16 into silence / speech / music / noise without external APIs."""
    import numpy as np

    if not pcm_bytes or len(pcm_bytes) < 640:
        return SystemAudioAnalysis(
            ok=True,
            is_playing=False,
            classification="silence",
            rms=0.0,
            dbfs=-96.0,
            duration_seconds=0.0,
            spectral_centroid_hz=0.0,
            spectral_flatness=0.0,
            message="No audible system audio is playing right now.",
        )

    samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    duration = len(samples) / 16000.0
    rms = float(np.sqrt(np.mean(samples * samples)))
    dbfs = float(20.0 * np.log10(max(rms, 1e-5)))

    if rms < 0.0025 or dbfs < -52.0:
        return SystemAudioAnalysis(
            ok=True,
            is_playing=False,
            classification="silence",
            rms=rms,
            dbfs=dbfs,
            duration_seconds=duration,
            spectral_centroid_hz=0.0,
            spectral_flatness=0.0,
            message="System audio output is currently silent.",
        )

    # Frame-level energy dynamics differentiate cadence-modulated speech from steady music/noise.
    frame_len = 512  # 32ms @ 16kHz
    n_frames = len(samples) // frame_len
    if n_frames >= 4:
        framed = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
        frame_rms = np.sqrt(np.mean(framed * framed, axis=1))
        energy_cv = float(np.std(frame_rms) / max(1e-5, np.mean(frame_rms)))
        low_energy_ratio = float(np.mean(frame_rms < (rms * 0.25)))
    else:
        energy_cv = 0.0
        low_energy_ratio = 0.0

    # Magnitude spectrum features
    windowed = samples[: min(len(samples), 16000 * 4)]
    mag = np.abs(np.fft.rfft(windowed)) + 1e-9
    freqs = np.fft.rfftfreq(len(windowed), d=1.0 / 16000.0)
    mag_sum = float(np.sum(mag))
    centroid = float(np.sum(freqs * mag) / mag_sum) if mag_sum > 0 else 0.0
    geom_mean = float(np.exp(np.mean(np.log(mag))))
    arith_mean = float(np.mean(mag))
    flatness = max(0.0, min(1.0, geom_mean / max(1e-9, arith_mean)))

    if flatness > 0.42:
        classification = "noise"
        desc = "System audio contains broadband or ambient noise."
    elif energy_cv >= 0.45 and low_energy_ratio >= 0.12 and 250.0 <= centroid <= 3400.0:
        classification = "speech"
        desc = "System audio contains spoken voice/dialogue."
    else:
        classification = "music"
        desc = (
            "System audio appears to be music or continuous media playback "
            "(note: track-title identification is not configured locally)."
        )

    return SystemAudioAnalysis(
        ok=True,
        is_playing=True,
        classification=classification,
        rms=round(rms, 4),
        dbfs=round(dbfs, 1),
        duration_seconds=round(duration, 2),
        spectral_centroid_hz=round(centroid, 1),
        spectral_flatness=round(flatness, 3),
        message=f"{desc} (Level: {dbfs:.1f} dBFS, window: {duration:.1f}s).",
    )


class SystemAudioListener:
    """Explicitly controlled Windows WASAPI loopback listener keeping a bounded RAM ring buffer."""

    SAMPLE_RATE = 16000

    def __init__(
        self,
        max_buffer_seconds: float = 15.0,
        stream_runner: Optional[Callable[[threading.Event, Callable[[bytes], None]], str]] = None,
        on_status_change: Optional[Callable[[SystemAudioStatus], None]] = None,
        music_identifier: Optional[Callable[[bytes], Optional[str]]] = None,
    ) -> None:
        self._max_buffer_seconds = max(4.0, min(300.0, float(max_buffer_seconds)))
        self._max_pcm_bytes = int(self._max_buffer_seconds * self.SAMPLE_RATE * 2)
        self._stream_runner = stream_runner
        self._on_status_change = on_status_change
        self._status_listeners: List[Callable[[SystemAudioStatus], None]] = []
        self._music_identifier = music_identifier

        self._lock = threading.Lock()
        self._chunks: Deque[bytes] = deque()
        self._buffered_bytes = 0
        self._enabled = False
        self._capturing = False
        self._is_playing = False
        self._classification = "silence"
        self._rms = 0.0
        self._dbfs = -96.0
        self._backend = "idle"
        self._last_error = ""
        self._events: Deque[str] = deque(maxlen=15)

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def is_enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def get_status(self) -> SystemAudioStatus:
        with self._lock:
            buf_sec = self._buffered_bytes / float(self.SAMPLE_RATE * 2)
            return SystemAudioStatus(
                enabled=self._enabled,
                capturing=self._capturing,
                is_playing=self._is_playing,
                classification=self._classification,
                rms=self._rms,
                dbfs=self._dbfs,
                buffer_seconds=round(buf_sec, 2),
                backend=self._backend,
                last_error=self._last_error,
                recent_events=list(self._events),
            )

    def probe_loopback_endpoint(self) -> Tuple[bool, str]:
        """Verify Windows WASAPI render endpoint accessibility without keeping a stream open."""
        if self._stream_runner is not None:
            return True, "Custom loopback capture provider ready."
        if os.name != "nt":
            return False, "Windows WASAPI loopback requires Windows."

        ole32 = ctypes.windll.ole32
        co_res = ole32.CoInitializeEx(None, 0x0)  # COINIT_MULTITHREADED
        did_init = co_res in (0, 1)  # S_OK or S_FALSE
        enum_ptr = ctypes.c_void_p()
        dev_ptr = ctypes.c_void_p()
        client_ptr = ctypes.c_void_p()
        try:
            hr = ole32.CoCreateInstance(
                ctypes.byref(_CLSID_MMDeviceEnumerator),
                None,
                _CLSCTX_ALL,
                ctypes.byref(_IID_IMMDeviceEnumerator),
                ctypes.byref(enum_ptr),
            )
            if hr < 0 or not enum_ptr.value:
                return False, f"CoCreateInstance(MMDeviceEnumerator) failed (0x{hr & 0xFFFFFFFF:08X})."
            hr = _com_call(
                enum_ptr, 4, ctypes.c_long, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)
            )(enum_ptr, 0, 0, ctypes.byref(dev_ptr))
            if hr < 0 or not dev_ptr.value:
                return False, f"No default Windows audio render device (0x{hr & 0xFFFFFFFF:08X})."
            hr = _com_call(
                dev_ptr, 3, ctypes.c_long, ctypes.POINTER(_GUID), ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
            )(dev_ptr, ctypes.byref(_IID_IAudioClient), _CLSCTX_ALL, None, ctypes.byref(client_ptr))
            if hr < 0 or not client_ptr.value:
                return False, f"IMMDevice::Activate(IAudioClient) failed (0x{hr & 0xFFFFFFFF:08X})."
            return True, "Windows WASAPI loopback endpoint ready."
        except Exception as exc:
            return False, f"WASAPI loopback probe error: {exc}"
        finally:
            _com_release(client_ptr)
            _com_release(dev_ptr)
            _com_release(enum_ptr)
            if did_init:
                try:
                    ole32.CoUninitialize()
                except Exception:
                    pass

    def set_buffer_duration(self, duration_seconds: float) -> None:
        """Adjust bounded rolling RAM retention (4s..300s / 5 minutes max ~9.6 MB)."""
        with self._lock:
            self._max_buffer_seconds = max(4.0, min(300.0, float(duration_seconds)))
            self._max_pcm_bytes = int(self._max_buffer_seconds * self.SAMPLE_RATE * 2)
            while self._buffered_bytes > self._max_pcm_bytes and self._chunks:
                dropped = self._chunks.popleft()
                self._buffered_bytes -= len(dropped)

    def enable(self, duration_seconds: Optional[float] = None) -> Tuple[bool, str]:
        """Explicitly start Windows WASAPI loopback system-audio capture."""
        if duration_seconds is not None:
            self.set_buffer_duration(float(duration_seconds))

        with self._lock:
            if self._capturing and self._thread and self._thread.is_alive():
                return True, f"System audio listening is already active (window: {int(self._max_buffer_seconds)}s via {self._backend})."

        ok, probe_msg = self.probe_loopback_endpoint()
        if not ok:
            with self._lock:
                self._last_error = probe_msg
                self._enabled = False
                self._capturing = False
            return False, probe_msg

        self._stop_event.clear()
        with self._lock:
            self._enabled = True
            self._last_error = ""
            self._chunks.clear()
            self._buffered_bytes = 0
            self._events.append(f"[{time.strftime('%H:%M:%S')}] System audio loopback enabled.")

        self._thread = threading.Thread(target=self._capture_loop, name="JarvisWasapiLoopback", daemon=True)
        self._thread.start()
        return True, (
            f"Listening to Windows system audio via WASAPI loopback "
            f"(rolling {int(self._max_buffer_seconds)}s RAM buffer; nothing saved to disk)."
        )

    def disable(self) -> Tuple[bool, str]:
        """Stop WASAPI loopback capture and discard buffered system audio from RAM."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._thread = None
        with self._lock:
            self._enabled = False
            self._capturing = False
            self._is_playing = False
            self._classification = "silence"
            self._rms = 0.0
            self._chunks.clear()
            self._buffered_bytes = 0
            self._events.append(f"[{time.strftime('%H:%M:%S')}] System audio loopback stopped.")
        self._notify()
        return True, "Stopped listening to system audio and cleared buffer."

    def ingest_pcm_chunk(self, pcm16_16k: bytes) -> None:
        """Append converted 16 kHz mono PCM16 frames, enforcing strict RAM bounds & live metrics."""
        if not pcm16_16k:
            return
        import numpy as np

        arr = np.frombuffer(pcm16_16k, dtype=np.int16).astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(arr * arr))) if len(arr) else 0.0
        dbfs = float(20.0 * np.log10(max(rms, 1e-5)))
        playing_now = rms >= 0.0025 and dbfs >= -52.0

        with self._lock:
            self._chunks.append(pcm16_16k)
            self._buffered_bytes += len(pcm16_16k)
            while self._buffered_bytes > self._max_pcm_bytes and self._chunks:
                dropped = self._chunks.popleft()
                self._buffered_bytes -= len(dropped)

            prev_playing = self._is_playing
            self._rms = round(rms, 4)
            self._dbfs = round(dbfs, 1)
            self._is_playing = playing_now
            if playing_now and not prev_playing:
                self._events.append(f"[{time.strftime('%H:%M:%S')}] System audio playback detected.")
            elif not playing_now and prev_playing:
                self._events.append(f"[{time.strftime('%H:%M:%S')}] System audio playback paused/silent.")

        self._notify()

    def get_recent_pcm(self, last_seconds: Optional[float] = None) -> bytes:
        """Return bounded slice of recent captured 16 kHz mono PCM16 bytes."""
        with self._lock:
            raw = b"".join(self._chunks)
        if last_seconds is not None:
            want_bytes = max(320, int(float(last_seconds) * self.SAMPLE_RATE * 2))
            if len(raw) > want_bytes:
                raw = raw[-want_bytes:]
        return raw

    def analyze_recent(self, last_seconds: Optional[float] = 10.0) -> SystemAudioAnalysis:
        """Analyze recent buffered system audio (up to 5 minutes) and invoke optional real song recognizer."""
        pcm = self.get_recent_pcm(last_seconds=last_seconds)
        analysis = analyze_pcm16_16k(pcm)
        if analysis.classification == "music" and self._music_identifier is not None and pcm:
            try:
                identified = self._music_identifier(pcm[: 16000 * 12 * 2])
                if identified and identified.strip():
                    analysis = SystemAudioAnalysis(
                        ok=analysis.ok,
                        is_playing=analysis.is_playing,
                        classification=analysis.classification,
                        rms=analysis.rms,
                        dbfs=analysis.dbfs,
                        duration_seconds=analysis.duration_seconds,
                        spectral_centroid_hz=analysis.spectral_centroid_hz,
                        spectral_flatness=analysis.spectral_flatness,
                        message=f"Music recognized: {identified.strip()} (Level: {analysis.dbfs:.1f} dBFS).",
                    )
            except Exception as exc:
                logger.debug("Optional music identifier failed: %s", exc)
        with self._lock:
            prev_cls = self._classification
            self._classification = analysis.classification
            if prev_cls != analysis.classification and analysis.is_playing:
                self._events.append(f"[{time.strftime('%H:%M:%S')}] Detected {analysis.classification}.")
        self._notify()
        return analysis

    def add_status_listener(self, callback: Callable[[SystemAudioStatus], None]) -> None:
        """Register an observer notified when system audio status changes."""
        if callback not in self._status_listeners:
            self._status_listeners.append(callback)

    def _notify(self) -> None:
        status = self.get_status()
        if self._on_status_change is not None:
            try:
                self._on_status_change(status)
            except Exception:
                pass
        for cb in list(self._status_listeners):
            try:
                cb(status)
            except Exception:
                pass

    def _capture_loop(self) -> None:
        with self._lock:
            self._capturing = True
        try:
            if self._stream_runner is not None:
                with self._lock:
                    self._backend = "custom_loopback"
                self._notify()
                self._stream_runner(self._stop_event, self.ingest_pcm_chunk)
                return

            with self._lock:
                self._backend = "windows_wasapi_loopback"
            self._notify()
            self._run_windows_wasapi_loopback()
        except Exception as exc:
            logger.exception("System audio WASAPI loopback loop error")
            with self._lock:
                self._last_error = str(exc)
        finally:
            with self._lock:
                self._capturing = False
                self._enabled = False
            self._notify()

    def _run_windows_wasapi_loopback(self) -> None:
        ole32 = ctypes.windll.ole32
        co_res = ole32.CoInitializeEx(None, 0x0)
        did_init = co_res in (0, 1)

        enum_ptr = ctypes.c_void_p()
        dev_ptr = ctypes.c_void_p()
        client_ptr = ctypes.c_void_p()
        cap_ptr = ctypes.c_void_p()
        mix_ptr = ctypes.c_void_p()
        started = False

        try:
            hr = ole32.CoCreateInstance(
                ctypes.byref(_CLSID_MMDeviceEnumerator),
                None,
                _CLSCTX_ALL,
                ctypes.byref(_IID_IMMDeviceEnumerator),
                ctypes.byref(enum_ptr),
            )
            if hr < 0:
                raise RuntimeError(f"MMDeviceEnumerator failed (0x{hr & 0xFFFFFFFF:08X})")

            hr = _com_call(
                enum_ptr, 4, ctypes.c_long, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)
            )(enum_ptr, 0, 0, ctypes.byref(dev_ptr))
            if hr < 0:
                raise RuntimeError(f"GetDefaultAudioEndpoint failed (0x{hr & 0xFFFFFFFF:08X})")

            hr = _com_call(
                dev_ptr, 3, ctypes.c_long, ctypes.POINTER(_GUID), ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
            )(dev_ptr, ctypes.byref(_IID_IAudioClient), _CLSCTX_ALL, None, ctypes.byref(client_ptr))
            if hr < 0:
                raise RuntimeError(f"Activate IAudioClient failed (0x{hr & 0xFFFFFFFF:08X})")

            hr = _com_call(client_ptr, 8, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
                client_ptr, ctypes.byref(mix_ptr)
            )
            if hr < 0 or not mix_ptr.value:
                raise RuntimeError(f"GetMixFormat failed (0x{hr & 0xFFFFFFFF:08X})")

            wfx = _WAVEFORMATEX.from_address(mix_ptr.value)
            src_rate = int(wfx.nSamplesPerSec)
            channels = int(wfx.nChannels)
            bits = int(wfx.wBitsPerSample)
            block_align = int(wfx.nBlockAlign)
            is_float = wfx.wFormatTag == _WAVE_FORMAT_IEEE_FLOAT
            if wfx.wFormatTag == _WAVE_FORMAT_EXTENSIBLE and wfx.cbSize >= 22:
                # SubFormat GUID sits at offset 24 (18 bytes WAVEFORMATEX + 2 ValidBits + 4 ChannelMask)
                subfmt_data1 = ctypes.c_uint32.from_address(mix_ptr.value + 24).value
                is_float = subfmt_data1 == 3

            # 1 second shared-mode loopback buffer (10,000,000 = 1s in 100ns units)
            hr = _com_call(
                client_ptr,
                3,
                ctypes.c_long,
                ctypes.c_int,
                ctypes.c_uint,
                ctypes.c_longlong,
                ctypes.c_longlong,
                ctypes.c_void_p,
                ctypes.c_void_p,
            )(client_ptr, _AUDCLNT_SHAREMODE_SHARED, _AUDCLNT_STREAMFLAGS_LOOPBACK, 10_000_000, 0, mix_ptr, None)
            if hr < 0:
                raise RuntimeError(f"IAudioClient::Initialize(LOOPBACK) failed (0x{hr & 0xFFFFFFFF:08X})")

            hr = _com_call(
                client_ptr, 14, ctypes.c_long, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
            )(client_ptr, ctypes.byref(_IID_IAudioCaptureClient), ctypes.byref(cap_ptr))
            if hr < 0:
                raise RuntimeError(f"GetService(IAudioCaptureClient) failed (0x{hr & 0xFFFFFFFF:08X})")

            hr = _com_call(client_ptr, 10, ctypes.c_long)(client_ptr)
            if hr < 0:
                raise RuntimeError(f"IAudioClient::Start failed (0x{hr & 0xFFFFFFFF:08X})")
            started = True

            get_next = _com_call(cap_ptr, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_uint32))
            get_buf = _com_call(
                cap_ptr,
                3,
                ctypes.c_long,
                ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(ctypes.c_uint64),
                ctypes.POINTER(ctypes.c_uint64),
            )
            rel_buf = _com_call(cap_ptr, 4, ctypes.c_long, ctypes.c_uint32)

            accum = bytearray()
            while not self._stop_event.is_set():
                pkt_len = ctypes.c_uint32(0)
                hr = get_next(cap_ptr, ctypes.byref(pkt_len))
                if hr < 0:
                    raise RuntimeError(f"GetNextPacketSize failed (0x{hr & 0xFFFFFFFF:08X})")
                if pkt_len.value == 0:
                    time.sleep(0.04)
                    continue

                while pkt_len.value > 0 and not self._stop_event.is_set():
                    data_ptr = ctypes.POINTER(ctypes.c_ubyte)()
                    num_frames = ctypes.c_uint32(0)
                    flags = ctypes.c_uint32(0)
                    dev_pos = ctypes.c_uint64(0)
                    qpc_pos = ctypes.c_uint64(0)
                    hr = get_buf(
                        cap_ptr,
                        ctypes.byref(data_ptr),
                        ctypes.byref(num_frames),
                        ctypes.byref(flags),
                        ctypes.byref(dev_pos),
                        ctypes.byref(qpc_pos),
                    )
                    if hr < 0:
                        raise RuntimeError(f"GetBuffer failed (0x{hr & 0xFFFFFFFF:08X})")
                    try:
                        n = int(num_frames.value)
                        is_silent = bool(flags.value & _AUDCLNT_BUFFERFLAGS_SILENT)
                        raw = b"" if is_silent else ctypes.string_at(data_ptr, n * block_align)
                        pcm_16k = resample_to_16k_mono_pcm16(
                            raw, src_rate, channels, bits, is_float, silent=is_silent, num_frames=n
                        )
                        accum.extend(pcm_16k)
                        if len(accum) >= 6400:  # ~200ms chunks
                            self.ingest_pcm_chunk(bytes(accum))
                            accum.clear()
                    finally:
                        rel_buf(cap_ptr, num_frames.value)
                    hr = get_next(cap_ptr, ctypes.byref(pkt_len))
                    if hr < 0:
                        break
        finally:
            if started and client_ptr.value:
                try:
                    _com_call(client_ptr, 11, ctypes.c_long)(client_ptr)
                except Exception:
                    pass
            if mix_ptr.value:
                try:
                    ole32.CoTaskMemFree(mix_ptr)
                except Exception:
                    pass
            _com_release(cap_ptr)
            _com_release(client_ptr)
            _com_release(dev_ptr)
            _com_release(enum_ptr)
            if did_init:
                try:
                    ole32.CoUninitialize()
                except Exception:
                    pass
