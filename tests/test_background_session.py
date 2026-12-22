"""Tests for once-per-session PIN auth, background show/hide/lock commands, and pause/resume controls."""

from __future__ import annotations

from pathlib import Path

from core.auth import PinAuthManager
from core.intent_parser import IntentParser
from core.nexus_events import NexusEventBus
from core.permissions import PermissionLevel, PermissionManager
from core.security_monitor import SecurityMonitor
from core.task_planner import TaskPlanner
from ai.conversation import ConversationBuffer
from ai.gemini_client import GeminiClient
from automation.applications import ApplicationController
from automation.browser import BrowserController
from automation.developer_tools import DeveloperTools
from automation.files import FileManager
from automation.windows_control import WindowsController
from core.tool_manager import ToolManager
from memory.memory_manager import MemoryManager


def test_pin_authenticates_once_per_session_and_persists(tmp_path: Path) -> None:
    now = [100.0]
    auth = PinAuthManager(
        auth_file=tmp_path / "auth_pin.json",
        reauth_ttl_seconds=60,
        time_fn=lambda: now[0],
        persist_session=True,
    )
    ok, _ = auth.configure_pin("4242")
    assert ok is True

    prompts: list[str] = []
    auth.set_challenge_handler(lambda req: (prompts.append(req.reason), "4242")[1])

    # Explicitly lock to simulate app launch needing initial session authentication
    auth.lock_session()
    assert auth.is_session_unlocked() is False

    # First restricted/normal action unlocks the session (1 prompt)
    r1 = auth.require_authentication("Unlock session", force_fresh=False)
    assert r1.ok is True
    assert len(prompts) == 1

    # Even far beyond the old TTL (1 hour later), normal actions DO NOT re-prompt
    now[0] += 3600.0
    r2 = auth.require_authentication("Open Chrome", force_fresh=False)
    assert r2.ok is True
    assert r2.method == "active_session"
    assert len(prompts) == 1

    # Explicit protected action still requires fresh PIN verification
    r_prot = auth.require_authentication("Change PIN", force_fresh=True)
    assert r_prot.ok is True
    assert len(prompts) == 2

    # Explicit lock ends session; next unlock prompts again
    auth.lock_session()
    assert auth.is_session_unlocked() is False
    r3 = auth.require_authentication("Unlock after lock", force_fresh=False)
    assert r3.ok is True
    assert len(prompts) == 3


def test_permission_tiers_normal_vs_confirmation_vs_protected(tmp_path: Path) -> None:
    auth = PinAuthManager(auth_file=tmp_path / "auth_pin.json", persist_session=True)
    auth.configure_pin("1357")
    pin_prompts = [0]
    auth.set_challenge_handler(lambda _req: (pin_prompts.__setitem__(0, pin_prompts[0] + 1), "1357")[1])
    auth.lock_session()

    confirms = [0]
    perms = PermissionManager(
        confirmer=lambda _req: (confirms.__setitem__(0, confirms[0] + 1), True)[1],
        auth_manager=auth,
    )

    # First NORMAL command prompts PIN once, no confirmation popup
    ok1, _ = perms.authorize("open_application", PermissionLevel.NORMAL, "Open Chrome")
    assert ok1 is True
    assert pin_prompts[0] == 1
    assert confirms[0] == 0

    # Subsequent NORMAL commands prompt NEITHER PIN nor confirmation
    ok2, _ = perms.authorize("search_web", PermissionLevel.NORMAL, "Search Python")
    ok3, _ = perms.authorize("take_screenshot", PermissionLevel.NORMAL, "Screenshot")
    assert ok2 is True and ok3 is True
    assert pin_prompts[0] == 1
    assert confirms[0] == 0

    # Dangerous / destructive action requires fresh verification AND explicit confirmation
    ok4, _ = perms.authorize("organize_folder", PermissionLevel.CONFIRM_REQUIRED, "Organize Downloads")
    assert ok4 is True
    assert pin_prompts[0] == 2
    assert confirms[0] == 1

    # Protected security setting change always asks fresh PIN
    ok5, _ = perms.authorize("security_settings", PermissionLevel.PROTECTED, "Change security policy")
    assert ok5 is True
    assert pin_prompts[0] == 3


def test_voice_intents_visibility_lock_and_task_control(tmp_path: Path) -> None:
    parser = IntentParser()

    p_min = parser.parse("JARVIS, minimize yourself.")
    assert p_min.kind == "tool" and p_min.tool_name == "minimize_assistant"

    p_show = parser.parse("JARVIS, show yourself.")
    assert p_show.kind == "tool" and p_show.tool_name == "show_assistant"

    p_lock = parser.parse("JARVIS, lock yourself.")
    assert p_lock.kind == "tool" and p_lock.tool_name == "lock_session"

    p_stop = parser.parse("JARVIS, stop the current task.")
    assert p_stop.kind == "tool" and p_stop.tool_name == "task_control" and p_stop.args["action"] == "stop"

    p_pause = parser.parse("JARVIS, pause the current task.")
    assert p_pause.kind == "tool" and p_pause.tool_name == "task_control" and p_pause.args["action"] == "pause"

    p_resume = parser.parse("JARVIS, resume the current task.")
    assert p_resume.kind == "tool" and p_resume.tool_name == "task_control" and p_resume.args["action"] == "resume"

    # End-to-end TaskPlanner + ToolManager visibility & live pause/resume/cancel without touching _active_task_id
    bus = NexusEventBus()
    sec = SecurityMonitor(log_path=tmp_path / "sec.log")
    auth = PinAuthManager(auth_file=tmp_path / "pin.json", security_monitor=sec)
    auth.configure_pin("9999")

    visibility_log: list[bool] = []
    locked_flag = [False]
    mem = MemoryManager(db_path=tmp_path / "mem.db")
    fm = FileManager(approved_dirs_provider=lambda: [str(tmp_path)], security_monitor=sec)
    tools = ToolManager(
        permissions=PermissionManager(auth_manager=auth, security_monitor=sec),
        apps=ApplicationController(),
        files=fm,
        windows=WindowsController(),
        browser=BrowserController(security_monitor=sec),
        dev_tools=DeveloperTools(project_dirs_provider=lambda: [str(tmp_path)], app_controller=ApplicationController(), file_manager=fm),
        memory=mem,
        security_monitor=sec,
        event_bus=bus,
        on_visibility_change=lambda v: visibility_log.append(v),
        on_lock_session=lambda: (locked_flag.__setitem__(0, True), auth.lock_session())[0],
    )
    planner = TaskPlanner(
        intent_parser=parser,
        tool_manager=tools,
        gemini_client=GeminiClient(api_key_provider=lambda: None),
        memory_manager=mem,
        conversation=ConversationBuffer(),
        security_monitor=sec,
        event_bus=bus,
    )

    res_min = planner.handle_instruction("Jarvis, minimize yourself")
    res_show = planner.handle_instruction("Jarvis, show yourself")
    assert res_min.ok is True and res_show.ok is True
    assert visibility_log == [False, True]
    assert auth.is_session_unlocked() is True  # Minimizing must NOT end the authenticated session!

    # Start a real tracked background task, then pause -> resume -> stop via voice instructions
    tid, cancel_ev = bus.start_task("Organize Downloads", "Organize my Downloads folder")
    r_pause = planner.handle_instruction("Jarvis, pause the current task")
    assert r_pause.ok is True
    assert bus.get_latest().status == "PAUSED"
    assert bus.get_latest().paused is True

    r_resume = planner.handle_instruction("Jarvis, resume the current task")
    assert r_resume.ok is True
    assert bus.get_latest().status == "RUNNING"
    assert bus.get_latest().paused is False

    r_stop = planner.handle_instruction("Jarvis, stop the current task")
    assert r_stop.ok is True
    assert cancel_ev.is_set() is True

    r_lock = planner.handle_instruction("Jarvis, lock yourself")
    assert r_lock.ok is True
    assert locked_flag[0] is True
    assert auth.is_session_unlocked() is False


def test_local_commands_skip_gemini_and_ai_path_has_no_nameerror(tmp_path: Path) -> None:
    parser = IntentParser()

    expected = [
        ("Open Notepad.", "open_application"),
        ("Open Calculator.", "open_application"),
        ("Take a screenshot.", "take_screenshot"),
        ("What time is it?", "current_datetime"),
        ("Minimize yourself.", "minimize_assistant"),
        ("Show yourself.", "show_assistant"),
        ("Stop current task.", "task_control"),
    ]
    for phrase, tool in expected:
        parsed = parser.parse(phrase)
        assert parsed.kind == "tool", f"Expected deterministic tool for: {phrase}"
        assert parsed.tool_name == tool

    # Ensure general AI query with event_bus runs cleanly without NameError on tool_name
    ai_calls = [0]

    def fake_transport(url, headers, payload, timeout):
        ai_calls[0] += 1
        return 200, '{"candidates": [{"content": {"parts": [{"text": "AI reply OK."}]}}]}'

    bus = NexusEventBus()
    sec = SecurityMonitor(log_path=tmp_path / "sec2.log")
    auth = PinAuthManager(auth_file=tmp_path / "pin2.json", security_monitor=sec)
    mem = MemoryManager(db_path=tmp_path / "mem2.db")
    fm = FileManager(approved_dirs_provider=lambda: [str(tmp_path)], security_monitor=sec)
    tools = ToolManager(
        permissions=PermissionManager(auth_manager=auth, security_monitor=sec),
        apps=ApplicationController(),
        files=fm,
        windows=WindowsController(),
        browser=BrowserController(security_monitor=sec),
        dev_tools=DeveloperTools(project_dirs_provider=lambda: [str(tmp_path)], app_controller=ApplicationController(), file_manager=fm),
        memory=mem,
        security_monitor=sec,
        event_bus=bus,
    )
    planner = TaskPlanner(
        intent_parser=parser,
        tool_manager=tools,
        gemini_client=GeminiClient(api_key_provider=lambda: "KEY", transport=fake_transport, sleep_fn=lambda _s: None),
        memory_manager=mem,
        conversation=ConversationBuffer(),
        security_monitor=sec,
        event_bus=bus,
    )

    # Local command never touches Gemini transport
    time_out = planner.handle_instruction("What time is it?")
    assert time_out.ok is True
    assert ai_calls[0] == 0

    # General AI question works cleanly with active event_bus (no NameError!)
    ai_out = planner.handle_instruction("Explain gravity briefly.")
    assert ai_out.ok is True
    assert "AI reply OK" in ai_out.reply
    assert ai_calls[0] >= 1

