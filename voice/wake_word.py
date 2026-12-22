"""Genuine background wake-word detection for JARVIS on Windows 11 ARM64.

Supports:
1. openwakeword (ONNX Runtime native ARM64) with 'hey_jarvis' model on 16kHz PCM stream.
2. Dedicated Windows System.Speech.Recognition strict keyword grammar ('Jarvis' / 'Hey Jarvis')
   running in a lightweight background worker—not generic dictation polling.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from typing import Callable, Optional

from voice.audio_manager import AudioManager

logger = logging.getLogger("jarvis.voice.wake")


class WakeWordEngine:
    """Continuously listens for the wake word without self-triggering on TTS."""

    def __init__(
        self,
        audio_manager: AudioManager,
        on_wake: Callable[[str], None],
        engine_preference: str = "auto",
        threshold: float = 0.45,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.audio_manager = audio_manager
        self.on_wake = on_wake
        self.engine_preference = engine_preference
        self.threshold = max(0.1, min(0.95, threshold))
        self.on_status = on_status

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sapi_proc: Optional[subprocess.Popen[str]] = None
        self.active_engine_name: str = "stopped"
        self._last_trigger_time = 0.0

    def _emit_status(self, msg: str) -> None:
        self.active_engine_name = msg
        if self.on_status:
            self.on_status(msg)

    def _can_trigger(self) -> bool:
        if self.audio_manager.is_paused():
            return False
        if self.audio_manager.is_capturing():
            return False
        if self.audio_manager.is_speaking_or_cooling_down(1.6):
            return False
        now = time.monotonic()
        if (now - self._last_trigger_time) < 2.2:
            return False
        self._last_trigger_time = now
        return True

    def start(self) -> str:
        if self._thread and self._thread.is_alive():
            return self.active_engine_name

        self._stop_event.clear()
        chosen = self._resolve_engine()
        if chosen == "unavailable":
            self._emit_status("Wake-word unavailable (check microphone / dependencies)")
            return self.active_engine_name

        target = self._run_openwakeword_loop if chosen == "openwakeword" else self._run_sapi_grammar_loop
        self._thread = threading.Thread(target=target, name=f"JarvisWake-{chosen}", daemon=True)
        self._thread.start()
        return self.active_engine_name

    def stop(self) -> None:
        self._stop_event.set()
        proc = self._sapi_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._sapi_proc = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._emit_status("Wake-word stopped")

    def _resolve_engine(self) -> str:
        if self.engine_preference in {"disabled", "none"}:
            return "unavailable"
        if self.engine_preference == "openwakeword":
            return "openwakeword" if self._has_openwakeword() else "unavailable"
        if self.engine_preference == "sapi_grammar":
            return "sapi_grammar" if self._has_windows_powershell() else "unavailable"

        # Auto: prefer openwakeword ONNX if installed, otherwise Windows native System.Speech grammar
        if self._has_openwakeword():
            return "openwakeword"
        if self._has_windows_powershell():
            return "sapi_grammar"
        return "unavailable"

    @staticmethod
    def _has_openwakeword() -> bool:
        try:
            import openwakeword  # noqa: F401
            import sounddevice  # noqa: F401
            return True
        except Exception:
            return False

    @staticmethod
    def _has_windows_powershell() -> bool:
        if os.name != "nt":
            return False
        ps = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        return ps.exists() or shutil.which("powershell.exe") is not None

    def _run_openwakeword_loop(self) -> None:
        try:
            import numpy as np
            from openwakeword.model import Model
            import sounddevice as sd

            oww = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
            self._emit_status("openwakeword (ONNX ARM64)")
            logger.info("Wake-word listener active via openwakeword.")

            chunk_samples = 1280  # 80ms at 16kHz
            dev_idx = self.audio_manager.get_input_device()
            with sd.InputStream(
                samplerate=16000,
                channels=1,
                dtype="int16",
                blocksize=chunk_samples,
                device=dev_idx,
            ) as stream:
                while not self._stop_event.is_set():
                    if (
                        self.audio_manager.is_paused()
                        or self.audio_manager.is_capturing()
                        or self.audio_manager.is_speaking_or_cooling_down(1.6)
                    ):
                        time.sleep(0.08)
                        continue

                    audio_block, _ = stream.read(chunk_samples)
                    pcm = audio_block.reshape(-1)
                    norm = pcm.astype(np.float32) / 32768.0
                    rms = float(np.sqrt(np.mean(norm * norm)))
                    self.audio_manager.set_rms(min(1.0, rms * 4.0))

                    preds = oww.predict(pcm)
                    for label, score in preds.items():
                        if float(score) >= self.threshold and self._can_trigger():
                            logger.info("Wake word triggered (%s, score=%.2f)", label, float(score))
                            oww.reset()
                            self.on_wake(label)
                            break
        except Exception as exc:
            logger.warning("openwakeword loop failed (%s); falling back if possible.", exc)
            if not self._stop_event.is_set() and self._has_windows_powershell():
                self._run_sapi_grammar_loop()
            else:
                self._emit_status(f"Wake-word error: {exc}")

    def _run_sapi_grammar_loop(self) -> None:
        ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if not Path(ps_exe).exists():
            ps_exe = shutil.which("powershell.exe") or "powershell.exe"

        # Dedicated System.Speech keyword-grammar engine (strictly constrained to "Jarvis" / "Hey Jarvis")
        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
            "$choices = New-Object System.Speech.Recognition.Choices('Jarvis','Hey Jarvis'); "
            "$gb = New-Object System.Speech.Recognition.GrammarBuilder($choices); "
            "$rec.LoadGrammar((New-Object System.Speech.Recognition.Grammar($gb))); "
            "$rec.SetInputToDefaultAudioDevice(); "
            "Write-Output 'READY'; "
            "while ($true) { "
            "  $res = $rec.Recognize([TimeSpan]::FromSeconds(1)); "
            "  if ($res -ne $null -and $res.Confidence -ge "
            f"{self.threshold:.2f}"
            ") { Write-Output ('WAKE:' + $res.Text) } "
            "}"
        )

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._sapi_proc = subprocess.Popen(
                [ps_exe, "-NoProfile", "-STA", "-Command", ps_script],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                creationflags=creationflags,
            )
            self._emit_status("Windows SAPI Wake-Grammar")
            logger.info("Wake-word listener active via Windows System.Speech keyword grammar.")

            assert self._sapi_proc.stdout is not None
            for line in self._sapi_proc.stdout:
                if self._stop_event.is_set():
                    break
                text = line.strip()
                if text.startswith("WAKE:") and self._can_trigger():
                    logger.info("Wake word triggered (%s)", text)
                    self.on_wake(text.split(":", 1)[1])
        except Exception as exc:
            logger.warning("Windows SAPI wake-word listener error: %s", exc)
            self._emit_status(f"Wake-word error: {exc}")
        finally:
            if not self._stop_event.is_set() and self._sapi_proc and self._sapi_proc.poll() is not None:
                err = ""
                if self._sapi_proc.stderr:
                    err = self._sapi_proc.stderr.read().strip()
                if err:
                    logger.warning("SAPI wake stderr: %s", err)
