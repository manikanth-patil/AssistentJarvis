"""Unit & integration tests for JARVIS NEXUS backend telemetry, intelligence, workflows, and HUD logic."""

from __future__ import annotations

import threading
from pathlib import Path

from automation.files import FileManager
from core.nexus_events import NexusEventBus, PIPELINE_NODES
from core.system_monitor import SystemMonitorService
from core.tool_manager import ToolResult
from core.workflow_engine import WorkflowDefinition, WorkflowEngine, WorkflowStepNode
from interface.hud_logic import NEXUS_SCREENS, ORB_STATES, SIMULATOR_STATES, map_assistant_to_orb_state
from memory.memory_manager import MemoryManager


class _StubToolManager:
    """Minimal allowlisted ToolManager double for isolated WorkflowEngine unit tests."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.allowed = {
            "current_datetime": "Check current date/time",
            "check_battery": "Check battery status",
            "storage_info": "Check disk storage",
            "fail_tool": "Simulated failing tool",
        }

    def list_tools(self) -> dict[str, str]:
        return dict(self.allowed)

    def execute(self, tool_name: str, args: dict, instruction: str = "") -> ToolResult:
        self.calls.append((tool_name, dict(args)))
        if tool_name == "fail_tool":
            return ToolResult(ok=False, message="Simulated failure", tool_name=tool_name)
        return ToolResult(ok=True, message=f"Ran {tool_name}", tool_name=tool_name)


def test_nexus_event_bus_lifecycle_and_cancellation() -> None:
    bus = NexusEventBus(max_history=5)
    seen_stages: list[str] = []
    bus.subscribe(lambda rec: seen_stages.append(rec.stage))

    tid, cancel_ev = bus.start_task(
        title="Organize Downloads",
        command_text="organize my Downloads folder",
        pending_subtasks=["Scan files", "Categorize files", "Move files"],
        from_voice=True,
    )
    assert cancel_ev.is_set() is False
    latest = bus.get_latest()
    assert latest is not None
    assert latest.task_id == tid
    assert latest.node_states["VOICE COMMAND"] == "DONE"
    assert latest.node_states["TASK PLANNER"] == "RUNNING"

    bus.update_stage(
        tid,
        stage="Scanning files",
        operation="Reading directory",
        node_updates={"TASK PLANNER": "DONE", "EXECUTION ENGINE": "RUNNING"},
        completed_subtask="Scan files",
        log_line="Found 3 items",
    )
    mid = bus.get_latest()
    assert mid is not None
    assert mid.progress_pct == 33  # 1 of 3 subtasks completed
    assert "Found 3 items" in mid.logs[-1]

    assert bus.request_cancel(tid) is True
    assert cancel_ev.is_set() is True

    done = bus.finish_task(tid, ok=False, summary="Cancelled by user", cancelled=True)
    assert done is not None
    assert done.status == "CANCELLED"
    assert len(bus.get_history()) == 1
    assert set(PIPELINE_NODES).issubset(done.node_states.keys())
    assert "Scanning files" in seen_stages


def test_system_monitor_service_real_and_na_formatting() -> None:
    svc = SystemMonitorService()
    assert svc.format_metric(None) == "N/A"
    assert svc.format_metric(None, " C") == "N/A"
    assert svc.format_metric(42.34, "%", precision=1) == "42.3%"
    assert svc.format_metric(95.2, "%", precision=0) == "95%"

    snap = svc.collect(max_processes=5)
    assert snap.disk_percent is not None
    assert snap.disk_total_gb is not None and snap.disk_total_gb > 0
    assert len(snap.top_processes) <= 5


def test_file_intelligence_and_organize_cancel(tmp_path: Path) -> None:
    root = tmp_path / "approved_workspace"
    root.mkdir()
    outside = tmp_path / "outside_workspace"
    outside.mkdir()
    (outside / "secret.txt").write_text("do not read", encoding="utf-8")

    (root / "report.pdf").write_bytes(b"pdf-bytes")
    (root / "photo.png").write_bytes(b"same-image-bytes")
    (root / "photo_copy.png").write_bytes(b"same-image-bytes")
    (root / "helper.py").write_text("print('ok')\n", encoding="utf-8")

    fm = FileManager(approved_dirs_provider=lambda: [str(root)])

    denied = fm.scan_directory_intelligence(str(outside))
    assert denied.ok is False

    intel = fm.scan_directory_intelligence(str(root), compute_duplicates=True)
    assert intel.ok is True
    assert intel.category_counts == {"Documents": 1, "Images": 2, "Code": 1}
    assert len(intel.duplicate_groups) == 1
    assert len(intel.duplicate_groups[0]) == 2
    assert ("helper.py", "Code/helper.py") in intel.preview_moves

    # Cooperative cancellation before moving files leaves directory untouched
    cancel_ev = threading.Event()
    cancel_ev.set()
    res_cancel = fm.organize_folder(str(root), cancel_event=cancel_ev)
    assert res_cancel.ok is False
    assert (root / "report.pdf").exists()

    stages: list[tuple[str, int]] = []
    res_ok = fm.organize_folder(
        str(root),
        progress_cb=lambda stage, _op, pct, _done: stages.append((stage, pct)),
    )
    assert res_ok.ok is True
    assert (root / "Documents" / "report.pdf").exists()
    assert (root / "Images" / "photo.png").exists()
    assert (root / "Code" / "helper.py").exists()
    assert any(stage == "Verifying results" and pct == 100 for stage, pct in stages)


def test_workflow_engine_allowlist_execution_and_cancel(tmp_path: Path) -> None:
    tools = _StubToolManager()
    bus = NexusEventBus()
    wf_file = tmp_path / "workflows.json"
    engine = WorkflowEngine(tools, event_bus=bus, workflows_file=wf_file)

    builtins = engine.list_workflows()
    assert {w.workflow_id for w in builtins} >= {
        "builtin_morning_brief",
        "builtin_security_workspace",
        "builtin_dev_check",
    }

    ok_bad, msg_bad, _ = engine.save_custom_workflow(
        "Unsafe Flow",
        "Attempt disallowed tool",
        [("Shell", "arbitrary_shell", {})],
    )
    assert ok_bad is False
    assert "allowlist" in msg_bad.lower()

    ok_good, _msg_good, saved = engine.save_custom_workflow(
        "Telemetry Snapshot",
        "Date + Battery",
        [("Time", "current_datetime", {}), ("Power", "check_battery", {})],
    )
    assert ok_good is True and saved is not None
    assert any(w.name == "Telemetry Snapshot" and not w.is_builtin for w in engine.list_workflows())

    snapshots: list[list[str]] = []
    ok_exec, summary = engine.execute_workflow(
        saved,
        on_update=lambda w: snapshots.append([n.status for n in w.nodes]),
    )
    assert ok_exec is True
    assert "[Time] Ran current_datetime" in summary
    assert "[Power] Ran check_battery" in summary
    assert tools.calls == [("current_datetime", {}), ("check_battery", {})]
    assert snapshots[-1] == ["DONE", "DONE"]
    assert len(engine.get_run_history()) == 1
    assert engine.get_run_history()[0].workflow_name == "Telemetry Snapshot"

    # Failure short-circuits remaining nodes cleanly
    fail_wf = WorkflowDefinition(
        workflow_id="custom_fail",
        name="Fail Test",
        description="",
        nodes=[
            WorkflowStepNode("n1", "Fail", "fail_tool", {}),
            WorkflowStepNode("n2", "Never Reached", "current_datetime", {}),
        ],
    )
    tools.calls.clear()
    ok_fail, _ = engine.execute_workflow(fail_wf)
    assert ok_fail is False
    assert tools.calls == [("fail_tool", {})]

    # Pre-cancelled run executes zero tools
    cancel_ev = threading.Event()
    cancel_ev.set()
    tools.calls.clear()
    ok_cancel, cancel_msg = engine.execute_workflow(saved, cancel_event=cancel_ev)
    assert ok_cancel is False
    assert "cancel" in cancel_msg.lower()
    assert tools.calls == []


def test_memory_task_audit_duration_and_redaction(tmp_path: Path) -> None:
    mem = MemoryManager(db_path=tmp_path / "test_jarvis.db")
    mem.record_task_audit(
        instruction="Check with key AIzaSyDummySecretValue1234567890",
        tool_name="system_info",
        status="ok",
        detail="Completed cleanly",
        duration_ms=145,
    )
    rows = mem.get_task_audit(limit=10)
    assert len(rows) == 1
    assert rows[0].duration_ms == 145
    assert "AIzaSyDummySecretValue1234567890" not in rows[0].instruction
    assert rows[0].instruction == "[REDACTED]"


def test_hud_logic_nexus_screens_and_executing_state() -> None:
    import pytest
    from interface.theme import NEXUS_SCREENS as THEME_NEXUS_SCREENS

    assert len(NEXUS_SCREENS) == 10
    assert THEME_NEXUS_SCREENS == NEXUS_SCREENS
    assert "EXECUTING" in ORB_STATES
    assert set(SIMULATOR_STATES) == set(ORB_STATES)
    assert map_assistant_to_orb_state("EXECUTING", is_locked=True, emergency_stopped=False) == "EXECUTING"
    assert map_assistant_to_orb_state("EXECUTING", is_locked=False, emergency_stopped=True) == "EMERGENCY_STOP"

    pytest.importorskip("PySide6")
    from interface.assistant_window import JarvisFloatingWindow
    from interface.hud_widgets import SpatialSurface
    from interface.main_window import JarvisMainWindow
    from interface.theme import spatial_input_qss

    assert JarvisMainWindow is JarvisFloatingWindow
    assert SpatialSurface is not None
    assert "border-radius: 14px" in spatial_input_qss(14)
