"""College & Learning Assistant: grounded document study aids, code line-by-line, MCQs & viva prep."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from pathlib import Path
from typing import List, Optional

from ai.gemini_client import GeminiClient
from automation.files import FileManager
from core.prompt_guard import wrap_untrusted_content
from core.security_monitor import SecurityMonitor
from memory.memory_manager import MemoryManager

logger = logging.getLogger("jarvis.automation.study")


@dataclass
class StudyResult:
    ok: bool
    message: str
    path: str = ""
    items: List[str] = field(default_factory=list)
    content: str = ""


class StudyAssistant:
    """Provides grounded revision notes, viva/MCQ questions, line-by-line code walkthroughs & study plans."""

    def __init__(
        self,
        file_manager: FileManager,
        memory_manager: MemoryManager,
        gemini_client: Optional[GeminiClient] = None,
        security_monitor: Optional[SecurityMonitor] = None,
    ) -> None:
        self._files = file_manager
        self._memory = memory_manager
        self._gemini = gemini_client
        self._monitor = security_monitor

    def run_study_task(
        self,
        mode: str,
        path_or_topic: str = "",
        count: int = 10,
        fallback_doc_path: str = "",
    ) -> StudyResult:
        """Execute a grounded study operation reusing approved documents and memory todos."""
        norm = " ".join(mode.strip().lower().split())
        qty = max(1, min(int(count), 25))
        target = path_or_topic.strip() or fallback_doc_path.strip()

        if norm in {"complete_task", "mark_done"}:
            if not target:
                return StudyResult(False, "Specify which study task or topic you completed.")
            todos = self._memory.list_todos_detailed()
            for t in todos:
                if target.lower() in str(t.get("title", "")).lower():
                    self._memory.complete_todo(str(t["id"]))
                    return StudyResult(True, f"Marked study task completed: {t['title']}.")
            return StudyResult(False, f"No pending study task matched '{target}'.")

        doc_text = ""
        resolved_path = ""
        if target and (Path(target).suffix or "/" in target or "\\" in target or Path(target).exists()):
            doc = self._files.read_document(target)
            if not doc.ok:
                return StudyResult(False, doc.message)
            doc_text = doc.content
            resolved_path = doc.path
        elif target:
            # Try finding a matching approved study material before treating as a pure concept
            found = self._files.find_files(target)
            if found.ok and found.items:
                doc = self._files.read_document(found.items[0])
                if doc.ok:
                    doc_text = doc.content
                    resolved_path = doc.path
        elif fallback_doc_path:
            doc = self._files.read_document(fallback_doc_path)
            if doc.ok:
                doc_text = doc.content
                resolved_path = doc.path

        if norm == "study_plan":
            topic_label = target or "Upcoming Exam"
            if self._gemini is not None:
                guarded_ctx = wrap_untrusted_content(resolved_path or "study_topic", doc_text[:6000] if doc_text else topic_label, self._monitor).wrapped_text
                ai = self._gemini.generate(
                    prompt=(
                        f"Create a concise, realistic {qty}-step study/revision schedule for '{topic_label}'. "
                        "Use only the provided source material where present, and explicitly call out any missing syllabus topics.\n\n"
                        f"{guarded_ctx}"
                    ),
                    system_instruction="Create structured academic revision plans grounded strictly in supplied context.",
                    max_output_tokens=900,
                )
                if ai.ok:
                    self._memory.add_todo(f"Study plan: {topic_label}", priority=1)
                    return StudyResult(True, ai.text, path=resolved_path)
            self._memory.add_todo(f"Review notes for {topic_label}", priority=1)
            return StudyResult(
                True,
                f"Created starter study checklist item for '{topic_label}' (saved to your to-do list). Configure a Gemini API key in Settings for AI-generated chapter schedules.",
                path=resolved_path,
            )

        if not doc_text and norm in {"viva", "viva_questions", "mcq", "revision_notes", "summarize_chapter", "practice", "explain_code_lines"}:
            if not target:
                return StudyResult(False, "Specify a study file/PDF path or concept to study.")
            if self._gemini is None:
                return StudyResult(False, "Configure a Gemini API key in Settings or pass an approved source file path.")

        if self._gemini is None:
            # Deterministic offline line-by-line outline for source files when Gemini key is absent
            if doc_text and norm == "explain_code_lines":
                numbered = "\n".join(f"L{idx}: {line}" for idx, line in enumerate(doc_text.splitlines()[:40], start=1))
                return StudyResult(True, f"Loaded {Path(resolved_path).name} (configure Gemini key for detailed commentary):\n{numbered}", path=resolved_path)
            return StudyResult(False, "Configure a Gemini API key in Settings to generate study questions or explanations from materials.", path=resolved_path)

        source_block = (
            wrap_untrusted_content(resolved_path, doc_text, self._monitor).wrapped_text
            if doc_text
            else f"Requested concept/topic: {target} (Note: no local document was supplied)."
        )

        instruction_map = {
            "explain_code_lines": "Explain this program line by line in clear terms, noting any assumptions or missing sections.",
            "viva": f"Generate exactly {qty} oral viva questions with concise model answers grounded strictly in the provided material. Explicitly note if key subtopics are missing.",
            "viva_questions": f"Generate exactly {qty} oral viva questions with concise model answers grounded strictly in the provided material. Explicitly note if key subtopics are missing.",
            "mcq": f"Generate {qty} multiple-choice questions (A-D) with an answer key based strictly on the supplied text.",
            "revision_notes": "Create crisp, exam-ready revision notes and formulas strictly from the supplied material, listing any gaps.",
            "summarize_chapter": "Summarize this chapter clearly with key definitions and takeaways strictly from the supplied text.",
            "practice": f"Create {qty} practice exercises of increasing difficulty based strictly on the supplied material.",
        }
        task_prompt = instruction_map.get(norm, f"Assist the student on '{target}' using the supplied material concisely.")
        resp = self._gemini.generate(
            prompt=f"{task_prompt}\n\n{source_block}",
            system_instruction="You are JARVIS acting as an accurate academic tutor. Never invent facts not in the provided study document when one is supplied.",
            temperature=0.25,
            max_output_tokens=1200,
        )
        if resp.ok:
            return StudyResult(True, resp.text, path=resolved_path)
        return StudyResult(False, resp.error_message or "Study assistant generation failed.", path=resolved_path)
