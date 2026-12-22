"""In-process automation engine: timed reminders, multi-step safe routines, and macro orchestration."""

from __future__ import annotations

import datetime
import json
import logging
from pathlib import Path
import threading
import uuid
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional

from automation.applications import ApplicationController
from automation.developer_tools import DeveloperTools
from automation.windows_control import WindowsController
from config.settings import DATA_DIR
from core.security_monitor import SecurityMonitor

logger = logging.getLogger("jarvis.core.automation_engine")


@dataclass
class ReminderItem:
    """Active countdown reminder."""

    reminder_id: str
    message: str
    due_at: str
    seconds: int


@dataclass
class RoutineResult:
    """Result returned by executing a multi-step JARVIS routine."""

    ok: bool
    message: str
    routine_name: str


@dataclass
class CustomRoutineSpec:
    """User-defined reusable routine persisted in data/routines.json."""

    name: str
    description: str
    steps: List[str] = field(default_factory=list)
    paused: bool = False


class AutomationEngine:
    """Manages countdown timers/reminders, alarms, and built-in/custom Windows routines."""

    def __init__(
        self,
        windows: WindowsController,
        apps: ApplicationController,
        dev_tools: DeveloperTools,
        security_monitor: Optional[SecurityMonitor] = None,
        on_reminder_fire: Optional[Callable[[str], None]] = None,
        routines_file: Path = DATA_DIR / "routines.json",
    ) -> None:
        self._windows = windows
        self._apps = apps
        self._dev_tools = dev_tools
        self._monitor = security_monitor
        self._on_reminder_fire = on_reminder_fire
        self._routines_file = Path(routines_file)
        self._routines_file.parent.mkdir(parents=True, exist_ok=True)
        self._on_stop_system_audio: Optional[Callable[[], None]] = None

        self._lock = threading.Lock()
        self._timers: Dict[str, threading.Timer] = {}
        self._items: Dict[str, ReminderItem] = {}

    def set_reminder_callback(self, callback: Callable[[str], None]) -> None:
        self._on_reminder_fire = callback

    def set_stop_system_audio_callback(self, callback: Optional[Callable[[], None]]) -> None:
        self._on_stop_system_audio = callback

    def _load_custom_routines(self) -> List[CustomRoutineSpec]:
        if not self._routines_file.exists():
            return []
        try:
            raw = json.loads(self._routines_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [
                    CustomRoutineSpec(
                        name=str(item["name"]),
                        description=str(item.get("description", "")),
                        steps=[str(s) for s in item.get("steps", [])],
                        paused=bool(item.get("paused", False)),
                    )
                    for item in raw
                    if isinstance(item, dict) and item.get("name")
                ]
        except Exception:
            pass
        return []

    def _save_custom_routines(self, items: List[CustomRoutineSpec]) -> None:
        self._routines_file.write_text(json.dumps([asdict(r) for r in items], indent=2), encoding="utf-8")

    def save_custom_routine(self, name: str, steps: List[str], description: str = "") -> tuple[bool, str]:
        cleaned = " ".join(name.strip().split())
        if not cleaned or not steps:
            return False, "Provide both a routine name and at least one step command."
        items = [r for r in self._load_custom_routines() if r.name.lower() != cleaned.lower()]
        items.append(CustomRoutineSpec(name=cleaned, description=description.strip(), steps=[s.strip() for s in steps if s.strip()], paused=False))
        self._save_custom_routines(items)
        return True, f"Saved custom routine '{cleaned}' ({len(steps)} step(s))."

    def set_routine_paused(self, name: str, paused: bool) -> tuple[bool, str]:
        items = self._load_custom_routines()
        for r in items:
            if r.name.lower() == name.strip().lower():
                r.paused = bool(paused)
                self._save_custom_routines(items)
                return True, f"{'Paused' if paused else 'Resumed'} custom routine '{r.name}'."
        return False, f"No custom routine named '{name}' was found."

    def delete_custom_routine(self, name: str) -> tuple[bool, str]:
        items = self._load_custom_routines()
        kept = [r for r in items if r.name.lower() != name.strip().lower()]
        if len(kept) == len(items):
            return False, f"No custom routine named '{name}' was found."
        self._save_custom_routines(kept)
        return True, f"Deleted custom routine '{name}'."

    def list_routines_summary(self) -> RoutineResult:
        builtins = "morning_brief, system_health, focus_mode, dev_workspace, study_mode, good_night"
        custom = self._load_custom_routines()
        c_txt = ", ".join(f"{r.name}{' (paused)' if r.paused else ''}" for r in custom) or "none"
        return RoutineResult(True, f"Built-in routines: {builtins}.\nCustom routines: {c_txt}.", "list_routines")

    def get_custom_routine(self, name: str) -> Optional[CustomRoutineSpec]:
        low = name.strip().lower().replace("_", " ")
        for r in self._load_custom_routines():
            if r.name.lower().replace("_", " ") == low:
                return r
        return None

    def schedule_reminder(self, seconds: int, message: str) -> RoutineResult:
        """Schedule a countdown timer between 1s and 24h without blocking the caller."""
        cleaned = message.strip()
        if not cleaned:
            return RoutineResult(False, "Provide reminder text.", "set_reminder")
        clamped = max(1, min(int(seconds), 86400))
        rid = uuid.uuid4().hex[:8]
        due = (datetime.datetime.now() + datetime.timedelta(seconds=clamped)).strftime("%I:%M:%S %p")

        def _fire() -> None:
            with self._lock:
                self._timers.pop(rid, None)
                self._items.pop(rid, None)
            if self._monitor and self._monitor.is_emergency_stopped():
                return
            logger.info("Reminder triggered (%s): %s", rid, cleaned)
            if self._on_reminder_fire is not None:
                try:
                    self._on_reminder_fire(cleaned)
                except Exception:
                    logger.exception("Reminder delivery callback failed.")

        timer = threading.Timer(float(clamped), _fire)
        timer.daemon = True
        with self._lock:
            self._timers[rid] = timer
            self._items[rid] = ReminderItem(reminder_id=rid, message=cleaned, due_at=due, seconds=clamped)
        timer.start()

        human = f"{clamped} second(s)" if clamped < 60 else f"{clamped // 60} minute(s)"
        return RoutineResult(True, f"Reminder set for {human} (due {due}): {cleaned}.", "set_reminder")

    def schedule_clock_alarm(self, time_text: str, message: str = "Alarm") -> RoutineResult:
        """Schedule an alarm for a clock time (e.g., '7:30 AM' or '18:45') using local system time."""
        import re

        m = re.match(r"^\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*$", time_text.strip(), flags=re.IGNORECASE)
        if not m:
            return RoutineResult(False, f"Could not parse alarm time '{time_text}'. Try formats like '7:30 AM' or '18:00'.", "set_alarm")
        hour = int(m.group(1))
        minute = int(m.group(2) or 0)
        ampm = (m.group(3) or "").lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return RoutineResult(False, f"Invalid clock time '{time_text}'.", "set_alarm")

        now = datetime.datetime.now()
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += datetime.timedelta(days=1)
        secs = int((target - now).total_seconds())
        label = message.strip() or f"Alarm for {target.strftime('%I:%M %p').lstrip('0')}"
        return self.schedule_reminder(secs, label)

    def read_reminders_summary(self) -> RoutineResult:
        items = self.list_active_reminders()
        if not items:
            return RoutineResult(True, "You have no active reminders or alarms.", "list_reminders")
        lines = [f"- {it.message} (due {it.due_at})" for it in items]
        return RoutineResult(True, "Active reminders & alarms:\n" + "\n".join(lines), "list_reminders")

    def list_active_reminders(self) -> List[ReminderItem]:
        with self._lock:
            return list(self._items.values())

    def cancel_all_reminders(self) -> int:
        """Cancel all pending timers immediately (used on shutdown and Emergency Stop)."""
        with self._lock:
            timers = list(self._timers.values())
            count = len(timers)
            self._timers.clear()
            self._items.clear()
        for t in timers:
            try:
                t.cancel()
            except Exception:
                pass
        return count

    def run_routine(self, routine_name: str, project_name: str = "") -> RoutineResult:
        """Execute an allowlisted multi-step desktop routine."""
        norm = " ".join(routine_name.strip().lower().replace("-", "_").split()).replace(" ", "_")

        if norm in {"morning_brief", "briefing", "daily_brief", "status_brief"}:
            dt = self._windows.get_datetime_summary().message
            batt = self._windows.get_battery_status().message
            stor = self._windows.get_storage_info().message
            sysi = self._windows.get_system_info().message
            rems = len(self.list_active_reminders())
            summary = f"{dt} {batt} {stor} {sysi} Active reminders: {rems}."
            return RoutineResult(True, summary, "morning_brief")

        if norm in {"system_health", "health_check", "diagnostics"}:
            batt = self._windows.get_battery_status().message
            sysi = self._windows.get_system_info().message
            stor = self._windows.get_storage_info().message
            sec_count = len(self._monitor.get_recent_events(limit=50)) if self._monitor else 0
            return RoutineResult(
                True,
                f"System Health Check:\n- {sysi}\n- {batt}\n- {stor}\n- Recent security events logged: {sec_count}",
                "system_health",
            )

        if norm in {"focus_mode", "focus", "deep_work"}:
            res = self._apps.minimize_all_except("J.A.R.V.I.S.")
            return RoutineResult(res.ok, f"Focus Mode engaged. {res.message}", "focus_mode")

        if norm in {"dev_workspace", "coding_mode", "work_mode", "development_mode", "dev_mode"}:
            target = project_name.strip() or "JarvisDesktop"
            opened = self._dev_tools.open_project_in_vscode(target)
            if opened.ok:
                git = self._dev_tools.run_allowlisted_command("git_status", working_dir=opened.output or None)
                detail = f" Git status: {git.message}" if git.ok else ""
                return RoutineResult(True, f"{opened.message}{detail}", "dev_workspace")
            app_res = self._apps.open_application("vscode")
            return RoutineResult(app_res.ok, app_res.message, "dev_workspace")

        if norm in {"study_mode", "study"}:
            notes: List[str] = []
            vs = self._apps.open_application("vscode")
            notes.append(vs.message)
            foc = self._apps.minimize_all_except("Code")
            notes.append(foc.message)
            tmr = self.schedule_reminder(25 * 60, "Study Pomodoro session complete")
            notes.append(tmr.message)
            return RoutineResult(True, "Study mode active:\n- " + "\n- ".join(notes), "study_mode")

        if norm in {"good_night", "night_mode", "bedtime"}:
            notes = [self.read_reminders_summary().message]
            if self._on_stop_system_audio is not None:
                try:
                    self._on_stop_system_audio()
                    notes.append("Stopped optional system audio capture.")
                except Exception:
                    pass
            notes.append("If you want to shut down Windows, ask explicitly and confirm.")
            return RoutineResult(True, "Good night summary:\n- " + "\n- ".join(notes), "good_night")

        return RoutineResult(
            False,
            f"Unknown routine '{routine_name}'. Available routines: morning_brief, system_health, focus_mode, dev_workspace, study_mode, good_night.",
            norm,
        )
