"""Allowlisted tool registry enforcing 3-tier authorization, argument validation, and audit logs."""

from __future__ import annotations

import datetime
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from automation.applications import ApplicationController
from automation.browser import BrowserController
from automation.developer_tools import DeveloperTools
from automation.files import FileManager
from automation.windows_control import WindowsController
from core.permissions import PermissionLevel, PermissionManager
from core.prompt_guard import validate_tool_arguments
from core.security_monitor import SecurityMonitor
from memory.memory_manager import MemoryManager

logger = logging.getLogger("jarvis.core.tool_manager")


@dataclass
class ToolResult:
    """Unified response returned by every allowlisted tool execution."""

    ok: bool
    message: str
    tool_name: str
    verified: bool = True
    data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolSpec:
    """Metadata and handler for an allowlisted JARVIS capability."""

    name: str
    description: str
    parameters_hint: str
    permission_level: PermissionLevel
    handler: Callable[[Dict[str, Any]], ToolResult]
    risk_reason: str = ""
    confirm_even_if_restricted: bool = False


class ToolManager:
    """Strict allowlist registry preventing arbitrary execution and unauthorized access."""

    def __init__(
        self,
        permissions: PermissionManager,
        apps: ApplicationController,
        files: FileManager,
        windows: WindowsController,
        browser: BrowserController,
        dev_tools: DeveloperTools,
        memory: MemoryManager,
        security_monitor: Optional[SecurityMonitor] = None,
    ) -> None:
        self._permissions = permissions
        self._apps = apps
        self._files = files
        self._windows = windows
        self._browser = browser
        self._dev_tools = dev_tools
        self._memory = memory
        self._monitor = security_monitor
        self._tools: Dict[str, ToolSpec] = {}
        self._register_default_tools()

    def _register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def list_tools(self) -> Dict[str, ToolSpec]:
        return dict(self._tools)

    def format_catalog_for_planner(self) -> str:
        """Render tool names, tier labels, and argument hints for LLM planning."""
        lines = []
        for spec in self._tools.values():
            lines.append(f"- {spec.name} [{spec.permission_level.value}] ({spec.parameters_hint}): {spec.description}")
        return "\n".join(lines)

    def execute(self, tool_name: str, args: Optional[Dict[str, Any]] = None, instruction: str = "") -> ToolResult:
        """Validate schema, check security policy, authorize 3-tier access, run, and audit."""
        if self._monitor and self._monitor.is_emergency_stopped():
            msg = "Emergency stop is engaged. Automation is halted until reauthenticated reset."
            self._memory.record_task_audit(instruction or tool_name, tool_name, "blocked", msg)
            return ToolResult(ok=False, message=msg, tool_name=tool_name, verified=False)

        spec = self._tools.get(tool_name)
        if spec is None:
            msg = f"Tool '{tool_name}' is not in the JARVIS allowlist."
            if self._monitor:
                self._monitor.record("TOOL_BLOCKED", msg, severity="WARNING")
            self._memory.record_task_audit(instruction or tool_name, tool_name, "blocked", msg)
            return ToolResult(ok=False, message=msg, tool_name=tool_name, verified=False)

        valid, payload, schema_err = validate_tool_arguments(tool_name, args)
        if not valid:
            if self._monitor:
                self._monitor.record("TOOL_BLOCKED", f"Argument validation rejected '{tool_name}': {schema_err}", severity="WARNING")
            self._memory.record_task_audit(instruction or tool_name, tool_name, "blocked", schema_err)
            return ToolResult(ok=False, message=schema_err, tool_name=tool_name, verified=False)

        level = spec.permission_level
        confirm_restricted = spec.confirm_even_if_restricted

        # Escalate to DANGEROUS whenever overwriting existing destinations.
        if tool_name in {"create_text_file", "move_item", "copy_item"} and payload.get("allow_overwrite"):
            level = PermissionLevel.DANGEROUS

        allowed, reason = self._permissions.authorize(
            action_name=tool_name,
            level=level,
            summary=f"{tool_name} ({spec.description})",
            risk_reason=spec.risk_reason or "Sensitive desktop modification or network action.",
            args_preview=str(payload),
            require_confirmation_for_restricted=confirm_restricted,
        )
        if not allowed:
            self._memory.record_task_audit(instruction or tool_name, tool_name, "denied", reason)
            return ToolResult(ok=False, message=reason, tool_name=tool_name, verified=False)

        try:
            result = spec.handler(payload)
        except Exception as exc:
            logger.exception("Tool '%s' raised an exception", tool_name)
            result = ToolResult(ok=False, message=f"{tool_name} failed: {exc}", tool_name=tool_name, verified=False)
            if self._monitor:
                self._monitor.record("TOOL_FAILED", f"{tool_name} raised exception: {exc}", severity="WARNING")

        self._memory.record_task_audit(
            instruction or tool_name,
            tool_name,
            "ok" if result.ok else "failed",
            result.message,
        )
        return result

    def _register_default_tools(self) -> None:
        self._register(
            ToolSpec(
                name="open_application",
                description="Open an allowlisted desktop application (Chrome, Edge, VS Code, Notepad, Calculator, Explorer).",
                parameters_hint="app_name: str",
                permission_level=PermissionLevel.RESTRICTED,
                handler=lambda a: self._wrap_simple("open_application", self._apps.open_application(str(a.get("app_name", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="close_application",
                description="Close a running user application gracefully.",
                parameters_hint="app_name: str",
                permission_level=PermissionLevel.DANGEROUS,
                risk_reason="Closing an application may discard unsaved work.",
                handler=lambda a: self._wrap_simple("close_application", self._apps.close_application(str(a.get("app_name", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="switch_window",
                description="Bring an open window matching a title to the foreground.",
                parameters_hint="title: str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple("switch_window", self._apps.switch_to_window(str(a.get("title", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="find_files",
                description="Search for files or folders inside user-approved directories.",
                parameters_hint="query: str, search_root: optional str",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_find_files,
            )
        )
        self._register(
            ToolSpec(
                name="create_folder",
                description="Create a folder inside user-approved directories and verify it exists.",
                parameters_hint="path: str, parent: optional str",
                permission_level=PermissionLevel.RESTRICTED,
                handler=lambda a: self._wrap_file(
                    "create_folder",
                    self._files.create_folder(str(a.get("path", "")), parent=a.get("parent")),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="create_text_file",
                description="Create a text file inside user-approved directories.",
                parameters_hint="path: str, content: str, parent: optional str, allow_overwrite: bool",
                permission_level=PermissionLevel.RESTRICTED,
                risk_reason="Creating or overwriting a text file modifies user workspace.",
                confirm_even_if_restricted=True,
                handler=lambda a: self._wrap_file(
                    "create_text_file",
                    self._files.create_text_file(
                        str(a.get("path", "")),
                        content=str(a.get("content", "")),
                        parent=a.get("parent"),
                        allow_overwrite=bool(a.get("allow_overwrite", False)),
                    ),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="read_document",
                description="Read a supported document inside user-approved directories (.txt, .md, .py, .json, .csv, .pdf).",
                parameters_hint="path: str",
                permission_level=PermissionLevel.RESTRICTED,
                handler=self._tool_read_document,
            )
        )
        self._register(
            ToolSpec(
                name="rename_item",
                description="Rename a file or folder inside user-approved directories.",
                parameters_hint="source: str, new_name: str",
                permission_level=PermissionLevel.DANGEROUS,
                risk_reason="Renaming files or folders alters filesystem paths.",
                handler=lambda a: self._wrap_file(
                    "rename_item",
                    self._files.rename_item(str(a.get("source", "")), str(a.get("new_name", ""))),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="move_item",
                description="Move a file or folder between user-approved directories.",
                parameters_hint="source: str, destination: str, allow_overwrite: bool",
                permission_level=PermissionLevel.DANGEROUS,
                risk_reason="Moving important files changes locations and may overwrite destinations.",
                handler=lambda a: self._wrap_file(
                    "move_item",
                    self._files.move_item(
                        str(a.get("source", "")),
                        str(a.get("destination", "")),
                        allow_overwrite=bool(a.get("allow_overwrite", False)),
                    ),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="copy_item",
                description="Copy a file or folder inside user-approved directories.",
                parameters_hint="source: str, destination: str, allow_overwrite: bool",
                permission_level=PermissionLevel.RESTRICTED,
                risk_reason="Copying files creates duplicates or overwrites when permitted.",
                handler=lambda a: self._wrap_file(
                    "copy_item",
                    self._files.copy_item(
                        str(a.get("source", "")),
                        str(a.get("destination", "")),
                        allow_overwrite=bool(a.get("allow_overwrite", False)),
                    ),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="organize_folder",
                description="Organize loose files inside an approved folder into category subfolders.",
                parameters_hint="path: str",
                permission_level=PermissionLevel.DANGEROUS,
                risk_reason="Organizing relocates multiple files into subfolders.",
                handler=lambda a: self._wrap_file("organize_folder", self._files.organize_folder(str(a.get("path", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="adjust_volume",
                description="Increase, decrease, or mute Windows audio volume.",
                parameters_hint="direction: 'up'|'down'|'mute', steps: optional int",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple(
                    "adjust_volume",
                    self._windows.adjust_volume(str(a.get("direction", "mute")), int(a.get("steps", 4))),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="check_battery",
                description="Check laptop battery percentage and charging status.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("check_battery", self._windows.get_battery_status()),
            )
        )
        self._register(
            ToolSpec(
                name="system_info",
                description="Check Windows version, ARM64 architecture, CPU cores, and RAM usage.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("system_info", self._windows.get_system_info()),
            )
        )
        self._register(
            ToolSpec(
                name="storage_info",
                description="Check free and total disk storage.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("storage_info", self._windows.get_storage_info()),
            )
        )
        self._register(
            ToolSpec(
                name="current_datetime",
                description="Show the current local date, day of week, and time.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("current_datetime", self._windows.get_datetime_summary()),
            )
        )
        self._register(
            ToolSpec(
                name="open_settings",
                description="Open Windows Settings or a page like wifi, bluetooth, sound, battery, display, privacy.",
                parameters_hint="page: optional str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple("open_settings", self._windows.open_windows_settings(str(a.get("page", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="search_web",
                description="Search Google in the default web browser.",
                parameters_hint="query: str",
                permission_level=PermissionLevel.RESTRICTED,
                handler=lambda a: self._wrap_simple("search_web", self._browser.search_google(str(a.get("query", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="open_website",
                description="Open a validated public HTTP/HTTPS URL in the browser.",
                parameters_hint="url: str",
                permission_level=PermissionLevel.RESTRICTED,
                handler=lambda a: self._wrap_simple("open_website", self._browser.open_website(str(a.get("url", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="summarize_webpage",
                description="Fetch a public webpage with SSRF protections and summarize its readable text.",
                parameters_hint="url: str",
                permission_level=PermissionLevel.RESTRICTED,
                handler=lambda a: self._wrap_simple("summarize_webpage", self._browser.fetch_and_summarize(str(a.get("url", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="open_project_vscode",
                description="Locate an approved coding project directory and open it in Visual Studio Code.",
                parameters_hint="project_name: str",
                permission_level=PermissionLevel.RESTRICTED,
                handler=lambda a: self._wrap_simple(
                    "open_project_vscode",
                    self._dev_tools.open_project_in_vscode(str(a.get("project_name", ""))),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="explain_code",
                description="Read an approved source file and explain or debug it.",
                parameters_hint="path: str, question: optional str",
                permission_level=PermissionLevel.RESTRICTED,
                handler=lambda a: self._wrap_simple(
                    "explain_code",
                    self._dev_tools.explain_source_file(str(a.get("path", "")), str(a.get("question", ""))),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="debug_error",
                description="Analyze an error message or traceback.",
                parameters_hint="error_text: str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple("debug_error", self._dev_tools.debug_error_text(str(a.get("error_text", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="run_dev_command",
                description="Run a read-only allowlisted developer command (git_status, git_log, git_branch, pytest, python_version).",
                parameters_hint="command_key: str, working_dir: optional str",
                permission_level=PermissionLevel.RESTRICTED,
                handler=lambda a: self._wrap_simple(
                    "run_dev_command",
                    self._dev_tools.run_allowlisted_command(str(a.get("command_key", "")), a.get("working_dir")),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="remember_fact",
                description="Save a user preference, project path, or note into long-term SQLite memory.",
                parameters_hint="key: str, value: str, category: optional str",
                permission_level=PermissionLevel.RESTRICTED,
                handler=self._tool_remember,
            )
        )
        self._register(
            ToolSpec(
                name="recall_memory",
                description="Recall stored preferences or past conversations (including yesterday).",
                parameters_hint="query: optional str, scope: optional 'preferences'|'yesterday'",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_recall,
            )
        )

    def _wrap_simple(self, tool_name: str, res: Any) -> ToolResult:
        return ToolResult(ok=bool(res.ok), message=str(res.message), tool_name=tool_name, verified=bool(res.ok))

    def _wrap_file(self, tool_name: str, res: Any) -> ToolResult:
        return ToolResult(
            ok=bool(res.ok),
            message=str(res.message),
            tool_name=tool_name,
            verified=bool(res.ok),
            data={"path": res.path, "items": res.items or [], "content": res.content},
        )

    def _tool_find_files(self, args: Dict[str, Any]) -> ToolResult:
        res = self._files.find_files(str(args.get("query", "")), search_root=args.get("search_root"))
        msg = res.message
        if res.ok and res.items:
            listed = "\n".join(f"- {p}" for p in res.items[:8])
            msg = f"{res.message}\n{listed}"
        return ToolResult(ok=res.ok, message=msg, tool_name="find_files", data={"items": res.items or []})

    def _tool_read_document(self, args: Dict[str, Any]) -> ToolResult:
        res = self._files.read_document(str(args.get("path", "")))
        msg = res.message if not res.content else f"{res.message}\n\n{res.content[:1500]}"
        return ToolResult(ok=res.ok, message=msg, tool_name="read_document", data={"path": res.path, "content": res.content})

    def _tool_remember(self, args: Dict[str, Any]) -> ToolResult:
        ok, msg = self._memory.remember(
            key=str(args.get("key", "")),
            value=str(args.get("value", "")),
            category=str(args.get("category", "preference")),
        )
        return ToolResult(ok=ok, message=msg, tool_name="remember_fact", verified=ok)

    def _tool_recall(self, args: Dict[str, Any]) -> ToolResult:
        scope = str(args.get("scope", "")).lower()
        if scope == "yesterday":
            yesterday = datetime.date.today() - datetime.timedelta(days=1)
            msgs = self._memory.get_messages_for_date(yesterday)
            if not msgs:
                return ToolResult(ok=True, message="We did not record any conversation yesterday.", tool_name="recall_memory")
            summary = "\n".join(f"{m.role.capitalize()}: {m.content}" for m in msgs[:12])
            return ToolResult(ok=True, message=f"Here is what we discussed yesterday:\n{summary}", tool_name="recall_memory")

        entries = self._memory.recall(query=str(args.get("query", "")))
        if not entries:
            return ToolResult(ok=True, message="I do not have any matching stored memory yet.", tool_name="recall_memory")
        lines = "\n".join(f"- {e.key}: {e.value}" for e in entries[:10])
        return ToolResult(ok=True, message=f"Here is what I remember:\n{lines}", tool_name="recall_memory")
