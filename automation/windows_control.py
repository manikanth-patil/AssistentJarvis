"""Windows system control: audio volume, battery, hardware info, storage, date/time, and settings."""

from __future__ import annotations

import ctypes
import datetime
import logging
import os
import platform
import shutil
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger("jarvis.automation.windows_control")

_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_KEYEVENTF_KEYUP = 0x0002


@dataclass
class SystemControlResult:
    """Structured output from Windows system controls."""

    ok: bool
    message: str


def _send_virtual_key(vk_code: int, presses: int = 1) -> bool:
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    except AttributeError:
        return False
    for _ in range(max(1, presses)):
        user32.keybd_event(vk_code, 0, 0, 0)
        user32.keybd_event(vk_code, 0, _KEYEVENTF_KEYUP, 0)
    return True


class WindowsController:
    """Native Windows 11 system inspection and control utilities."""

    def adjust_volume(self, direction: str, steps: int = 4) -> SystemControlResult:
        """Raise, lower, or mute Windows master volume via hardware media key events."""
        mode = direction.strip().lower()
        clamped = max(1, min(steps, 15))
        if mode in {"up", "increase", "louder"}:
            if _send_virtual_key(_VK_VOLUME_UP, clamped):
                return SystemControlResult(True, "Volume increased.")
            return SystemControlResult(False, "Volume control is only supported on Windows.")
        if mode in {"down", "decrease", "quieter", "lower"}:
            if _send_virtual_key(_VK_VOLUME_DOWN, clamped):
                return SystemControlResult(True, "Volume decreased.")
            return SystemControlResult(False, "Volume control is only supported on Windows.")
        if mode in {"mute", "unmute", "toggle"}:
            if _send_virtual_key(_VK_VOLUME_MUTE, 1):
                return SystemControlResult(True, "Audio mute toggled.")
            return SystemControlResult(False, "Mute control is only supported on Windows.")
        return SystemControlResult(False, f"Unknown volume command '{direction}'.")

    def get_battery_status(self) -> SystemControlResult:
        """Inspect laptop battery charge percentage and AC power state."""
        try:
            import psutil

            batt = psutil.sensors_battery()
            if batt is not None:
                state = "charging" if batt.power_plugged else "on battery"
                extra = ""
                if not batt.power_plugged and batt.secsleft and batt.secsleft > 0:
                    mins = batt.secsleft // 60
                    extra = f", about {mins // 60}h {mins % 60}m remaining"
                return SystemControlResult(True, f"Battery is at {int(round(batt.percent))}% ({state}{extra}).")
        except Exception:
            pass

        class SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte),
                ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte),
                ("SystemStatusFlag", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong),
            ]

        try:
            status = SYSTEM_POWER_STATUS()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):  # type: ignore[attr-defined]
                pct = status.BatteryLifePercent
                if pct <= 100:
                    ac = "charging" if status.ACLineStatus == 1 else "on battery"
                    return SystemControlResult(True, f"Battery is at {pct}% ({ac}).")
        except Exception as exc:
            logger.debug("GetSystemPowerStatus failed: %s", exc)

        return SystemControlResult(False, "Battery information is unavailable on this device.")

    def get_system_info(self) -> SystemControlResult:
        """Report OS version, architecture, CPU cores, and RAM summary."""
        arch = platform.machine() or "Unknown"
        os_desc = f"{platform.system()} {platform.release()} (Build {platform.version()})"
        cpu_count = os.cpu_count() or 1
        ram_text = "RAM unavailable"
        try:
            import psutil

            vm = psutil.virtual_memory()
            total_gb = vm.total / (1024**3)
            avail_gb = vm.available / (1024**3)
            ram_text = f"{avail_gb:.1f} GB free of {total_gb:.1f} GB RAM ({vm.percent:.0f}% used)"
        except ImportError:
            pass
        return SystemControlResult(
            True,
            f"System: {os_desc}, architecture {arch}, {cpu_count} logical CPUs, {ram_text}.",
        )

    def get_storage_info(self, drive_path: str = "C:\\") -> SystemControlResult:
        """Report free and total disk space for installed Windows drives."""
        drives = []
        for letter in ("C:\\", "D:\\"):
            if os.path.exists(letter):
                drives.append(letter)
        if not drives:
            drives = [drive_path]

        summaries = []
        for drv in drives:
            try:
                usage = shutil.disk_usage(drv)
                free_gb = usage.free / (1024**3)
                total_gb = usage.total / (1024**3)
                summaries.append(f"{drv[:2]} {free_gb:.1f} GB free of {total_gb:.1f} GB")
            except OSError:
                continue
        if not summaries:
            return SystemControlResult(False, "Could not inspect disk storage.")
        return SystemControlResult(True, "Storage: " + "; ".join(summaries) + ".")

    def get_datetime_summary(self, now: Optional[datetime.datetime] = None) -> SystemControlResult:
        """Return human-readable local date, weekday, and time."""
        current = now or datetime.datetime.now()
        formatted = current.strftime("%A, %B %d, %Y at %I:%M %p").replace(" 0", " ")
        return SystemControlResult(True, f"It is {formatted}.")

    def open_windows_settings(self, page: str = "") -> SystemControlResult:
        """Open Windows Settings or a named subsection via ms-settings URI."""
        pages = {
            "": "ms-settings:",
            "wifi": "ms-settings:network-wifi",
            "bluetooth": "ms-settings:bluetooth",
            "sound": "ms-settings:sound",
            "display": "ms-settings:display",
            "privacy": "ms-settings:privacy-microphone",
            "microphone": "ms-settings:privacy-microphone",
            "battery": "ms-settings:batterysaver",
            "update": "ms-settings:windowsupdate",
        }
        uri = pages.get(page.strip().lower(), "ms-settings:")
        try:
            os.startfile(uri)  # type: ignore[attr-defined]
            label = f"Windows {page} settings" if page.strip() else "Windows Settings"
            return SystemControlResult(True, f"Opening {label}.")
        except OSError as exc:
            return SystemControlResult(False, f"Could not open Windows Settings: {exc}")
