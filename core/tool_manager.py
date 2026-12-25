"""Allowlisted tool registry enforcing 3-tier authorization, argument validation, and audit logs."""

from __future__ import annotations

import datetime
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from automation.applications import ApplicationController
from automation.browser import BrowserController
from automation.calendar_ics import LocalCalendarManager
from automation.developer_tools import DeveloperTools
from automation.email_assistant import EmailAssistant
from automation.files import FileManager
from automation.study_assistant import StudyAssistant
from automation.ui_automation import WindowsUiAutomator, is_consequential_control
from automation.windows_control import WindowsController
from core.automation_engine import AutomationEngine
from core.permissions import PermissionLevel, PermissionManager
from core.prompt_guard import validate_tool_arguments, wrap_untrusted_content
from core.security_monitor import SecurityMonitor
from core.system_monitor import SystemMonitorService
from memory.memory_manager import MemoryManager, contains_sensitive_secret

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
        automation_engine: Optional[AutomationEngine] = None,
        event_bus: Any = None,
        on_visibility_change: Optional[Callable[[bool], None]] = None,
        on_lock_session: Optional[Callable[[], None]] = None,
        system_audio: Any = None,
        gemini_client: Any = None,
        speech_recognizer: Any = None,
        on_mic_pause: Optional[Callable[[bool], None]] = None,
        ui_automator: Optional[WindowsUiAutomator] = None,
        calendar_manager: Optional[LocalCalendarManager] = None,
        gesture_controller: Any = None,
        system_monitor_service: Optional[SystemMonitorService] = None,
        study_assistant: Optional[StudyAssistant] = None,
        email_assistant: Optional[EmailAssistant] = None,
        on_ui_mode_change: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._permissions = permissions
        self._apps = apps
        self._files = files
        self._windows = windows
        self._browser = browser
        self._dev_tools = dev_tools
        self._memory = memory
        self._monitor = security_monitor
        self._event_bus = event_bus
        self._on_visibility_change = on_visibility_change
        self._on_lock_session = on_lock_session
        self._system_audio = system_audio
        self._gemini = gemini_client
        self._stt = speech_recognizer
        self._on_mic_pause = on_mic_pause
        self._ui = ui_automator or WindowsUiAutomator(windows=windows)
        self._calendar = calendar_manager or LocalCalendarManager(file_manager=files)
        self._gesture = gesture_controller
        self._on_ui_mode_change = on_ui_mode_change
        self._sys_mon = system_monitor_service or SystemMonitorService()
        self._study = study_assistant or StudyAssistant(
            file_manager=files,
            memory_manager=memory,
            gemini_client=gemini_client,
            security_monitor=security_monitor,
        )
        self._email = email_assistant or EmailAssistant(
            gemini_client=gemini_client,
            security_monitor=security_monitor,
        )
        self._automation = automation_engine or AutomationEngine(
            windows=windows,
            apps=apps,
            dev_tools=dev_tools,
            security_monitor=security_monitor,
        )
        self._tools: Dict[str, ToolSpec] = {}
        self._register_default_tools()

    def set_runtime_callbacks(
        self,
        on_visibility_change: Optional[Callable[[bool], None]] = None,
        on_lock_session: Optional[Callable[[], None]] = None,
    ) -> None:
        if on_visibility_change is not None:
            self._on_visibility_change = on_visibility_change
        if on_lock_session is not None:
            self._on_lock_session = on_lock_session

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

    def execute(
        self,
        tool_name: str,
        args: Optional[Dict[str, Any]] = None,
        instruction: str = "",
        progress_cb: Optional[Callable[[str, str, int, Optional[str]], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> ToolResult:
        """Validate schema, check security policy, authorize 3-tier access, run, and audit."""
        started = time.monotonic()
        if self._monitor and self._monitor.is_emergency_stopped():
            msg = "Emergency stop is engaged. Automation is halted until reauthenticated reset."
            self._memory.record_task_audit(instruction or tool_name, tool_name, "blocked", msg, 0)
            return ToolResult(ok=False, message=msg, tool_name=tool_name, verified=False)

        spec = self._tools.get(tool_name)
        if spec is None:
            msg = f"Tool '{tool_name}' is not in the JARVIS allowlist."
            if self._monitor:
                self._monitor.record("TOOL_BLOCKED", msg, severity="WARNING")
            self._memory.record_task_audit(instruction or tool_name, tool_name, "blocked", msg, 0)
            return ToolResult(ok=False, message=msg, tool_name=tool_name, verified=False)

        valid, payload, schema_err = validate_tool_arguments(tool_name, args)
        if not valid:
            if self._monitor:
                self._monitor.record("TOOL_BLOCKED", f"Argument validation rejected '{tool_name}': {schema_err}", severity="WARNING")
            self._memory.record_task_audit(instruction or tool_name, tool_name, "blocked", schema_err, 0)
            return ToolResult(ok=False, message=schema_err, tool_name=tool_name, verified=False)

        level = spec.permission_level
        confirm_restricted = spec.confirm_even_if_restricted

        # Escalate to DANGEROUS whenever overwriting existing destinations, closing tabs, adding calendar events, or clicking consequential UI buttons.
        summary_text = f"{tool_name} ({spec.description})"
        preview_text = str(payload)
        if tool_name in {"create_text_file", "move_item", "copy_item", "create_report"} and payload.get("allow_overwrite"):
            level = PermissionLevel.DANGEROUS
        elif tool_name == "browser_tab_control" and str(payload.get("action", "")).lower() == "close_tab":
            level = PermissionLevel.DANGEROUS
        elif tool_name == "todo_manage" and str(payload.get("action", "")).lower() == "list":
            level = PermissionLevel.SAFE
        elif tool_name == "custom_command_manage" and str(payload.get("action", "")).lower() == "list":
            level = PermissionLevel.SAFE
        elif tool_name == "routine_manage" and str(payload.get("action", "")).lower() == "list":
            level = PermissionLevel.SAFE
        elif tool_name == "calendar_events":
            level = PermissionLevel.SAFE if str(payload.get("action", "")).lower() in {"list", "available"} else PermissionLevel.DANGEROUS
        elif tool_name == "compose_email_draft" and payload.get("open_client"):
            level = PermissionLevel.DANGEROUS
        elif tool_name == "email_inbox" and str(payload.get("action", "")).lower() == "send":
            level = PermissionLevel.DANGEROUS
        elif tool_name == "click_ui_control" and is_consequential_control(str(payload.get("control_name", ""))):
            level = PermissionLevel.DANGEROUS
        elif tool_name == "organize_folder":
            intel = self._files.scan_directory_intelligence(str(payload.get("path", "")), compute_duplicates=False)
            if intel.ok and intel.preview_moves:
                sample = ", ".join(f"{s} -> {d}" for s, d in intel.preview_moves[:5])
                preview_text = f"Planned {len(intel.preview_moves)} move(s): {sample}"
                summary_text = f"Organize {len(intel.preview_moves)} file(s) in {intel.root_path}"
        elif tool_name == "run_routine":
            r_name = str(payload.get("routine_name", "")).strip().lower().replace("-", "_").replace(" ", "_")
            if r_name in {"focus_mode", "focus", "deep_work", "dev_workspace", "coding_mode", "work_mode", "study_mode"}:
                level = PermissionLevel.RESTRICTED

        allowed, reason = self._permissions.authorize(
            action_name=tool_name,
            level=level,
            summary=summary_text,
            risk_reason=spec.risk_reason or "Sensitive desktop modification or network action.",
            args_preview=preview_text,
            require_confirmation_for_restricted=confirm_restricted,
        )
        if not allowed:
            dur = int((time.monotonic() - started) * 1000)
            self._memory.record_task_audit(instruction or tool_name, tool_name, "denied", reason, dur)
            return ToolResult(ok=False, message=reason, tool_name=tool_name, verified=False)

        try:
            if tool_name == "organize_folder":
                pause_ev = self._event_bus.get_pause_event() if self._event_bus is not None else None
                result = self._wrap_file(
                    "organize_folder",
                    self._files.organize_folder(
                        str(payload.get("path", "")),
                        progress_cb=progress_cb,
                        cancel_event=cancel_event,
                        pause_event=pause_ev,
                    ),
                )
            else:
                result = spec.handler(payload)
        except Exception as exc:
            logger.exception("Tool '%s' raised an exception", tool_name)
            result = ToolResult(ok=False, message=f"{tool_name} failed: {exc}", tool_name=tool_name, verified=False)
            if self._monitor:
                self._monitor.record("TOOL_FAILED", f"{tool_name} raised exception: {exc}", severity="WARNING")

        dur = int((time.monotonic() - started) * 1000)
        self._memory.record_task_audit(
            instruction or tool_name,
            tool_name,
            "ok" if result.ok else "failed",
            result.message,
            dur,
        )
        return result

    def _register_default_tools(self) -> None:
        self._register(
            ToolSpec(
                name="open_application",
                description="Open an allowlisted desktop application (Chrome, Edge, VS Code, Notepad, Calculator, Explorer).",
                parameters_hint="app_name: str",
                permission_level=PermissionLevel.NORMAL,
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
                permission_level=PermissionLevel.NORMAL,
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
                permission_level=PermissionLevel.NORMAL,
                risk_reason="Creating or overwriting a text file modifies user workspace.",
                confirm_even_if_restricted=False,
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
                permission_level=PermissionLevel.NORMAL,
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
                permission_level=PermissionLevel.NORMAL,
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
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_simple("search_web", self._browser.search_google(str(a.get("query", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="open_website",
                description="Open a validated public HTTP/HTTPS URL in the browser.",
                parameters_hint="url: str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_simple("open_website", self._browser.open_website(str(a.get("url", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="summarize_webpage",
                description="Fetch a public webpage with SSRF protections and summarize its readable text.",
                parameters_hint="url: str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_simple("summarize_webpage", self._browser.fetch_and_summarize(str(a.get("url", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="open_project_vscode",
                description="Locate an approved coding project directory and open it in Visual Studio Code.",
                parameters_hint="project_name: str",
                permission_level=PermissionLevel.NORMAL,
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
                permission_level=PermissionLevel.NORMAL,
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
                permission_level=PermissionLevel.NORMAL,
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
                permission_level=PermissionLevel.NORMAL,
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
        self._register(
            ToolSpec(
                name="list_windows",
                description="List visible open application windows.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("list_windows", self._apps.list_windows_summary()),
            )
        )
        self._register(
            ToolSpec(
                name="window_control",
                description="Minimize, maximize, restore, or focus a running window.",
                parameters_hint="title: str, action: 'minimize'|'maximize'|'restore'|'focus'",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple(
                    "window_control",
                    self._apps.control_window(str(a.get("title", "")), str(a.get("action", "focus"))),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="media_control",
                description="Control music/video playback (play, pause, next, previous, stop).",
                parameters_hint="action: 'play'|'pause'|'next'|'previous'|'stop'",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple("media_control", self._windows.media_control(str(a.get("action", "play_pause")))),
            )
        )
        self._register(
            ToolSpec(
                name="read_clipboard",
                description="Read safe non-secret text from the Windows clipboard.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda _a: self._wrap_simple("read_clipboard", self._windows.read_clipboard()),
            )
        )
        self._register(
            ToolSpec(
                name="take_screenshot",
                description="Capture a desktop screenshot PNG into your approved Screenshots folder.",
                parameters_hint="filename: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=self._tool_take_screenshot,
            )
        )
        self._register(
            ToolSpec(
                name="minimize_assistant",
                description="Minimize the floating JARVIS window into the Windows system tray while keeping voice active.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_minimize_assistant,
            )
        )
        self._register(
            ToolSpec(
                name="show_assistant",
                description="Restore and display the floating JARVIS window from the system tray.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_show_assistant,
            )
        )
        self._register(
            ToolSpec(
                name="lock_session",
                description="Lock the current JARVIS authentication session explicitly.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_lock_session,
            )
        )
        self._register(
            ToolSpec(
                name="task_control",
                description="Stop, pause, or resume the currently running background automation task.",
                parameters_hint="action: 'stop'|'pause'|'resume'",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_task_control,
            )
        )
        self._register(
            ToolSpec(
                name="mic_control",
                description="Pause, resume, or check microphone background wake-word listening.",
                parameters_hint="action: 'pause'|'resume'|'status'",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_mic_control,
            )
        )
        self._register(
            ToolSpec(
                name="system_audio_control",
                description="Explicitly start, stop, or inspect Windows WASAPI loopback system-audio capture.",
                parameters_hint="action: 'start'|'stop'|'status', duration_seconds: optional int",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_system_audio_control,
            )
        )
        self._register(
            ToolSpec(
                name="system_audio_query",
                description="Analyze, transcribe, or answer questions about explicitly captured Windows system audio.",
                parameters_hint="mode: 'status'|'analyze'|'transcribe'|'summarize'|'question', question: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=self._tool_system_audio_query,
            )
        )
        self._register(
            ToolSpec(
                name="inspect_screen",
                description="Capture the current screen ONLY when explicitly requested and describe visible UI/errors.",
                parameters_hint="question: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=self._tool_inspect_screen,
            )
        )
        self._register(
            ToolSpec(
                name="search_apps",
                description="Search installed Windows applications, Start Menu shortcuts, and registered App Paths.",
                parameters_hint="query: str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple("search_apps", self._apps.search_installed_applications(str(a.get("query", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="show_desktop",
                description="Minimize visible desktop windows to reveal the Windows desktop.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("show_desktop", self._apps.show_desktop()),
            )
        )
        self._register(
            ToolSpec(
                name="close_active_window",
                description="Close the currently active foreground user window.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.DANGEROUS,
                risk_reason="Closing the active application may lose unsaved changes.",
                handler=lambda _a: self._wrap_simple("close_active_window", self._apps.close_active_window()),
            )
        )
        self._register(
            ToolSpec(
                name="lock_windows",
                description="Lock the Windows workstation.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("lock_windows", self._windows.lock_windows()),
            )
        )
        self._register(
            ToolSpec(
                name="power_action",
                description="Put the computer to sleep or restart after explicit confirmation.",
                parameters_hint="action: 'sleep'|'restart'",
                permission_level=PermissionLevel.DANGEROUS,
                risk_reason="Sleeping or restarting interrupts active desktop sessions.",
                handler=lambda a: self._wrap_simple("power_action", self._windows.power_action(str(a.get("action", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="check_wifi",
                description="Inspect Windows Wi-Fi connection status and signal.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("check_wifi", self._windows.check_wifi_status()),
            )
        )
        self._register(
            ToolSpec(
                name="check_bluetooth",
                description="Inspect active Windows Bluetooth adapters and devices.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("check_bluetooth", self._windows.check_bluetooth_status()),
            )
        )
        self._register(
            ToolSpec(
                name="open_task_manager",
                description="Open Windows Task Manager.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("open_task_manager", self._windows.open_task_manager()),
            )
        )
        self._register(
            ToolSpec(
                name="find_by_extension",
                description="Find files with a specific extension inside approved directories.",
                parameters_hint="extension: str, search_root: optional str",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_find_by_extension,
            )
        )
        self._register(
            ToolSpec(
                name="find_largest_files",
                description="Find the largest files inside approved directories.",
                parameters_hint="search_root: optional str, top_n: optional int",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_file(
                    "find_largest_files",
                    self._files.find_largest_files(search_root=a.get("search_root"), top_n=int(a.get("top_n", 10))),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="open_item",
                description="Open a verified file or folder inside user-approved directories.",
                parameters_hint="path: str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_file("open_item", self._files.open_approved_item(str(a.get("path", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="open_latest_file",
                description="Find and optionally open the newest file matching an extension (e.g. .pdf) in approved folders.",
                parameters_hint="extension: optional str, search_root: optional str, open_now: optional bool",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_file(
                    "open_latest_file",
                    self._files.find_latest_file(
                        extension=str(a.get("extension") or ".pdf"),
                        search_root=a.get("search_root"),
                        open_now=bool(a.get("open_now", True)),
                    ),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="open_project_folder",
                description="Open the active or matching approved software project folder in File Explorer.",
                parameters_hint="project_name: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=self._tool_open_project_folder,
            )
        )
        self._register(
            ToolSpec(
                name="compose_email_draft",
                description="Prepare a local Markdown email draft in approved Documents (never auto-sends mail; opening mail client requires confirmation).",
                parameters_hint="to: optional str, subject: str, body: optional str, open_client: optional bool",
                permission_level=PermissionLevel.NORMAL,
                risk_reason="Opening an external email compose window exposes draft text.",
                handler=self._tool_compose_email_draft,
            )
        )
        self._register(
            ToolSpec(
                name="system_performance",
                description="Diagnose Windows CPU, RAM, disk, battery, and top memory/CPU processes without killing processes.",
                parameters_hint="focus: optional 'general'|'slow'|'memory'",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: ToolResult(True, self._sys_mon.diagnose_performance(str(a.get("focus", "general"))), "system_performance"),
            )
        )
        self._register(
            ToolSpec(
                name="transform_clipboard",
                description="Summarize, grammar-check, rewrite professionally, extract key info, or turn copied clipboard text into structured notes.",
                parameters_hint="mode: 'summarize'|'rewrite'|'grammar'|'notes'|'explain_code', question: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._tool_analyze_clipboard(
                    mode=str(a.get("mode", "summarize")),
                    question=str(a.get("question", "")),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="find_files_filtered",
                description="Search approved directories filtering by keyword, extension, modified_within_days, and min_size_mb.",
                parameters_hint="query: optional str, extension: optional str, modified_within_days: optional int, min_size_mb: optional float, search_root: optional str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_file(
                    "find_files_filtered",
                    self._files.find_files_filtered(
                        query=str(a.get("query", "")),
                        extension=str(a.get("extension", "")),
                        modified_within_days=a.get("modified_within_days"),
                        min_size_mb=a.get("min_size_mb"),
                        search_root=a.get("search_root"),
                    ),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="preview_organize_folder",
                description="Preview proposed file categorization moves for an approved folder without changing files.",
                parameters_hint="path: str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_file("preview_organize_folder", self._files.preview_organize_folder(str(a.get("path", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="folder_summary",
                description="Summarize file counts, size breakdown, categories, and duplicates for an approved folder.",
                parameters_hint="path: str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_file("folder_summary", self._files.summarize_folder(str(a.get("path", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="create_backup",
                description="Create and verify a timestamped backup copy inside approved Backups/.",
                parameters_hint="source: str, backup_root: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_file(
                    "create_backup",
                    self._files.create_verified_backup(str(a.get("source", "")), a.get("backup_root")),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="scan_unsafe_files",
                description="Scan approved folders read-only for risky executable, script, or double-extension filenames.",
                parameters_hint="path: optional str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_file("scan_unsafe_files", self._files.scan_unsafe_file_types(a.get("path"))),
            )
        )
        self._register(
            ToolSpec(
                name="study_assist",
                description="Study assistant: explain code line by line, viva questions, MCQs, revision notes, study plans, and study tasks grounded in documents.",
                parameters_hint="mode: 'viva_questions'|'mcq'|'revision_notes'|'summarize_chapter'|'explain_code_lines'|'practice'|'study_plan'|'complete_task', topic_or_path: optional str, count: optional int",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_file(
                    "study_assist",
                    self._study.run_study_task(
                        mode=str(a.get("mode", "revision_notes")),
                        path_or_topic=str(a.get("topic_or_path", "")),
                        count=int(a.get("count", 10)),
                    ),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="email_inbox",
                description="Search or summarize OAuth-connected Gmail/Outlook inbox, extract deadlines, or send after explicit confirmation.",
                parameters_hint="action: 'search'|'summarize'|'send', query: optional str, to: optional str, subject: optional str, body: optional str, provider: optional str",
                permission_level=PermissionLevel.NORMAL,
                risk_reason="Sending an email dispatches external correspondence on your behalf.",
                handler=self._tool_email_inbox,
            )
        )
        self._register(
            ToolSpec(
                name="search_file_contents",
                description="Search inside approved text/source documents for a phrase.",
                parameters_hint="query: str, search_root: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_file(
                    "search_file_contents",
                    self._files.search_file_contents(str(a.get("query", "")), search_root=a.get("search_root")),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="summarize_document",
                description="Read an approved document safely and summarize its contents.",
                parameters_hint="path: str",
                permission_level=PermissionLevel.NORMAL,
                handler=self._tool_summarize_document,
            )
        )
        self._register(
            ToolSpec(
                name="find_duplicates",
                description="Detect SHA-256 duplicate files inside an approved directory.",
                parameters_hint="folder_path: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=self._tool_find_duplicates,
            )
        )
        self._register(
            ToolSpec(
                name="empty_temp_folders",
                description="Clean temporary user files inside %TEMP% after confirmation.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.DANGEROUS,
                risk_reason="Cleaning temporary folders permanently deletes stale files in %TEMP%.",
                handler=lambda _a: self._wrap_file("empty_temp_folders", self._files.empty_temp_folder()),
            )
        )
        self._register(
            ToolSpec(
                name="browser_tab_control",
                description="Control active browser tabs (new_tab, next_tab, previous_tab, reopen_tab, close_tab).",
                parameters_hint="action: str",
                permission_level=PermissionLevel.NORMAL,
                risk_reason="Closing a browser tab may discard unsaved form entries.",
                handler=lambda a: self._wrap_simple("browser_tab_control", self._windows.browser_tab_control(str(a.get("action", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="write_clipboard",
                description="Copy non-secret text onto the Windows clipboard.",
                parameters_hint="text: str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_simple("write_clipboard", self._windows.write_clipboard(str(a.get("text", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="paste_clipboard",
                description="Paste current clipboard contents into the active window.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda _a: self._wrap_simple("paste_clipboard", self._windows.paste_clipboard()),
            )
        )
        self._register(
            ToolSpec(
                name="summarize_clipboard",
                description="Summarize safe non-secret clipboard text when explicitly requested.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda _a: self._tool_analyze_clipboard(mode="summarize"),
            )
        )
        self._register(
            ToolSpec(
                name="explain_clipboard_code",
                description="Explain or debug non-secret code currently on the clipboard.",
                parameters_hint="question: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._tool_analyze_clipboard(mode="explain_code", question=str(a.get("question", ""))),
            )
        )
        self._register(
            ToolSpec(
                name="todo_manage",
                description="Manage persistent to-do items (add, list, complete).",
                parameters_hint="action: 'add'|'list'|'complete', item: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=self._tool_todo_manage,
            )
        )
        self._register(
            ToolSpec(
                name="set_alarm",
                description="Set a local clock alarm (e.g. '7:30 AM').",
                parameters_hint="time_text: str, message: optional str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple(
                    "set_alarm",
                    self._automation.schedule_clock_alarm(str(a.get("time_text", "")), str(a.get("message", "Alarm"))),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="list_reminders",
                description="List active timers, alarms, and reminders.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("list_reminders", self._automation.read_reminders_summary()),
            )
        )
        self._register(
            ToolSpec(
                name="search_history",
                description="Search persisted conversation history.",
                parameters_hint="query: str",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_search_history,
            )
        )
        self._register(
            ToolSpec(
                name="generate_code",
                description="Generate a safe code snippet without executing arbitrary commands.",
                parameters_hint="prompt: str",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_generate_code,
            )
        )
        self._register(
            ToolSpec(
                name="adjust_brightness",
                description="Adjust or set screen brightness where WMI panel control is supported.",
                parameters_hint="target: 'up'|'down'|'0..100'",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple("adjust_brightness", self._windows.adjust_brightness(str(a.get("target", "up")))),
            )
        )
        self._register(
            ToolSpec(
                name="active_media_session",
                description="Identify the active media application and playing track via Windows SMTC.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("active_media_session", self._windows.get_active_media_session()),
            )
        )
        self._register(
            ToolSpec(
                name="screen_ocr",
                description="Extract readable on-screen text offline using Windows OCR on demand.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda _a: self._wrap_simple("screen_ocr", self._ui.extract_screen_ocr()),
            )
        )
        self._register(
            ToolSpec(
                name="list_ui_controls",
                description="List accessible buttons, menus, and input control names in the active window.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("list_ui_controls", self._ui.list_active_controls()),
            )
        )
        self._register(
            ToolSpec(
                name="click_ui_control",
                description="Activate a named button or menu item via Windows UI Automation.",
                parameters_hint="control_name: str",
                permission_level=PermissionLevel.NORMAL,
                risk_reason="Activating a button or menu item can submit forms or change application state.",
                handler=lambda a: self._wrap_simple("click_ui_control", self._ui.click_control(str(a.get("control_name", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="type_ui_control",
                description="Type non-secret text into a named Edit field via Windows UI Automation.",
                parameters_hint="text: str, control_name: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_simple("type_ui_control", self._ui.type_into_control(str(a.get("text", "")), str(a.get("control_name", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="compare_documents",
                description="Compare two approved documents (.txt/.md/.py/.docx/.pdf/.xlsx/.pptx) and highlight differences.",
                parameters_hint="path_a: str, path_b: str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_file("compare_documents", self._files.compare_documents(str(a.get("path_a", "")), str(a.get("path_b", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="create_report",
                description="Create a Markdown, CSV, or Excel (.xlsx) report inside an approved directory.",
                parameters_hint="output_path: str, title: str, body: str, allow_overwrite: optional bool",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_file(
                    "create_report",
                    self._files.create_report(
                        str(a.get("output_path", "")),
                        str(a.get("title", "JARVIS Report")),
                        str(a.get("body", "")),
                        allow_overwrite=bool(a.get("allow_overwrite", False)),
                    ),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="scaffold_project",
                description="Create a clean starter project structure (src/, tests/, README.md) inside an approved directory.",
                parameters_hint="project_name: str, language: optional str, parent: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_file(
                    "scaffold_project",
                    self._files.scaffold_project(str(a.get("project_name", "")), str(a.get("language", "python")), a.get("parent")),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="forget_memory",
                description="Delete stored long-term JARVIS memories matching a keyword or topic.",
                parameters_hint="query: str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._tool_forget_memory(a),
            )
        )
        self._register(
            ToolSpec(
                name="custom_command_manage",
                description="Add or list personalized voice command shortcuts.",
                parameters_hint="action: 'add'|'list', trigger: optional str, command: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=self._tool_custom_command,
            )
        )
        self._register(
            ToolSpec(
                name="calendar_events",
                description="List or schedule local .ics calendar meetings (adding events requires confirmation).",
                parameters_hint="action: 'list'|'add', summary: optional str, start_time: optional str, duration_minutes: optional int",
                permission_level=PermissionLevel.SAFE,
                risk_reason="Creating calendar events modifies your personal schedule.",
                handler=self._tool_calendar_events,
            )
        )
        self._register(
            ToolSpec(
                name="daily_plan",
                description="Summarize prioritized tasks, reminders, and today's calendar schedule.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_daily_plan,
            )
        )
        self._register(
            ToolSpec(
                name="open_search_result",
                description="Open Nth result (e.g., 1, 2, 3) from the most recent web search.",
                parameters_hint="index: int",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_simple("open_search_result", self._browser.open_search_result(int(a.get("index", 1)))),
            )
        )
        self._register(
            ToolSpec(
                name="inspect_project",
                description="Analyze an approved software project structure and language breakdown.",
                parameters_hint="project_name: optional str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple("inspect_project", self._dev_tools.inspect_project(str(a.get("project_name", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="run_project_tests",
                description="Run allowlisted pytest tests inside an approved project.",
                parameters_hint="project_name: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_simple("run_project_tests", self._dev_tools.run_project_tests(str(a.get("project_name", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="explain_failed_test",
                description="Explain the failure from the most recent project test run.",
                parameters_hint="(no args)",
                permission_level=PermissionLevel.SAFE,
                handler=lambda _a: self._wrap_simple("explain_failed_test", self._dev_tools.explain_last_test_failure()),
            )
        )
        self._register(
            ToolSpec(
                name="find_project_symbol",
                description="Search an approved project for a function, class, or error string.",
                parameters_hint="symbol: str, project_name: optional str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple("find_project_symbol", self._dev_tools.find_symbol_in_project(str(a.get("symbol", "")), str(a.get("project_name", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="prepare_git_commit",
                description="Inspect git status cleanly and suggest a commit message without auto-pushing.",
                parameters_hint="project_name: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=lambda a: self._wrap_simple("prepare_git_commit", self._dev_tools.prepare_git_commit(str(a.get("project_name", "")))),
            )
        )
        self._register(
            ToolSpec(
                name="routine_manage",
                description="Create, pause, resume, delete, or list reusable custom automation routines.",
                parameters_hint="action: 'list'|'create'|'pause'|'resume'|'delete', name: optional str, steps: optional str",
                permission_level=PermissionLevel.NORMAL,
                handler=self._tool_routine_manage,
            )
        )
        self._register(
            ToolSpec(
                name="gesture_control",
                description="Start/stop local camera hand gesture mode, toggle virtual mouse, or switch gesture profile.",
                parameters_hint="action: 'start'|'stop'|'status'|'mouse_on'|'mouse_off'|'presentation'|'media'|'default'",
                permission_level=PermissionLevel.NORMAL,
                handler=self._tool_gesture_control,
            )
        )
        self._register(
            ToolSpec(
                name="set_reminder",
                description="Schedule a countdown reminder or timer (speaks & notifies when due).",
                parameters_hint="seconds: int, message: str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple(
                    "set_reminder",
                    self._automation.schedule_reminder(int(a.get("seconds", 60)), str(a.get("message", ""))),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="run_routine",
                description="Run a multi-step desktop macro routine (morning_brief, system_health, focus_mode, dev_workspace).",
                parameters_hint="routine_name: str, project_name: optional str",
                permission_level=PermissionLevel.SAFE,
                handler=lambda a: self._wrap_simple(
                    "run_routine",
                    self._automation.run_routine(str(a.get("routine_name", "")), str(a.get("project_name", ""))),
                ),
            )
        )
        self._register(
            ToolSpec(
                name="ui_mode_control",
                description="Switch JARVIS 3D HUD between 'immersive' fullscreen holographic mode and 'floating' compact mode.",
                parameters_hint="mode: 'immersive'|'floating'|'toggle'",
                permission_level=PermissionLevel.SAFE,
                handler=self._tool_ui_mode_control,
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

    def _tool_take_screenshot(self, args: Dict[str, Any]) -> ToolResult:
        roots = self._files._get_approved_roots()
        if not roots:
            return ToolResult(False, "No user-approved directories are configured for saving screenshots.", "take_screenshot", False)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        raw_name = Path(str(args.get("filename") or f"jarvis_screenshot_{stamp}.png")).name
        if not raw_name.lower().endswith(".png"):
            raw_name += ".png"
        target_candidate = str(roots[0] / "Screenshots" / raw_name)
        ok, resolved, err = self._files.validate_path(target_candidate)
        if not ok or resolved is None:
            return ToolResult(False, err, "take_screenshot", False)
        res = self._windows.capture_screenshot(resolved)
        return ToolResult(ok=res.ok, message=res.message, tool_name="take_screenshot", verified=res.ok, data={"path": str(resolved)})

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

    def _tool_minimize_assistant(self, _args: Dict[str, Any]) -> ToolResult:
        if self._on_visibility_change is None:
            return ToolResult(False, "Floating window controller is not active in headless mode.", "minimize_assistant", False)
        self._on_visibility_change(False)
        return ToolResult(True, "Minimizing to the system tray, sir. Background voice listening remains active.", "minimize_assistant")

    def _tool_show_assistant(self, _args: Dict[str, Any]) -> ToolResult:
        if self._on_visibility_change is None:
            return ToolResult(False, "Floating window controller is not active in headless mode.", "show_assistant", False)
        self._on_visibility_change(True)
        return ToolResult(True, "Here I am, sir.", "show_assistant")

    def _tool_lock_session(self, _args: Dict[str, Any]) -> ToolResult:
        if self._on_lock_session is None:
            return ToolResult(False, "Session lock handler is unavailable.", "lock_session", False)
        self._on_lock_session()
        return ToolResult(True, "JARVIS authentication session locked, sir.", "lock_session")

    def _tool_task_control(self, args: Dict[str, Any]) -> ToolResult:
        action = str(args.get("action", "")).strip().lower()
        if self._event_bus is None:
            return ToolResult(False, "Task event bus is unavailable.", "task_control", False)
        if action in {"stop", "cancel"}:
            # Cancel background tool execution or active reminders/tasks excluding the current task_control call itself
            ok = self._event_bus.request_cancel()
            msg = "Cancellation signaled for the active task, sir." if ok else "No cancellable task is currently running, sir."
            return ToolResult(ok=ok, message=msg, tool_name="task_control", verified=ok)
        if action == "pause":
            ok = self._event_bus.request_pause()
            msg = "Paused the active operation, sir." if ok else "No pausable operation is currently running, sir."
            return ToolResult(ok=ok, message=msg, tool_name="task_control", verified=ok)
        if action == "resume":
            ok = self._event_bus.request_resume()
            msg = "Resumed the paused operation, sir." if ok else "No paused operation is waiting to resume, sir."
            return ToolResult(ok=ok, message=msg, tool_name="task_control", verified=ok)
        return ToolResult(False, f"Unsupported task control action '{action}'.", "task_control", False)

    def _tool_mic_control(self, args: Dict[str, Any]) -> ToolResult:
        action = str(args.get("action", "")).strip().lower()
        if self._on_mic_pause is None:
            return ToolResult(False, "Microphone controller is unavailable.", "mic_control", False)
        if action == "pause":
            self._on_mic_pause(True)
            return ToolResult(True, "Microphone listening paused, sir.", "mic_control")
        if action == "resume":
            self._on_mic_pause(False)
            return ToolResult(True, "Microphone listening resumed, sir.", "mic_control")
        return ToolResult(True, "Microphone control ready.", "mic_control")

    def _tool_system_audio_control(self, args: Dict[str, Any]) -> ToolResult:
        if self._system_audio is None:
            return ToolResult(False, "Windows WASAPI system-audio listener is not initialized.", "system_audio_control", False)
        action = str(args.get("action", "")).strip().lower()
        if action == "start":
            dur = args.get("duration_seconds")
            ok, msg = self._system_audio.enable(duration_seconds=float(dur) if dur is not None else None)
            return ToolResult(ok=ok, message=msg, tool_name="system_audio_control", verified=ok)
        if action == "stop":
            ok, msg = self._system_audio.disable()
            return ToolResult(ok=ok, message=msg, tool_name="system_audio_control", verified=ok)
        st = self._system_audio.get_status()
        state_desc = "active" if st.capturing else ("enabled" if st.enabled else "off")
        playing_desc = "playing" if st.is_playing else "silent"
        return ToolResult(
            True,
            f"System audio loopback is {state_desc} ({st.backend}); output is {playing_desc} ({st.classification}, {st.dbfs:.1f} dBFS).",
            "system_audio_control",
        )

    def _tool_system_audio_query(self, args: Dict[str, Any]) -> ToolResult:
        if self._system_audio is None:
            return ToolResult(False, "Windows WASAPI system-audio listener is unavailable.", "system_audio_query", False)
        mode = str(args.get("mode", "status")).strip().lower()
        question = str(args.get("question", "")).strip()

        if not self._system_audio.is_enabled():
            return ToolResult(
                False,
                "System audio listening is currently off. Say 'Jarvis, listen to the system audio' first so capture is enabled explicitly.",
                "system_audio_query",
                verified=False,
            )

        analysis = self._system_audio.analyze_recent(last_seconds=10.0)
        if mode in {"status", "analyze"}:
            st = self._system_audio.get_status()
            events_note = f" Recent changes: {st.recent_events[-1]}" if st.recent_events else ""
            return ToolResult(True, f"{analysis.message}{events_note}", "system_audio_query")

        if self._stt is None:
            return ToolResult(False, "Speech recognition is unavailable to transcribe system audio.", "system_audio_query", False)

        pcm = self._system_audio.get_recent_pcm(last_seconds=12.0)
        if not analysis.is_playing or not pcm:
            return ToolResult(True, "System audio is currently silent or paused—there is no spoken dialogue to transcribe.", "system_audio_query")

        stt_res = self._stt.transcribe_pcm(pcm)
        transcript = stt_res.text.strip() if stt_res.ok else ""
        if mode == "transcribe":
            if transcript:
                return ToolResult(True, f"Captured system audio ({analysis.classification}):\n“{transcript}”", "system_audio_query")
            return ToolResult(True, f"{analysis.message} No intelligible speech was transcribed locally.", "system_audio_query")

        if not transcript:
            return ToolResult(
                True,
                f"{analysis.message} Local transcription found no intelligible spoken words to answer from.",
                "system_audio_query",
            )
        if self._gemini is None:
            return ToolResult(True, f"Transcribed system speech: {transcript}", "system_audio_query")

        guarded = wrap_untrusted_content("system_audio_transcript", transcript, security_monitor=self._monitor)
        prompt = (
            f"User request about captured system audio ({analysis.classification}): "
            f"{question or 'Summarize clearly what the speaker is saying.'}\n\n{guarded.wrapped_text}"
        )
        ai = self._gemini.generate(
            prompt=prompt,
            system_instruction="Summarize or answer strictly from the provided local audio transcript.",
            temperature=0.3,
            max_output_tokens=600,
        )
        if ai.ok:
            return ToolResult(True, ai.text, "system_audio_query")
        return ToolResult(True, f"Local transcript (Gemini unavailable: {ai.error_message}):\n{transcript}", "system_audio_query")

    def _tool_inspect_screen(self, args: Dict[str, Any]) -> ToolResult:
        ok, png_bytes, err, w, h = self._windows.capture_screenshot_bytes()
        if not ok:
            return ToolResult(False, err, "inspect_screen", False)
        if self._gemini is None:
            return ToolResult(False, "Screen understanding requires a configured Gemini API key.", "inspect_screen", False)
        q = str(args.get("question", "")).strip() or "Describe clearly what is visible on my screen, including any active apps, errors, or buttons."
        resp = self._gemini.generate_with_image(
            prompt=q,
            image_bytes=png_bytes,
            mime_type="image/png",
            system_instruction="You are JARVIS analyzing an explicit on-demand user screenshot. Be concise and helpful; never reveal sensitive passwords if visible.",
            max_output_tokens=900,
        )
        if resp.ok:
            return ToolResult(True, resp.text, "inspect_screen")
        return ToolResult(False, resp.error_message or f"Screen analysis failed ({w}x{h} captured).", "inspect_screen", False)

    def _tool_find_by_extension(self, args: Dict[str, Any]) -> ToolResult:
        res = self._files.find_files_by_extension(str(args.get("extension", "")), search_root=args.get("search_root"))
        msg = res.message
        if res.ok and res.items:
            msg = f"{res.message}\n" + "\n".join(f"- {p}" for p in res.items[:10])
        return ToolResult(ok=res.ok, message=msg, tool_name="find_by_extension", data={"items": res.items or []})

    def _tool_summarize_document(self, args: Dict[str, Any]) -> ToolResult:
        doc = self._files.read_document(str(args.get("path", "")))
        if not doc.ok:
            return ToolResult(False, doc.message, "summarize_document", False)
        if self._gemini is None:
            return ToolResult(True, f"Loaded {doc.path}:\n{doc.content[:1000]}", "summarize_document")
        guarded = wrap_untrusted_content(doc.path, doc.content, security_monitor=self._monitor)
        ai = self._gemini.generate(
            prompt=f"Summarize the document below clearly in bullet points:\n\n{guarded.wrapped_text}",
            system_instruction="Summarize strictly as factual document content.",
            temperature=0.3,
            max_output_tokens=800,
        )
        if ai.ok:
            return ToolResult(True, ai.text, "summarize_document", data={"path": doc.path})
        return ToolResult(True, f"Document loaded (AI unavailable: {ai.error_message}):\n{doc.content[:900]}", "summarize_document", data={"path": doc.path})

    def _tool_open_project_folder(self, args: Dict[str, Any]) -> ToolResult:
        hint = str(args.get("project_name", "")).strip()
        root = self._dev_tools._resolve_target_project(hint)
        if root is None:
            return ToolResult(False, "No approved project directory found. Check Settings -> Approved/Project Folders.", "open_project_folder", False)
        res = self._files.open_approved_item(str(root))
        return ToolResult(ok=res.ok, message=res.message, tool_name="open_project_folder", verified=res.ok, data={"path": str(root)})

    def _tool_compose_email_draft(self, args: Dict[str, Any]) -> ToolResult:
        import urllib.parse
        import webbrowser

        to_addr = " ".join(str(args.get("to", "")).strip().split())
        subject = " ".join(str(args.get("subject", "Draft")).strip().split()) or "Draft"
        body = str(args.get("body", "")).strip() or "(Draft body — review and customize before sending.)"
        if contains_sensitive_secret(subject + "\n" + body):
            return ToolResult(False, "Email draft appears to contain secrets/credentials—blocked.", "compose_email_draft", False)

        roots = self._files._get_approved_roots()
        if not roots:
            return ToolResult(False, "No approved folder is available for saving email drafts.", "compose_email_draft", False)
        preferred = next((r for r in roots if r.name.lower() == "documents"), roots[0])
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_slug = "".join(ch if ch.isalnum() else "_" for ch in subject[:28]).strip("_") or "email"
        draft_path = preferred / "Email Drafts" / f"draft_{stamp}_{safe_slug}.md"
        draft_md = f"# Email Draft\n\n- **To:** {to_addr or '(unspecified)'}\n- **Subject:** {subject}\n\n---\n\n{body}\n"
        saved = self._files.create_text_file(str(draft_path), content=draft_md)
        if not saved.ok:
            return ToolResult(False, saved.message, "compose_email_draft", False)

        note = f"Prepared email draft at {saved.path}."
        if args.get("open_client"):
            mailto = f"mailto:{urllib.parse.quote(to_addr)}?subject={urllib.parse.quote(subject)}&body={urllib.parse.quote(body)}"
            try:
                webbrowser.open(mailto)
                note += " Opened default mail composer for your final review (nothing was sent automatically)."
            except Exception as exc:
                note += f" (Could not launch external mail app: {exc})"
        return ToolResult(True, note, "compose_email_draft", verified=True, data={"path": saved.path})

    def _tool_find_duplicates(self, args: Dict[str, Any]) -> ToolResult:
        folder = str(args.get("folder_path") or "").strip()
        if not folder:
            roots = self._files._get_approved_roots()
            if not roots:
                return ToolResult(False, "No approved folders configured.", "find_duplicates", False)
            folder = str(roots[0])
        intel = self._files.scan_directory_intelligence(folder, compute_duplicates=True)
        if not intel.ok:
            return ToolResult(False, intel.message, "find_duplicates", False)
        if not intel.duplicate_groups:
            return ToolResult(True, f"No duplicate files found in {intel.root_path}.", "find_duplicates")
        lines = ["Duplicate file groups detected (review before deleting):"]
        for idx, grp in enumerate(intel.duplicate_groups[:8], start=1):
            lines.append(f"{idx}. " + " == ".join(grp))
        return ToolResult(True, "\n".join(lines), "find_duplicates")

    def _tool_ui_mode_control(self, args: Dict[str, Any]) -> ToolResult:
        mode = str(args.get("mode", "toggle")).strip().lower()
        if mode not in {"immersive", "floating", "toggle"}:
            return ToolResult(False, f"Unsupported UI mode '{mode}'. Use 'immersive', 'floating', or 'toggle'.", "ui_mode_control", False)
        if self._on_ui_mode_change is None:
            return ToolResult(False, "UI mode switching is unavailable in headless mode.", "ui_mode_control", False)
        self._on_ui_mode_change(mode)
        label = "Immersive Holographic Fullscreen Mode" if mode == "immersive" else ("Normal Floating Mode" if mode == "floating" else "toggled HUD mode")
        return ToolResult(True, f"Switched to {label}, sir.", "ui_mode_control")

    def _tool_email_inbox(self, args: Dict[str, Any]) -> ToolResult:
        act = str(args.get("action", "search")).strip().lower()
        if act == "send":
            r = self._email.send_email(
                to=str(args.get("to", "")),
                subject=str(args.get("subject", "")),
                body=str(args.get("body", "")),
                provider=str(args.get("provider", "auto")),
            )
            return ToolResult(ok=r.ok, message=r.message, tool_name="email_inbox", verified=r.ok)
        if act == "summarize":
            r = self._email.summarize_and_extract_deadlines(query=str(args.get("query", "")))
            return ToolResult(ok=r.ok, message=r.message, tool_name="email_inbox", verified=r.ok)
        r = self._email.search_inbox(query=str(args.get("query", "")), provider=str(args.get("provider", "auto")))
        return ToolResult(ok=r.ok, message=r.message, tool_name="email_inbox", verified=r.ok)

    def _tool_analyze_clipboard(self, mode: str, question: str = "") -> ToolResult:
        clip = self._windows.read_clipboard()
        if not clip.ok:
            return ToolResult(False, clip.message, f"{mode}_clipboard", False)
        raw_text = clip.message.split(":\n", 1)[-1]
        if contains_sensitive_secret(raw_text):
            return ToolResult(False, "Clipboard appears to contain credentials/secrets—refused external analysis.", "clipboard_guard", False)
        if self._gemini is None:
            return ToolResult(True, clip.message, "read_clipboard")
        guarded = wrap_untrusted_content("windows_clipboard", raw_text, security_monitor=self._monitor)
        m = mode.strip().lower()
        if m == "explain_code":
            prompt = f"Explain or debug this clipboard code ({question or 'what does it do and are there bugs?'}):\n\n{guarded.wrapped_text}"
        elif m in {"rewrite", "professional", "grammar"}:
            prompt = f"Correct grammar and rewrite the clipboard text below cleanly and professionally:\n\n{guarded.wrapped_text}"
        elif m in {"notes", "structured_notes", "extract"}:
            prompt = f"Extract key points and convert this copied text into clear structured Markdown notes:\n\n{guarded.wrapped_text}"
        else:
            prompt = f"Summarize this copied text concisely:\n\n{guarded.wrapped_text}"
        ai = self._gemini.generate(prompt=prompt, temperature=0.3, max_output_tokens=900)
        if ai.ok:
            return ToolResult(True, ai.text, "clipboard_ai")
        return ToolResult(False, ai.error_message or "Could not analyze clipboard.", "clipboard_ai", False)

    def _tool_todo_manage(self, args: Dict[str, Any]) -> ToolResult:
        action = str(args.get("action", "list")).strip().lower()
        item = str(args.get("item", "")).strip()
        if action == "add":
            ok, msg = self._memory.add_todo(item)
            return ToolResult(ok=ok, message=msg, tool_name="todo_manage", verified=ok)
        if action == "complete":
            ok, msg = self._memory.complete_todo(item)
            return ToolResult(ok=ok, message=msg, tool_name="todo_manage", verified=ok)
        todos = self._memory.list_todos()
        if not todos:
            return ToolResult(True, "Your to-do list is currently empty.", "todo_manage")
        lines = "\n".join(f"- [{tid}] {title}" for tid, title, _ in todos[:15])
        return ToolResult(True, f"Active to-do list:\n{lines}", "todo_manage")

    def _tool_search_history(self, args: Dict[str, Any]) -> ToolResult:
        query = str(args.get("query", "")).strip()
        hits = self._memory.search_messages(query, limit=12)
        if not hits:
            return ToolResult(True, f"No saved conversation history matched '{query}'.", "search_history")
        lines = "\n".join(f"[{m.local_date}] {m.role.capitalize()}: {m.content[:140]}" for m in hits)
        return ToolResult(True, f"Matching conversation history:\n{lines}", "search_history")

    def _tool_generate_code(self, args: Dict[str, Any]) -> ToolResult:
        prompt = str(args.get("prompt", "")).strip()
        if not prompt:
            return ToolResult(False, "Specify what code snippet to generate.", "generate_code", False)
        if self._gemini is None:
            return ToolResult(False, "Configure a Gemini API key in Settings to generate code snippets.", "generate_code", False)
        ai = self._gemini.generate(
            prompt=prompt,
            system_instruction="Generate clean, secure code only (never tell the user to run destructive commands or expose secrets).",
            temperature=0.25,
            max_output_tokens=1400,
        )
        if ai.ok:
            return ToolResult(True, ai.text, "generate_code")
        return ToolResult(False, ai.error_message or "Code generation failed.", "generate_code", False)

    def _tool_forget_memory(self, args: Dict[str, Any]) -> ToolResult:
        ok, msg = self._memory.forget_memory(str(args.get("query", "")))
        return ToolResult(ok=ok, message=msg, tool_name="forget_memory", verified=ok)

    def _tool_custom_command(self, args: Dict[str, Any]) -> ToolResult:
        action = str(args.get("action", "list")).strip().lower()
        if action == "add":
            ok, msg = self._memory.add_custom_command(str(args.get("trigger", "")), str(args.get("command", "")))
            return ToolResult(ok=ok, message=msg, tool_name="custom_command_manage", verified=ok)
        return ToolResult(True, "Say 'when I say <trigger>, <command>' to bind a personal shortcut.", "custom_command_manage")

    def _tool_calendar_events(self, args: Dict[str, Any]) -> ToolResult:
        action = str(args.get("action", "list")).strip().lower()
        if action == "add":
            ok, msg = self._calendar.add_event(
                summary=str(args.get("summary", "")),
                start_time_text=str(args.get("start_time", "")),
                duration_minutes=int(args.get("duration_minutes", 30)),
            )
            return ToolResult(ok=ok, message=msg, tool_name="calendar_events", verified=ok)
        if action == "available":
            ok, msg, _ = self._calendar.find_available_slots(
                target_date_text=str(args.get("start_time", "today")),
                duration_minutes=int(args.get("duration_minutes", 30)),
            )
            return ToolResult(ok=ok, message=msg, tool_name="calendar_events", verified=ok)
        ok, msg, _ = self._calendar.list_events()
        return ToolResult(ok=ok, message=msg, tool_name="calendar_events", verified=ok)

    def _tool_daily_plan(self, _args: Dict[str, Any]) -> ToolResult:
        todos = self._memory.list_todos_detailed()
        rems = self._automation.read_reminders_summary().message
        _, cal_msg, _ = self._calendar.list_events(target_date=datetime.date.today())
        todo_lines = (
            "\n".join(f"- [P{t['priority']}] {t['title']}" for t in todos[:8])
            if todos
            else "- No pending to-do tasks."
        )
        return ToolResult(True, f"Today's Plan:\nTasks:\n{todo_lines}\n\n{rems}\n\n{cal_msg}", "daily_plan")

    def _tool_routine_manage(self, args: Dict[str, Any]) -> ToolResult:
        action = str(args.get("action", "list")).strip().lower()
        name = str(args.get("name", "")).strip()
        if action == "list":
            r = self._automation.list_routines_summary()
            return ToolResult(r.ok, r.message, "routine_manage")
        if action == "create":
            steps = [s.strip() for s in str(args.get("steps", "")).split(";") if s.strip()]
            ok, msg = self._automation.save_custom_routine(name, steps)
            return ToolResult(ok=ok, message=msg, tool_name="routine_manage", verified=ok)
        if action in {"pause", "resume"}:
            ok, msg = self._automation.set_routine_paused(name, paused=(action == "pause"))
            return ToolResult(ok=ok, message=msg, tool_name="routine_manage", verified=ok)
        if action == "delete":
            ok, msg = self._automation.delete_custom_routine(name)
            return ToolResult(ok=ok, message=msg, tool_name="routine_manage", verified=ok)
        return ToolResult(False, f"Unsupported routine action '{action}'.", "routine_manage", False)

    def _tool_gesture_control(self, args: Dict[str, Any]) -> ToolResult:
        if self._gesture is None:
            return ToolResult(False, "Camera and gesture subsystem is unavailable.", "gesture_control", False)
        action = str(args.get("action", "status")).strip().lower()
        if action == "start":
            prof = str(args.get("profile", "default") or "default").strip().lower()
            mouse_on = bool(args.get("mouse_enabled", False))
            ok, msg = self._gesture.start(enable_virtual_mouse=mouse_on, profile=prof, arm_immediately=True)
            return ToolResult(ok=ok, message=msg, tool_name="gesture_control", verified=ok)
        if action == "stop":
            ok, msg = self._gesture.stop()
            return ToolResult(ok=ok, message=msg, tool_name="gesture_control", verified=ok)
        if action == "mouse_on":
            st = self._gesture.get_status()
            if not st.camera_active:
                ok, msg = self._gesture.start(enable_virtual_mouse=True, profile=st.profile, arm_immediately=True)
            else:
                ok, msg = self._gesture.set_virtual_mouse_enabled(True)
            return ToolResult(ok=ok, message=msg, tool_name="gesture_control", verified=ok)
        if action == "mouse_off":
            ok, msg = self._gesture.set_virtual_mouse_enabled(False)
            return ToolResult(ok=ok, message=msg, tool_name="gesture_control", verified=ok)
        if action in {"presentation", "media", "default"}:
            st = self._gesture.get_status()
            if not st.camera_active:
                ok, msg = self._gesture.start(enable_virtual_mouse=False, profile=action, arm_immediately=True)
            else:
                ok, msg = self._gesture.set_profile(action)
            return ToolResult(ok=ok, message=msg, tool_name="gesture_control", verified=ok)
        st = self._gesture.get_status()
        summary = (
            f"Camera {'active (' + st.camera_name + ')' if st.camera_active else 'inactive'}, "
            f"profile={st.profile}, virtual mouse={'on' if st.virtual_mouse_active else 'off'}, "
            f"backend={st.tracker_backend}."
        )
        return ToolResult(True, summary, "gesture_control", verified=True)
