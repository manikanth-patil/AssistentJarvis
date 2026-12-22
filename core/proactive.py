"""Optional low-CPU proactive assistant checks (disk alerts, pending deadlines, task notifications)."""

from __future__ import annotations

import logging
import os
import shutil
import threading
from typing import Callable, List, Optional

from memory.memory_manager import MemoryManager

logger = logging.getLogger("jarvis.core.proactive")


class ProactiveMonitor:
    """Configurable low-frequency monitor that never reads private user content."""

    def __init__(
        self,
        memory: MemoryManager,
        on_suggestion: Optional[Callable[[str], None]] = None,
        enabled: bool = True,
        interval_seconds: float = 600.0,
        low_disk_threshold_pct: float = 10.0,
    ) -> None:
        self._memory = memory
        self._on_suggestion = on_suggestion
        self.enabled = bool(enabled)
        self.interval_seconds = max(30.0, float(interval_seconds))
        self.low_disk_threshold_pct = float(low_disk_threshold_pct)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_alerts: set[str] = set()

    def set_callback(self, callback: Callable[[str], None]) -> None:
        self._on_suggestion = callback

    def evaluate_once(self) -> List[str]:
        """Run one lightweight check for low disk space and high-priority pending tasks."""
        if not self.enabled:
            return []

        suggestions: List[str] = []
        for drv in ("C:\\", "D:\\"):
            if not os.path.exists(drv):
                continue
            try:
                usage = shutil.disk_usage(drv)
                if usage.total > 0:
                    free_pct = (usage.free / usage.total) * 100.0
                    if free_pct < self.low_disk_threshold_pct:
                        suggestions.append(
                            f"Heads up: {drv[:2]} free disk space is low ({free_pct:.1f}% / {usage.free / (1024**3):.1f} GB left)."
                        )
            except OSError:
                continue

        try:
            todos = self._memory.list_todos_detailed()
            urgent = [t for t in todos if int(t.get("priority", 2)) == 1]
            if urgent:
                suggestions.append(f"You have {len(urgent)} high-priority task(s) pending (top: {urgent[0]['title']}).")
        except Exception:
            pass

        return suggestions

    def start(self) -> None:
        if not self.enabled or (self._thread and self._thread.is_alive()):
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="JarvisProactiveMonitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop_event.wait(self.interval_seconds):
            if not self.enabled:
                continue
            for note in self.evaluate_once():
                if note not in self._last_alerts and self._on_suggestion is not None:
                    self._last_alerts.add(note)
                    try:
                        self._on_suggestion(note)
                    except Exception:
                        logger.debug("Proactive callback error", exc_info=True)
