"""Unit tests for JARVIS ContextManager, multi-turn follow-ups, latest PDF, duplicates, calendar slots & drafts."""

from __future__ import annotations

import os
from pathlib import Path
import time

from ai.conversation import ConversationBuffer
from ai.gemini_client import GeminiClient
from automation.applications import ApplicationController
from automation.browser import BrowserController
from automation.calendar_ics import LocalCalendarManager
from automation.developer_tools import DeveloperTools
from automation.files import FileManager
from automation.windows_control import WindowsController
from core.auth import PinAuthManager
from core.context_manager import ContextManager
from core.intent_parser import IntentParser
from core.nexus_events import NexusEventBus
from core.permissions import PermissionManager
from core.prompt_guard import validate_tool_arguments
from core.security_monitor import SecurityMonitor
from core.task_planner import TaskPlanner
from core.tool_manager import ToolManager
from memory.memory_manager import MemoryManager


def _build_planner(tmp_path: Path, gemini: GeminiClient | None = None) -> tuple[TaskPlanner, FileManager, MemoryManager, LocalCalendarManager]:
    root = tmp_path / "workspace"
    root.mkdir(exist_ok=True)
    sec = SecurityMonitor(log_path=tmp_path / "sec.log")
    auth = PinAuthManager(auth_file=tmp_path / "pin.json", security_monitor=sec)
    auth.configure_pin("1234")
    mem = MemoryManager(db_path=tmp_path / "jarvis.db")
    fm = FileManager(approved_dirs_provider=lambda: [str(root)], security_monitor=sec)
    cal = LocalCalendarManager(file_manager=fm)
    dev = DeveloperTools(project_dirs_provider=lambda: [str(root)], file_manager=fm, security_monitor=sec)
    gem = gemini or GeminiClient(api_key_provider=lambda: None)
    tools = ToolManager(
        permissions=PermissionManager(confirmer=lambda _req: True, auth_manager=auth, security_monitor=sec),
        apps=ApplicationController(),
        files=fm,
        windows=WindowsController(),
        browser=BrowserController(gemini_client=gem, security_monitor=sec),
        dev_tools=dev,
        memory=mem,
        security_monitor=sec,
        event_bus=NexusEventBus(),
        gemini_client=gem,
        calendar_manager=cal,
    )
    planner = TaskPlanner(
        intent_parser=IntentParser(),
        tool_manager=tools,
        gemini_client=gem,
        memory_manager=mem,
        conversation=ConversationBuffer(),
        security_monitor=sec,
        event_bus=NexusEventBus(),
        context_manager=ContextManager(),
    )
    return planner, fm, mem, cal


def test_context_find_resume_create_folder_and_move_followup(tmp_path: Path) -> None:
    planner, fm, _mem, _cal = _build_planner(tmp_path)
    root = fm._get_approved_roots()[0]
    resume_file = root / "Manikanth_Resume_2026.pdf"
    resume_file.write_bytes(b"%PDF-1.4\n%resume")

    # 1. Find resume -> strips "my" cleanly and records ContextManager.last_files/last_document
    res_find = planner.handle_instruction("Find my resume.")
    assert res_find.ok is True
    assert "Manikanth_Resume_2026.pdf" in res_find.reply
    assert planner.context.last_document == str(resume_file)

    # 2. Create folder -> records ContextManager.last_folder
    res_mkdir = planner.handle_instruction("Create a folder called AI Projects.")
    assert res_mkdir.ok is True
    target_dir = root / "AI Projects"
    assert target_dir.is_dir()
    assert planner.context.last_folder == str(target_dir)

    # 3. Follow-up: "Move these files into that folder."
    res_move = planner.handle_instruction("Move these files into that folder.")
    assert res_move.ok is True
    assert (target_dir / "Manikanth_Resume_2026.pdf").exists()
    assert not resume_file.exists()


def test_latest_pdf_duplicates_and_document_vs_webpage_summarize_context(tmp_path: Path) -> None:
    planner, fm, _mem, _cal = _build_planner(
        tmp_path,
        gemini=GeminiClient(
            api_key_provider=lambda: "KEY",
            transport=lambda _u, _h, _p, _t: (200, '{"candidates": [{"content": {"parts": [{"text": "Concise document summary."}]}}]}'),
        ),
    )
    root = fm._get_approved_roots()[0]
    old_pdf = root / "old_notes.pdf"
    new_pdf = root / "latest_report.pdf"
    old_pdf.write_bytes(b"%PDF-1.4 old")
    new_pdf.write_bytes(b"%PDF-1.4 latest")
    now = time.time()
    os.utime(old_pdf, (now - 100, now - 100))
    os.utime(new_pdf, (now, now))

    res_latest = fm.find_latest_file(".pdf", open_now=False)
    assert res_latest.ok is True
    assert res_latest.path == str(new_pdf)

    # Read a text doc so context marks last_focus_kind == "document", then "summarize it" summarizes that doc
    notes = root / "project_overview.txt"
    notes.write_text("JARVIS executes approved desktop tools safely.", encoding="utf-8")
    read_r = planner.handle_instruction(f"read document {notes}")
    assert read_r.ok is True
    assert planner.context.last_focus_kind == "document"

    sum_r = planner.handle_instruction("Summarize it")
    assert sum_r.ok is True
    assert "Concise document summary" in sum_r.reply

    # Duplicate finder detects identical SHA-256 files cleanly
    dup1 = root / "copy_a.txt"
    dup2 = root / "copy_b.txt"
    dup1.write_text("identical content payload", encoding="utf-8")
    dup2.write_text("identical content payload", encoding="utf-8")
    dup_r = planner.handle_instruction("find duplicate files")
    assert dup_r.ok is True
    assert "copy_a.txt" in dup_r.reply and "copy_b.txt" in dup_r.reply


def test_screen_error_intent_calendar_slots_email_draft_and_memory_correction(tmp_path: Path) -> None:
    parser = IntentParser()
    assert parser.parse("JARVIS, what is this error?").tool_name == "inspect_screen"
    assert parser.parse("JARVIS, open my project folder.").tool_name == "open_project_folder"
    assert parser.parse("JARVIS, open the latest PDF.").tool_name == "open_latest_file"

    planner, fm, mem, cal = _build_planner(tmp_path)
    root = fm._get_approved_roots()[0]

    # Memory update/correction
    planner.handle_instruction("Remember that my preferred browser is Chrome.")
    planner.handle_instruction("Actually my preferred browser is Edge.")
    entries = mem.recall("preferred browser")
    assert entries and entries[0].value == "Edge"

    # Calendar conflict-free available slots
    cal.add_event("Morning Sync", "today 10:00", duration_minutes=60)
    avail = planner.handle_instruction("When am I free today?")
    assert avail.ok is True
    assert "9:00 AM - 10:00 AM" in avail.reply and "11:00 AM - 6:00 PM" in avail.reply

    # Safe local email draft creation (never auto-sends)
    draft_res = planner.handle_instruction("Prepare an email draft to recruiter@example.com about ML Internship Application.")
    assert draft_res.ok is True
    drafts = list((root / "Email Drafts").glob("draft_*.md"))
    assert len(drafts) == 1
    assert "ML Internship Application" in drafts[0].read_text(encoding="utf-8")

    # PromptGuard validates new tool schemas
    ok_s, _, err_s = validate_tool_arguments("compose_email_draft", {"to": "a@b.com", "subject": "Update", "open_client": False})
    assert ok_s is True, err_s
