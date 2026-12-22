"""Real-time backend event bus for live automation tracking, stage updates, and cancellation."""

from __future__ import annotations

import datetime
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

PIPELINE_NODES = (
    "VOICE COMMAND",
    "AI INTELLIGENCE",
    "TASK PLANNER",
    "SECURITY VALIDATION",
    "EXECUTION ENGINE",
    "RESULT VERIFICATION",
)


@dataclass
class AutomationTaskRecord:
    """Live telemetry snapshot for a real backend command or multi-step automation."""

    task_id: str
    title: str
    command_text: str
    stage: str = "Understanding command"
    current_operation: str = "Initializing"
    progress_pct: int = 0
    completed_subtasks: List[str] = field(default_factory=list)
    pending_subtasks: List[str] = field(default_factory=list)
    logs: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    status: str = "RUNNING"  # RUNNING | PAUSED | COMPLETED | FAILED | CANCELLED
    paused: bool = False
    start_time: str = field(default_factory=lambda: datetime.datetime.now().strftime("%H:%M:%S"))
    end_time: str = ""
    duration_ms: int = 0
    node_states: Dict[str, str] = field(default_factory=lambda: {n: "PENDING" for n in PIPELINE_NODES})

    def snapshot(self) -> "AutomationTaskRecord":
        return AutomationTaskRecord(
            task_id=self.task_id,
            title=self.title,
            command_text=self.command_text,
            stage=self.stage,
            current_operation=self.current_operation,
            progress_pct=self.progress_pct,
            completed_subtasks=list(self.completed_subtasks),
            pending_subtasks=list(self.pending_subtasks),
            logs=list(self.logs),
            errors=list(self.errors),
            status=self.status,
            paused=self.paused,
            start_time=self.start_time,
            end_time=self.end_time,
            duration_ms=self.duration_ms,
            node_states=dict(self.node_states),
        )


class NexusEventBus:
    """Thread-safe event hub publishing genuine backend automation states to the HUD."""

    def __init__(self, max_history: int = 50) -> None:
        self._lock = threading.Lock()
        self._listeners: List[Callable[[AutomationTaskRecord], None]] = []
        self._tasks: Dict[str, AutomationTaskRecord] = {}
        self._order: List[str] = []
        self._cancel_events: Dict[str, threading.Event] = {}
        self._pause_events: Dict[str, threading.Event] = {}
        self._started_monotonic: Dict[str, float] = {}
        self._active_task_id: Optional[str] = None
        self._max_history = max_history

    def subscribe(self, listener: Callable[[AutomationTaskRecord], None]) -> None:
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def start_task(
        self,
        title: str,
        command_text: str,
        pending_subtasks: Optional[List[str]] = None,
        from_voice: bool = False,
    ) -> tuple[str, threading.Event]:
        """Create and broadcast a new live automation record with a cancellation token."""
        tid = uuid.uuid4().hex[:10]
        cancel_ev = threading.Event()
        pause_ev = threading.Event()
        subtasks = list(pending_subtasks or [])
        nodes = {n: "PENDING" for n in PIPELINE_NODES}
        nodes["VOICE COMMAND"] = "DONE" if from_voice else "SKIPPED"
        nodes["TASK PLANNER"] = "RUNNING"

        rec = AutomationTaskRecord(
            task_id=tid,
            title=title,
            command_text=command_text,
            stage="Understanding command",
            current_operation=f"Received: {command_text[:90]}",
            progress_pct=0,
            completed_subtasks=[],
            pending_subtasks=subtasks,
            logs=[f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Task started: {title}"],
            status="RUNNING",
            node_states=nodes,
        )
        with self._lock:
            self._tasks[tid] = rec
            self._order.append(tid)
            self._cancel_events[tid] = cancel_ev
            self._pause_events[tid] = pause_ev
            self._started_monotonic[tid] = time.monotonic()
            self._active_task_id = tid
            if len(self._order) > self._max_history:
                old = self._order.pop(0)
                self._tasks.pop(old, None)
                self._cancel_events.pop(old, None)
                self._pause_events.pop(old, None)
                self._started_monotonic.pop(old, None)
            snap = rec.snapshot()
        self._notify(snap)
        return tid, cancel_ev

    def get_cancel_event(self, task_id: str) -> Optional[threading.Event]:
        with self._lock:
            return self._cancel_events.get(task_id)

    def get_pause_event(self, task_id: Optional[str] = None) -> Optional[threading.Event]:
        with self._lock:
            target = task_id or self._active_task_id
            return self._pause_events.get(target) if target else None

    def request_pause(self, task_id: Optional[str] = None) -> bool:
        """Pause the active or specified automation task cleanly if supported."""
        with self._lock:
            target = task_id or self._active_task_id
            if not target:
                return False
            pev = self._pause_events.get(target)
            rec = self._tasks.get(target)
            if pev is None or rec is None or rec.status != "RUNNING":
                return False
            pev.set()
            rec.paused = True
            rec.status = "PAUSED"
            rec.logs.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Operation paused by user.")
            snap = rec.snapshot()
        self._notify(snap)
        return True

    def request_resume(self, task_id: Optional[str] = None) -> bool:
        """Resume a paused automation task."""
        with self._lock:
            target = task_id or self._active_task_id
            if not target:
                return False
            pev = self._pause_events.get(target)
            rec = self._tasks.get(target)
            if pev is None or rec is None or rec.status != "PAUSED":
                return False
            pev.clear()
            rec.paused = False
            rec.status = "RUNNING"
            rec.logs.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Operation resumed by user.")
            snap = rec.snapshot()
        self._notify(snap)
        return True

    def request_cancel(self, task_id: Optional[str] = None) -> bool:
        """Signal cooperative cancellation for the active or specified automation task."""
        with self._lock:
            target = task_id or self._active_task_id
            if not target:
                return False
            ev = self._cancel_events.get(target)
            pev = self._pause_events.get(target)
            rec = self._tasks.get(target)
            if ev is None or rec is None or rec.status not in {"RUNNING", "PAUSED"}:
                return False
            ev.set()
            if pev is not None:
                pev.clear()
            rec.paused = False
            rec.logs.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Cancellation requested by user.")
            snap = rec.snapshot()
        self._notify(snap)
        return True

    def update_stage(
        self,
        task_id: str,
        stage: str,
        operation: str = "",
        node_updates: Optional[Dict[str, str]] = None,
        completed_subtask: Optional[str] = None,
        pending_subtasks: Optional[List[str]] = None,
        progress_pct: Optional[int] = None,
        log_line: Optional[str] = None,
    ) -> None:
        """Update execution stage, real subtask lists, and optional workflow node states."""
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                return
            rec.stage = stage
            if operation:
                rec.current_operation = operation
            if node_updates:
                for k, v in node_updates.items():
                    if k in rec.node_states:
                        rec.node_states[k] = v
            if pending_subtasks is not None:
                rec.pending_subtasks = list(pending_subtasks)
            if completed_subtask:
                rec.completed_subtasks.append(completed_subtask)
                if completed_subtask in rec.pending_subtasks:
                    rec.pending_subtasks.remove(completed_subtask)
            if progress_pct is not None:
                rec.progress_pct = max(0, min(100, int(progress_pct)))
            elif rec.completed_subtasks or rec.pending_subtasks:
                total = len(rec.completed_subtasks) + len(rec.pending_subtasks)
                if total > 0:
                    rec.progress_pct = int(round((len(rec.completed_subtasks) / total) * 100))
            if log_line:
                rec.logs.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {log_line}")
            snap = rec.snapshot()
        self._notify(snap)

    def finish_task(
        self,
        task_id: str,
        ok: bool,
        summary: str = "",
        cancelled: bool = False,
        error: str = "",
    ) -> Optional[AutomationTaskRecord]:
        """Finalize task timestamps, duration, and terminal node states."""
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                return None
            started = self._started_monotonic.get(task_id, time.monotonic())
            rec.duration_ms = max(0, int((time.monotonic() - started) * 1000))
            rec.end_time = datetime.datetime.now().strftime("%H:%M:%S")
            if cancelled:
                rec.status = "CANCELLED"
                rec.stage = "Cancelled"
                rec.node_states["EXECUTION ENGINE"] = "ERROR"
                rec.node_states["RESULT VERIFICATION"] = "SKIPPED"
            elif ok:
                rec.status = "COMPLETED"
                rec.stage = "Completed"
                rec.progress_pct = 100
                rec.node_states["EXECUTION ENGINE"] = "DONE"
                rec.node_states["RESULT VERIFICATION"] = "DONE"
            else:
                rec.status = "FAILED"
                rec.stage = "Failed"
                if error:
                    rec.errors.append(error)
                rec.node_states["RESULT VERIFICATION"] = "ERROR"
            if summary:
                rec.current_operation = summary[:140]
                rec.logs.append(f"[{rec.end_time}] {rec.status}: {summary[:160]}")
            if self._active_task_id == task_id:
                self._active_task_id = None
            snap = rec.snapshot()
        self._notify(snap)
        return snap

    def get_latest(self) -> Optional[AutomationTaskRecord]:
        with self._lock:
            if self._active_task_id and self._active_task_id in self._tasks:
                return self._tasks[self._active_task_id].snapshot()
            if self._order:
                return self._tasks[self._order[-1]].snapshot()
            return None

    def get_history(self, limit: int = 20) -> List[AutomationTaskRecord]:
        with self._lock:
            ids = list(reversed(self._order[-max(1, limit) :]))
            return [self._tasks[tid].snapshot() for tid in ids if tid in self._tasks]

    def _notify(self, record: AutomationTaskRecord) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(record)
            except Exception:
                pass
