"""Task planner combining fast deterministic routing with Gemini multi-step tool planning."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ai.conversation import ConversationBuffer
from ai.gemini_client import GeminiClient
from ai.prompts import build_assistant_system_prompt, build_planner_prompt
from core.intent_parser import IntentParser, strip_wake_prefix
from core.permissions import PermissionLevel, PermissionManager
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
    """Interpret instructions, execute single/multi-step allowlisted tools, and generate natural replies."""

    def __init__(
        self,
        intent_parser: IntentParser,
        tool_manager: ToolManager,
        gemini_client: GeminiClient,
        memory_manager: MemoryManager,
        conversation: ConversationBuffer,
        user_title: str = "sir",
        security_monitor: Optional[SecurityMonitor] = None,
    ) -> None:
        self._parser = intent_parser
        self._tools = tool_manager
        self._gemini = gemini_client
        self._memory = memory_manager
        self._conversation = conversation
        self._user_title = user_title
        self._monitor = security_monitor

    def handle_instruction(self, user_text: str) -> ExecutionOutcome:
        """Process a user prompt through security policy checks, local intent matching, Gemini planning, or chat."""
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

        parsed = self._parser.parse(cleaned)
        if parsed.kind == "direct_reply":
            return ExecutionOutcome(reply=parsed.direct_reply, ok=True)

        if parsed.kind == "tool":
            res = self._tools.execute(parsed.tool_name, parsed.args, instruction=cleaned)
            return ExecutionOutcome(
                reply=self._format_single_tool_reply(parsed.tool_name, res),
                used_tools=[parsed.tool_name],
                tool_results=[res],
                ok=res.ok,
            )

        # AI path: check if Gemini is available; otherwise answer honestly.
        memory_ctx = self._memory.build_context_summary()
        plan = self._try_ai_tool_plan(strip_wake_prefix(cleaned), memory_ctx)
        if plan is not None:
            mode = str(plan.get("mode", "chat"))
            steps = plan.get("steps")
            if mode == "tools" and isinstance(steps, list) and steps:
                return self._execute_planned_steps(cleaned, steps, plan.get("final_reply"))
            if mode == "chat" and isinstance(plan.get("final_reply"), str) and plan["final_reply"].strip():
                return ExecutionOutcome(reply=plan["final_reply"].strip(), used_ai=True, ok=True)

        # Standard multi-turn Gemini conversation fallback
        system_prompt = build_assistant_system_prompt(user_title=self._user_title, memory_context=memory_ctx)
        ai_resp = self._gemini.generate(
            prompt=strip_wake_prefix(cleaned),
            system_instruction=system_prompt,
            history=self._conversation.to_gemini_contents(),
        )
        if ai_resp.ok:
            return ExecutionOutcome(reply=ai_resp.text, used_ai=True, ok=True)
        return ExecutionOutcome(
            reply=ai_resp.error_message or "I could not reach Gemini right now, sir. Please verify your API key and network.",
            used_ai=False,
            ok=False,
        )

    def _try_ai_tool_plan(self, instruction: str, memory_ctx: str) -> Optional[Dict[str, Any]]:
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
            max_output_tokens=768,
            json_mode=True,
        )
        if not resp.ok or not resp.text:
            return None
        try:
            data = json.loads(resp.text)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            logger.debug("Planner returned non-JSON payload: %s", resp.text[:200])
        return None

    def _execute_planned_steps(
        self,
        original_instruction: str,
        steps: List[Any],
        suggested_reply: Any,
    ) -> ExecutionOutcome:
        # Validate all AI-generated tool names/arguments before executing anything.
        for raw_step in steps[:5]:
            if not isinstance(raw_step, dict):
                return ExecutionOutcome(reply="AI planner returned malformed step format.", used_ai=True, ok=False)
            tool_name = str(raw_step.get("tool", "")).strip()
            args = raw_step.get("args")
            valid, clean_args, schema_err = validate_tool_arguments(tool_name, args)
            if not valid:
                if self._monitor:
                    self._monitor.record("TOOL_BLOCKED", f"Planner emitted invalid tool step: {schema_err}", severity="WARNING")
                return ExecutionOutcome(reply=f"Rejected invalid AI tool request: {schema_err}", used_ai=True, ok=False)
            # Detect prompt injection leaking from recent context into dangerous/restricted tool args.
            if detect_prompt_injection(json.dumps(clean_args)):
                if self._monitor:
                    self._monitor.record("INJECTION_FLAGGED", f"Blocked AI tool args containing injection pattern ({tool_name}).", severity="CRITICAL")
                return ExecutionOutcome(
                    reply="Blocked suspicious AI-generated tool arguments matching prompt-injection patterns.",
                    used_ai=True,
                    ok=False,
                )

        results: List[ToolResult] = []
        used: List[str] = []
        for raw_step in steps[:5]:
            tool_name = str(raw_step.get("tool", "")).strip()
            _, clean_args, _ = validate_tool_arguments(tool_name, raw_step.get("args"))
            res = self._tools.execute(tool_name, clean_args, instruction=original_instruction)
            results.append(res)
            used.append(tool_name)
            if not res.ok:
                return ExecutionOutcome(
                    reply=res.message,
                    used_tools=used,
                    tool_results=results,
                    used_ai=True,
                    ok=False,
                )

        if not results:
            return ExecutionOutcome(reply="No valid tool steps were produced.", used_ai=True, ok=False)

        if len(results) == 1:
            return ExecutionOutcome(
                reply=self._format_single_tool_reply(used[0], results[0]),
                used_tools=used,
                tool_results=results,
                used_ai=True,
                ok=True,
            )

        joined = " ".join(r.message for r in results)
        if isinstance(suggested_reply, str) and suggested_reply.strip():
            reply = f"{suggested_reply.strip()} ({joined})"
        else:
            reply = joined
        return ExecutionOutcome(reply=reply, used_tools=used, tool_results=results, used_ai=True, ok=True)

    def _format_single_tool_reply(self, tool_name: str, res: ToolResult) -> str:
        if not res.ok:
            return res.message
        if tool_name == "create_folder":
            return f"{self._user_title.capitalize()}, your folder has been created and verified. {res.message}"
        return res.message
