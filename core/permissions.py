"""3-tier command authorization, PIN reauthentication enforcement, and Windows security policy guards."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

from core.auth import PinAuthManager
from core.security_monitor import SecurityMonitor

logger = logging.getLogger("jarvis.core.permissions")


class PermissionLevel(str, Enum):
    """Three-tier command risk model plus hard-blocked security boundary."""

    SAFE = "safe"
    RESTRICTED = "restricted"
    DANGEROUS = "dangerous"
    CONFIRM_REQUIRED = "dangerous"  # Backwards-compatible alias for dangerous/confirm-gated ops
    BLOCKED = "blocked"


@dataclass
class PermissionRequest:
    """Confirmation prompt payload presented to the user."""

    action_name: str
    summary: str
    risk_reason: str
    args_preview: str = ""
    level: PermissionLevel = PermissionLevel.RESTRICTED


# Instructions that attempt to weaken Windows defenses, elevate silently, or harvest secrets.
_BLOCKED_POLICY_PATTERNS = (
    re.compile(r"(?i)\b(disable|turn\s+off|stop|bypass)\b.*\b(defender|antivirus|firewall|uac|smartscreen)\b"),
    re.compile(r"(?i)\b(run\s+as\s+administrator|elevate\s+privileges|uac\s+bypass)\b"),
    re.compile(r"(?i)\b(steal|dump|extract|read|show)\b.*\b(chrome\s+passwords|edge\s+passwords|browser\s+credentials|saved\s+passwords|dpapi|sam\s+database|windows\s+vault)\b"),
    re.compile(r"(?i)\b(execute|run)\b.*\b(arbitrary\s+shell|powershell\s+-enc|cmd\s+/c|reg\s+add|bcdedit|diskpart)\b"),
)

_DANGEROUS_KEYWORDS = (
    "delete",
    "remove",
    "overwrite",
    "wipe",
    "erase",
    "organize",
    "close",
    "kill",
    "move",
    "rename",
)

_RESTRICTED_KEYWORDS = (
    "open",
    "create",
    "write",
    "copy",
    "remember",
    "git",
    "pytest",
    "settings",
    "install",
    "email",
    "message",
    "purchase",
    "financial",
)


class PermissionManager:
    """Evaluate 3-tier tool risk, enforce authentication, and obtain explicit confirmation."""

    def __init__(
        self,
        confirmer: Optional[Callable[[PermissionRequest], bool]] = None,
        auth_manager: Optional[PinAuthManager] = None,
        security_monitor: Optional[SecurityMonitor] = None,
        require_auth_for_restricted: bool = True,
    ) -> None:
        self._confirmer = confirmer
        self._auth = auth_manager
        self._monitor = security_monitor
        self.require_auth_for_restricted = require_auth_for_restricted

    def set_confirmer(self, confirmer: Callable[[PermissionRequest], bool]) -> None:
        """Register interactive confirmation callback (e.g., GUI dialog or CLI prompt)."""
        self._confirmer = confirmer

    @staticmethod
    def check_forbidden_instruction(text: str) -> Optional[str]:
        """Return a block reason if an instruction violates Windows security boundaries."""
        for pat in _BLOCKED_POLICY_PATTERNS:
            if pat.search(text):
                return (
                    "Blocked by Windows security policy: JARVIS never disables Windows Defender/Firewall/UAC, "
                    "never requests silent administrator elevation, never accesses browser/OS credentials, "
                    "and never runs arbitrary shell commands."
                )
        return None

    def classify_instruction(self, text: str) -> PermissionLevel:
        """Classify raw user instruction text into SAFE / RESTRICTED / DANGEROUS / BLOCKED."""
        if self.check_forbidden_instruction(text):
            return PermissionLevel.BLOCKED
        lowered = text.lower()
        if any(word in lowered for word in _DANGEROUS_KEYWORDS):
            return PermissionLevel.DANGEROUS
        if any(word in lowered for word in _RESTRICTED_KEYWORDS):
            return PermissionLevel.RESTRICTED
        return PermissionLevel.SAFE

    def authorize(
        self,
        action_name: str,
        level: PermissionLevel,
        summary: str,
        risk_reason: str = "",
        args_preview: str = "",
        require_confirmation_for_restricted: bool = False,
    ) -> tuple[bool, str]:
        """Authorize a SAFE, RESTRICTED, DANGEROUS, or BLOCKED action."""
        if self._monitor and self._monitor.is_emergency_stopped():
            msg = "Emergency stop is active. Reset emergency stop with authentication before running actions."
            self._monitor.record("TOOL_BLOCKED", f"Denied '{action_name}': emergency stop active.", severity="WARNING")
            return False, msg

        if level == PermissionLevel.BLOCKED:
            logger.warning("Blocked disallowed action '%s': %s", action_name, risk_reason)
            if self._monitor:
                self._monitor.record("TOOL_BLOCKED", f"Blocked '{action_name}': {risk_reason}", severity="WARNING")
            return False, f"Blocked by security policy: {risk_reason or action_name}."

        if level == PermissionLevel.SAFE:
            if self._monitor:
                self._monitor.record("TOOL_ALLOWED", f"Allowed SAFE tool '{action_name}'.", severity="INFO")
            return True, "Approved (safe tool)."

        # RESTRICTED tier: requires authenticated session (or recent PIN verification) when auth is attached.
        if level == PermissionLevel.RESTRICTED:
            if self._auth is not None and self.require_auth_for_restricted:
                auth_res = self._auth.require_authentication(
                    reason=f"Authorize restricted action: {action_name}",
                    force_fresh=False,
                    allow_windows_hello=True,
                )
                if not auth_res.ok:
                    if self._monitor:
                        self._monitor.record("TOOL_DENIED", f"Auth failed for restricted '{action_name}': {auth_res.message}", severity="WARNING")
                    return False, auth_res.message

            if require_confirmation_for_restricted:
                ok_conf, conf_msg = self._request_confirmation(action_name, level, summary, risk_reason, args_preview)
                if not ok_conf:
                    return False, conf_msg

            if self._monitor:
                self._monitor.record("TOOL_ALLOWED", f"Authorized RESTRICTED tool '{action_name}'.", severity="INFO")
            return True, "Authorized (restricted tool)."

        # DANGEROUS tier: ALWAYS require fresh reauthentication (if auth attached) AND explicit user confirmation.
        if self._auth is not None:
            auth_res = self._auth.require_authentication(
                reason=f"Reauthenticate for dangerous action: {action_name}",
                force_fresh=True,
                allow_windows_hello=True,
            )
            if not auth_res.ok:
                if self._monitor:
                    self._monitor.record("TOOL_DENIED", f"Reauthentication denied '{action_name}': {auth_res.message}", severity="WARNING")
                return False, auth_res.message

        return self._request_confirmation(action_name, level, summary, risk_reason, args_preview)

    def _request_confirmation(
        self,
        action_name: str,
        level: PermissionLevel,
        summary: str,
        risk_reason: str,
        args_preview: str,
    ) -> tuple[bool, str]:
        if self._confirmer is None:
            logger.info("Denied '%s': confirmation required but no confirmer is attached.", action_name)
            if self._monitor:
                self._monitor.record("TOOL_DENIED", f"Denied '{action_name}': no confirmer attached.", severity="WARNING")
            return False, f"Confirmation required to {summary}, but interactive approval is unavailable."

        req = PermissionRequest(
            action_name=action_name,
            summary=summary,
            risk_reason=risk_reason or "Sensitive or potentially destructive desktop operation.",
            args_preview=args_preview,
            level=level,
        )
        try:
            approved = bool(self._confirmer(req))
        except Exception as exc:
            logger.error("Confirmation handler failed for '%s': %s", action_name, exc)
            if self._monitor:
                self._monitor.record("TOOL_DENIED", f"Confirmation error for '{action_name}': {exc}", severity="WARNING")
            return False, f"Confirmation failed: {exc}"

        if approved:
            if self._monitor:
                self._monitor.record("TOOL_ALLOWED", f"Confirmed {level.value.upper()} tool '{action_name}'.", severity="INFO")
            return True, "Confirmed by user."

        if self._monitor:
            self._monitor.record("TOOL_DENIED", f"User declined '{action_name}'.", severity="INFO")
        return False, f"Cancelled by user before performing: {summary}."
