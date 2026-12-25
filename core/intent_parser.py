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

        # Assistant visibility, session lock & live task controls
        if re.match(r"^(?:minimize|hide)\s+(?:yourself|jarvis|window|to\s+(?:the\s+)?(?:system\s+)?tray)$", lowered) or lowered in {"go to tray", "go to system tray", "run in background"}:
            return ParsedIntent(kind="tool", tool_name="minimize_assistant", args={}, raw_text=raw_text)

        if re.match(r"^(?:show|open|restore|display|bring back)\s+(?:yourself|jarvis|window)$", lowered) or lowered in {"come back", "show up"}:
            return ParsedIntent(kind="tool", tool_name="show_assistant", args={}, raw_text=raw_text)

        if re.search(r"\b(?:switch\s+to\s+|enter\s+|activate\s+)?(?:immersive(?:\s+holographic)?|fullscreen(?:\s+holographic)?|full\s+screen)\s+(?:mode|interface|hud)\b", lowered) or lowered in {"immersive mode", "go fullscreen", "fullscreen"}:
            return ParsedIntent(kind="tool", tool_name="ui_mode_control", args={"mode": "immersive"}, raw_text=raw_text)

        if re.search(r"\b(?:switch\s+to\s+|enter\s+|return\s+to\s+)?(?:normal\s+|compact\s+)?floating\s+(?:mode|interface)\b|\b(?:exit|leave)\s+fullscreen\b", lowered) or lowered in {"floating mode", "compact mode"}:
            return ParsedIntent(kind="tool", tool_name="ui_mode_control", args={"mode": "floating"}, raw_text=raw_text)

        if re.match(r"^lock\s+(?:yourself|jarvis|session|auth|authentication)$", lowered) or lowered == "lock":
            return ParsedIntent(kind="tool", tool_name="lock_session", args={}, raw_text=raw_text)

        if re.match(r"^(?:stop|cancel|abort)\s+(?:the\s+)?(?:current\s+)?(?:task|operation|automation)$", lowered):
            return ParsedIntent(kind="tool", tool_name="task_control", args={"action": "stop"}, raw_text=raw_text)

        if re.match(r"^pause\s+(?:the\s+)?(?:current\s+)?(?:task|operation|automation)$", lowered):
            return ParsedIntent(kind="tool", tool_name="task_control", args={"action": "pause"}, raw_text=raw_text)

        if re.match(r"^(?:resume|continue)\s+(?:the\s+)?(?:current\s+)?(?:task|operation|automation)$", lowered):
            return ParsedIntent(kind="tool", tool_name="task_control", args={"action": "resume"}, raw_text=raw_text)

        # Microphone listening controls
        if re.search(r"\b(pause\s+(?:mic(?:rophone)?|listening)|stop\s+listening\s+to\s+mic|mute\s+mic(?:rophone)?)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="mic_control", args={"action": "pause"}, raw_text=raw_text)
        if re.search(r"\b(resume\s+(?:mic(?:rophone)?|listening)|start\s+listening\s+again|unmute\s+mic(?:rophone)?)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="mic_control", args={"action": "resume"}, raw_text=raw_text)

        # Camera & Hand Gesture controls
        if re.search(r"\b(?:stop|disable|turn\s+off|deactivate|exit)\s+(?:the\s+)?(?:hand\s+)?(?:gesture\s+(?:mode|control)|camera\s+(?:tracking|vision)?)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="gesture_control", args={"action": "stop"}, raw_text=raw_text)
        if re.search(r"\b(?:activate|start|enable)\s+(?:the\s+)?presentation\s+mode\b", lowered):
            return ParsedIntent(kind="tool", tool_name="gesture_control", args={"action": "presentation", "profile": "presentation"}, raw_text=raw_text)
        if re.search(r"\b(?:use\s+(?:my\s+)?hand\s+gestures\s+for\s+media(?:\s+control)?|activate\s+media\s+gestures)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="gesture_control", args={"action": "media", "profile": "media"}, raw_text=raw_text)
        if re.search(r"\b(?:enable|start|activate)\s+(?:the\s+)?virtual\s+mouse\b", lowered):
            return ParsedIntent(kind="tool", tool_name="gesture_control", args={"action": "mouse_on", "mouse_enabled": True}, raw_text=raw_text)
        if re.search(r"\b(?:disable|stop|pause|turn\s+off)\s+(?:the\s+)?virtual\s+mouse\b", lowered):
            return ParsedIntent(kind="tool", tool_name="gesture_control", args={"action": "mouse_off", "mouse_enabled": False}, raw_text=raw_text)
        if re.search(r"\b(?:activate\s+gesture\s+mode|control\s+(?:my\s+)?computer\s+using\s+hand\s+gestures|start\s+(?:hand\s+)?gesture\s+(?:control|mode)|enable\s+hand\s+gestures)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="gesture_control", args={"action": "start"}, raw_text=raw_text)

        # Separate Windows WASAPI Loopback System-Audio commands (explicit enable/disable & query)
        if re.search(r"\b(?:stop|disable|turn\s+off)\s+(?:listening\s+to\s+)?(?:the\s+)?system\s+audio\b", lowered):
            return ParsedIntent(kind="tool", tool_name="system_audio_control", args={"action": "stop"}, raw_text=raw_text)
        if re.search(r"\b(?:listen\s+to|start|enable|capture)\s+(?:the\s+)?(?:system|desktop|computer)\s+audio\b", lowered):
            return ParsedIntent(kind="tool", tool_name="system_audio_control", args={"action": "start"}, raw_text=raw_text)
        if re.search(r"\b(?:summarize|what\s+is\s+(?:the\s+)?speaker\s+saying|what\s+are\s+they\s+saying)\b.*\b(?:audio|speaker|playing|video)?\b", lowered) and "clipboard" not in lowered and "webpage" not in lowered:
            if any(w in lowered for w in ("speaker", "audio", "playing", "saying", "video", "youtube")):
                return ParsedIntent(kind="tool", tool_name="system_audio_query", args={"mode": "summarize"}, raw_text=raw_text)
        if re.search(r"\btranscribe\s+(?:the\s+)?(?:system\s+)?audio\b", lowered):
            return ParsedIntent(kind="tool", tool_name="system_audio_query", args={"mode": "transcribe"}, raw_text=raw_text)
        if re.search(r"\b(?:what\s+are\s+you\s+hearing|what\s+do\s+you\s+hear|is\s+(?:music|audio)\s+playing|what'?s\s+playing)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="system_audio_query", args={"mode": "status"}, raw_text=raw_text)

        # On-demand Screen Understanding (including natural error queries)
        if re.search(
            r"\b(?:look\s+at\s+(?:my\s+)?screen|what\s+(?:is\s+happening|error\s+is)\s+on\s+(?:my\s+)?screen|describe\s+(?:my\s+)?screen|inspect\s+(?:my\s+)?screen|what(?:'s|\s+is)\s+this\s+error|explain\s+this\s+error)\b",
            lowered,
        ):
            return ParsedIntent(kind="tool", tool_name="inspect_screen", args={"question": text}, raw_text=raw_text)

        # Conversational memory recall: yesterday
        if "yesterday" in lowered and any(w in lowered for w in ("discuss", "talk", "chat", "say", "conversation")):
            return ParsedIntent(kind="tool", tool_name="recall_memory", args={"scope": "yesterday"}, raw_text=raw_text)

        # Explicit remember & memory correction: "remember that..." / "actually my ... is ..."
        rem_match = re.match(r"^(?:remember(?:\s+that)?|update\s+memory(?:\s+that)?|actually)\s+(.+)$", text, flags=re.IGNORECASE)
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

        # Natural battery check: "How much battery do I have?"
        if re.search(r"\b(battery|charge level|power status)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="check_battery", raw_text=raw_text)

        if re.search(r"\b(wifi|wi-fi)\s+(status|connected|connection|network)?\b", lowered) or lowered in {"check wifi", "check wi-fi", "wifi status"}:
            return ParsedIntent(kind="tool", tool_name="check_wifi", raw_text=raw_text)

        if re.search(r"\bbluetooth\s*(status|devices)?\b", lowered):
            return ParsedIntent(kind="tool", tool_name="check_bluetooth", raw_text=raw_text)

        if re.search(r"\b(open\s+task\s+manager|launch\s+task\s+manager|show\s+task\s+manager)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="open_task_manager", raw_text=raw_text)

        if re.search(r"\b(lock\s+windows|lock\s+my\s+pc|lock\s+computer|lock\s+screen)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="lock_windows", raw_text=raw_text)

        if re.search(r"\b(sleep\s+(?:my\s+)?(?:pc|computer)|put\s+(?:the\s+)?(?:pc|computer)\s+to\s+sleep)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="power_action", args={"action": "sleep"}, raw_text=raw_text)

        if re.search(r"\b(restart\s+(?:my\s+)?(?:pc|computer)|reboot\s+(?:my\s+)?(?:pc|computer))\b", lowered):
            return ParsedIntent(kind="tool", tool_name="power_action", args={"action": "restart"}, raw_text=raw_text)

        if re.search(r"\b(show\s+(?:the\s+)?desktop|minimize\s+all\s+windows)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="show_desktop", raw_text=raw_text)

        if re.search(r"\b(what time|what'?s\s+the\s+time|what\s+is\s+the\s+time|tell\s+me\s+the\s+time|current time|today'?s date|what day is|date and time)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="current_datetime", raw_text=raw_text)

        if re.search(r"\b(how\s+is\s+my\s+system\s+performing|system\s+performance)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="system_performance", args={"focus": "general"}, raw_text=raw_text)
        if re.search(r"\b(why\s+is\s+(?:my\s+)?(?:laptop|pc|computer|system)\s+(?:slow|lagging)|diagnose\s+performance)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="system_performance", args={"focus": "slow"}, raw_text=raw_text)
        if re.search(r"\b(which\s+(?:apps?|applications?|processes)\s+are\s+(?:consuming|using)\s+(?:the\s+)?most\s+(?:memory|ram)|top\s+memory\s+processes)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="system_performance", args={"focus": "memory"}, raw_text=raw_text)

        if re.search(r"\b(system info|system information|ram|memory usage|cpu|specs)\b", lowered) and "remember" not in lowered:
            return ParsedIntent(kind="tool", tool_name="system_info", raw_text=raw_text)

        if re.search(r"\b(storage|disk space|free space|available space)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="storage_info", raw_text=raw_text)

        # Routines & multi-step macros
        if re.search(r"\b(morning brief|daily brief|status brief)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="run_routine", args={"routine_name": "morning_brief"}, raw_text=raw_text)
        if re.search(r"\b(system health|health check|diagnostics)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="run_routine", args={"routine_name": "system_health"}, raw_text=raw_text)
        if re.search(r"\b(focus mode|deep work)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="run_routine", args={"routine_name": "focus_mode"}, raw_text=raw_text)
        if re.search(r"\b(dev workspace|coding mode|work mode|development mode)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="run_routine", args={"routine_name": "dev_workspace"}, raw_text=raw_text)
        if re.search(r"\b(meeting mode|start meeting)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="run_routine", args={"routine_name": "meeting_mode"}, raw_text=raw_text)
        if re.search(r"\bstudy\s+mode\b", lowered):
            return ParsedIntent(kind="tool", tool_name="run_routine", args={"routine_name": "study_mode"}, raw_text=raw_text)
        if re.search(r"\bgood\s+night\b", lowered):
            return ParsedIntent(kind="tool", tool_name="run_routine", args={"routine_name": "good_night"}, raw_text=raw_text)

        # Lecture & 5-minute system audio summaries
        if re.search(r"\b(listen\s+to\s+(?:this\s+)?lecture|record\s+lecture\s+audio)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="system_audio_control", args={"action": "start", "duration_seconds": 300}, raw_text=raw_text)
        if re.search(r"\b(summarize|what\s+did\s+the\s+(?:teacher|speaker)\s+say)\b.*\b(last\s+five\s+minutes|lecture|audio|neural|speaker|said)\b", lowered) or "last five minutes" in lowered:
            return ParsedIntent(kind="tool", tool_name="system_audio_query", args={"mode": "summarize", "question": text}, raw_text=raw_text)
        if re.search(r"\b(continue\s+playing|resume\s+playback)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="media_control", args={"action": "play_pause"}, raw_text=raw_text)
        if re.search(r"\b(what\s+(?:app|program)\s+is\s+(?:playing|producing)\s+audio|active\s+media\s+session|what\s+song\s+app)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="active_media_session", args={}, raw_text=raw_text)

        # Brightness controls
        br_m = re.match(r"^(?:set|change|make)?\s*brightness\s+(?:to\s+)?(\d{1,3}%?|up|down|higher|lower)$", lowered)
        if br_m or re.search(r"\b(increase\s+brightness|brightness\s+up|brighter|decrease\s+brightness|brightness\s+down|dim\s+screen)\b", lowered):
            tgt = br_m.group(1) if br_m else ("up" if any(w in lowered for w in ("increase", "up", "brighter")) else "down")
            return ParsedIntent(kind="tool", tool_name="adjust_brightness", args={"target": tgt}, raw_text=raw_text)

        # Shutdown (CONFIRM_REQUIRED inside ToolManager)
        if re.search(r"\b(shut\s*down\s+(?:my\s+)?(?:pc|computer|windows))\b", lowered):
            return ParsedIntent(kind="tool", tool_name="power_action", args={"action": "shutdown"}, raw_text=raw_text)

        # Conversational web follow-ups: "open the second result" / "summarize it"
        ord_map = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}
        res_m = re.match(r"^(?:open|click)\s+(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|\d+)\s+(?:search\s+)?(?:result|link)$", lowered)
        if res_m:
            raw_i = res_m.group(1)
            idx = ord_map.get(raw_i, int(raw_i) if raw_i.isdigit() else 1)
            return ParsedIntent(kind="tool", tool_name="open_search_result", args={"index": idx}, raw_text=raw_text)
        if lowered in {"summarize it", "summarize this", "summarize the page", "summarize this page"}:
            return ParsedIntent(kind="tool", tool_name="summarize_webpage", args={"url": ""}, raw_text=raw_text)

        # UI Automation & OCR
        if re.search(r"\b(read\s+screen\s+text|ocr\s+(?:the\s+)?screen|read\s+visible\s+text)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="screen_ocr", args={}, raw_text=raw_text)
        if re.search(r"\b(list|read|show)\s+(?:ui\s+)?(?:controls|buttons|menus)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="list_ui_controls", args={}, raw_text=raw_text)
        click_m = re.match(r"^click\s+(?:the\s+|button\s+)?(.+)$", text.rstrip("."), flags=re.IGNORECASE)
        if click_m and "result" not in lowered:
            return ParsedIntent(kind="tool", tool_name="click_ui_control", args={"control_name": click_m.group(1).strip()}, raw_text=raw_text)
        type_m = re.match(r"^type\s+[\"']?(.+?)[\"']?(?:\s+into\s+(.+))?$", text.rstrip("."), flags=re.IGNORECASE)
        if type_m:
            return ParsedIntent(kind="tool", tool_name="type_ui_control", args={"text": type_m.group(1), "control_name": (type_m.group(2) or "").strip()}, raw_text=raw_text)

        # Forget memory & custom voice shortcuts
        forget_m = re.match(r"^forget\s+(?:about\s+|my\s+)?(.+)$", text.rstrip("."), flags=re.IGNORECASE)
        if forget_m:
            return ParsedIntent(kind="tool", tool_name="forget_memory", args={"query": forget_m.group(1).strip()}, raw_text=raw_text)
        cc_m = re.match(r"^when\s+i\s+say\s+[\"']?(.+?)[\"']?,\s+(.+)$", text.rstrip("."), flags=re.IGNORECASE)
        if cc_m:
            return ParsedIntent(kind="tool", tool_name="custom_command_manage", args={"action": "add", "trigger": cc_m.group(1).strip(), "command": cc_m.group(2).strip()}, raw_text=raw_text)

        # Productivity: daily plan, pending tasks, relative tomorrow reminder, calendar
        if re.search(r"\b(what\s+should\s+i\s+work\s+on\s+today|daily\s+plan|today'?s\s+plan|my\s+schedule\s+today|schedule\s+for\s+today)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="daily_plan", args={}, raw_text=raw_text)
        if re.search(r"\b(read|show|list)\s+(?:my\s+)?pending\s+tasks\b", lowered):
            return ParsedIntent(kind="tool", tool_name="todo_manage", args={"action": "list"}, raw_text=raw_text)
        if re.search(r"\bremind\s+me\s+tomorrow\b", lowered):
            msg_part = re.sub(r"^remind\s+me\s+tomorrow\s*(?:to)?\s*", "", text, flags=re.IGNORECASE).strip() or "Tomorrow reminder"
            return ParsedIntent(kind="tool", tool_name="set_alarm", args={"time_text": "09:00 AM", "message": msg_part}, raw_text=raw_text)
        if re.search(r"\b(show|list|what'?s\s+on)\s+(?:my\s+)?calendar\b", lowered):
            return ParsedIntent(kind="tool", tool_name="calendar_events", args={"action": "list"}, raw_text=raw_text)
        if re.search(r"\b(?:available|free)\s+(?:meeting\s+)?(?:times|slots)|when\s+am\s+i\s+free\b", lowered):
            day_hint = "tomorrow" if "tomorrow" in lowered else "today"
            return ParsedIntent(kind="tool", tool_name="calendar_events", args={"action": "available", "start_time": day_hint}, raw_text=raw_text)

        # Email draft composition (never auto-sends mail)
        draft_m = re.match(
            r"^(?:prepare|write|compose|create)\s+(?:an?\s+)?email\s+draft(?:\s+to\s+([^\s,]+(?:@[^\s,]+)?))?(?:\s+(?:about|regarding|subject)\s+(.+))?$",
            text.rstrip("."),
            flags=re.IGNORECASE,
        )
        if draft_m or re.match(r"^draft\s+(?:an?\s+)?email(?:\s+(?:to|about)\s+(.+))?$", text.rstrip("."), flags=re.IGNORECASE):
            if draft_m:
                to_v = (draft_m.group(1) or "").strip()
                subj_v = (draft_m.group(2) or "Email Draft").strip()
            else:
                alt = re.match(r"^draft\s+(?:an?\s+)?email(?:\s+(?:to|about)\s+(.+))?$", text.rstrip("."), flags=re.IGNORECASE)
                to_v = ""
                subj_v = (alt.group(1) if alt and alt.group(1) else "Email Draft").strip()
            return ParsedIntent(kind="tool", tool_name="compose_email_draft", args={"to": to_v, "subject": subj_v}, raw_text=raw_text)

        # Latest PDF / project folder / duplicate files / contextual follow-ups
        if re.search(r"\bopen\s+(?:the\s+)?latest\s+(pdf|docx|pptx|xlsx|txt|md)\b", lowered):
            ext_found = re.search(r"\bopen\s+(?:the\s+)?latest\s+(pdf|docx|pptx|xlsx|txt|md)\b", lowered).group(1)  # type: ignore[union-attr]
            return ParsedIntent(kind="tool", tool_name="open_latest_file", args={"extension": ext_found, "open_now": True}, raw_text=raw_text)
        if re.match(r"^open\s+(?:my\s+)?project\s+folder$", lowered):
            return ParsedIntent(kind="tool", tool_name="open_project_folder", args={}, raw_text=raw_text)
        dup_m = re.match(r"^(?:find|scan(?:\s+for)?)\s+duplicate\s+files(?:\s+in\s+(?:my\s+)?(.+))?$", text.rstrip("."), flags=re.IGNORECASE)
        if dup_m:
            return ParsedIntent(kind="tool", tool_name="find_duplicates", args={"folder_path": (dup_m.group(1) or "").strip()}, raw_text=raw_text)
        if re.match(r"^move\s+(?:these|the|this)\s+files?\s+(?:in)?to\s+(?:that|the)\s+folder$", lowered):
            return ParsedIntent(kind="tool", tool_name="__context_move_files__", args={}, raw_text=raw_text)
        if lowered in {"open it", "open that", "open that file"}:
            return ParsedIntent(kind="tool", tool_name="__context_open_it__", args={}, raw_text=raw_text)

        # Software development mode intents
        if re.search(r"\binspect\s+(?:my\s+)?(?:current\s+)?project\b", lowered):
            return ParsedIntent(kind="tool", tool_name="inspect_project", args={}, raw_text=raw_text)
        if re.search(r"\brun\s+(?:its\s+|project\s+)?tests\b", lowered):
            return ParsedIntent(kind="tool", tool_name="run_project_tests", args={}, raw_text=raw_text)
        if re.search(r"\bexplain\s+(?:the\s+)?failed\s+test\b", lowered):
            return ParsedIntent(kind="tool", tool_name="explain_failed_test", args={}, raw_text=raw_text)
        if re.search(r"\bprepare\s+(?:a\s+)?git\s+commit\b", lowered):
            return ParsedIntent(kind="tool", tool_name="prepare_git_commit", args={}, raw_text=raw_text)
        if re.search(r"\b(list|show)\s+(?:my\s+)?routines\b", lowered):
            return ParsedIntent(kind="tool", tool_name="routine_manage", args={"action": "list"}, raw_text=raw_text)

        # Countdown timers & reminders: "remind me in 5 minutes to drink water"
        rem_timer = re.match(
            r"^(?:remind\s+me\s+in|set\s+(?:a\s+)?timer\s+for)\s+(\d+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)(?:\s+(?:to|for)\s+(.+))?$",
            text.rstrip("."),
            flags=re.IGNORECASE,
        )
        if rem_timer:
            amount = int(rem_timer.group(1))
            unit = rem_timer.group(2).lower()
            mult = 3600 if unit.startswith("h") else (60 if unit.startswith("m") else 1)
            msg = (rem_timer.group(3) or f"{amount} {unit} timer finished").strip()
            return ParsedIntent(
                kind="tool",
                tool_name="set_reminder",
                args={"seconds": amount * mult, "message": msg},
                raw_text=raw_text,
            )

        # Media playback controls
        if re.search(r"\b(pause music|pause media|pause video|play music|resume music|resume media|play pause)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="media_control", args={"action": "play_pause"}, raw_text=raw_text)
        if re.search(r"\b(next song|next track|skip song|skip track)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="media_control", args={"action": "next"}, raw_text=raw_text)
        if re.search(r"\b(previous song|previous track|prev track)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="media_control", args={"action": "previous"}, raw_text=raw_text)

        # Screenshot & clipboard
        if re.search(r"\b(take\s+(?:a\s+)?screenshot|capture\s+(?:the\s+)?screen|screenshot)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="take_screenshot", args={}, raw_text=raw_text)
        if re.search(r"\b(read\s+clipboard|show\s+clipboard|what'?s\s+on\s+(?:my\s+)?clipboard)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="read_clipboard", args={}, raw_text=raw_text)

        # Window listing & state management
        if re.search(r"\b(list|show|what)\s+(?:open\s+)?windows(?:\s+are\s+open)?\b", lowered):
            return ParsedIntent(kind="tool", tool_name="list_windows", args={}, raw_text=raw_text)
        win_ctrl = re.match(r"^(minimize|maximize|restore)\s+(?:window\s+)?(.+)$", text.rstrip("."), flags=re.IGNORECASE)
        if win_ctrl:
            return ParsedIntent(
                kind="tool",
                tool_name="window_control",
                args={"action": win_ctrl.group(1).lower(), "title": win_ctrl.group(2).strip()},
                raw_text=raw_text,
            )

        # Organize folder preview-first vs direct organize
        if re.search(r"\borganize\b.*\b(preview|propose|proposed|show\s+me.*first|dry\s*run)\b", lowered):
            target_f = "downloads" if "downloads" in lowered else ("documents" if "documents" in lowered else "desktop")
            return ParsedIntent(kind="tool", tool_name="preview_organize_folder", args={"path": target_f}, raw_text=raw_text)

        # Organize folder (DANGEROUS -> requires PIN + confirmation)
        org_match = re.match(r"^organize\s+(?:my\s+)?(desktop|documents|downloads)$", lowered)
        if org_match:
            return ParsedIntent(kind="tool", tool_name="organize_folder", args={"path": org_match.group(1)}, raw_text=raw_text)

        # Natural volume controls: "Make the volume a little lower", "Lower the volume", etc.
        if re.search(r"\b(mute|unmute)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="adjust_volume", args={"direction": "mute"}, raw_text=raw_text)
        if re.search(r"\b(volume up|increase volume|louder|turn up|raise(?: the)? volume)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="adjust_volume", args={"direction": "up"}, raw_text=raw_text)
        if re.search(r"\b(volume down|decrease volume|quieter|lower(?: the)? volume|volume (?:a little )?lower|turn down)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="adjust_volume", args={"direction": "down"}, raw_text=raw_text)

        # Natural active app close: "Close the application I am currently using."
        if re.search(r"\bclose\s+(?:the\s+)?(?:active|current)\s+(?:app|application|window)\b|\bclose\s+the\s+application\s+i\s+am\s+(?:currently\s+)?using\b", lowered):
            return ParsedIntent(kind="tool", tool_name="close_active_window", args={}, raw_text=raw_text)

        # Browser tab controls
        if re.search(r"\b(open\s+(?:a\s+)?new\s+tab|new\s+browser\s+tab)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="browser_tab_control", args={"action": "new_tab"}, raw_text=raw_text)
        if re.search(r"\bclose\s+(?:this\s+|current\s+)?(?:browser\s+)?tab\b", lowered):
            return ParsedIntent(kind="tool", tool_name="browser_tab_control", args={"action": "close_tab"}, raw_text=raw_text)
        if re.search(r"\bnext\s+(?:browser\s+)?tab\b", lowered):
            return ParsedIntent(kind="tool", tool_name="browser_tab_control", args={"action": "next_tab"}, raw_text=raw_text)
        if re.search(r"\bprevious\s+(?:browser\s+)?tab\b", lowered):
            return ParsedIntent(kind="tool", tool_name="browser_tab_control", args={"action": "previous_tab"}, raw_text=raw_text)

        # Natural clipboard intelligence
        if re.search(r"\bexplain\s+(?:the\s+)?code\b.*\bclipboard\b|\bexplain\s+copied\s+code\b", lowered):
            return ParsedIntent(kind="tool", tool_name="explain_clipboard_code", args={"question": text}, raw_text=raw_text)
        if re.search(r"\b(clean\s+(?:this|the)\s+text.*professional|rewrite.*professionally|correct\s+grammar(?:\s+of\s+clipboard)?)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="transform_clipboard", args={"mode": "rewrite", "question": text}, raw_text=raw_text)
        if re.search(r"\b(convert\s+copied\s+text.*notes|structured\s+notes\s+from\s+clipboard)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="transform_clipboard", args={"mode": "notes", "question": text}, raw_text=raw_text)
        if re.search(r"\bsummarize\s+(?:what\s+i\s+copied|(?:the\s+)?clipboard)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="summarize_clipboard", args={}, raw_text=raw_text)
        if re.search(r"\bpaste\b", lowered) and len(lowered.split()) <= 4:
            return ParsedIntent(kind="tool", tool_name="paste_clipboard", args={}, raw_text=raw_text)

        # Natural project finder: "Find my Java project" -> open/find project
        proj_find = re.match(r"^(?:find|locate|open|launch)\s+(?:my\s+)?(.+?)\s+project$", text.rstrip("."), flags=re.IGNORECASE)
        if proj_find:
            return ParsedIntent(kind="tool", tool_name="open_project_vscode", args={"project_name": proj_find.group(1).strip()}, raw_text=raw_text)

        # Natural largest files finder: "Find the largest files in downloads" / "on my D drive"
        large_m = re.search(r"\blargest\s+files(?:\s+(?:in|on)(?:\s+my)?\s+(.+))?$", text.rstrip("."), flags=re.IGNORECASE)
        if large_m:
            loc = (large_m.group(1) or "").strip()
            return ParsedIntent(kind="tool", tool_name="find_largest_files", args={"search_root": loc} if loc else {}, raw_text=raw_text)

        # Filtered smart file intelligence (size, modified this week, language programs, topic PDFs, backup, unsafe scan)
        size_m = re.search(r"\bfiles\s+larger\s+than\s+(\d+(?:\.\d+)?)\s*(mb|gb)\b", lowered)
        if size_m:
            val_mb = float(size_m.group(1)) * (1024.0 if size_m.group(2) == "gb" else 1.0)
            return ParsedIntent(kind="tool", tool_name="find_files_filtered", args={"min_size_mb": val_mb}, raw_text=raw_text)
        week_m = re.search(r"\b(java|python|py|pdf|word|excel|markdown)\s+(?:programs?|files?|documents?)?\s*modified\s+(?:this\s+week|recently)\b", lowered)
        if week_m or re.search(r"\brecently\s+modified\s+files\b", lowered):
            ext_map = {"java": "java", "python": "py", "py": "py", "pdf": "pdf", "word": "docx", "excel": "xlsx", "markdown": "md"}
            ext_val = ext_map.get(week_m.group(1), "") if week_m else ""
            return ParsedIntent(kind="tool", tool_name="find_files_filtered", args={"extension": ext_val, "modified_within_days": 7}, raw_text=raw_text)
        topic_pdf = re.match(r"^(?:find|search)\s+pdfs?\s+(?:related\s+to|about|on)\s+(.+)$", text.rstrip("."), flags=re.IGNORECASE)
        if topic_pdf:
            return ParsedIntent(kind="tool", tool_name="find_files_filtered", args={"extension": "pdf", "query": topic_pdf.group(1).strip()}, raw_text=raw_text)
        if re.search(r"\b(?:scan|check|detect)\s+(?:for\s+)?(?:unsafe|risky|suspicious)\s+files\b", lowered):
            return ParsedIntent(kind="tool", tool_name="scan_unsafe_files", args={}, raw_text=raw_text)
        backup_m = re.match(r"^(?:back\s*up|backup|create\s+(?:a\s+)?backup\s+(?:of|for))\s+(.+)$", text.rstrip("."), flags=re.IGNORECASE)
        if backup_m:
            return ParsedIntent(kind="tool", tool_name="create_backup", args={"source": backup_m.group(1).strip()}, raw_text=raw_text)

        # Study assistant intents (viva, MCQs, line-by-line code, revision plan)
        viva_m = re.search(r"\b(?:prepare|generate|create)\s+(?:(\d+)\s+)?viva\s+questions(?:\s+from\s+(?:this\s+)?(?:pdf|document|notes)\s*(.*))?$", text.rstrip("."), flags=re.IGNORECASE)
        if viva_m:
            return ParsedIntent(kind="tool", tool_name="study_assist", args={"mode": "viva_questions", "count": int(viva_m.group(1) or 10), "topic_or_path": (viva_m.group(2) or "").strip()}, raw_text=raw_text)
        mcq_m = re.search(r"\b(?:prepare|generate|create)\s+(?:(\d+)\s+)?mcqs?(?:\s+from\s+(.*))?$", text.rstrip("."), flags=re.IGNORECASE)
        if mcq_m:
            return ParsedIntent(kind="tool", tool_name="study_assist", args={"mode": "mcq", "count": int(mcq_m.group(1) or 10), "topic_or_path": (mcq_m.group(2) or "").strip()}, raw_text=raw_text)
        if re.search(r"\bexplain\s+(?:this\s+)?(?:\w+\s+)?(?:program|code)\s+line\s+by\s+line\b", lowered):
            return ParsedIntent(kind="tool", tool_name="study_assist", args={"mode": "explain_code_lines"}, raw_text=raw_text)
        if re.search(r"\b(?:create|make|prepare)\s+(?:a\s+)?(?:revision|study)\s+(?:plan|schedule)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="study_assist", args={"mode": "study_plan", "topic_or_path": text}, raw_text=raw_text)

        # Presentation generator: "prepare a presentation explaining neural networks"
        pres_m = re.match(r"^(?:prepare|create|make|generate)\s+(?:a\s+)?(?:powerpoint\s+|pptx\s+)?presentation\s+(?:explaining|about|on)\s+(.+)$", text.rstrip("."), flags=re.IGNORECASE)
        if pres_m:
            topic = pres_m.group(1).strip()
            slug = re.sub(r"[^a-zA-Z0-9]+", "_", topic.lower()).strip("_") or "presentation"
            return ParsedIntent(
                kind="tool",
                tool_name="create_report",
                args={
                    "output_path": f"Presentations/{slug}.pptx",
                    "title": topic.title(),
                    "body": f"{topic.title()} Overview\nCore fundamentals and terminology.\n\nArchitecture & Workflow\nKey components, mechanics, and real-world applications.",
                },
                raw_text=raw_text,
            )

        # Email inbox OAuth routes
        if re.search(r"\b(check|summarize|read)\s+(?:my\s+)?(?:inbox|emails?|unread\s+emails?)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="email_inbox", args={"action": "summarize"}, raw_text=raw_text)
        email_q = re.match(r"^search\s+(?:my\s+)?(?:inbox|emails?)\s+(?:for\s+)?(.+)$", text.rstrip("."), flags=re.IGNORECASE)
        if email_q:
            return ParsedIntent(kind="tool", tool_name="email_inbox", args={"action": "search", "query": email_q.group(1).strip()}, raw_text=raw_text)

        # Extension search: "find pdf files"
        ext_m = re.match(r"^(?:find|list|show)\s+(\.?\w{1,6})\s+files(?:\s+in\s+(.+))?$", lowered)
        if ext_m:
            args_ext: Dict[str, Any] = {"extension": ext_m.group(1)}
            if ext_m.group(2):
                args_ext["search_root"] = ext_m.group(2)
            return ParsedIntent(kind="tool", tool_name="find_by_extension", args=args_ext, raw_text=raw_text)

        # Empty temp folder (requires confirmation)
        if re.search(r"\b(empty|clean|clear)\s+(?:the\s+)?(?:temp|temporary)\s+(?:files|folder|folders)\b", lowered):
            return ParsedIntent(kind="tool", tool_name="empty_temp_folders", args={}, raw_text=raw_text)

        # Productivity: alarm, reminders, to-do list, search history
        alarm_m = re.match(r"^set\s+(?:an\s+)?alarm\s+(?:for|at)\s+([0-9:apmAPM\s]+?)(?:\s+(?:for|to|labeled)\s+(.+))?$", text.rstrip("."), flags=re.IGNORECASE)
        if alarm_m:
            return ParsedIntent(kind="tool", tool_name="set_alarm", args={"time_text": alarm_m.group(1).strip(), "message": (alarm_m.group(2) or "Alarm").strip()}, raw_text=raw_text)
        if re.search(r"\b(read|list|show)\s+(?:my\s+)?(?:active\s+)?reminders\b", lowered):
            return ParsedIntent(kind="tool", tool_name="list_reminders", args={}, raw_text=raw_text)
        todo_add = re.match(r"^(?:add\s+(.+?)\s+to\s+(?:my\s+)?to-?do(?:\s+list)?|to-?do\s*:\s*(.+))$", text.rstrip("."), flags=re.IGNORECASE)
        if todo_add:
            return ParsedIntent(kind="tool", tool_name="todo_manage", args={"action": "add", "item": (todo_add.group(1) or todo_add.group(2)).strip()}, raw_text=raw_text)
        if re.search(r"\b(show|list|read)\s+(?:my\s+)?to-?do(?:\s+list)?\b", lowered):
            return ParsedIntent(kind="tool", tool_name="todo_manage", args={"action": "list"}, raw_text=raw_text)
        hist_m = re.match(r"^search\s+(?:conversation\s+|chat\s+)?history\s+(?:for\s+)?(.+)$", text.rstrip("."), flags=re.IGNORECASE)
        if hist_m:
            return ParsedIntent(kind="tool", tool_name="search_history", args={"query": hist_m.group(1).strip()}, raw_text=raw_text)
        apps_m = re.match(r"^search\s+(?:for\s+)?installed\s+apps?(?:\s+matching\s+|\s+for\s+)?(.*)$", lowered)
        if apps_m:
            return ParsedIntent(kind="tool", tool_name="search_apps", args={"query": apps_m.group(1).strip()}, raw_text=raw_text)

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
            folder_args: Dict[str, Any] = {"path": folder_match.group(1).strip()}
            if folder_match.group(2):
                folder_args["parent"] = folder_match.group(2)
            return ParsedIntent(
                kind="tool",
                tool_name="create_folder",
                args=folder_args,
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

        # Read / summarize approved document
        read_doc_m = re.match(r"^(?:read|open|show)\s+(?:the\s+)?document\s+(.+)$", text, flags=re.IGNORECASE)
        if read_doc_m:
            return ParsedIntent(kind="tool", tool_name="read_document", args={"path": read_doc_m.group(1).strip().rstrip(".")}, raw_text=raw_text)
        sum_doc_m = re.match(r"^summarize\s+(?:the\s+)?document\s+(.+)$", text, flags=re.IGNORECASE)
        if sum_doc_m:
            return ParsedIntent(kind="tool", tool_name="summarize_document", args={"path": sum_doc_m.group(1).strip().rstrip(".")}, raw_text=raw_text)

        # Summarize webpage
        sum_match = re.match(r"^summarize\s+(?:webpage|page|url|website)?\s*(https?://\S+|\S+\.\S+)$", text, flags=re.IGNORECASE)
        if sum_match:
            return ParsedIntent(kind="tool", tool_name="summarize_webpage", args={"url": sum_match.group(1).strip()}, raw_text=raw_text)

        # Find files ("find my resume", "locate file budget.xlsx", "search files for notes")
        find_match = re.match(
            r"^(?:find|locate|search\s+files\s+for)\s+(?:my\s+|the\s+|a\s+)?(?:file|folder)?\s*(?:called|named\s+)?(.+)$",
            text.rstrip("."),
            flags=re.IGNORECASE,
        )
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
