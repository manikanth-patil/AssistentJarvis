"""Security event monitoring, sanitized audit logging, and emergency kill-switch state."""

from __future__ import annotations

import datetime
import json
import logging
import threading
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, Dict, List, Optional

from config.settings import SECURITY_LOG_FILE, SecretRedactor


@dataclass
class SecurityEvent:
    """Single structured security telemetry record."""

    timestamp: str
    severity: str  # INFO | WARNING | CRITICAL
    event_type: str
    detail: str
    actor: str = "system"


class SecurityMonitor:
    """Records security-relevant events without secrets and manages the emergency stop gate."""

    def __init__(self, log_path: Path = SECURITY_LOG_FILE, max_recent: int = 200) -> None:
        self._log_path = Path(log_path)
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._recent: List[SecurityEvent] = []
        self._max_recent = max_recent
        self._emergency_stopped = False
        self._emergency_reason = ""
        self._on_event: Optional[Callable[[SecurityEvent], None]] = None

        self._logger = logging.getLogger(f"jarvis.security.{id(self)}")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        if not self._logger.handlers:
            handler = RotatingFileHandler(
                self._log_path,
                maxBytes=2 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            )
            handler.setFormatter(logging.Formatter("%(message)s"))
            handler.addFilter(SecretRedactor())
            self._logger.addHandler(handler)

    def bind_listener(self, callback: Callable[[SecurityEvent], None]) -> None:
        """Register an optional UI/telemetry listener for live security events."""
        self._on_event = callback

    def record(
        self,
        event_type: str,
        detail: str,
        severity: str = "INFO",
        actor: str = "user",
        metadata: Optional[Dict[str, str]] = None,
    ) -> SecurityEvent:
        """Persist a redacted security audit entry."""
        safe_detail = SecretRedactor.redact_text(str(detail))[:600]
        safe_meta = {
            str(k): SecretRedactor.redact_text(str(v))[:200]
            for k, v in (metadata or {}).items()
        }
        event = SecurityEvent(
            timestamp=datetime.datetime.now().isoformat(timespec="seconds"),
            severity=severity.upper(),
            event_type=event_type.upper(),
            detail=safe_detail,
            actor=actor,
        )
        line = json.dumps(
            {
                "ts": event.timestamp,
                "severity": event.severity,
                "event": event.event_type,
                "actor": event.actor,
                "detail": event.detail,
                "meta": safe_meta,
            },
            ensure_ascii=False,
        )
        with self._lock:
            self._recent.append(event)
            if len(self._recent) > self._max_recent:
                self._recent = self._recent[-self._max_recent :]
            self._logger.info(line)

        if self._on_event is not None:
            try:
                self._on_event(event)
            except Exception:
                pass
        return event

    def get_recent_events(self, limit: int = 50) -> List[SecurityEvent]:
        with self._lock:
            return list(self._recent[-max(1, limit) :])

    def trigger_emergency_stop(self, reason: str = "Manual emergency stop activated.") -> None:
        """Engage emergency stop, blocking all automation and AI tool execution."""
        with self._lock:
            self._emergency_stopped = True
            self._emergency_reason = SecretRedactor.redact_text(reason)[:200]
        self.record("EMERGENCY_STOP", reason, severity="CRITICAL")

    def clear_emergency_stop(self, actor: str = "authenticated_user") -> None:
        """Clear emergency stop after authenticated user confirmation."""
        with self._lock:
            self._emergency_stopped = False
            self._emergency_reason = ""
        self.record("EMERGENCY_RESET", "Emergency stop cleared after reauthentication.", severity="WARNING", actor=actor)

    def is_emergency_stopped(self) -> bool:
        with self._lock:
            return self._emergency_stopped

    def emergency_reason(self) -> str:
        with self._lock:
            return self._emergency_reason
