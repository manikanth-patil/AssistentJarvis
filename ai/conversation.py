"""Short-term conversation buffer for multi-turn Gemini calls."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List


@dataclass
class ConversationTurn:
    role: str  # "user" | "assistant"
    content: str
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class ConversationBuffer:
    """Maintains bounded short-term dialogue history for context continuity."""

    def __init__(self, max_turns: int = 20) -> None:
        self.max_turns = max(2, max_turns)
        self._turns: List[ConversationTurn] = []

    def add_turn(self, role: str, content: str) -> None:
        cleaned = content.strip()
        if not cleaned:
            return
        if role not in ("user", "assistant"):
            raise ValueError(f"Unsupported role: {role}")
        self._turns.append(ConversationTurn(role=role, content=cleaned))
        while len(self._turns) > self.max_turns:
            self._turns.pop(0)

    def get_turns(self) -> List[ConversationTurn]:
        return list(self._turns)

    def to_gemini_contents(self) -> List[Dict[str, object]]:
        contents: List[Dict[str, object]] = []
        for turn in self._turns:
            gemini_role = "model" if turn.role == "assistant" else "user"
            contents.append({"role": gemini_role, "parts": [{"text": turn.content}]})
        return contents

    def clear(self) -> None:
        self._turns.clear()
