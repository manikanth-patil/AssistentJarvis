"""Windows system control: audio volume, battery, hardware info, storage, date/time, and settings."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import datetime
import logging
import os
import platform
import shutil
import struct
import subprocess
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from memory.memory_manager import contains_sensitive_secret

logger = logging.getLogger("jarvis.automation.windows_control")

_VK_CONTROL = 0x11
_VK_SHIFT = 0x10
_VK_TAB = 0x09
_VK_T = 0x54
_VK_V = 0x56
_VK_W = 0x57
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_VK_MEDIA_NEXT = 0xB0
_VK_MEDIA_PREV = 0xB1
_VK_MEDIA_STOP = 0xB2
_VK_MEDIA_PLAY_PAUSE = 0xB3
_KEYEVENTF_KEYUP = 0x0002
_CF_UNICODETEXT = 13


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


def _send_key_combo(*vk_codes: int) -> bool:
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    except AttributeError:
        return False
    for vk in vk_codes:
        user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vk_codes):
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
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

    def media_control(self, action: str) -> SystemControlResult:
        """Control media playback (play/pause, next, previous, stop) via Windows media virtual keys."""
        mode = " ".join(action.strip().lower().split())
        key_map = {
            "play": (_VK_MEDIA_PLAY_PAUSE, "Toggled media play/pause."),
            "pause": (_VK_MEDIA_PLAY_PAUSE, "Toggled media play/pause."),
            "play_pause": (_VK_MEDIA_PLAY_PAUSE, "Toggled media play/pause."),
            "resume": (_VK_MEDIA_PLAY_PAUSE, "Toggled media play/pause."),
            "next": (_VK_MEDIA_NEXT, "Skipped to next track."),
            "next track": (_VK_MEDIA_NEXT, "Skipped to next track."),
            "previous": (_VK_MEDIA_PREV, "Returned to previous track."),
            "prev": (_VK_MEDIA_PREV, "Returned to previous track."),
            "stop": (_VK_MEDIA_STOP, "Stopped media playback."),
        }
        entry = key_map.get(mode)
        if entry is None:
            return SystemControlResult(False, f"Unknown media action '{action}'. Use play, pause, next, previous, or stop.")
        vk, msg = entry
        if _send_virtual_key(vk, 1):
            return SystemControlResult(True, msg)
        return SystemControlResult(False, "Media playback control is only supported on Windows.")

    def read_clipboard(self) -> SystemControlResult:
        """Read clipboard text safely while refusing to expose secret tokens or credentials."""
        if os.name != "nt":
            return SystemControlResult(False, "Clipboard reading is only supported on Windows.")
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.GetClipboardData.restype = wintypes.HANDLE
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]

        if not user32.OpenClipboard(0):
            return SystemControlResult(False, "Clipboard is currently busy with another application.")
        try:
            if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                return SystemControlResult(False, "Clipboard does not currently contain text.")
            handle = user32.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return SystemControlResult(False, "Clipboard is empty.")
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return SystemControlResult(False, "Could not lock clipboard memory.")
            try:
                text = ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

        cleaned = text.strip()
        if not cleaned:
            return SystemControlResult(False, "Clipboard is empty.")
        if contains_sensitive_secret(cleaned):
            return SystemControlResult(False, "Clipboard appears to contain an API key, token, or password—blocked for safety.")
        preview = cleaned[:1500]
        return SystemControlResult(True, f"Clipboard contents:\n{preview}")

    def write_clipboard(self, text: str) -> SystemControlResult:
        """Copy non-secret text onto the Windows clipboard."""
        if os.name != "nt":
            return SystemControlResult(False, "Clipboard writing requires Windows.")
        cleaned = text.strip()
        if not cleaned:
            return SystemControlResult(False, "Specify text to copy to the clipboard.")
        if contains_sensitive_secret(cleaned):
            return SystemControlResult(False, "Refused to place credential or secret-like text on clipboard.")

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        GMEM_MOVEABLE = 0x0002
        encoded = (cleaned + "\x00").encode("utf-16-le")
        kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]

        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not h_mem:
            return SystemControlResult(False, "Could not allocate clipboard buffer.")
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            return SystemControlResult(False, "Could not lock clipboard buffer.")
        ctypes.memmove(ptr, encoded, len(encoded))
        kernel32.GlobalUnlock(h_mem)

        if not user32.OpenClipboard(0):
            return SystemControlResult(False, "Clipboard is busy with another application.")
        try:
            user32.EmptyClipboard()
            if not user32.SetClipboardData(_CF_UNICODETEXT, h_mem):
                return SystemControlResult(False, "Failed to update Windows clipboard.")
        finally:
            user32.CloseClipboard()
        return SystemControlResult(True, "Copied text to the Windows clipboard.")

    def paste_clipboard(self) -> SystemControlResult:
        """Send Ctrl+V to paste clipboard contents into the active window."""
        if os.name != "nt":
            return SystemControlResult(False, "Paste shortcut requires Windows.")
        if _send_key_combo(_VK_CONTROL, _VK_V):
            return SystemControlResult(True, "Pasted clipboard contents.")
        return SystemControlResult(False, "Could not send paste shortcut.")

    def lock_windows(self) -> SystemControlResult:
        """Lock the Windows workstation session cleanly."""
        if os.name != "nt":
            return SystemControlResult(False, "Locking workstation requires Windows.")
        if ctypes.windll.user32.LockWorkStation():  # type: ignore[attr-defined]
            return SystemControlResult(True, "Locking Windows workstation.")
        return SystemControlResult(False, "Windows could not lock the workstation.")

    def power_action(self, action: str) -> SystemControlResult:
        """Execute user-confirmed sleep or restart power action safely."""
        if os.name != "nt":
            return SystemControlResult(False, "System power actions require Windows.")
        mode = action.strip().lower()
        if mode == "sleep":
            try:
                ok = bool(ctypes.windll.powrprof.SetSuspendState(0, 0, 0))  # type: ignore[attr-defined]
                return SystemControlResult(ok, "Putting computer to sleep." if ok else "Sleep transition failed.")
            except Exception as exc:
                return SystemControlResult(False, f"Sleep failed: {exc}")
        if mode == "restart":
            try:
                proc = subprocess.run(["shutdown", "/r", "/t", "5"], capture_output=True, text=True, timeout=10)
                if proc.returncode == 0:
                    return SystemControlResult(True, "Windows will restart in 5 seconds.")
                return SystemControlResult(False, proc.stderr.strip() or "Restart command failed.")
            except Exception as exc:
                return SystemControlResult(False, f"Restart failed: {exc}")
        if mode == "shutdown":
            try:
                proc = subprocess.run(["shutdown", "/s", "/t", "5"], capture_output=True, text=True, timeout=10)
                if proc.returncode == 0:
                    return SystemControlResult(True, "Windows will shut down in 5 seconds.")
                return SystemControlResult(False, proc.stderr.strip() or "Shutdown command failed.")
            except Exception as exc:
                return SystemControlResult(False, f"Shutdown failed: {exc}")
        return SystemControlResult(False, f"Unsupported power action '{action}'. Use sleep, restart, or shutdown.")

    def adjust_brightness(self, direction_or_level: str) -> SystemControlResult:
        """Adjust or set internal display brightness via WMI (where hardware panel supports it)."""
        if os.name != "nt":
            return SystemControlResult(False, "Brightness control requires Windows.")
        ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if not Path(ps_exe).exists():
            ps_exe = shutil.which("powershell.exe") or ""
        if not ps_exe:
            return SystemControlResult(False, "PowerShell unavailable for brightness control.")

        raw = direction_or_level.strip().lower().rstrip("%")
        script = (
            "$cur = (Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop).CurrentBrightness; "
            "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop; "
            "$req = $env:JARVIS_BRIGHTNESS; "
            "if ($req -eq 'up') { $target = [Math]::Min(100, $cur + 15) } "
            "elseif ($req -eq 'down') { $target = [Math]::Max(5, $cur - 15) } "
            "else { $target = [Math]::Max(0, [Math]::Min(100, [int]$req)) }; "
            "$null = Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{Timeout=1; Brightness=$target}; "
            "Write-Output ('BRIGHTNESS:' + $target)"
        )
        env = os.environ.copy()
        env["JARVIS_BRIGHTNESS"] = "up" if raw in {"up", "increase", "brighter"} else ("down" if raw in {"down", "decrease", "dimmer", "lower"} else raw)
        try:
            proc = subprocess.run(
                [ps_exe, "-NoProfile", "-Command", script],
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = (proc.stdout or "").strip()
            if proc.returncode == 0 and out.startswith("BRIGHTNESS:"):
                return SystemControlResult(True, f"Screen brightness set to {out.split(':', 1)[1]}%.")
            return SystemControlResult(False, proc.stderr.strip() or "Display brightness WMI control is not supported on this monitor.")
        except Exception as exc:
            return SystemControlResult(False, f"Brightness adjustment failed: {exc}")

    def get_active_media_session(self) -> SystemControlResult:
        """Identify the active Windows media application and playback track via WinRT SMTC."""
        if os.name != "nt":
            return SystemControlResult(False, "Active media session lookup requires Windows.")
        ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if not Path(ps_exe).exists():
            ps_exe = shutil.which("powershell.exe") or ""
        if not ps_exe:
            return SystemControlResult(False, "PowerShell unavailable for media session query.")
        script = (
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
            "$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]; "
            "$mgr = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync().GetAwaiter().GetResult(); "
            "$sess = $mgr.GetCurrentSession(); "
            "if ($null -eq $sess) { Write-Output 'NONE'; exit 0 }; "
            "$app = $sess.SourceAppUserModelId; "
            "$info = $sess.GetPlaybackInfo(); "
            "$props = $sess.TryGetMediaPropertiesAsync().GetAwaiter().GetResult(); "
            "Write-Output ('APP=' + $app + '|STATUS=' + $info.PlaybackStatus + '|TITLE=' + $props.Title + '|ARTIST=' + $props.Artist)"
        )
        try:
            proc = subprocess.run(
                [ps_exe, "-NoProfile", "-Command", script],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = (proc.stdout or "").strip()
            if not out or out == "NONE":
                return SystemControlResult(True, "No active Windows media playback session was detected.")
            parts = dict(p.split("=", 1) for p in out.split("|") if "=" in p)
            app_name = parts.get("APP", "Unknown").split("!")[-1]
            status = parts.get("STATUS", "Unknown")
            title = parts.get("TITLE", "").strip()
            artist = parts.get("ARTIST", "").strip()
            track = f" — “{title}”" + (f" by {artist}" if artist else "") if title else ""
            return SystemControlResult(True, f"Active media app: {app_name} ({status}){track}.")
        except Exception as exc:
            return SystemControlResult(False, f"Could not query active media session: {exc}")

    def check_wifi_status(self) -> SystemControlResult:
        """Inspect active Wi-Fi connection SSID and signal strength on Windows."""
        if os.name != "nt":
            return SystemControlResult(False, "Wi-Fi check requires Windows.")
        try:
            proc = subprocess.run(
                ["netsh", "wlan", "show", "interfaces"],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = (proc.stdout or "").strip()
            if proc.returncode != 0 or not out:
                return SystemControlResult(False, "Could not query Wi-Fi interface status.")
            state, ssid, signal = "disconnected", "", ""
            for line in out.splitlines():
                if ":" not in line:
                    continue
                k, v = [p.strip() for p in line.split(":", 1)]
                kl = k.lower()
                if kl == "state":
                    state = v
                elif kl == "ssid" and not ssid:
                    ssid = v
                elif kl == "signal":
                    signal = v
            if ssid and "connected" in state.lower():
                return SystemControlResult(True, f"Wi-Fi is connected to '{ssid}' (signal: {signal or 'unknown'}).")
            return SystemControlResult(True, f"Wi-Fi status: {state}.")
        except Exception as exc:
            return SystemControlResult(False, f"Wi-Fi check failed: {exc}")

    def check_bluetooth_status(self) -> SystemControlResult:
        """Inspect Windows Bluetooth devices cleanly via PowerShell PnP query."""
        if os.name != "nt":
            return SystemControlResult(False, "Bluetooth check requires Windows.")
        ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if not Path(ps_exe).exists():
            ps_exe = shutil.which("powershell.exe") or ""
        if not ps_exe:
            return SystemControlResult(False, "PowerShell unavailable for Bluetooth check.")
        script = (
            "$devs = Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'OK' }; "
            "if (-not $devs) { Write-Output 'NONE' } else { ($devs | Select-Object -First 8 -ExpandProperty FriendlyName) -join '; ' }"
        )
        try:
            proc = subprocess.run(
                [ps_exe, "-NoProfile", "-Command", script],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = (proc.stdout or "").strip()
            if out == "NONE" or not out:
                return SystemControlResult(True, "Bluetooth is disabled or no active Bluetooth devices were detected.")
            return SystemControlResult(True, f"Active Bluetooth adapters/devices: {out}.")
        except Exception as exc:
            return SystemControlResult(False, f"Bluetooth check failed: {exc}")

    def open_task_manager(self) -> SystemControlResult:
        """Open Windows Task Manager."""
        if os.name != "nt":
            return SystemControlResult(False, "Task Manager is only available on Windows.")
        try:
            os.startfile("taskmgr.exe")  # type: ignore[attr-defined]
            return SystemControlResult(True, "Opening Windows Task Manager.")
        except OSError as exc:
            return SystemControlResult(False, f"Could not open Task Manager: {exc}")

    def browser_tab_control(self, action: str) -> SystemControlResult:
        """Send standard browser tab shortcuts (new, close, next, previous, reopen) to the active browser."""
        mode = action.strip().lower().replace(" ", "_")
        mapping = {
            "new_tab": ((_VK_CONTROL, _VK_T), "Opened a new browser tab."),
            "close_tab": ((_VK_CONTROL, _VK_W), "Closed the active browser tab."),
            "next_tab": ((_VK_CONTROL, _VK_TAB), "Switched to the next browser tab."),
            "previous_tab": ((_VK_CONTROL, _VK_SHIFT, _VK_TAB), "Switched to the previous browser tab."),
            "reopen_tab": ((_VK_CONTROL, _VK_SHIFT, _VK_T), "Reopened the last closed browser tab."),
        }
        entry = mapping.get(mode)
        if entry is None:
            return SystemControlResult(False, f"Unsupported browser tab action '{action}'.")
        keys, msg = entry
        if _send_key_combo(*keys):
            return SystemControlResult(True, msg)
        return SystemControlResult(False, "Browser tab control requires Windows.")

    @staticmethod
    def _encode_png_rgb(width: int, height: int, rgb_bytes: bytes) -> bytes:
        """Encode raw top-down 24-bit RGB rows into a valid PNG without external imaging deps."""
        stride = width * 3
        raw = bytearray()
        for y in range(height):
            raw.append(0)  # PNG filter type 0 (None)
            start = y * stride
            raw.extend(rgb_bytes[start : start + stride])

        def chunk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

        ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
        idat = zlib.compress(bytes(raw), level=6)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")

    def capture_screenshot_bytes(self) -> Tuple[bool, bytes, str, int, int]:
        """Capture the primary desktop screen in-memory as verified PNG bytes (zero background capture)."""
        if os.name != "nt":
            return False, b"", "Desktop screenshot capture requires Windows.", 0, 0
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass

        width = int(user32.GetSystemMetrics(0))
        height = int(user32.GetSystemMetrics(1))
        if width <= 0 or height <= 0:
            return False, b"", "Could not determine desktop screen dimensions.", 0, 0

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        hdc_screen = user32.GetDC(0)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        hbitmap = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
        old_obj = gdi32.SelectObject(hdc_mem, hbitmap)
        SRCCOPY = 0x00CC0020
        try:
            if not gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_screen, 0, 0, SRCCOPY):
                return False, b"", "Screen capture BitBlt failed.", 0, 0
            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth = width
            bmi.biHeight = -height  # Top-down DIB
            bmi.biPlanes = 1
            bmi.biBitCount = 24
            bmi.biCompression = 0  # BI_RGB

            # GDI 24-bit scanlines are 4-byte aligned and BGR ordered.
            row_bytes = ((width * 3 + 3) // 4) * 4
            buf = (ctypes.c_ubyte * (row_bytes * height))()
            lines = gdi32.GetDIBits(hdc_mem, hbitmap, 0, height, buf, ctypes.byref(bmi), 0)
            if lines != height:
                return False, b"", "GetDIBits failed to read captured pixels.", 0, 0

            raw_view = bytes(buf)
            try:
                import numpy as np

                arr = np.frombuffer(raw_view, dtype=np.uint8).reshape((height, row_bytes))
                bgr = arr[:, : width * 3].reshape((height, width, 3))
                rgb_bytes = np.ascontiguousarray(bgr[:, :, ::-1]).tobytes()
            except Exception:
                rgb = bytearray(width * height * 3)
                for y in range(height):
                    src_row = y * row_bytes
                    dst_row = y * width * 3
                    for x in range(width):
                        rgb[dst_row + x * 3] = raw_view[src_row + x * 3 + 2]
                        rgb[dst_row + x * 3 + 1] = raw_view[src_row + x * 3 + 1]
                        rgb[dst_row + x * 3 + 2] = raw_view[src_row + x * 3]
                rgb_bytes = bytes(rgb)

            png_bytes = self._encode_png_rgb(width, height, rgb_bytes)
            return True, png_bytes, "OK", width, height
        except Exception as exc:
            return False, b"", f"Screenshot capture failed: {exc}", 0, 0
        finally:
            gdi32.SelectObject(hdc_mem, old_obj)
            gdi32.DeleteObject(hbitmap)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(0, hdc_screen)

    def capture_screenshot(self, output_path: Path) -> SystemControlResult:
        """Capture the primary Windows desktop screen directly into a verified PNG file."""
        ok, png_bytes, msg, width, height = self.capture_screenshot_bytes()
        if not ok:
            return SystemControlResult(False, msg)
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(png_bytes)
            return SystemControlResult(True, f"Screenshot saved ({width}x{height}) at {output_path}.")
        except Exception as exc:
            return SystemControlResult(False, f"Screenshot save failed: {exc}")
