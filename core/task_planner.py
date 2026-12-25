"""Task planner combining fast deterministic routing, Gemini planning, and real Nexus event telemetry."""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from ai.conversation import ConversationBuffer
from ai.gemini_client import GeminiClient
from ai.prompts import build_assistant_system_prompt, build_planner_prompt
from core.context_manager import ContextManager
from core.intent_parser import IntentParser, strip_wake_prefix
from core.nexus_events import NexusEventBus
from core.permissions import PermissionManager
from core.prompt_guard import detect_prompt_injection, validate_tool_arguments
from core.security_monitor import SecurityMonitor
from core.tool_manager import ToolManager, ToolResult
from memory.memory_manager import MemoryManager

logger = logging.getLogger("jarvis.core.task_planner")


@dataclass
class ExecutionOutcome:
    """Result returned by TaskPlanner for a user turn."""

    reply: str
    used_tools: List[str] = field(default_factory=list)
    tool_results: List[ToolResult] = field(default_factory=list)
    used_ai: bool = False
    ok: bool = True


class TaskPlanner:
    """Interpret instructions, execute single/multi-step allowlisted tools, and emit live Nexus events."""

    def __init__(
        self,
        intent_parser: IntentParser,
        tool_manager: ToolManager,
        gemini_client: GeminiClient,
        memory_manager: MemoryManager,
        conversation: ConversationBuffer,
        user_title: str = "sir",
        security_monitor: Optional[SecurityMonitor] = None,
        event_bus: Optional[NexusEventBus] = None,
        context_manager: Optional[ContextManager] = None,
    ) -> None:
        self._parser = intent_parser
        self._tools = tool_manager
        self._gemini = gemini_client
        self._memory = memory_manager
        self._conversation = conversation
        self._user_title = user_title
        self._monitor = security_monitor
        self._bus = event_bus
        self.context = context_manager or ContextManager()

    def handle_instruction(
        self,
        user_text: str,
        from_voice: bool = False,
        on_state: Optional[Callable[[str], None]] = None,
    ) -> ExecutionOutcome:
        """Process a user prompt through policy checks, local routing, Gemini planning, or chat."""
        cleaned = user_text.strip()
        if not cleaned:
            return ExecutionOutcome(reply=f"Yes, {self._user_title}?", ok=True)

        if self._monitor and self._monitor.is_emergency_stopped():
            return ExecutionOutcome(
                reply="Emergency stop is engaged. Automation and AI tool execution are paused until reset.",
                ok=False,
            )

        forbidden_msg = PermissionManager.check_forbidden_instruction(cleaned)
        if forbidden_msg:
            if self._monitor:
                self._monitor.record("POLICY_BLOCKED", f"Forbidden instruction rejected: {cleaned[:140]}", severity="WARNING")
            return ExecutionOutcome(reply=forbidden_msg, ok=False)

        # Expand personalized saved custom voice commands if matched
        alias_target = self._memory.match_custom_command(strip_wake_prefix(cleaned))
        if alias_target:
            cleaned = alias_target

        parsed = self._parser.parse(cleaned)
        if parsed.kind == "direct_reply":
            return ExecutionOutcome(reply=parsed.direct_reply, ok=True)

        if parsed.kind == "tool":
            return self._execute_single_deterministic_tool(cleaned, parsed.tool_name, parsed.args, from_voice, on_state)

        # Check saved user custom multi-step routine by name if not matched deterministically
        auto_eng = getattr(self._tools, "_automation", None)
        if auto_eng is not None and hasattr(auto_eng, "get_custom_routine"):
            routine_spec = auto_eng.get_custom_routine(strip_wake_prefix(cleaned).lower().removeprefix("run ").strip())
            if routine_spec is not None and not routine_spec.paused:
                outputs = []
                for step_cmd in routine_spec.steps[:8]:
                    step_res = self.handle_instruction(step_cmd, from_voice=from_voice, on_state=on_state)
                    outputs.append(step_res.reply)
                    if not step_res.ok:
                        return ExecutionOutcome(reply=f"Custom routine '{routine_spec.name}' stopped: {step_res.reply}", ok=False)
                return ExecutionOutcome(reply=f"Completed routine '{routine_spec.name}':\n" + "\n".join(outputs), ok=True)

        # AI path
        tid: Optional[str] = None
        cancel_ev: Optional[threading.Event] = None
        if self._bus is not None:
            tid, cancel_ev = self._bus.start_task(
                title="AI Command / Query",
                command_text=cleaned,
                pending_subtasks=["Planning operations", "Security validation", "Generating response"],
                from_voice=from_voice,
            )
            self._bus.update_stage(
                tid,
                stage="Planning operations",
                operation="Consulting Gemini AI intelligence",
                node_updates={"AI INTELLIGENCE": "RUNNING", "TASK PLANNER": "RUNNING"},
                progress_pct=25,
                log_line="Sending request to Gemini planner",
            )

        try:
            memory_ctx = self._memory.build_context_summary()
            ctx_summary = self.context.summarize_for_planner()
            combined_ctx = f"{memory_ctx}\nSession working context: {ctx_summary}" if ctx_summary else memory_ctx
            plan, planner_err = self._try_ai_tool_plan(strip_wake_prefix(cleaned), combined_ctx)
            if planner_err is not None:
                if self._bus and tid:
                    self._bus.finish_task(tid, ok=False, summary=planner_err, error=planner_err)
                return ExecutionOutcome(reply=planner_err, used_ai=False, ok=False)

            if cancel_ev and cancel_ev.is_set():
                if self._bus and tid:
                    self._bus.finish_task(tid, ok=False, summary="Cancelled by user.", cancelled=True)
                return ExecutionOutcome(reply="Task cancelled.", used_ai=True, ok=False)

            if plan is not None:
                mode = str(plan.get("mode", "chat"))
                steps = plan.get("steps")
                if mode == "tools" and isinstance(steps, list) and steps:
                    return self._execute_planned_steps(cleaned, steps, plan.get("final_reply"), tid, cancel_ev, on_state)
                if mode == "chat" and isinstance(plan.get("final_reply"), str) and plan["final_reply"].strip():
                    reply = plan["final_reply"].strip()
                    if self._bus and tid:
                        self._bus.update_stage(
                            tid,
                            stage="Verifying results",
                            operation="Conversational response ready",
                            node_updates={"AI INTELLIGENCE": "DONE", "TASK PLANNER": "DONE", "SECURITY VALIDATION": "DONE"},
                            completed_subtask="Generating response",
                        )
                        self._bus.finish_task(tid, ok=True, summary="Responded via Gemini.")
                    return ExecutionOutcome(reply=reply, used_ai=True, ok=True)

            # Standard multi-turn Gemini conversation fallback
            if self._bus and tid:
                self._bus.update_stage(
                    tid,
                    stage="Executing approved operations",
                    operation="Streaming multi-turn response from Gemini",
                    node_updates={"AI INTELLIGENCE": "DONE", "TASK PLANNER": "DONE", "SECURITY VALIDATION": "DONE", "EXECUTION ENGINE": "RUNNING"},
                    completed_subtask="Planning operations",
                    progress_pct=65,
                )

            system_prompt = build_assistant_system_prompt(user_title=self._user_title, memory_context=combined_ctx)
            ai_resp = self._gemini.generate(
                prompt=strip_wake_prefix(cleaned),
                system_instruction=system_prompt,
                history=self._conversation.to_gemini_contents(),
                max_output_tokens=2048,
            )
            if ai_resp.ok:
                if self._bus and tid:
                    self._bus.finish_task(tid, ok=True, summary="Gemini response delivered.")
                return ExecutionOutcome(reply=ai_resp.text, used_ai=True, ok=True)

            err = ai_resp.error_message or "I could not reach Gemini right now, sir. Please verify your API key and network."
            if self._bus and tid:
                self._bus.finish_task(tid, ok=False, summary=err, error=err)
            return ExecutionOutcome(reply=err, used_ai=False, ok=False)
        except Exception as exc:
            logger.exception("Unhandled error during AI instruction handling")
            err = f"AI command failed ({type(exc).__name__}): {exc}"
            if self._bus and tid:
                self._bus.finish_task(tid, ok=False, summary=err, error=err)
            return ExecutionOutcome(reply=err, used_ai=False, ok=False)

    def _execute_single_deterministic_tool(
        self,
        instruction: str,
        tool_name: str,
        args: Dict[str, Any],
        from_voice: bool,
        on_state: Optional[Callable[[str], None]],
    ) -> ExecutionOutcome:
        # Resolve contextual follow-ups deterministically using working session ContextManager
        if tool_name == "summarize_webpage" and not str(args.get("url", "")).strip():
            if self.context.last_focus_kind == "document" and self.context.last_document:
                tool_name = "summarize_document"
                args = {"path": self.context.last_document}
        elif tool_name == "study_assist" and not str(args.get("topic_or_path", "")).strip():
            if self.context.last_document:
                args = dict(args)
                args["topic_or_path"] = self.context.last_document
        elif tool_name == "__context_open_it__":
            if self.context.last_focus_kind == "webpage" and self.context.last_url:
                tool_name = "open_website"
                args = {"url": self.context.last_url}
            elif self.context.last_document:
                tool_name = "open_item"
                args = {"path": self.context.last_document}
            elif self.context.last_folder:
                tool_name = "open_item"
                args = {"path": self.context.last_folder}
            else:
                return ExecutionOutcome(reply="What file, folder, or webpage would you like me to open?", ok=False)
        elif tool_name == "__context_move_files__":
            if not self.context.last_files:
                return ExecutionOutcome(reply="I don't know which files to move yet—search for or create them first.", ok=False)
            if not self.context.last_folder:
                return ExecutionOutcome(reply="Which destination folder should I move those files into?", ok=False)
            from pathlib import Path

            moved_msgs: List[str] = []
            used_list: List[str] = []
            for src in self.context.last_files[:10]:
                dst = str(Path(self.context.last_folder) / Path(src).name)
                r = self._tools.execute("move_item", {"source": src, "destination": dst}, instruction=instruction)
                used_list.append("move_item")
                moved_msgs.append(r.message)
                self.context.record_tool_result("move_item", {"source": src, "destination": dst}, r)
                if not r.ok:
                    return ExecutionOutcome(reply=r.message, used_tools=used_list, tool_results=[r], ok=False)
            return ExecutionOutcome(reply="\n".join(moved_msgs), used_tools=used_list, ok=True)

        _SKIP_BUS_TRACKING = {"minimize_assistant", "show_assistant", "lock_session", "task_control"}
        tid: Optional[str] = None
        cancel_ev: Optional[threading.Event] = None
        if self._bus is not None and tool_name not in _SKIP_BUS_TRACKING:
            subtasks = (
                ["Checking folder permissions", "Scanning files", "Categorizing files", "Executing approved operations", "Verifying results"]
                if tool_name == "organize_folder"
                else ["Security validation", f"Run {tool_name}", "Verifying results"]
            )
            tid, cancel_ev = self._bus.start_task(
                title=f"Tool: {tool_name}",
                command_text=instruction,
                pending_subtasks=subtasks,
                from_voice=from_voice,
            )
            self._bus.update_stage(
                tid,
                stage="Security validation",
                operation=f"Checking authorization for {tool_name}",
                node_updates={"AI INTELLIGENCE": "SKIPPED", "TASK PLANNER": "DONE", "SECURITY VALIDATION": "RUNNING"},
                progress_pct=20,
                log_line=f"Authorizing {tool_name}",
            )

        if on_state:
            on_state("EXECUTING")

        def _progress(stage: str, op: str, pct: int, done_sub: Optional[str]) -> None:
            if self._bus and tid:
                self._bus.update_stage(
                    tid,
                    stage=stage,
                    operation=op,
                    node_updates={"SECURITY VALIDATION": "DONE", "EXECUTION ENGINE": "RUNNING"},
                    completed_subtask=done_sub,
                    progress_pct=pct,
                    log_line=f"{stage}: {op}",
                )

        try:
            res = self._tools.execute(
                tool_name,
                args,
                instruction=instruction,
                progress_cb=_progress if self._bus and tid else None,
                cancel_event=cancel_ev,
            )
        except Exception as exc:
            logger.exception("Deterministic tool '%s' raised an exception", tool_name)
            err = f"Tool '{tool_name}' failed ({type(exc).__name__}): {exc}"
            if self._bus and tid:
                self._bus.finish_task(tid, ok=False, summary=err, error=err)
            return ExecutionOutcome(reply=err, used_tools=[tool_name], ok=False)

        self.context.record_tool_result(tool_name, args, res)

        if self._bus and tid:
            cancelled = bool(cancel_ev and cancel_ev.is_set())
            self._bus.finish_task(tid, ok=res.ok, summary=res.message, cancelled=cancelled, error="" if res.ok else res.message)

        return ExecutionOutcome(
            reply=self._format_single_tool_reply(tool_name, res),
            used_tools=[tool_name],
            tool_results=[res],
            ok=res.ok,
        )

    def _try_ai_tool_plan(self, instruction: str, memory_ctx: str) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Ask Gemini whether the instruction maps cleanly to allowlisted multi-step tools."""
        planner_prompt = build_planner_prompt(
            tool_catalog_text=self._tools.format_catalog_for_planner(),
            user_instruction=instruction,
            memory_context=memory_ctx,
        )
        resp = self._gemini.generate(
            prompt=planner_prompt,
            system_instruction="Output valid JSON only. Never invent tools outside the provided catalog.",
            history=self._conversation.to_gemini_contents(),
            temperature=0.2,
            max_output_tokens=1536,
            json_mode=True,
        )
        if not resp.ok:
            return None, resp.error_message or "Unable to reach Gemini."
        if not resp.text:
            return None, None
        try:
            data = json.loads(resp.text)
            if isinstance(data, dict):
                return data, None
        except json.JSONDecodeError:
            logger.debug("Planner returned non-JSON payload: %s", resp.text[:200])
        return None, None

    def _execute_planned_steps(
        self,
        original_instruction: str,
        steps: List[Any],
        suggested_reply: Any,
        tid: Optional[str] = None,
        cancel_ev: Optional[threading.Event] = None,
        on_state: Optional[Callable[[str], None]] = None,
    ) -> ExecutionOutcome:
        if self._bus and tid:
            self._bus.update_stage(
                tid,
                stage="Security validation",
                operation="Validating AI-generated tool schemas",
                node_updates={"AI INTELLIGENCE": "DONE", "TASK PLANNER": "DONE", "SECURITY VALIDATION": "RUNNING"},
                pending_subtasks=[str(s.get("tool", "step")) for s in steps[:5] if isinstance(s, dict)],
                progress_pct=35,
            )

        for raw_step in steps[:8]:
            if not isinstance(raw_step, dict):
                if self._bus and tid:
                    self._bus.finish_task(tid, ok=False, error="Malformed AI step.")
                return ExecutionOutcome(reply="AI planner returned malformed step format.", used_ai=True, ok=False)
            tool_name = str(raw_step.get("tool", "")).strip()
            args = raw_step.get("args")
            valid, clean_args, schema_err = validate_tool_arguments(tool_name, args)
            if not valid:
                if self._monitor:
                    self._monitor.record("TOOL_BLOCKED", f"Planner emitted invalid tool step: {schema_err}", severity="WARNING")
                if self._bus and tid:
                    self._bus.finish_task(tid, ok=False, summary=schema_err, error=schema_err)
                return ExecutionOutcome(reply=f"Rejected invalid AI tool request: {schema_err}", used_ai=True, ok=False)
            if detect_prompt_injection(json.dumps(clean_args)):
                if self._monitor:
                    self._monitor.record("INJECTION_FLAGGED", f"Blocked AI tool args containing injection pattern ({tool_name}).", severity="CRITICAL")
                if self._bus and tid:
                    self._bus.finish_task(tid, ok=False, summary="Prompt injection blocked.", error="Injection detected in tool args.")
                return ExecutionOutcome(
                    reply="Blocked suspicious AI-generated tool arguments matching prompt-injection patterns.",
                    used_ai=True,
                    ok=False,
                )

        if on_state:
            on_state("EXECUTING")

        results: List[ToolResult] = []
        used: List[str] = []
        total_steps = max(1, len(steps[:8]))
        for idx, raw_step in enumerate(steps[:8]):
            if cancel_ev and cancel_ev.is_set():
                if self._bus and tid:
                    self._bus.finish_task(tid, ok=False, summary="Cancelled by user.", cancelled=True)
                return ExecutionOutcome(reply="Execution cancelled by user.", used_tools=used, tool_results=results, used_ai=True, ok=False)

            tool_name = str(raw_step.get("tool", "")).strip()
            _, clean_args, _ = validate_tool_arguments(tool_name, raw_step.get("args"))
            if self._bus and tid:
                self._bus.update_stage(
                    tid,
                    stage="Executing approved operations",
                    operation=f"Running step {idx + 1}/{total_steps}: {tool_name}",
                    node_updates={"SECURITY VALIDATION": "DONE", "EXECUTION ENGINE": "RUNNING"},
                    progress_pct=40 + int((idx / total_steps) * 50),
                    log_line=f"Executing {tool_name}",
                )

            res = self._tools.execute(
                tool_name,
                clean_args,
                instruction=original_instruction,
                cancel_event=cancel_ev,
            )
            self.context.record_tool_result(tool_name, clean_args, res)
            results.append(res)
            used.append(tool_name)
            if not res.ok:
                if self._bus and tid:
                    self._bus.finish_task(tid, ok=False, summary=res.message, error=res.message)
                return ExecutionOutcome(
                    reply=res.message,
                    used_tools=used,
                    tool_results=results,
                    used_ai=True,
                    ok=False,
                )
            if self._bus and tid:
                self._bus.update_stage(tid, stage="Executing approved operations", completed_subtask=tool_name)

        if not results:
            if self._bus and tid:
                self._bus.finish_task(tid, ok=False, error="No valid tool steps produced.")
            return ExecutionOutcome(reply="No valid tool steps were produced.", used_ai=True, ok=False)

        if len(results) == 1:
            reply = self._format_single_tool_reply(used[0], results[0])
        else:
            joined = " ".join(r.message for r in results)
            reply = f"{suggested_reply.strip()} ({joined})" if isinstance(suggested_reply, str) and suggested_reply.strip() else joined

        if self._bus and tid:
            self._bus.finish_task(tid, ok=True, summary=reply[:160])
        return ExecutionOutcome(reply=reply, used_tools=used, tool_results=results, used_ai=True, ok=True)

    def _format_single_tool_reply(self, tool_name: str, res: ToolResult) -> str:
        if not res.ok:
            return res.message
        if tool_name == "create_folder":
            return f"{self._user_title.capitalize()}, your folder has been created and verified. {res.message}"
        return res.message
