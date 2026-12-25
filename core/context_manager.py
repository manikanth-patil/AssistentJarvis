"""Short-term working session context tracker for natural multi-turn follow-ups."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List


@dataclass
class ContextManager:
    """Tracks recent files, folders, URLs, apps, and errors inside the active session (no secrets)."""

    last_files: List[str] = field(default_factory=list)
    last_folder: str = ""
    last_document: str = ""
    last_url: str = ""
    last_search_query: str = ""
    last_application: str = ""
    last_project: str = ""
    last_error: str = ""
    last_focus_kind: str = ""  # "document" | "webpage" | "folder" | "application"
    last_task_summary: str = ""

    def record_tool_result(self, tool_name: str, args: Dict[str, Any], result: Any) -> None:
        """Update working context from a verified tool execution result."""
        ok = bool(getattr(result, "ok", False))
        msg = str(getattr(result, "message", "") or "")
        if not ok:
            if msg:
                self.last_error = msg[:300]
            return

        data = getattr(result, "data", None) or {}
        raw_path = str(data.get("path") or "").strip()
        raw_items = [str(x) for x in (data.get("items") or []) if str(x).strip()]

        if tool_name in {"find_files", "find_by_extension", "find_largest_files", "search_file_contents", "open_latest_file"}:
            if raw_items:
                self.last_files = list(raw_items[:15])
                first = Path(raw_items[0])
                if first.is_dir():
                    self.last_folder = str(first)
                    self.last_focus_kind = "folder"
                else:
                    self.last_document = str(first)
                    self.last_focus_kind = "document"
            elif raw_path:
                self.last_files = [raw_path]
                self.last_document = raw_path
                self.last_focus_kind = "document"

        elif tool_name in {"read_document", "summarize_document", "create_text_file", "create_report", "compose_email_draft", "take_screenshot"}:
            if raw_path:
                self.last_document = raw_path
                if raw_path not in self.last_files:
                    self.last_files = [raw_path]
                self.last_focus_kind = "document"

        elif tool_name in {"create_folder", "organize_folder", "scaffold_project", "open_project_folder"}:
            if raw_path:
                self.last_folder = raw_path
                self.last_focus_kind = "folder"

        elif tool_name in {"open_project_vscode", "inspect_project", "run_project_tests"}:
            if str(args.get("project_name", "")).strip():
                self.last_project = str(args.get("project_name")).strip()
            if raw_path:
                self.last_folder = raw_path
                self.last_focus_kind = "folder"

        elif tool_name == "search_web":
            q = str(args.get("query", "")).strip()
            if q:
                self.last_search_query = q
            self.last_focus_kind = "webpage"

        elif tool_name in {"open_website", "open_search_result", "summarize_webpage"}:
            u = str(args.get("url", "")).strip()
            if u:
                self.last_url = u
            self.last_focus_kind = "webpage"

        elif tool_name in {"open_application", "switch_window"}:
            app = str(args.get("app_name") or args.get("title") or "").strip()
            if app:
                self.last_application = app
                self.last_focus_kind = "application"

        elif tool_name == "open_item" and raw_path:
            p = Path(raw_path)
            if p.is_dir():
                self.last_folder = raw_path
                self.last_focus_kind = "folder"
            else:
                self.last_document = raw_path
                self.last_focus_kind = "document"

        if msg:
            self.last_task_summary = f"{tool_name}: {msg.splitlines()[0][:140]}"

    def summarize_for_planner(self) -> str:
        """Render non-secret active working context for natural follow-up reasoning."""
        parts: List[str] = []
        if self.last_document:
            parts.append(f"last_document={self.last_document}")
        if self.last_folder:
            parts.append(f"last_folder={self.last_folder}")
        if self.last_files:
            parts.append(f"last_files_count={len(self.last_files)} ({self.last_files[0]})")
        if self.last_url:
            parts.append(f"last_url={self.last_url}")
        if self.last_search_query:
            parts.append(f"last_search_query={self.last_search_query}")
        if self.last_application:
            parts.append(f"last_application={self.last_application}")
        if self.last_project:
            parts.append(f"last_project={self.last_project}")
        return "; ".join(parts)
