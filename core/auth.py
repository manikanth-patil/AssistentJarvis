"""Application PIN authentication (salted scrypt), optional Windows Hello check, lockout, and reauth."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from config.settings import AUTH_FILE
from core.security_monitor import SecurityMonitor


@dataclass
class AuthRequest:
    """Challenge passed to interactive PIN / Windows Hello prompt."""

    reason: str
    allow_windows_hello: bool = True
    require_fresh: bool = True


@dataclass
class AuthResult:
    """Authentication verification outcome."""

    ok: bool
    method: str
    message: str


class PinAuthManager:
    """Salted scrypt PIN verifier with lockout, session state, and optional Windows Hello support."""

    _MIN_PIN_LEN = 4
    _MAX_PIN_LEN = 64
    _MAX_FAILED_BEFORE_LOCKOUT = 5
    _BASE_LOCKOUT_SECONDS = 30.0

    def __init__(
        self,
        auth_file: Path = AUTH_FILE,
        security_monitor: Optional[SecurityMonitor] = None,
        reauth_ttl_seconds: int = 180,
        windows_hello_enabled: bool = True,
        time_fn: Callable[[], float] = time.monotonic,
        hello_verifier: Optional[Callable[[str], tuple[bool, str]]] = None,
        persist_session: bool = True,
    ) -> None:
        self._auth_file = Path(auth_file)
        self._auth_file.parent.mkdir(parents=True, exist_ok=True)
        self._monitor = security_monitor
        self.reauth_ttl_seconds = max(0, int(reauth_ttl_seconds))
        self.windows_hello_enabled = bool(windows_hello_enabled)
        self.persist_session = bool(persist_session)
        self._time = time_fn
        self._hello_verifier = hello_verifier

        self._lock = threading.Lock()
        self._failed_attempts = 0
        self._locked_until = 0.0
        self._session_unlocked = False
        self._last_verified_at = 0.0
        self._challenge_handler: Optional[Callable[[AuthRequest], Optional[str]]] = None

    def set_challenge_handler(self, handler: Callable[[AuthRequest], Optional[str]]) -> None:
        """Attach UI or CLI PIN prompt callback returning entered PIN (or None if cancelled)."""
        self._challenge_handler = handler

    def is_pin_configured(self) -> bool:
        """Return True if a salted PIN hash record exists on disk."""
        return self._read_record() is not None

    def is_session_unlocked(self) -> bool:
        """Return True when the app session has passed authentication (or no PIN set yet)."""
        with self._lock:
            if not self.is_pin_configured():
                return False
            return self._session_unlocked

    def has_recent_reauth(self, max_age_seconds: Optional[int] = None) -> bool:
        """Return True if user recently reauthenticated within TTL."""
        ttl = self.reauth_ttl_seconds if max_age_seconds is None else max(0, max_age_seconds)
        if ttl == 0:
            return False
        with self._lock:
            if not self._session_unlocked:
                return False
            return (self._time() - self._last_verified_at) <= ttl

    def lock_session(self) -> None:
        """Force reauthentication before restricted/dangerous actions."""
        with self._lock:
            self._session_unlocked = False
            self._last_verified_at = 0.0
        if self._monitor:
            self._monitor.record("AUTH_LOCK", "Application authentication session locked.")

    def lockout_remaining_seconds(self) -> float:
        with self._lock:
            rem = self._locked_until - self._time()
            return max(0.0, rem)

    def remaining_attempts(self) -> int:
        with self._lock:
            if self._locked_until > self._time():
                return 0
            return max(0, self._MAX_FAILED_BEFORE_LOCKOUT - self._failed_attempts)

    @staticmethod
    def _hash_pin(pin: str, salt: bytes) -> dict:
        if hasattr(hashlib, "scrypt"):
            n, r, p = 16384, 8, 1
            digest = hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
            return {
                "algo": "scrypt",
                "n": n,
                "r": r,
                "p": p,
                "salt": base64.b64encode(salt).decode("ascii"),
                "hash": base64.b64encode(digest).decode("ascii"),
            }
        iters = 600_000
        digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iters, dklen=32)
        return {
            "algo": "pbkdf2_sha256",
            "iterations": iters,
            "salt": base64.b64encode(salt).decode("ascii"),
            "hash": base64.b64encode(digest).decode("ascii"),
        }

    @staticmethod
    def _verify_hash(pin: str, record: dict) -> bool:
        try:
            salt = base64.b64decode(str(record["salt"]))
            expected = base64.b64decode(str(record["hash"]))
            algo = record.get("algo")
            if algo == "scrypt" and hasattr(hashlib, "scrypt"):
                candidate = hashlib.scrypt(
                    pin.encode("utf-8"),
                    salt=salt,
                    n=int(record.get("n", 16384)),
                    r=int(record.get("r", 8)),
                    p=int(record.get("p", 1)),
                    dklen=len(expected),
                )
            elif algo == "pbkdf2_sha256":
                candidate = hashlib.pbkdf2_hmac(
                    "sha256",
                    pin.encode("utf-8"),
                    salt,
                    int(record.get("iterations", 600_000)),
                    dklen=len(expected),
                )
            else:
                return False
            return hmac.compare_digest(candidate, expected)
        except Exception:
            return False

    def _read_record(self) -> Optional[dict]:
        if not self._auth_file.exists():
            return None
        try:
            data = json.loads(self._auth_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "salt" in data and "hash" in data:
                return data
        except Exception:
            pass
        return None

    def configure_pin(self, new_pin: str, current_pin: Optional[str] = None) -> tuple[bool, str]:
        """Set or rotate the salted PIN hash (requires current PIN if already configured)."""
        cleaned = new_pin.strip()
        if len(cleaned) < self._MIN_PIN_LEN or len(cleaned) > self._MAX_PIN_LEN:
            return False, f"PIN must be between {self._MIN_PIN_LEN} and {self._MAX_PIN_LEN} characters."

        if self.is_pin_configured():
            if not current_pin:
                return False, "Current PIN is required before changing the PIN."
            ver = self.verify_pin(current_pin, context="change_pin")
            if not ver.ok:
                return False, ver.message

        salt = os.urandom(16)
        record = self._hash_pin(cleaned, salt)
        self._auth_file.write_text(json.dumps(record, indent=2), encoding="utf-8")
        with self._lock:
            self._session_unlocked = True
            self._last_verified_at = self._time()
            self._failed_attempts = 0
            self._locked_until = 0.0
        if self._monitor:
            self._monitor.record("AUTH_PIN_CONFIGURED", "Application PIN updated (salted scrypt hash).")
        return True, "Application PIN configured securely."

    def verify_pin(self, candidate_pin: str, context: str = "session_unlock") -> AuthResult:
        """Verify candidate PIN with lockout enforcement and constant-time comparison."""
        rem = self.lockout_remaining_seconds()
        if rem > 0:
            msg = f"Authentication temporarily locked. Wait {int(rem) + 1}s before retrying."
            if self._monitor:
                self._monitor.record("AUTH_LOCKOUT", f"Rejected attempt during lockout ({context}).", severity="WARNING")
            return AuthResult(False, "pin", msg)

        record = self._read_record()
        if record is None:
            return AuthResult(False, "pin", "No application PIN is configured yet. Set a PIN in Settings first.")

        if self._verify_hash(candidate_pin.strip(), record):
            with self._lock:
                self._failed_attempts = 0
                self._locked_until = 0.0
                self._session_unlocked = True
                self._last_verified_at = self._time()
            if self._monitor:
                self._monitor.record("AUTH_SUCCESS", f"PIN verified ({context}).")
            return AuthResult(True, "pin", "PIN verified.")

        with self._lock:
            self._failed_attempts += 1
            attempts = self._failed_attempts
            left = max(0, self._MAX_FAILED_BEFORE_LOCKOUT - attempts)
            lock_dur = 0.0
            if attempts >= self._MAX_FAILED_BEFORE_LOCKOUT:
                exponent = min(4, attempts - self._MAX_FAILED_BEFORE_LOCKOUT)
                lock_dur = self._BASE_LOCKOUT_SECONDS * (2 ** exponent)
                self._locked_until = self._time() + lock_dur
        if self._monitor:
            self._monitor.record(
                "AUTH_FAILURE",
                f"Incorrect PIN entered ({context}, failed_attempts={attempts}).",
                severity="WARNING",
            )
        if attempts >= self._MAX_FAILED_BEFORE_LOCKOUT:
            return AuthResult(False, "pin", f"Too many failed PIN attempts. Locked for {int(lock_dur)}s.")
        return AuthResult(False, "pin", f"Incorrect application PIN. {left} attempt(s) remaining before lockout.")

    def verify_windows_hello(self, reason: str = "Verify identity for JARVIS") -> AuthResult:
        """Attempt Windows Hello verification via WinRT UserConsentVerifier when available."""
        if not self.windows_hello_enabled:
            return AuthResult(False, "windows_hello", "Windows Hello is disabled in Settings.")

        if self._hello_verifier is not None:
            ok, msg = self._hello_verifier(reason)
            if ok:
                with self._lock:
                    self._session_unlocked = True
                    self._last_verified_at = self._time()
                    self._failed_attempts = 0
                if self._monitor:
                    self._monitor.record("AUTH_SUCCESS", f"Windows Hello verified ({reason}).")
                return AuthResult(True, "windows_hello", msg or "Windows Hello verified.")
            if self._monitor:
                self._monitor.record("AUTH_FAILURE", f"Windows Hello rejected: {msg}", severity="WARNING")
            return AuthResult(False, "windows_hello", msg)

        if os.name != "nt":
            return AuthResult(False, "windows_hello", "Windows Hello is only available on Windows.")

        ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if not Path(ps_exe).exists():
            ps_exe = shutil.which("powershell.exe") or ""
        if not ps_exe:
            return AuthResult(False, "windows_hello", "PowerShell unavailable for Windows Hello check.")

        # Use environment variable for message to prevent any script interpolation.
        ps_script = (
            "$avail = [Windows.Security.Credentials.UI.UserConsentVerifier,Windows.Security.Credentials.UI,ContentType=WindowsRuntime]::CheckAvailabilityAsync().GetAwaiter().GetResult(); "
            "if ($avail -ne 'Available') { Write-Output ('UNAVAILABLE:' + $avail); exit 2 }; "
            "$res = [Windows.Security.Credentials.UI.UserConsentVerifier]::RequestVerificationAsync($env:JARVIS_HELLO_MSG).GetAwaiter().GetResult(); "
            "Write-Output ('RESULT:' + $res)"
        )
        env = os.environ.copy()
        env["JARVIS_HELLO_MSG"] = reason[:120]
        try:
            proc = subprocess.run(
                [ps_exe, "-NoProfile", "-Command", ps_script],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            out = (proc.stdout or "").strip()
            if "RESULT:Verified" in out:
                with self._lock:
                    self._session_unlocked = True
                    self._last_verified_at = self._time()
                if self._monitor:
                    self._monitor.record("AUTH_SUCCESS", f"Windows Hello verified ({reason}).")
                return AuthResult(True, "windows_hello", "Windows Hello verified.")
            if self._monitor:
                self._monitor.record("AUTH_FAILURE", f"Windows Hello result: {out or 'Cancelled'}", severity="WARNING")
            return AuthResult(False, "windows_hello", f"Windows Hello not verified ({out or 'unavailable'}).")
        except Exception as exc:
            return AuthResult(False, "windows_hello", f"Windows Hello unavailable: {exc}")

    def authenticate_voice_only(self) -> AuthResult:
        """Explicit policy guard: wake-word or voice recognition is NEVER sufficient authentication."""
        if self._monitor:
            self._monitor.record(
                "AUTH_FAILURE",
                "Rejected attempt to treat voice/wake-word as authentication.",
                severity="WARNING",
            )
        return AuthResult(
            False,
            "voice_rejected",
            "Voice recognition is not trusted for authentication. Please enter your PIN or verify with Windows Hello.",
        )

    def ensure_session_authenticated(self, reason: str = "Start JARVIS authenticated session") -> AuthResult:
        """Authenticate once per application session (stays active across minimize/tray restore)."""
        if not self.is_pin_configured():
            return AuthResult(False, "unconfigured", "Application PIN is not configured yet.")
        if self.is_session_unlocked():
            return AuthResult(True, "active_session", "Authenticated session is active.")
        return self.require_authentication(reason=reason, force_fresh=False, allow_windows_hello=True)

    def require_authentication(self, reason: str, force_fresh: bool = True, allow_windows_hello: bool = True) -> AuthResult:
        """Enforce PIN (or optional Windows Hello) once per session, or freshly for protected security changes."""
        if not self.is_pin_configured():
            if self._monitor:
                self._monitor.record("AUTH_FAILURE", f"Blocked '{reason}': PIN not configured.", severity="WARNING")
            return AuthResult(
                False,
                "unconfigured",
                "Application PIN must be configured in Settings before running sensitive operations.",
            )

        if not force_fresh:
            if self.persist_session and self.is_session_unlocked():
                return AuthResult(True, "active_session", "Authenticated session is active.")
            if self.has_recent_reauth():
                return AuthResult(True, "cached_session", "Session recently authenticated.")

        rem = self.lockout_remaining_seconds()
        if rem > 0:
            return AuthResult(False, "lockout", f"Authentication locked for {int(rem) + 1}s due to failed attempts.")

        if self._challenge_handler is None:
            return AuthResult(False, "no_handler", f"Authentication required ({reason}), but no prompt handler is active.")

        req = AuthRequest(reason=reason, allow_windows_hello=allow_windows_hello and self.windows_hello_enabled, require_fresh=force_fresh)
        token = self._challenge_handler(req)
        if token is None:
            if self._monitor:
                self._monitor.record("AUTH_FAILURE", f"User cancelled authentication ({reason}).", severity="INFO")
            return AuthResult(False, "cancelled", "Authentication cancelled.")

        if token == "__WINDOWS_HELLO__":
            return self.verify_windows_hello(reason)

        return self.verify_pin(token, context=reason)
