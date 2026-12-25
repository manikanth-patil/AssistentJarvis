"""Local speech recognition for JARVIS Desktop (Windows 11 ARM64 compatible).

Evaluates and supports in priority order:
1. faster-whisper (tiny.en / base.en CPU int8, when ctranslate2 ARM64 wheel is present)
2. pywhispercpp (whisper.cpp native ARM64 fallback)
3. Windows native System.Speech.Recognition offline dictation on captured WAV audio
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Optional

from voice.audio_manager import AudioManager

logger = logging.getLogger("jarvis.voice.stt")


@dataclass
class TranscriptionResult:
    ok: bool
    text: str
    engine: str
    error: Optional[str] = None


class SpeechRecognizer:
    """Transcribes user voice commands locally on Windows 11 ARM64."""

    def __init__(
        self,
        audio_manager: AudioManager,
        preferred_engine: str = "auto",
        whisper_model_size: str = "tiny.en",
        language: str = "en-IN",
    ) -> None:
        self.audio_manager = audio_manager
        self.preferred_engine = preferred_engine
        self.whisper_model_size = whisper_model_size
        self.language = (language or "en-IN").strip()
        self._faster_whisper_model = None
        self._whisper_cpp_model = None
        self.active_engine = self._detect_best_engine()

    @staticmethod
    def normalize_punctuation(text: str) -> str:
        """Normalize raw SAPI dictation capitalization and trailing punctuation cleanly."""
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            return ""
        cleaned = cleaned[0].upper() + cleaned[1:]
        if cleaned[-1] not in ".?!":
            q_starts = ("what ", "why ", "how ", "when ", "where ", "who ", "is ", "are ", "can ", "do ", "does ", "did ", "will ", "would ", "could ", "should ")
            cleaned += "?" if cleaned.lower().startswith(q_starts) else "."
        return cleaned

    def _detect_best_engine(self) -> str:
        if self.preferred_engine == "faster_whisper" and self._can_import("faster_whisper"):
            return "faster_whisper"
        if self.preferred_engine == "whisper_cpp" and self._can_import("pywhispercpp"):
            return "whisper_cpp"
        if self.preferred_engine == "windows_sapi":
            return "windows_sapi"

        if self._can_import("faster_whisper"):
            return "faster_whisper"
        if self._can_import("pywhispercpp"):
            return "whisper_cpp"
        return "windows_sapi"

    @staticmethod
    def _can_import(module_name: str) -> bool:
        try:
            __import__(module_name)
            return True
        except Exception:
            return False

    @staticmethod
    def interpret_yes_no(text: str) -> Optional[bool]:
        """Parse natural spoken confirmation ('yes', 'confirm', 'go ahead' vs 'no', 'cancel')."""
        cleaned = " ".join(re.sub(r"[,;.!?]+", " ", text.lower()).split())
        if not cleaned:
            return None
        yes_phrases = {
            "yes",
            "yeah",
            "yep",
            "sure",
            "confirm",
            "confirmed",
            "approve",
            "approved",
            "do it",
            "go ahead",
            "proceed",
            "ok",
            "okay",
            "yes please",
            "yes go ahead",
            "yes do it",
            "yes confirm",
            "yes proceed",
            "yeah go ahead",
            "ok go ahead",
            "okay go ahead",
            "sure go ahead",
        }
        no_phrases = {
            "no",
            "nope",
            "cancel",
            "stop",
            "abort",
            "deny",
            "don't",
            "do not",
            "no cancel",
            "no thanks",
            "no thank you",
            "no stop",
            "no abort",
            "no don't",
            "no do not",
            "cancel that",
            "stop it",
        }
        if cleaned in yes_phrases:
            return True
        if cleaned in no_phrases:
            return False
        return None

    def listen_and_transcribe(
        self,
        max_duration_sec: float = 8.0,
        on_rms=None,
    ) -> TranscriptionResult:
        pcm_bytes = self.audio_manager.capture_command_pcm(
            max_duration_sec=max_duration_sec,
            on_rms=on_rms,
        )
        if not pcm_bytes:
            return TranscriptionResult(
                ok=False,
                text="",
                engine=self.active_engine,
                error="No speech detected from microphone. Check mic level or move closer.",
            )
        return self.transcribe_pcm(pcm_bytes)

    def transcribe_pcm(self, pcm_bytes: bytes) -> TranscriptionResult:
        if not pcm_bytes:
            return TranscriptionResult(ok=False, text="", engine=self.active_engine, error="Empty audio buffer.")

        if self.active_engine == "faster_whisper":
            res = self._transcribe_faster_whisper(pcm_bytes)
            if res.ok:
                return res
            logger.warning("faster-whisper failed (%s); falling back to Windows SAPI.", res.error)

        if self.active_engine == "whisper_cpp":
            res = self._transcribe_whisper_cpp(pcm_bytes)
            if res.ok:
                return res
            logger.warning("pywhispercpp failed (%s); falling back to Windows SAPI.", res.error)

        return self._transcribe_windows_sapi(pcm_bytes)

    def _transcribe_faster_whisper(self, pcm_bytes: bytes) -> TranscriptionResult:
        try:
            import numpy as np
            from faster_whisper import WhisperModel

            if self._faster_whisper_model is None:
                self._faster_whisper_model = WhisperModel(
                    self.whisper_model_size,
                    device="cpu",
                    compute_type="int8",
                )
            audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            segments, _ = self._faster_whisper_model.transcribe(
                audio,
                language="en",
                vad_filter=True,
                initial_prompt="Indian English Windows desktop assistant commands: Jarvis, Chrome, VS Code, Notepad, Wi-Fi, downloads.",
            )
            text = self.normalize_punctuation(" ".join(seg.text.strip() for seg in segments))
            if not text:
                return TranscriptionResult(ok=False, text="", engine="faster_whisper", error="Could not understand speech.")
            return TranscriptionResult(ok=True, text=text, engine="faster_whisper")
        except Exception as exc:
            return TranscriptionResult(ok=False, text="", engine="faster_whisper", error=str(exc))

    def _transcribe_whisper_cpp(self, pcm_bytes: bytes) -> TranscriptionResult:
        try:
            import numpy as np
            from pywhispercpp.model import Model

            if self._whisper_cpp_model is None:
                self._whisper_cpp_model = Model(self.whisper_model_size)
            audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            segments = self._whisper_cpp_model.transcribe(audio)
            text = " ".join(getattr(seg, "text", "").strip() for seg in segments).strip()
            if not text:
                return TranscriptionResult(ok=False, text="", engine="whisper_cpp", error="Could not understand speech.")
            return TranscriptionResult(ok=True, text=text, engine="whisper_cpp")
        except Exception as exc:
            return TranscriptionResult(ok=False, text="", engine="whisper_cpp", error=str(exc))

    def _transcribe_windows_sapi(self, pcm_bytes: bytes) -> TranscriptionResult:
        if os.name != "nt":
            return TranscriptionResult(
                ok=False,
                text="",
                engine="windows_sapi",
                error="Windows System.Speech requires Windows.",
            )

        wav_bytes = AudioManager.pcm_to_wav_bytes(pcm_bytes)
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp.write(wav_bytes)
                tmp_path = Path(tmp.name)

            ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
            if not Path(ps_exe).exists():
                ps_exe = shutil.which("powershell.exe") or "powershell.exe"

            escaped = str(tmp_path).replace("'", "''")
            ps_script = (
                "Add-Type -AssemblyName System.Speech; "
                "$rec = $null; "
                "try { $ci = [System.Globalization.CultureInfo]::GetCultureInfo($env:JARVIS_STT_LANG); "
                "$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine($ci) } "
                "catch { $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine }; "
                "$rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
                f"$rec.SetInputToWaveFile('{escaped}'); "
                "$out = @(); "
                "while (($r = $rec.Recognize()) -ne $null) { $out += $r.Text }; "
                "$rec.Dispose(); "
                "Write-Output ($out -join ' ')"
            )
            env = os.environ.copy()
            env["JARVIS_STT_LANG"] = self.language
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                [ps_exe, "-NoProfile", "-STA", "-Command", ps_script],
                env=env,
                capture_output=True,
                text=True,
                timeout=25,
                creationflags=creationflags,
            )
            text = self.normalize_punctuation(proc.stdout.strip())
            if proc.returncode == 0 and text:
                return TranscriptionResult(ok=True, text=text, engine="windows_sapi")
            err = proc.stderr.strip() or "No speech recognized."
            return TranscriptionResult(ok=False, text="", engine="windows_sapi", error=err)
        except Exception as exc:
            return TranscriptionResult(ok=False, text="", engine="windows_sapi", error=str(exc))
        finally:
            if tmp_path and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except Exception:
                    pass
