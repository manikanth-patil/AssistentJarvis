"""Configuration, Windows DPAPI secret storage, and logging setup for JARVIS Desktop."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wintypes
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
import re
from typing import List, Optional


APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = APP_DIR / "data"
LOGS_DIR = APP_DIR / "logs"
ASSETS_DIR = APP_DIR / "assets"
SETTINGS_FILE = DATA_DIR / "settings.json"
AUTH_FILE = DATA_DIR / "auth_pin.json"
SECRET_FILE = DATA_DIR / "gemini_key.dpapi"
DB_FILE = DATA_DIR / "jarvis_memory.db"
LOG_FILE = LOGS_DIR / "jarvis.log"
SECURITY_LOG_FILE = LOGS_DIR / "security_events.log"


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


class SecretRedactor(logging.Filter):
    """Redacts API keys, Bearer tokens, PINs, and secret-like strings from log records."""

    _PATTERNS = (
        re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
        re.compile(r"sk-[0-9A-Za-z\-_]{16,}"),
        re.compile(r"gh[pousr]_[0-9A-Za-z]{20,}"),
        re.compile(r"ya29\.[0-9A-Za-z\-_]{16,}"),
        re.compile(r"(?i)Bearer\s+[A-Za-z0-9\-._~+/]+=*"),
        re.compile(r"(?i)(api[_-]?key|x-goog-api-key|token|password|passphrase|secret|pin)\s*[:=]\s*[^\s,;\"']+"),
    )

    @classmethod
    def redact_text(cls, value: str) -> str:
        msg = value
        for pat in cls._PATTERNS:
            msg = pat.sub("[REDACTED]", msg)
        return msg

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.redact_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: (self.redact_text(v) if isinstance(v, str) else v)
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    self.redact_text(a) if isinstance(a, str) else a
                    for a in record.args
                )
        if isinstance(record.exc_text, str) and record.exc_text:
            record.exc_text = self.redact_text(record.exc_text)
        return True


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure rotating file + console logging with secret redaction."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("jarvis")
    if logger.handlers:
        return logger

    logger.setLevel(level)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")

    file_handler = RotatingFileHandler(LOG_FILE, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(fmt)
    file_handler.addFilter(SecretRedactor())

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(fmt)
    stream_handler.addFilter(SecretRedactor())

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    return logger


def _dpapi_protect(plaintext: bytes) -> bytes:
    """Encrypt bytes using Windows DPAPI (current user scope via crypt32.dll)."""
    if os.name != "nt":
        raise OSError("Windows DPAPI is only available on Windows.")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = (ctypes.c_ubyte * len(plaintext)).from_buffer_copy(plaintext)
    in_blob = _DataBlob(len(plaintext), in_buf)
    out_blob = _DataBlob()

    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "JarvisDesktopGeminiKey",
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise ctypes.WinError()

    try:
        return bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    """Decrypt bytes previously protected by Windows DPAPI."""
    if os.name != "nt":
        raise OSError("Windows DPAPI is only available on Windows.")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = (ctypes.c_ubyte * len(ciphertext)).from_buffer_copy(ciphertext)
    in_blob = _DataBlob(len(ciphertext), in_buf)
    out_blob = _DataBlob()

    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise ctypes.WinError()

    try:
        return bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _default_approved_dirs() -> List[str]:
    """Safe default user-owned directories (never drive roots, C:\\Windows, or app internals)."""
    home = Path.home()
    candidates = [
        home / "Desktop",
        home / "Documents",
        home / "Downloads",
    ]
    return [str(p.resolve()) for p in candidates if p.exists()]


def _default_project_dirs() -> List[str]:
    """Safe default project roots without exposing an entire drive root."""
    home = Path.home()
    candidates = [
        home / "Projects",
        home / "Documents" / "Projects",
        home / "Desktop",
        home / "Documents",
        Path("D:/Projects"),
    ]
    return [str(p.resolve()) for p in candidates if p.exists()]


@dataclass
class JarvisSettings:
    user_title: str = "sir"
    gemini_model: str = "gemini-3.5-flash-lite"
    wake_word_enabled: bool = True
    wake_word_engine: str = "auto"  # auto | openwakeword | sapi_grammar
    wake_word_threshold: float = 0.45
    stt_engine: str = "auto"  # auto | faster_whisper | whisper_cpp | windows_sapi
    whisper_model_size: str = "tiny.en"
    tts_engine: str = "auto"  # auto | pyttsx3 | windows_sapi | piper
    tts_voice: str = ""
    tts_rate: int = 185
    tts_volume: float = 0.92
    minimize_to_tray: bool = True
    start_with_windows: bool = False
    approved_directories: List[str] = field(default_factory=_default_approved_dirs)
    project_directories: List[str] = field(default_factory=_default_project_dirs)
    piper_model_path: str = ""
    mic_device_index: Optional[int] = None
    speech_locale: str = "en-IN"
    system_audio_buffer_seconds: int = 120
    proactive_enabled: bool = True
    windows_hello_enabled: bool = True
    restricted_reauth_ttl_seconds: int = 180
    require_pin_for_restricted: bool = True
    performance_mode: str = "Balanced"  # High | Balanced | Battery saver
    graphics_quality: str = "High"  # Low | Medium | High | Ultra
    use_gpu_opengl: bool = True
    immersive_mode: bool = False
    reduce_motion: Optional[bool] = None  # None -> auto-detect Windows animation setting
    camera_id: str = ""
    gesture_profile: str = "default"  # default | media | presentation
    virtual_mouse_enabled: bool = False
    mouse_sensitivity: float = 1.25
    mouse_smoothing: float = 0.65
    gesture_min_confidence: float = 0.72
    gesture_mirror_x: bool = True
    gesture_require_raise_hold: bool = True


class ConfigManager:
    """Manages non-secret JSON settings and DPAPI-encrypted Gemini API key storage."""

    def __init__(
        self,
        settings_path: Path = SETTINGS_FILE,
        secret_path: Path = SECRET_FILE,
    ) -> None:
        self.settings_path = Path(settings_path)
        self.secret_path = Path(secret_path)
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        self.secret_path.parent.mkdir(parents=True, exist_ok=True)

    def load_settings(self) -> JarvisSettings:
        if not self.settings_path.exists():
            settings = JarvisSettings()
            self.save_settings(settings)
            return settings
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
            defaults = asdict(JarvisSettings())
            defaults.update({k: v for k, v in raw.items() if k in defaults})
            # Auto-migrate deprecated Gemini 2.x Flash defaults to the currently supported model.
            if str(defaults.get("gemini_model", "")).strip() in {"", "gemini-2.5-flash", "gemini-2.0-flash", "models/gemini-2.5-flash"}:
                defaults["gemini_model"] = "gemini-3.5-flash-lite"
            settings = JarvisSettings(**defaults)
            if raw.get("gemini_model") != settings.gemini_model:
                self.save_settings(settings)
            return settings
        except Exception:
            return JarvisSettings()

    def save_settings(self, settings: JarvisSettings) -> None:
        self.settings_path.write_text(
            json.dumps(asdict(settings), indent=2),
            encoding="utf-8",
        )

    def set_api_key(self, api_key: str) -> None:
        cleaned = api_key.strip().strip('"').strip("'")
        if not cleaned:
            self.delete_api_key()
            return

        if os.name == "nt":
            protected = _dpapi_protect(cleaned.encode("utf-8"))
            payload = {"scheme": "dpapi", "blob": base64.b64encode(protected).decode("ascii")}
            self.secret_path.write_text(json.dumps(payload), encoding="utf-8")
        else:
            # Non-Windows test environments should supply GEMINI_API_KEY via env var.
            raise OSError("Local encrypted key storage requires Windows DPAPI.")

    def get_api_key(self) -> Optional[str]:
        env_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if env_key:
            return env_key

        if not self.secret_path.exists() or os.name != "nt":
            return None

        try:
            payload = json.loads(self.secret_path.read_text(encoding="utf-8"))
            if payload.get("scheme") != "dpapi":
                return None
            raw = base64.b64decode(payload["blob"])
            return _dpapi_unprotect(raw).decode("utf-8").strip() or None
        except Exception:
            return None

    def has_api_key(self) -> bool:
        return bool(self.get_api_key())

    def delete_api_key(self) -> None:
        if self.secret_path.exists():
            self.secret_path.unlink()
