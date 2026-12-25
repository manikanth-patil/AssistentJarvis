"""Unit tests for Stage 1-3 upgrades: system diagnostics, clipboard, smart files, study, docs, reminders & OAuth email."""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
import time

from ai.gemini_client import GeminiClient
from automation.applications import ApplicationController
from automation.developer_tools import DeveloperTools
from automation.email_assistant import EmailAssistant
from automation.files import FileManager
from automation.study_assistant import StudyAssistant
from automation.windows_control import WindowsController
from core.automation_engine import AutomationEngine
from core.intent_parser import IntentParser
from core.permissions import PermissionLevel, PermissionManager
from core.security_monitor import SecurityMonitor
from core.system_monitor import SystemMonitorService
from memory.memory_manager import MemoryManager


def test_system_performance_diagnosis_and_intents() -> None:
    mon = SystemMonitorService()
    gen = mon.diagnose_performance("general")
    slow = mon.diagnose_performance("slow")
    mem = mon.diagnose_performance("memory")
    assert "System Performance:" in gen
    assert "Performance Diagnosis:" in slow
    assert "Top memory-consuming processes:" in mem

    p = IntentParser()
    assert p.parse("JARVIS, how is my system performing?").tool_name == "system_performance"
    assert p.parse("Why is my laptop slow?").args["focus"] == "slow"
    assert p.parse("Which applications are consuming the most memory?").args["focus"] == "memory"


def test_smart_file_intelligence_filters_backup_unsafe_and_docs_generation(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    fm = FileManager(approved_dirs_provider=lambda: [str(root)])

    recent_java = root / "MainApp.java"
    old_java = root / "LegacyApp.java"
    recent_java.write_text("class MainApp {}", encoding="utf-8")
    old_java.write_text("class LegacyApp {}", encoding="utf-8")
    old_ts = time.time() - (20 * 86400)
    os.utime(old_java, (old_ts, old_ts))

    week_java = fm.find_files_filtered(extension=".java", modified_within_days=7)
    assert week_java.ok is True
    assert str(recent_java) in (week_java.items or [])
    assert str(old_java) not in (week_java.items or [])

    ml_doc = root / "notes_ml.txt"
    ml_doc.write_text("Supervised machine learning gradient descent overview.", encoding="utf-8")
    topic_hits = fm.find_files_filtered(query="machine learning")
    assert str(ml_doc) in (topic_hits.items or [])

    preview = fm.preview_organize_folder(str(root))
    assert preview.ok is True and "Proposed organization plan" in preview.message
    assert recent_java.exists()  # Dry run did NOT move files

    backup = fm.create_verified_backup(str(ml_doc))
    assert backup.ok is True and Path(backup.path).exists()

    risky = root / "invoice.pdf.exe"
    risky.write_bytes(b"MZ")
    unsafe = fm.scan_unsafe_file_types(str(root))
    assert unsafe.ok is True and "DOUBLE-EXTENSION RISK" in unsafe.message
    assert risky.exists()  # Read-only check never auto-deletes

    # Multi-format verified document generation (.docx, .pptx, .pdf)
    docx_res = fm.create_report(str(root / "brief.docx"), "Quarterly Brief", "Revenue grew cleanly.")
    assert docx_res.ok is True and "Quarterly Brief" in fm.read_document(docx_res.path).content

    pptx_res = fm.create_report(str(root / "nn.pptx"), "Neural Networks", "Perceptrons\nBackpropagation")
    assert pptx_res.ok is True and "Neural Networks" in fm.read_document(pptx_res.path).content

    pdf_res = fm.create_report(str(root / "summary.pdf"), "Exam Summary", "Core formulas verified.")
    assert pdf_res.ok is True and Path(pdf_res.path).read_bytes().startswith(b"%PDF-")


def test_study_assistant_grounded_materials_and_completion(tmp_path: Path) -> None:
    root = tmp_path / "study"
    root.mkdir()
    fm = FileManager(approved_dirs_provider=lambda: [str(root)])
    mem = MemoryManager(db_path=tmp_path / "mem.db")
    java_src = root / "BinarySearch.java"
    java_src.write_text("public class BinarySearch { int mid = (l + r) / 2; }", encoding="utf-8")

    prompts_seen: list[str] = []
    gemini = GeminiClient(
        api_key_provider=lambda: "KEY",
        transport=lambda _u, _h, payload, _t: (
            prompts_seen.append(str(payload)),
            (200, json.dumps({"candidates": [{"content": {"parts": [{"text": "Q1: What is mid = (l + r) / 2?"}]}}]})),
        )[1],
    )
    study = StudyAssistant(file_manager=fm, memory_manager=mem, gemini_client=gemini)
    res_viva = study.run_study_task("viva_questions", path_or_topic=str(java_src), count=5)
    assert res_viva.ok is True
    assert "BinarySearch" in prompts_seen[0]

    plan_r = study.run_study_task("study_plan", path_or_topic="Algorithms")
    assert plan_r.ok is True
    done_r = study.run_study_task("complete_task", path_or_topic="Algorithms")
    assert done_r.ok is True


def test_persistent_reminders_quiet_hours_and_workspace_profiles(tmp_path: Path) -> None:
    rem_file = tmp_path / "reminders.json"
    fired: list[str] = []
    sec = SecurityMonitor(log_path=tmp_path / "sec.log")
    eng = AutomationEngine(
        windows=WindowsController(),
        apps=ApplicationController(),
        dev_tools=DeveloperTools(project_dirs_provider=lambda: [str(tmp_path)]),
        security_monitor=sec,
        on_reminder_fire=fired.append,
        routines_file=tmp_path / "routines.json",
        reminders_file=rem_file,
    )
    res = eng.schedule_reminder(120, "Submit OS lab report", category="deadline")
    assert res.ok is True and rem_file.exists()
    assert eng.run_routine("meeting_mode").ok is True
    assert eng.run_routine("presentation_mode").ok is True
    eng.cancel_all_reminders()

    # Quiet hours check across wrap-around midnight window
    eng.set_quiet_hours(22, 7)
    assert eng.is_quiet_hour_now(datetime.datetime(2026, 12, 22, 23, 15)) is True
    assert eng.is_quiet_hour_now(datetime.datetime(2026, 12, 22, 10, 0)) is False


def test_email_oauth_architecture_without_passwords(tmp_path: Path) -> None:
    sec = SecurityMonitor(log_path=tmp_path / "email_sec.log")
    email = EmailAssistant(
        token_file=tmp_path / "tokens.dpapi",
        security_monitor=sec,
        transport=lambda url, _h, _b, _m: (
            (200, json.dumps({"messages": [{"id": "m1", "from": "prof@uni.edu", "subject": "Project Deadline", "snippet": "Submit report by tomorrow."}]}))
            if "gmail" in url
            else (404, "{}")
        ),
    )
    # Honest error when disconnected
    disconn = email.search_inbox("deadline")
    assert disconn.ok is False and "oauth" in disconn.message.lower()

    # Connected via OAuth token (never password) -> categorizes deadline cleanly
    ok_tok, _ = email.store_oauth_token("gmail", "ya29.mock_oauth_token")
    assert ok_tok is True
    res = email.summarize_and_extract_deadlines("deadline")
    assert res.ok is True and "Project Deadline" in res.message and "Deadlines/urgent items: 1" in res.message

    # Sending requires explicit confirmation via PermissionManager
    pm = PermissionManager(confirmer=lambda _req: False, security_monitor=sec)
    allowed, _ = pm.authorize("email_inbox", PermissionLevel.DANGEROUS, "Send email")
    assert allowed is False
