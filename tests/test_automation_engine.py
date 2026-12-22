"""Tests for AutomationEngine routines, timers, PNG encoder, IntentParser rules, and tool tiers."""

import time

from automation.applications import ApplicationController
from automation.browser import BrowserController
from automation.developer_tools import DeveloperTools
from automation.files import FileManager
from automation.windows_control import WindowsController
from core.auth import PinAuthManager
from core.automation_engine import AutomationEngine
from core.intent_parser import IntentParser
from core.permissions import PermissionManager
from core.prompt_guard import validate_tool_arguments
from core.security_monitor import SecurityMonitor
from core.tool_manager import ToolManager
from memory.memory_manager import MemoryManager


def test_new_automation_intent_parsing():
    parser = IntentParser()

    brief = parser.parse("Jarvis, run morning brief")
    assert brief.kind == "tool" and brief.tool_name == "run_routine"
    assert brief.args["routine_name"] == "morning_brief"

    timer = parser.parse("Remind me in 2 minutes to check build")
    assert timer.kind == "tool" and timer.tool_name == "set_reminder"
    assert timer.args["seconds"] == 120
    assert "check build" in timer.args["message"]

    media = parser.parse("Jarvis, pause music")
    assert media.kind == "tool" and media.tool_name == "media_control"
    assert media.args["action"] == "play_pause"

    shot = parser.parse("take a screenshot")
    assert shot.kind == "tool" and shot.tool_name == "take_screenshot"

    win = parser.parse("minimize Chrome")
    assert win.kind == "tool" and win.tool_name == "window_control"
    assert win.args == {"action": "minimize", "title": "Chrome"}

    org = parser.parse("organize downloads")
    assert org.kind == "tool" and org.tool_name == "organize_folder"
    assert org.args["path"] == "downloads"


def test_png_encoder_and_routine_execution(tmp_path):
    png = WindowsController._encode_png_rgb(2, 2, b"\xff\x00\x00" * 4)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert b"IHDR" in png and b"IDAT" in png and b"IEND" in png

    win = WindowsController()
    apps = ApplicationController()
    files = FileManager(approved_dirs_provider=lambda: [str(tmp_path)])
    dev = DeveloperTools(project_dirs_provider=lambda: [str(tmp_path)], app_controller=apps, file_manager=files)
    monitor = SecurityMonitor(log_path=tmp_path / "sec.log")
    fired = []
    engine = AutomationEngine(win, apps, dev, security_monitor=monitor, on_reminder_fire=fired.append)

    brief = engine.run_routine("morning_brief")
    assert brief.ok is True and ("Battery" in brief.message or "Storage" in brief.message)

    health = engine.run_routine("system_health")
    assert health.ok is True and "System Health Check" in health.message

    bad = engine.run_routine("hack_nasa")
    assert bad.ok is False

    # Short reminder fires asynchronously and cancel_all_reminders clears cleanly
    rem = engine.schedule_reminder(1, "Stretch break")
    assert rem.ok is True
    deadline = time.monotonic() + 2.5
    while not fired and time.monotonic() < deadline:
        time.sleep(0.05)
    assert fired == ["Stretch break"]

    rem2 = engine.schedule_reminder(60, "Later task")
    assert rem2.ok is True
    assert engine.cancel_all_reminders() == 1


def test_new_tool_schemas_and_auth_enforcement(tmp_path):
    for name, args, expected in (
        ("media_control", {"action": "next"}, True),
        ("window_control", {"title": "Code", "action": "maximize"}, True),
        ("take_screenshot", {}, True),
        ("read_clipboard", {}, True),
        ("set_reminder", {"seconds": 10, "message": "Ping"}, True),
        ("run_routine", {"routine_name": "morning_brief"}, True),
        ("media_control", {"action": "next", "shell": "bad"}, False),
    ):
        ok, _, _ = validate_tool_arguments(name, args)
        assert ok is expected

    monitor = SecurityMonitor(log_path=tmp_path / "sec.log")
    auth = PinAuthManager(auth_file=tmp_path / "auth.json", security_monitor=monitor)
    auth.configure_pin("1234")
    auth.lock_session()

    perms = PermissionManager(confirmer=lambda _r: True, auth_manager=auth, security_monitor=monitor, require_auth_for_restricted=True)
    files = FileManager(approved_dirs_provider=lambda: [str(tmp_path)], security_monitor=monitor)
    apps = ApplicationController()
    win = WindowsController()
    dev = DeveloperTools(project_dirs_provider=lambda: [str(tmp_path)], app_controller=apps, file_manager=files)
    mem = MemoryManager(db_path=tmp_path / "mem.db")
    tools = ToolManager(perms, apps, files, win, BrowserController(), dev, mem, security_monitor=monitor)

    # SAFE routine succeeds while locked
    res_safe = tools.execute("run_routine", {"routine_name": "morning_brief"})
    assert res_safe.ok is True

    # RESTRICTED tools (screenshot, focus_mode) are denied while PIN session is locked without challenge handler
    res_shot = tools.execute("take_screenshot", {})
    assert res_shot.ok is False
    res_focus = tools.execute("run_routine", {"routine_name": "focus_mode"})
    assert res_focus.ok is False
