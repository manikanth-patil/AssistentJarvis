"""Windows application launching (allowlist-only), window switching, and safe process closing."""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger("jarvis.automation.applications")

# Allowlisted desktop productivity applications only (no shells/admin binaries).
_APP_CATALOG: Dict[str, Dict[str, object]] = {
    "chrome": {
        "display": "Google Chrome",
        "commands": ["chrome.exe"],
        "paths": [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
        ],
        "process_names": ["chrome.exe"],
    },
    "edge": {
        "display": "Microsoft Edge",
        "commands": ["msedge.exe"],
        "paths": [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ],
        "process_names": ["msedge.exe"],
    },
    "vscode": {
        "display": "Visual Studio Code",
        "commands": ["code.cmd", "code.exe", "code"],
        "paths": [
            r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
            r"C:\Program Files\Microsoft VS Code\Code.exe",
        ],
        "process_names": ["Code.exe"],
    },
    "notepad": {
        "display": "Notepad",
        "commands": ["notepad.exe"],
        "paths": [r"C:\Windows\System32\notepad.exe"],
        "process_names": ["Notepad.exe", "notepad.exe"],
    },
    "calculator": {
        "display": "Calculator",
        "commands": ["calc.exe"],
        "paths": [r"C:\Windows\System32\calc.exe"],
        "process_names": ["CalculatorApp.exe", "calc.exe"],
    },
    "explorer": {
        "display": "File Explorer",
        "commands": ["explorer.exe"],
        "paths": [r"C:\Windows\explorer.exe"],
        "process_names": ["explorer.exe"],
    },
    "settings": {
        "display": "Windows Settings",
        "uri": "ms-settings:",
        "process_names": ["SystemSettings.exe"],
    },
}

_ALIASES: Dict[str, str] = {
    "google chrome": "chrome",
    "browser": "chrome",
    "microsoft edge": "edge",
    "visual studio code": "vscode",
    "vs code": "vscode",
    "code": "vscode",
    "file explorer": "explorer",
    "windows explorer": "explorer",
    "calc": "calculator",
    "windows settings": "settings",
}

# System / shell / admin tools that JARVIS refuses to launch or terminate.
_BLOCKED_EXECUTABLES = {
    "cmd",
    "cmd.exe",
    "command prompt",
    "powershell",
    "powershell.exe",
    "pwsh",
    "pwsh.exe",
    "terminal",
    "windows terminal",
    "wt",
    "wt.exe",
    "regedit",
    "regedit.exe",
    "netsh",
    "netsh.exe",
    "sc",
    "sc.exe",
    "taskkill",
    "taskkill.exe",
    "schtasks",
    "schtasks.exe",
    "wscript",
    "wscript.exe",
    "cscript",
    "cscript.exe",
    "mshta",
    "mshta.exe",
    "runas",
    "runas.exe",
    "diskpart",
    "diskpart.exe",
    "bcdedit",
    "bcdedit.exe",
    "vssadmin",
    "vssadmin.exe",
    "mmc",
    "mmc.exe",
    "csrss.exe",
    "lsass.exe",
    "winlogon.exe",
    "services.exe",
    "svchost.exe",
    "explorer.exe",
}


@dataclass
class AppActionResult:
    """Result of an application or window operation."""

    ok: bool
    message: str
    target: str = ""


def _normalize_app_name(app_name: str) -> str:
    cleaned = " ".join(app_name.strip().lower().split())
    if cleaned in _APP_CATALOG:
        return cleaned
    return _ALIASES.get(cleaned, cleaned)


def _is_blocked_name(name: str) -> bool:
    norm = " ".join(name.strip().lower().split())
    base = Path(norm).name
    return norm in _BLOCKED_EXECUTABLES or base in _BLOCKED_EXECUTABLES


def _resolve_executable(spec: Dict[str, object]) -> Optional[str]:
    for raw_path in spec.get("paths", []):  # type: ignore[union-attr]
        expanded = os.path.expandvars(str(raw_path))
        if Path(expanded).exists():
            return expanded
    for cmd in spec.get("commands", []):  # type: ignore[union-attr]
        found = shutil.which(str(cmd))
        if found:
            return found
    return None


def _search_start_menu(query: str) -> Optional[Path]:
    """Locate a safe Start Menu .lnk shortcut matching the requested application name."""
    roots = [
        Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs")),
        Path(os.path.expandvars(r"%PROGRAMDATA%\Microsoft\Windows\Start Menu\Programs")),
    ]
    needle = query.strip().lower()
    if not needle:
        return None
    for root in roots:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            stem = lnk.stem.lower()
            if needle in stem and not any(bad in stem for bad in ("powershell", "command prompt", "terminal", "admin", "registry")):
                return lnk
    return None


class ApplicationController:
    """Launch allowlisted applications, close user apps safely, and switch active windows."""

    def __init__(self, launcher=None, process_runner=None) -> None:
        self._launcher = launcher
        self._process_runner = process_runner

    def open_application(self, app_name: str, extra_args: Optional[List[str]] = None) -> AppActionResult:
        """Launch a safe allowlisted application or benign Start Menu app shortcut."""
        if not app_name or not app_name.strip():
            return AppActionResult(False, "No application name was provided.")

        if _is_blocked_name(app_name):
            return AppActionResult(
                False,
                f"Launching system shell or administrative tool '{app_name.strip()}' is blocked by security policy.",
            )

        # Reject CLI switch injection via extra_args unless they are plain verified filesystem paths.
        safe_args: List[str] = []
        for arg in (extra_args or []):
            s = str(arg).strip()
            if not s or s.startswith("-") or any(ch in s for ch in ("&", "|", ";", "`", "\n", "\r", "\x00")):
                return AppActionResult(False, "Rejected unsafe application launch arguments.")
            safe_args.append(s)

        key = _normalize_app_name(app_name)
        spec = _APP_CATALOG.get(key)
        display_name = str(spec["display"]) if spec else app_name.strip()

        if self._launcher is not None:
            return self._launcher(key, display_name, safe_args)

        if spec and "uri" in spec:
            try:
                os.startfile(str(spec["uri"]))  # type: ignore[attr-defined]
                return AppActionResult(True, f"Opening {display_name}.", target=str(spec["uri"]))
            except OSError as exc:
                return AppActionResult(False, f"Could not open {display_name}: {exc}")

        if spec:
            exe = _resolve_executable(spec)
            if exe:
                try:
                    cmd = [exe] + safe_args
                    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return AppActionResult(True, f"Opening {display_name}.", target=exe)
                except OSError as exc:
                    return AppActionResult(False, f"Failed to launch {display_name}: {exc}")

        # Only inspect Start Menu .lnk shortcuts without extra CLI args (never arbitrary PATH binaries).
        if not safe_args:
            shortcut = _search_start_menu(app_name)
            if shortcut is not None:
                try:
                    os.startfile(str(shortcut))  # type: ignore[attr-defined]
                    return AppActionResult(True, f"Opening {shortcut.stem}.", target=str(shortcut))
                except OSError as exc:
                    return AppActionResult(False, f"Failed to open {shortcut.stem}: {exc}")

        return AppActionResult(False, f"'{app_name.strip()}' is not in the approved application list or is not installed.")

    def close_application(self, app_name: str) -> AppActionResult:
        """Close a running user application gracefully (critical Windows processes are blocked)."""
        if not app_name or not app_name.strip():
            return AppActionResult(False, "Specify which application to close.")

        if _is_blocked_name(app_name):
            return AppActionResult(False, f"Closing critical Windows or shell process '{app_name.strip()}' is blocked.")

        key = _normalize_app_name(app_name)
        spec = _APP_CATALOG.get(key)
        candidates: List[str] = []
        if spec and "process_names" in spec:
            candidates = list(spec["process_names"])  # type: ignore[arg-type]
        else:
            cleaned = Path(app_name.strip()).name
            if not cleaned or any(ch in cleaned for ch in (" ", "&", "|", ";", "/", "\\")):
                return AppActionResult(False, "Invalid process name.")
            candidates = [cleaned if cleaned.lower().endswith(".exe") else f"{cleaned}.exe"]

        for proc_name in candidates:
            if _is_blocked_name(proc_name):
                return AppActionResult(False, f"Closing protected Windows process '{proc_name}' is blocked.")

        if self._process_runner is not None:
            return self._process_runner(candidates)

        for proc_name in candidates:
            proc = subprocess.run(
                ["taskkill", "/IM", proc_name],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if proc.returncode == 0:
                display = str(spec["display"]) if spec else proc_name
                return AppActionResult(True, f"Closed {display}.", target=proc_name)

        return AppActionResult(False, f"No running window for {app_name.strip()} accepted a close request.")

    def list_open_windows(self) -> List[Tuple[int, str]]:
        """Enumerate visible top-level windows as (hwnd, title) pairs."""
        windows: List[Tuple[int, str]] = []
        try:
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        except AttributeError:
            return windows

        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if title:
                windows.append((int(hwnd), title))
            return True

        user32.EnumWindows(EnumWindowsProc(callback), 0)
        return windows

    def switch_to_window(self, title_query: str) -> AppActionResult:
        """Bring the first visible window whose title contains title_query to the foreground."""
        needle = title_query.strip().lower()
        if not needle:
            return AppActionResult(False, "Specify which window you want to switch to.")

        windows = self.list_open_windows()
        for hwnd, title in windows:
            if needle in title.lower():
                try:
                    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
                    SW_RESTORE = 9
                    if user32.IsIconic(hwnd):
                        user32.ShowWindow(hwnd, SW_RESTORE)
                    user32.SetForegroundWindow(hwnd)
                    return AppActionResult(True, f"Switched to {title}.", target=title)
                except Exception as exc:
                    logger.warning("Window switch failed for '%s': %s", title, exc)
                    return AppActionResult(False, f"Could not focus window '{title}': {exc}")

        return AppActionResult(False, f"No open window matched '{title_query}'.")
