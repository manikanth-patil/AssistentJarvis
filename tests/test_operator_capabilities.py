"""Comprehensive unit tests for JARVIS operator capabilities across audio, UIA, docs, web, dev, calendar & routines."""

from __future__ import annotations

import json
import math
from pathlib import Path
import zipfile

import numpy as np

from ai.conversation import ConversationBuffer
from ai.gemini_client import GeminiClient
from automation.applications import ApplicationController
from automation.browser import BrowserController
from automation.calendar_ics import LocalCalendarManager
from automation.developer_tools import DeveloperTools
from automation.files import FileManager
from automation.ui_automation import WindowsUiAutomator, is_consequential_control
from automation.windows_control import WindowsController
from core.auth import PinAuthManager
from core.automation_engine import AutomationEngine
from core.intent_parser import IntentParser
from core.permissions import PermissionLevel, PermissionManager
from core.proactive import ProactiveMonitor
from core.security_monitor import SecurityMonitor
from core.task_planner import TaskPlanner
from core.tool_manager import ToolManager
from memory.memory_manager import MemoryManager
from voice.speech_recognition import SpeechRecognizer
from voice.system_audio import SystemAudioListener


def _sine_pcm(seconds: float = 1.0, freq: float = 440.0) -> bytes:
    n = int(16000 * seconds)
    t = np.arange(n, dtype=np.float32) / 16000.0
    return (0.25 * np.sin(2.0 * math.pi * freq * t) * 32767.0).astype(np.int16).tobytes()


def test_punctuation_and_five_minute_system_audio_buffer() -> None:
    assert SpeechRecognizer.normalize_punctuation("open notepad") == "Open notepad."
    assert SpeechRecognizer.normalize_punctuation("what is the time") == "What is the time?"

    listener = SystemAudioListener(
        max_buffer_seconds=300.0,
        stream_runner=lambda ev, _cb: (ev.wait(0.05), "mock")[1],
        music_identifier=lambda _pcm: "Daft Punk - Derezzed",
    )
    listener.enable(duration_seconds=300.0)
    listener.ingest_pcm_chunk(_sine_pcm(1.0, 440.0))
    analysis = listener.analyze_recent(last_seconds=300.0)
    assert "Daft Punk - Derezzed" in analysis.message
    listener.disable()


def test_conversational_browser_search_and_second_result(tmp_path: Path) -> None:
    opened_urls: list[str] = []
    ddg_html = (
        '<a class="result__a" href="https://example.org/one">Result One</a>'
        '<a class="result__a" href="https://example.org/two">Neural Networks Intro</a>'
    )
    browser = BrowserController(
        opener=lambda u: (opened_urls.append(u), True)[1],
        ip_resolver=lambda _h: ["93.184.216.34"],
        search_fetcher=lambda _q: ddg_html,
    )
    res_search = browser.search_google("neural networks")
    assert res_search.ok is True
    assert len(browser.last_results) == 2

    res_two = browser.open_search_result(2)
    assert res_two.ok is True
    assert browser.last_url == "https://example.org/two"
    assert opened_urls[-1] == "https://example.org/two"


def test_ui_automation_guards_and_consequential_escalation(tmp_path: Path) -> None:
    calls: list[tuple[str, dict]] = []

    def fake_ps(script: str, env: dict):
        calls.append((script, env))
        if "TryCreateFromUserProfileLanguages" in script:
            return 0, "Submit Order\nError: Missing field", ""
        if "FocusedElement" in script and "FindAll" in script and "CLICKED:" not in script and "TYPED:" not in script:
            return 0, "Button: Save\nEdit: Subject", ""
        if "CLICKED:" in script:
            return 0, f"CLICKED:{env.get('JARVIS_CTRL_NAME', '')}", ""
        return 0, f"TYPED:{env.get('JARVIS_CTRL_NAME', '')}", ""

    ui = WindowsUiAutomator(ps_runner=fake_ps)
    ctrl_res = ui.list_active_controls()
    assert ctrl_res.ok is True and "Button: Save" in ctrl_res.message

    blocked_pw = ui.click_control("Password Field")
    assert blocked_pw.ok is False

    blocked_sec_type = ui.type_into_control("AIzaSySecretKey1234567890123", "Notes")
    assert blocked_sec_type.ok is False

    assert is_consequential_control("Submit Payment") is True
    assert is_consequential_control("Cancel") is False

    # Verify ToolManager escalates clicking "Submit" to confirmation dialog
    sec = SecurityMonitor(log_path=tmp_path / "sec.log")
    auth = PinAuthManager(auth_file=tmp_path / "pin.json", security_monitor=sec)
    auth.configure_pin("1234")
    confirms: list[str] = []
    tools = ToolManager(
        permissions=PermissionManager(
            confirmer=lambda req: (confirms.append(req.action_name), False)[1],
            auth_manager=auth,
            security_monitor=sec,
        ),
        apps=ApplicationController(),
        files=FileManager(approved_dirs_provider=lambda: [str(tmp_path)], security_monitor=sec),
        windows=WindowsController(),
        browser=BrowserController(security_monitor=sec),
        dev_tools=DeveloperTools(project_dirs_provider=lambda: [str(tmp_path)]),
        memory=MemoryManager(db_path=tmp_path / "mem.db"),
        security_monitor=sec,
        ui_automator=ui,
    )
    denied = tools.execute("click_ui_control", {"control_name": "Submit Form"})
    assert denied.ok is False
    assert "click_ui_control" in confirms


def test_office_documents_diff_report_and_scaffold(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    fm = FileManager(approved_dirs_provider=lambda: [str(root)])

    # Create and read real .xlsx report (works via openpyxl or stdlib minimal XLSX)
    rep = fm.create_report(str(root / "metrics.xlsx"), "Test Metrics", "Name,Score\nAlpha,95")
    assert rep.ok is True
    read_xlsx = fm.read_document(str(root / "metrics.xlsx"))
    assert read_xlsx.ok is True
    assert "Test Metrics" in read_xlsx.content and "Alpha" in read_xlsx.content

    # Create valid minimal .docx and .pptx archives and extract text cleanly
    docx_p = root / "notes.docx"
    with zipfile.ZipFile(docx_p, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Hello DOCX World</w:t></w:r></w:p></w:body></w:document>",
        )
    assert "Hello DOCX World" in fm.read_document(str(docx_p)).content

    pptx_p = root / "deck.pptx"
    with zipfile.ZipFile(pptx_p, "w") as zf:
        zf.writestr(
            "ppt/slides/slide1.xml",
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            "<a:t>Architecture Overview</a:t></p:sld>",
        )
    assert "Architecture Overview" in fm.read_document(str(pptx_p)).content

    # Compare two text documents
    f1 = root / "v1.txt"
    f2 = root / "v2.txt"
    f1.write_text("line one\nline two\n", encoding="utf-8")
    f2.write_text("line one\nline two updated\n", encoding="utf-8")
    diff = fm.compare_documents(str(f1), str(f2))
    assert diff.ok is True and "+line two updated" in diff.message

    # Scaffold project
    sc = fm.scaffold_project("demo_proj", language="python", parent=str(root))
    assert sc.ok is True
    assert (root / "demo_proj" / "src" / "main.py").exists()
    assert (root / "demo_proj" / "tests").is_dir()


def test_memory_forget_custom_commands_calendar_routines_and_proactive(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    mem = MemoryManager(db_path=tmp_path / "mem.db")
    mem.remember("main project", "Jarvis Desktop")
    ok_f, msg_f = mem.forget_memory("main project")
    assert ok_f is True and "Removed" in msg_f
    assert mem.recall("main project") == []

    mem.add_todo("Finish physics report", priority=1, due_date="2026-12-23")
    pro = ProactiveMonitor(memory=mem, enabled=True)
    alerts = pro.evaluate_once()
    assert any("Finish physics report" in a for a in alerts)

    # Custom command expansion in TaskPlanner
    parser = IntentParser()
    sec = SecurityMonitor(log_path=tmp_path / "sec.log")
    auth = PinAuthManager(auth_file=tmp_path / "pin.json", security_monitor=sec)
    auth.configure_pin("4321")
    fm = FileManager(approved_dirs_provider=lambda: [str(root)], security_monitor=sec)
    cal = LocalCalendarManager(file_manager=fm)
    dev = DeveloperTools(project_dirs_provider=lambda: [str(root)], file_manager=fm)
    auto = AutomationEngine(
        windows=WindowsController(),
        apps=ApplicationController(),
        dev_tools=dev,
        security_monitor=sec,
        routines_file=tmp_path / "routines.json",
    )
    ok_cr, _ = auto.save_custom_routine("quick check", ["what time is it", "show my to-do list"])
    assert ok_cr is True

    tools = ToolManager(
        permissions=PermissionManager(confirmer=lambda _r: True, auth_manager=auth, security_monitor=sec),
        apps=ApplicationController(),
        files=fm,
        windows=WindowsController(),
        browser=BrowserController(security_monitor=sec),
        dev_tools=dev,
        memory=mem,
        security_monitor=sec,
        automation_engine=auto,
        calendar_manager=cal,
    )
    planner = TaskPlanner(
        intent_parser=parser,
        tool_manager=tools,
        gemini_client=GeminiClient(api_key_provider=lambda: None),
        memory_manager=mem,
        conversation=ConversationBuffer(),
        security_monitor=sec,
    )

    planner.handle_instruction("When I say morning tasks, show my to-do list")
    custom_out = planner.handle_instruction("morning tasks")
    assert custom_out.ok is True and "Finish physics report" in custom_out.reply

    routine_out = planner.handle_instruction("run quick check")
    assert routine_out.ok is True and "Completed routine 'quick check'" in routine_out.reply

    ok_cal, cal_msg = cal.add_event("ML Review Meeting", "tomorrow 10:00 AM", 45)
    assert ok_cal is True and "ML Review Meeting" in cal_msg
    ok_lst, lst_msg, evs = cal.list_events()
    assert ok_lst is True and len(evs) == 1 and "ML Review Meeting" in lst_msg

    # Dev project inspect
    (root / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    insp = planner.handle_instruction("inspect my current project")
    assert insp.ok is True and ".py: 1" in insp.reply

    # Organize folder preview-first check
    (root / "loose.txt").write_text("hello", encoding="utf-8")
    previews: list[str] = []
    tools_preview = ToolManager(
        permissions=PermissionManager(
            confirmer=lambda req: (previews.append(req.args_preview), True)[1],
            auth_manager=auth,
            security_monitor=sec,
        ),
        apps=ApplicationController(),
        files=fm,
        windows=WindowsController(),
        browser=BrowserController(security_monitor=sec),
        dev_tools=dev,
        memory=mem,
        security_monitor=sec,
    )
    org_res = tools_preview.execute("organize_folder", {"path": str(root)})
    assert org_res.ok is True
    assert previews and "loose.txt -> Documents/loose.txt" in previews[0]
