"""Tests for PermissionManager gates, ToolManager allowlist, real FileManager ops, and TaskPlanner."""

import json

from ai.conversation import ConversationBuffer
from ai.gemini_client import GeminiClient
from automation.applications import ApplicationController
from automation.browser import BrowserController
from automation.developer_tools import DeveloperTools
from automation.files import FileManager
from automation.windows_control import WindowsController
from core.intent_parser import IntentParser
from core.permissions import PermissionLevel, PermissionManager
from core.task_planner import TaskPlanner
from core.tool_manager import ToolManager
from memory.memory_manager import MemoryManager


def _build_stack(tmp_path, confirmer=None, gemini_transport=None):
    perms = PermissionManager(confirmer=confirmer)
    mem = MemoryManager(db_path=tmp_path / "mem.db")
    files = FileManager(approved_dirs_provider=lambda: [str(tmp_path)])
    apps = ApplicationController()
    win = WindowsController()
    gemini = GeminiClient(
        api_key_provider=lambda: "TEST_KEY",
        transport=gemini_transport or (lambda _u, _h, _p, _t: (200, json.dumps({"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}))),
    )
    browser = BrowserController(gemini_client=gemini, opener=lambda _u: True)
    dev = DeveloperTools(project_dirs_provider=lambda: [str(tmp_path)], app_controller=apps, file_manager=files, gemini_client=gemini)
    tools = ToolManager(perms, apps, files, win, browser, dev, mem)
    planner = TaskPlanner(IntentParser(), tools, gemini, mem, ConversationBuffer())
    return perms, tools, planner, files


def test_permission_confirmation_gate(tmp_path):
    asked = []

    def deny_confirmer(req):
        asked.append(req.action_name)
        return False

    perms, tools, _planner, _files = _build_stack(tmp_path, confirmer=deny_confirmer)

    # Closing an app or organizing a folder requires confirmation.
    res = tools.execute("close_application", {"app_name": "notepad"})
    assert res.ok is False
    assert "Cancelled" in res.message
    assert "close_application" in asked

    # Unknown / disallowed tool names are blocked.
    blocked = tools.execute("rm_rf_everything", {})
    assert blocked.ok is False
    assert "allowlist" in blocked.message.lower()

    # Overwriting an existing file requires confirmation.
    target = tmp_path / "notes.txt"
    target.write_text("original", encoding="utf-8")
    overwrite_res = tools.execute(
        "create_text_file",
        {"path": str(target), "content": "replaced", "allow_overwrite": True},
    )
    assert overwrite_res.ok is False
    assert target.read_text(encoding="utf-8") == "original"

    # Non-allowlisted dev command is rejected.
    bad_dev = tools.execute("run_dev_command", {"command_key": "format_c_drive"})
    assert bad_dev.ok is False


def test_real_file_operations_and_planner_execution(tmp_path):
    perms, tools, planner, _files = _build_stack(tmp_path, confirmer=lambda _r: True)
    assert perms.classify_instruction("delete old logs") == PermissionLevel.CONFIRM_REQUIRED

    folder_target = tmp_path / "AI Projects"
    res = tools.execute("create_folder", {"path": str(folder_target)})
    assert res.ok is True
    assert folder_target.is_dir()

    file_target = folder_target / "readme.txt"
    write_res = tools.execute("create_text_file", {"path": str(file_target), "content": "Jarvis integration check"})
    assert write_res.ok is True
    assert file_target.read_text(encoding="utf-8") == "Jarvis integration check"

    read_res = tools.execute("read_document", {"path": str(file_target)})
    assert read_res.ok is True
    assert "Jarvis integration check" in read_res.data["content"]

    rename_res = tools.execute("rename_item", {"source": str(file_target), "new_name": "renamed.txt"})
    assert rename_res.ok is True
    renamed = folder_target / "renamed.txt"
    assert renamed.exists()

    # Planner multi-step execution from Gemini JSON plan
    planned_folder = tmp_path / "PlannedDir"
    plan_json = json.dumps(
        {
            "mode": "tools",
            "steps": [
                {"tool": "create_folder", "args": {"path": str(planned_folder)}},
                {"tool": "remember_fact", "args": {"key": "workspace", "value": str(planned_folder)}},
            ],
            "final_reply": "Created PlannedDir and saved your preference.",
        }
    )

    def plan_transport(_u, _h, _p, _t):
        return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": plan_json}]}}]})

    _, _, ai_planner, _ = _build_stack(tmp_path, confirmer=lambda _r: True, gemini_transport=plan_transport)
    outcome = ai_planner.handle_instruction("Set up a workspace folder and remember it")
    assert outcome.ok is True
    assert outcome.used_ai is True
    assert planned_folder.is_dir()
