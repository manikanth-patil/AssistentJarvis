"""Fast deterministic intent recognition for local commands before falling back to AI planning."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class ParsedIntent:
    """Deterministic parse outcome mapping user phrasing to a tool or conversational reply."""

    kind: str  # "tool", "direct_reply", "ai_chat"
    tool_name: str = ""
    args: Dict[str, Any] = field(default_factory=dict)
    direct_reply: str = ""
    raw_text: str = ""


def strip_wake_prefix(text: str) -> str:
    """Remove leading 'Jarvis,' / 'Hey Jarvis' invocation prefixes cleanly."""
    cleaned = text.strip()
    cleaned = re.sub(r"^(?:hey\s+)?jarvis[\s,:\-]*", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned


class IntentParser:
    """Recognize deterministic desktop, file, developer, system, and memory intents."""

    def parse(self, raw_text: str) -> ParsedIntent:
        """Classify a user instruction into a local tool, direct reply, or AI route."""
        text = strip_wake_prefix(raw_text)
        lowered = text.lower().strip(" .?!,")
        if not lowered:
            return ParsedIntent(kind="direct_reply", direct_reply="Yes, sir?", raw_text=raw_text)

        gratitude_norm = re.sub(r"[\s,]+(?:hey\s+)?jarvis$", "", lowered).strip(" .?!,")
        if gratitude_norm in {"thanks", "thank you", "thank you very much", "thanks a lot"}:
            return ParsedIntent(kind="direct_reply", direct_reply="You're welcome, sir.", raw_text=raw_text)

        if lowered in {"emergency stop", "kill switch", "stop all automation", "halt everything"}:
            return ParsedIntent(kind="direct_reply", direct_reply="__EMERGENCY_STOP__", raw_text=raw_text)

        # Conversational memory recall: yesterday
        if "yesterday" in lowered and any(w in lowered for w in ("discuss", "talk", "chat", "say", "conversation")):
            return ParsedIntent(kind="tool", tool_name="recall_memory", args={"scope": "yesterday"}, raw_text=raw_text)

        # Explicit remember: "remember that my current project is Jarvis Desktop"
        rem_match = re.match(r"^remember(?:\s+that)?\s+(.+)$", text, flags=re.IGNORECASE)
        if rem_match:
            statement = rem_match.group(1).strip().rstrip(".")
            kv_match = re.match(r"^(?:my\s+)?(.+?)\s+(?:is|are|=)\s+(.+)$", statement, flags=re.IGNORECASE)
            if kv_match:
                return ParsedIntent(
                    kind="tool",
                    tool_name="remember_fact",
                    args={"key": kv_match.group(1).strip(), "value": kv_match.group(2).strip(), "category": "user_fact"},
                    raw_text=raw_text,
                )
            return ParsedIntent(
                kind="tool",
                tool_name="remember_fact",
                args={"key": "note", "value": statement, "category": "user_note"},
                raw_text=raw_text,
            )

        if re.search(r"\b(what do you remember|show memories|recall memory)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="recall_memory", args={}, raw_text=raw_text)

        # Battery, time, date, system info, storage
        if re.search(r"\b(battery|charge level|power status)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="check_battery", raw_text=raw_text)

        if re.search(r"\b(what time|current time|today'?s date|what day is|date and time)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="current_datetime", raw_text=raw_text)

        if re.search(r"\b(system info|system information|ram|memory usage|cpu|specs)\b", lowered) and "remember" not in lowered:
            return ParsedIntent(kind="tool", tool_name="system_info", raw_text=raw_text)

        if re.search(r"\b(storage|disk space|free space|available space)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="storage_info", raw_text=raw_text)

        # Volume controls
        if re.search(r"\b(mute|unmute)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="adjust_volume", args={"direction": "mute"}, raw_text=raw_text)
        if re.search(r"\b(volume up|increase volume|louder|turn up)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="adjust_volume", args={"direction": "up"}, raw_text=raw_text)
        if re.search(r"\b(volume down|decrease volume|quieter|lower volume|turn down)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="adjust_volume", args={"direction": "down"}, raw_text=raw_text)

        # Open project in VS Code: "open my student management project in vs code"
        vscode_proj = re.match(
            r"^(?:open|launch)\s+(?:my\s+)?(.+?)\s+(?:in|with)\s+(?:vs\s*code|visual studio code)$",
            text,
            flags=re.IGNORECASE,
        )
        if vscode_proj:
            return ParsedIntent(
                kind="tool",
                tool_name="open_project_vscode",
                args={"project_name": vscode_proj.group(1).strip()},
                raw_text=raw_text,
            )

        # Create folder: "create a folder called AI Projects on my desktop"
        folder_match = re.match(
            r"^(?:create|make)\s+(?:a\s+)?(?:folder|directory)\s+(?:called|named\s+)?(.+?)(?:\s+(?:on|in)\s+(?:my\s+)?(desktop|documents|downloads))?$",
            text.rstrip("."),
            flags=re.IGNORECASE,
        )
        if folder_match:
            return ParsedIntent(
                kind="tool",
                tool_name="create_folder",
                args={"path": folder_match.group(1).strip(), "parent": folder_match.group(2) or "desktop"},
                raw_text=raw_text,
            )

        # Switch windows
        switch_match = re.match(r"^switch\s+(?:to\s+)?(?:window\s+)?(.+)$", text, flags=re.IGNORECASE)
        if switch_match:
            return ParsedIntent(kind="tool", tool_name="switch_window", args={"title": switch_match.group(1).strip()}, raw_text=raw_text)

        # Close application (permission gated inside ToolManager)
        close_match = re.match(r"^(?:close|quit|exit)\s+(.+)$", text, flags=re.IGNORECASE)
        if close_match and close_match.group(1).strip().lower() not in {"jarvis"}:
            return ParsedIntent(
                kind="tool",
                tool_name="close_application",
                args={"app_name": close_match.group(1).strip()},
                raw_text=raw_text,
            )

        # Open Windows Settings
        settings_match = re.match(
            r"^open\s+(?:windows\s+)?(wifi|bluetooth|sound|display|privacy|battery|update)?\s*settings$",
            lowered,
        )
        if settings_match:
            return ParsedIntent(
                kind="tool",
                tool_name="open_settings",
                args={"page": settings_match.group(1) or ""},
                raw_text=raw_text,
            )

        # Google search
        search_match = re.match(r"^(?:search(?:\s+google)?(?:\s+for)?|google)\s+(.+)$", text, flags=re.IGNORECASE)
        if search_match:
            return ParsedIntent(kind="tool", tool_name="search_web", args={"query": search_match.group(1).strip()}, raw_text=raw_text)

        # Summarize webpage
        sum_match = re.match(r"^summarize\s+(?:webpage|page|url|website)?\s*(https?://\S+|\S+\.\S+)$", text, flags=re.IGNORECASE)
        if sum_match:
            return ParsedIntent(kind="tool", tool_name="summarize_webpage", args={"url": sum_match.group(1).strip()}, raw_text=raw_text)

        # Find files
        find_match = re.match(r"^(?:find|locate|search files for)\s+(?:file|folder)?\s*(.+)$", text, flags=re.IGNORECASE)
        if find_match:
            return ParsedIntent(kind="tool", tool_name="find_files", args={"query": find_match.group(1).strip()}, raw_text=raw_text)

        # Open website vs open application
        open_match = re.match(r"^(?:open|launch|start)\s+(.+)$", text, flags=re.IGNORECASE)
        if open_match:
            target = open_match.group(1).strip().rstrip(".")
            if target.startswith(("http://", "https://")) or (
                "." in target and " " not in target and not target.lower().endswith(".exe")
            ):
                return ParsedIntent(kind="tool", tool_name="open_website", args={"url": target}, raw_text=raw_text)
            return ParsedIntent(kind="tool", tool_name="open_application", args={"app_name": target}, raw_text=raw_text)

        # Debug error request
        if lowered.startswith(("help me debug", "debug this", "fix this error")):
            return ParsedIntent(kind="tool", tool_name="debug_error", args={"error_text": text}, raw_text=raw_text)

        return ParsedIntent(kind="ai_chat", raw_text=raw_text)
