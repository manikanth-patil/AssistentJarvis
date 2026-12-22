"""Visual Workflow Studio engine: node definitions, JSON persistence, and allowlisted execution."""

from __future__ import annotations

import datetime
import json
import threading
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from config.settings import DATA_DIR
from core.nexus_events import NexusEventBus
from core.tool_manager import ToolManager

WORKFLOWS_FILE = DATA_DIR / "workflows.json"


@dataclass
class WorkflowStepNode:
    """Single executable allowlisted step inside a visual workflow."""

    node_id: str
    title: str
    tool_name: str
    args: Dict[str, Any] = field(default_factory=dict)
    status: str = "PENDING"  # PENDING | RUNNING | DONE | ERROR | CANCELLED
    detail: str = ""


@dataclass
class WorkflowDefinition:
    """Saved or built-in reusable multi-step workflow."""

    workflow_id: str
    name: str
    description: str
    nodes: List[WorkflowStepNode] = field(default_factory=list)
    is_builtin: bool = False


@dataclass
class WorkflowRunHistory:
    """Recorded execution of a workflow."""

    workflow_id: str
    workflow_name: str
    status: str
    started_at: str
    summary: str


def _builtin_workflows() -> List[WorkflowDefinition]:
    return [
        WorkflowDefinition(
            workflow_id="builtin_morning_brief",
            name="Morning Brief Pipeline",
            description="Check current date/time, battery power, disk storage, and system specs.",
            is_builtin=True,
            nodes=[
                WorkflowStepNode("n1", "Current Date & Time", "current_datetime", {}),
                WorkflowStepNode("n2", "Battery Telemetry", "check_battery", {}),
                WorkflowStepNode("n3", "Disk Storage", "storage_info", {}),
                WorkflowStepNode("n4", "System Specs", "system_info", {}),
            ],
        ),
        WorkflowDefinition(
            workflow_id="builtin_security_workspace",
            name="Workspace & Window Audit",
            description="Inspect open desktop windows and verify recent user memories.",
            is_builtin=True,
            nodes=[
                WorkflowStepNode("n1", "List Open Windows", "list_windows", {}),
                WorkflowStepNode("n2", "Recall Memories", "recall_memory", {}),
                WorkflowStepNode("n3", "System Health", "run_routine", {"routine_name": "system_health"}),
            ],
        ),
        WorkflowDefinition(
            workflow_id="builtin_dev_check",
            name="Developer Git Inspection",
            description="Run read-only allowlisted Git status and branch inspection.",
            is_builtin=True,
            nodes=[
                WorkflowStepNode("n1", "Git Branch", "run_dev_command", {"command_key": "git_branch"}),
                WorkflowStepNode("n2", "Git Status", "run_dev_command", {"command_key": "git_status"}),
            ],
        ),
    ]


class WorkflowEngine:
    """Manages reusable allowlisted workflows and executes them node-by-node with real progress."""

    def __init__(
        self,
        tool_manager: ToolManager,
        event_bus: Optional[NexusEventBus] = None,
        workflows_file: Path = WORKFLOWS_FILE,
    ) -> None:
        self._tools = tool_manager
        self._bus = event_bus
        self._file = Path(workflows_file)
        self._file.parent.mkdir(parents=True, exist_ok=True)
        self._history: List[WorkflowRunHistory] = []

    def list_workflows(self) -> List[WorkflowDefinition]:
        """Return built-in workflows plus user-created saved workflows."""
        workflows = _builtin_workflows()
        if self._file.exists():
            try:
                raw = json.loads(self._file.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    for item in raw:
                        nodes = [WorkflowStepNode(**n) for n in item.get("nodes", [])]
                        workflows.append(
                            WorkflowDefinition(
                                workflow_id=str(item["workflow_id"]),
                                name=str(item["name"]),
                                description=str(item.get("description", "")),
                                nodes=nodes,
                                is_builtin=False,
                            )
                        )
            except Exception:
                pass
        return workflows

    def save_custom_workflow(self, name: str, description: str, steps: List[tuple[str, str, Dict[str, Any]]]) -> tuple[bool, str, Optional[WorkflowDefinition]]:
        """Validate all tools against ToolManager allowlist and persist reusable workflow."""
        cleaned_name = name.strip()
        if not cleaned_name:
            return False, "Workflow name is required.", None
        if not steps:
            return False, "Add at least one allowlisted tool node.", None

        allowed_tools = self._tools.list_tools()
        nodes: List[WorkflowStepNode] = []
        for idx, (title, tool_name, args) in enumerate(steps, start=1):
            if tool_name not in allowed_tools:
                return False, f"Tool '{tool_name}' is not in the JARVIS allowlist.", None
            nodes.append(
                WorkflowStepNode(
                    node_id=f"step_{idx}",
                    title=title.strip() or tool_name,
                    tool_name=tool_name,
                    args=dict(args or {}),
                )
            )

        wf = WorkflowDefinition(
            workflow_id=f"custom_{uuid.uuid4().hex[:8]}",
            name=cleaned_name,
            description=description.strip() or f"Custom {len(nodes)}-step workflow",
            nodes=nodes,
            is_builtin=False,
        )

        existing_custom = [asdict(w) for w in self.list_workflows() if not w.is_builtin]
        existing_custom.append(asdict(wf))
        self._file.write_text(json.dumps(existing_custom, indent=2), encoding="utf-8")
        return True, f"Saved workflow '{cleaned_name}'.", wf

    def get_run_history(self, limit: int = 25) -> List[WorkflowRunHistory]:
        return list(reversed(self._history[-max(1, limit) :]))

    def execute_workflow(
        self,
        workflow: WorkflowDefinition,
        on_update: Optional[Callable[[WorkflowDefinition], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> tuple[bool, str]:
        """Execute every workflow node strictly through ToolManager (enforcing PIN & confirmation)."""
        wf = WorkflowDefinition(
            workflow_id=workflow.workflow_id,
            name=workflow.name,
            description=workflow.description,
            is_builtin=workflow.is_builtin,
            nodes=[
                WorkflowStepNode(n.node_id, n.title, n.tool_name, dict(n.args), "PENDING", "")
                for n in workflow.nodes
            ],
        )

        task_id: Optional[str] = None
        if self._bus is not None:
            task_id, bus_cancel = self._bus.start_task(
                title=f"Workflow: {wf.name}",
                command_text=f"Run workflow '{wf.name}'",
                pending_subtasks=[n.title for n in wf.nodes],
            )
            if cancel_event is None:
                cancel_event = bus_cancel

        started_at = datetime.datetime.now().strftime("%H:%M:%S")
        outputs: List[str] = []
        if on_update:
            on_update(wf)

        for idx, node in enumerate(wf.nodes):
            if cancel_event and cancel_event.is_set():
                node.status = "CANCELLED"
                node.detail = "Cancelled by user."
                if on_update:
                    on_update(wf)
                if self._bus and task_id:
                    self._bus.finish_task(task_id, ok=False, summary="Workflow cancelled.", cancelled=True)
                self._history.append(WorkflowRunHistory(wf.workflow_id, wf.name, "CANCELLED", started_at, "Cancelled by user."))
                return False, f"Workflow '{wf.name}' cancelled at '{node.title}'."

            node.status = "RUNNING"
            if on_update:
                on_update(wf)
            if self._bus and task_id:
                pct = int((idx / max(1, len(wf.nodes))) * 100)
                self._bus.update_stage(
                    task_id,
                    stage="Executing approved operations",
                    operation=f"Node {idx + 1}/{len(wf.nodes)}: {node.title}",
                    node_updates={"SECURITY VALIDATION": "DONE", "EXECUTION ENGINE": "RUNNING"},
                    progress_pct=pct,
                    log_line=f"Running workflow node '{node.title}' ({node.tool_name})",
                )

            res = self._tools.execute(node.tool_name, node.args, instruction=f"Workflow {wf.name}: {node.title}")
            node.detail = res.message
            if not res.ok:
                node.status = "ERROR"
                if on_update:
                    on_update(wf)
                if self._bus and task_id:
                    self._bus.finish_task(task_id, ok=False, summary=res.message, error=res.message)
                self._history.append(WorkflowRunHistory(wf.workflow_id, wf.name, "FAILED", started_at, res.message[:140]))
                return False, f"Workflow '{wf.name}' stopped at '{node.title}': {res.message}"

            node.status = "DONE"
            outputs.append(f"[{node.title}] {res.message}")
            if self._bus and task_id:
                self._bus.update_stage(
                    task_id,
                    stage="Executing approved operations",
                    operation=f"Completed {node.title}",
                    completed_subtask=node.title,
                    log_line=f"Completed node '{node.title}'",
                )
            if on_update:
                on_update(wf)

        summary = "\n".join(outputs)
        if self._bus and task_id:
            self._bus.finish_task(task_id, ok=True, summary=f"Workflow '{wf.name}' completed ({len(wf.nodes)} nodes).")
        self._history.append(WorkflowRunHistory(wf.workflow_id, wf.name, "COMPLETED", started_at, f"{len(wf.nodes)} nodes succeeded"))
        return True, summary
