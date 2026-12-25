"""Real-time Windows 11 ARM64 system monitoring service (psutil + safe N/A hardware fallbacks)."""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import time
from dataclasses import dataclass, field
from typing import List, Optional

logger = logging.getLogger("jarvis.core.system_monitor")


@dataclass
class ProcessSnapshot:
    """Running process entry."""

    pid: int
    name: str
    cpu_percent: float
    memory_mb: float


@dataclass
class SystemMetricsSnapshot:
    """Real hardware & OS telemetry; unsupported sensors are explicitly None (rendered as N/A)."""

    cpu_percent: Optional[float] = None
    ram_percent: Optional[float] = None
    ram_used_gb: Optional[float] = None
    ram_total_gb: Optional[float] = None
    gpu_percent: Optional[float] = None
    cpu_temp_c: Optional[float] = None
    battery_percent: Optional[float] = None
    power_plugged: Optional[bool] = None
    disk_percent: Optional[float] = None
    disk_free_gb: Optional[float] = None
    disk_total_gb: Optional[float] = None
    net_up_kbps: Optional[float] = None
    net_down_kbps: Optional[float] = None
    process_count: int = 0
    top_processes: List[ProcessSnapshot] = field(default_factory=list)


class SystemMonitorService:
    """Collects non-blocking real OS telemetry without inventing unavailable sensors."""

    def __init__(self) -> None:
        self._last_net_sent: Optional[int] = None
        self._last_net_recv: Optional[int] = None
        self._last_net_ts: Optional[float] = None
        try:
            import psutil

            psutil.cpu_percent(interval=None)
        except Exception:
            pass

    def collect(self, max_processes: int = 12) -> SystemMetricsSnapshot:
        """Sample CPU, RAM, battery, network throughput, disk, temperatures/GPU (if supported), and top procs."""
        snap = SystemMetricsSnapshot()
        try:
            import psutil
        except ImportError:
            # Minimal stdlib fallback when psutil is absent
            try:
                usage = shutil.disk_usage("C:\\" if os.name == "nt" else "/")
                snap.disk_total_gb = usage.total / (1024**3)
                snap.disk_free_gb = usage.free / (1024**3)
                snap.disk_percent = ((usage.total - usage.free) / usage.total) * 100.0 if usage.total else None
            except OSError:
                pass
            return snap

        try:
            snap.cpu_percent = float(psutil.cpu_percent(interval=None))
        except Exception:
            pass

        try:
            vm = psutil.virtual_memory()
            snap.ram_percent = float(vm.percent)
            snap.ram_used_gb = vm.used / (1024**3)
            snap.ram_total_gb = vm.total / (1024**3)
        except Exception:
            pass

        try:
            batt = psutil.sensors_battery()
            if batt is not None:
                snap.battery_percent = float(batt.percent)
                snap.power_plugged = bool(batt.power_plugged)
        except Exception:
            pass

        # Real temperature only if driver exposes it (never invented; stays None -> N/A on Snapdragon if unsupported)
        if hasattr(psutil, "sensors_temperatures"):
            try:
                temps = psutil.sensors_temperatures()
                if temps:
                    for entries in temps.values():
                        if entries:
                            snap.cpu_temp_c = float(entries[0].current)
                            break
            except Exception:
                pass

        try:
            disk_root = "C:\\" if os.path.exists("C:\\") else "/"
            du = psutil.disk_usage(disk_root)
            snap.disk_percent = float(du.percent)
            snap.disk_free_gb = du.free / (1024**3)
            snap.disk_total_gb = du.total / (1024**3)
        except Exception:
            pass

        try:
            nio = psutil.net_io_counters()
            now = time.monotonic()
            if nio is not None:
                if (
                    self._last_net_ts is not None
                    and self._last_net_sent is not None
                    and self._last_net_recv is not None
                ):
                    dt = max(0.1, now - self._last_net_ts)
                    snap.net_up_kbps = max(0.0, (nio.bytes_sent - self._last_net_sent) / 1024.0 / dt)
                    snap.net_down_kbps = max(0.0, (nio.bytes_recv - self._last_net_recv) / 1024.0 / dt)
                else:
                    snap.net_up_kbps = 0.0
                    snap.net_down_kbps = 0.0
                self._last_net_sent = int(nio.bytes_sent)
                self._last_net_recv = int(nio.bytes_recv)
                self._last_net_ts = now
        except Exception:
            pass

        try:
            procs: List[ProcessSnapshot] = []
            for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
                info = p.info
                mem_info = info.get("memory_info")
                mem_mb = (mem_info.rss / (1024 * 1024)) if mem_info else 0.0
                procs.append(
                    ProcessSnapshot(
                        pid=int(info.get("pid") or 0),
                        name=str(info.get("name") or "unknown"),
                        cpu_percent=float(info.get("cpu_percent") or 0.0),
                        memory_mb=round(mem_mb, 1),
                    )
                )
            snap.process_count = len(procs)
            procs.sort(key=lambda x: (x.memory_mb, x.cpu_percent), reverse=True)
            snap.top_processes = procs[:max_processes]
        except Exception:
            pass

        return snap

    @staticmethod
    def format_metric(val: Optional[float], suffix: str = "%", precision: int = 1) -> str:
        """Render real sensor reading or honest N/A when unsupported."""
        if val is None:
            return "N/A"
        if precision == 0:
            return f"{int(round(val))}{suffix}"
        return f"{val:.{precision}f}{suffix}"

    def diagnose_performance(self, focus: str = "general", top_n: int = 5) -> str:
        """Analyze real OS metrics and top consumers cleanly without modifying processes."""
        snap = self.collect(max_processes=max(3, top_n))
        cpu_txt = self.format_metric(snap.cpu_percent, "%", 1)
        ram_txt = (
            f"{snap.ram_percent:.1f}% ({snap.ram_used_gb:.1f}/{snap.ram_total_gb:.1f} GB)"
            if snap.ram_percent is not None and snap.ram_used_gb is not None and snap.ram_total_gb is not None
            else self.format_metric(snap.ram_percent, "%", 1)
        )
        disk_txt = (
            f"{snap.disk_percent:.1f}% used ({snap.disk_free_gb:.1f} GB free)"
            if snap.disk_percent is not None and snap.disk_free_gb is not None
            else self.format_metric(snap.disk_percent, "%", 1)
        )
        batt_txt = (
            f"{int(round(snap.battery_percent))}% ({'plugged in' if snap.power_plugged else 'on battery'})"
            if snap.battery_percent is not None
            else "N/A"
        )

        notes: List[str] = []
        if snap.ram_percent is not None and snap.ram_percent >= 85.0:
            notes.append("High RAM usage (>=85%) may be slowing down switching and multitasking.")
        if snap.cpu_percent is not None and snap.cpu_percent >= 80.0:
            notes.append("High CPU utilization (>=80%) is keeping cores busy.")
        if snap.disk_percent is not None and snap.disk_percent >= 90.0:
            notes.append("Low free disk space (>=90% full) can degrade paging and I/O.")
        if not notes:
            notes.append("CPU, memory, and disk utilization are within normal operating ranges.")

        top_lines = [
            f"- {p.name} (PID {p.pid}): {p.memory_mb:.1f} MB RAM, {p.cpu_percent:.1f}% CPU"
            for p in snap.top_processes[:top_n]
        ] or ["- Detailed process telemetry requires psutil."]

        if focus == "memory":
            return "Top memory-consuming processes:\n" + "\n".join(top_lines) + f"\nTotal RAM: {ram_txt}."
        if focus == "slow":
            return (
                f"Performance Diagnosis: {' '.join(notes)}\n"
                f"CPU: {cpu_txt} | RAM: {ram_txt} | Disk: {disk_txt} | Battery: {batt_txt}\n"
                "Top resource consumers:\n" + "\n".join(top_lines)
            )
        return (
            f"System Performance: CPU {cpu_txt} | RAM {ram_txt} | Disk {disk_txt} | Battery {batt_txt} | Processes {snap.process_count}.\n"
            f"Assessment: {' '.join(notes)}\nTop processes:\n" + "\n".join(top_lines[:3])
        )
