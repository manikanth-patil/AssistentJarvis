"""High-level memory manager with deduplication, date recall, and secret-storage guards."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from config.settings import DB_FILE
from memory.database import MemoryDatabase

# Patterns indicating credentials or API tokens that must never enter SQLite memory.
_SENSITIVE_VALUE_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"sk-[0-9A-Za-z\-_]{16,}"),
    re.compile(r"gh[pousr]_[0-9A-Za-z]{20,}"),
    re.compile(r"ya29\.[0-9A-Za-z\-_]{16,}"),
    re.compile(r"(?i)Bearer\s+[A-Za-z0-9\-._~+/]+=*"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)
_SENSITIVE_KEY_WORDS = (
    "password",
    "passphrase",
    "api key",
    "apikey",
    "x-goog-api-key",
    "secret key",
    "access token",
    "bearer token",
    "pin",
)


@dataclass
class TaskAuditRecord:
    """Persisted tool/automation audit record."""

    id: int
    instruction: str
    tool_name: str
    status: str
    detail: str
    duration_ms: int
    created_at: str


@dataclass
class MemoryEntry:
    """Long-term user memory item."""

    id: int
    category: str
    key: str
    value: str
    updated_at: str


@dataclass
class StoredMessage:
    """Persisted conversation message."""

    id: int
    role: str
    content: str
    local_date: str
    created_at: str


def contains_sensitive_secret(text: str) -> bool:
    """Detect whether text contains API keys, private keys, or credential assignments."""
    if not text:
        return False
    for pattern in _SENSITIVE_VALUE_PATTERNS:
        if pattern.search(text):
            return True
    lowered = text.lower()
    if any(word in lowered for word in _SENSITIVE_KEY_WORDS):
        if any(sep in lowered for sep in ("is ", "=", ":")):
            return True
    return False


class MemoryManager:
    """Manage short-term persistent chat history and deduplicated long-term user facts."""

    def __init__(self, db_path: Path = DB_FILE) -> None:
        self._db = MemoryDatabase(db_path=db_path)

    def save_message(
        self,
        role: str,
        content: str,
        timestamp: Optional[datetime.datetime] = None,
    ) -> bool:
        """Persist a chat message unless it appears to contain sensitive secrets."""
        cleaned = content.strip()
        if not cleaned or contains_sensitive_secret(cleaned):
            return False
        now = timestamp or datetime.datetime.now()
        with self._db.connect() as conn:
            conn.execute(
                "INSERT INTO messages (role, content, local_date, created_at) VALUES (?, ?, ?, ?)",
                (role.strip(), cleaned, now.strftime("%Y-%m-%d"), now.isoformat(timespec="seconds")),
            )
            conn.commit()
        return True

    def get_recent_messages(self, limit: int = 20) -> List[StoredMessage]:
        """Return the latest conversation turns in chronological order."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT id, role, content, local_date, created_at FROM messages ORDER BY id DESC LIMIT ?",
                (max(1, limit),),
            ).fetchall()
        items = [
            StoredMessage(
                id=int(r["id"]),
                role=str(r["role"]),
                content=str(r["content"]),
                local_date=str(r["local_date"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]
        items.reverse()
        return items

    def get_messages_for_date(self, target_date: datetime.date, limit: int = 40) -> List[StoredMessage]:
        """Return messages recorded on a specific calendar date (e.g., yesterday)."""
        date_str = target_date.strftime("%Y-%m-%d")
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT id, role, content, local_date, created_at FROM messages WHERE local_date = ? ORDER BY id ASC LIMIT ?",
                (date_str, max(1, limit)),
            ).fetchall()
        return [
            StoredMessage(
                id=int(r["id"]),
                role=str(r["role"]),
                content=str(r["content"]),
                local_date=str(r["local_date"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    def search_messages(self, query: str, limit: int = 20) -> List[StoredMessage]:
        """Search past conversation history for a keyword or phrase."""
        needle = query.strip()
        if not needle:
            return self.get_recent_messages(limit=limit)
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT id, role, content, local_date, created_at FROM messages WHERE content LIKE ? ORDER BY id DESC LIMIT ?",
                (f"%{needle}%", max(1, limit)),
            ).fetchall()
        items = [
            StoredMessage(
                id=int(r["id"]),
                role=str(r["role"]),
                content=str(r["content"]),
                local_date=str(r["local_date"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]
        items.reverse()
        return items

    def add_todo(self, title: str, priority: int = 2, due_date: str = "") -> tuple[bool, str]:
        cleaned = " ".join(title.strip().split())
        if not cleaned:
            return False, "Specify what to add to your to-do list."
        if contains_sensitive_secret(cleaned):
            return False, "Refused to store sensitive credentials in to-do list."
        prio = max(1, min(3, int(priority)))
        now = datetime.datetime.now().isoformat(timespec="seconds")
        with self._db.connect() as conn:
            conn.execute(
                "INSERT INTO todos (title, priority, due_date, done, created_at) VALUES (?, ?, ?, 0, ?)",
                (cleaned, prio, due_date.strip()[:30], now),
            )
            conn.commit()
        due_note = f" (due {due_date.strip()})" if due_date.strip() else ""
        return True, f"Added priority-{prio} task{due_note}: {cleaned}."

    def list_todos(self, include_done: bool = False) -> List[tuple[int, str, bool]]:
        sql = "SELECT id, title, done FROM todos" if include_done else "SELECT id, title, done FROM todos WHERE done = 0"
        with self._db.connect() as conn:
            rows = conn.execute(sql + " ORDER BY priority ASC, id ASC LIMIT 50").fetchall()
        return [(int(r["id"]), str(r["title"]), bool(r["done"])) for r in rows]

    def list_todos_detailed(self) -> List[dict]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT id, title, priority, due_date, done FROM todos WHERE done = 0 ORDER BY priority ASC, id ASC LIMIT 50"
            ).fetchall()
        return [dict(r) for r in rows]

    def forget_memory(self, query: str) -> tuple[bool, str]:
        """Delete user memories matching a key/topic ('Forget my previous project preference')."""
        needle = " ".join(query.strip().lower().split())
        if not needle:
            return False, "Specify what you want JARVIS to forget."
        with self._db.connect() as conn:
            cur = conn.execute(
                "DELETE FROM user_memory WHERE LOWER(memory_key) LIKE ? OR LOWER(memory_value) LIKE ?",
                (f"%{needle}%", f"%{needle}%"),
            )
            conn.commit()
            if cur.rowcount:
                return True, f"Removed {cur.rowcount} stored memory entry(s) matching '{query}'."
        return False, f"No stored memories matched '{query}'."

    def add_custom_command(self, trigger_phrase: str, action_text: str) -> tuple[bool, str]:
        trig = " ".join(trigger_phrase.strip().lower().split()).strip(" .?!")
        act = action_text.strip()
        if not trig or not act:
            return False, "Specify both trigger phrase and target command."
        if contains_sensitive_secret(f"{trig}: {act}"):
            return False, "Refused to save sensitive text inside custom commands."
        now = datetime.datetime.now().isoformat(timespec="seconds")
        with self._db.connect() as conn:
            conn.execute(
                "INSERT INTO custom_commands (trigger_phrase, action_text, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(trigger_phrase) DO UPDATE SET action_text=excluded.action_text, updated_at=excluded.updated_at",
                (trig, act, now),
            )
            conn.commit()
        return True, f"Saved custom command: '{trig}' -> '{act}'."

    def match_custom_command(self, user_phrase: str) -> Optional[str]:
        norm = " ".join(user_phrase.strip().lower().split()).strip(" .?!")
        if not norm:
            return None
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT action_text FROM custom_commands WHERE trigger_phrase = ?",
                (norm,),
            ).fetchone()
        return str(row["action_text"]) if row else None

    def complete_todo(self, title_or_id: str) -> tuple[bool, str]:
        cleaned = title_or_id.strip()
        with self._db.connect() as conn:
            if cleaned.isdigit():
                cur = conn.execute("UPDATE todos SET done = 1 WHERE id = ? AND done = 0", (int(cleaned),))
            else:
                cur = conn.execute("UPDATE todos SET done = 1 WHERE LOWER(title) LIKE ? AND done = 0", (f"%{cleaned.lower()}%",))
            conn.commit()
            if cur.rowcount:
                return True, f"Marked to-do item matching '{cleaned}' as completed."
        return False, f"No active to-do item matched '{cleaned}'."

    def remember(self, key: str, value: str, category: str = "preference") -> tuple[bool, str]:
        """Upsert a deduplicated long-term memory entry after credential filtering."""
        norm_key = " ".join(key.strip().lower().split())
        norm_cat = " ".join(category.strip().lower().split()) or "general"
        cleaned_val = value.strip()
        if not norm_key or not cleaned_val:
            return False, "Both memory key and value are required."
        if contains_sensitive_secret(f"{norm_key}: {cleaned_val}"):
            return False, "Refused to store passwords, API keys, or credentials in Jarvis memory."

        now = datetime.datetime.now().isoformat(timespec="seconds")
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO user_memory (category, memory_key, memory_value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(category, memory_key) DO UPDATE SET
                    memory_value = excluded.memory_value,
                    updated_at = excluded.updated_at
                """,
                (norm_cat, norm_key, cleaned_val, now),
            )
            conn.commit()
        return True, f"Remembered {norm_key}: {cleaned_val}"

    def recall(self, query: str = "", category: Optional[str] = None, limit: int = 20) -> List[MemoryEntry]:
        """Search or list stored long-term memories."""
        sql = "SELECT id, category, memory_key, memory_value, updated_at FROM user_memory"
        clauses = []
        params: List[object] = []
        if category:
            clauses.append("category = ?")
            params.append(category.strip().lower())
        if query.strip():
            like = f"%{query.strip().lower()}%"
            clauses.append("(LOWER(memory_key) LIKE ? OR LOWER(memory_value) LIKE ?)")
            params.extend([like, like])
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(max(1, limit))

        with self._db.connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [
            MemoryEntry(
                id=int(r["id"]),
                category=str(r["category"]),
                key=str(r["memory_key"]),
                value=str(r["memory_value"]),
                updated_at=str(r["updated_at"]),
            )
            for r in rows
        ]

    def delete_memory(self, memory_id: int) -> bool:
        """Delete a single stored long-term memory entry by ID."""
        with self._db.connect() as conn:
            cur = conn.execute("DELETE FROM user_memory WHERE id = ?", (memory_id,))
            conn.commit()
            return cur.rowcount > 0

    def clear_messages(self) -> None:
        """Clear saved conversation turns while leaving long-term preferences intact."""
        with self._db.connect() as conn:
            conn.execute("DELETE FROM messages")
            conn.commit()

    def build_context_summary(self, max_items: int = 8) -> str:
        """Format long-term preferences into a compact prompt snippet."""
        entries = self.recall(limit=max_items)
        if not entries:
            return ""
        lines = [f"- [{entry.category}] {entry.key}: {entry.value}" for entry in entries]
        return "\n".join(lines)

    def record_task_audit(
        self,
        instruction: str,
        tool_name: str,
        status: str,
        detail: str,
        duration_ms: int = 0,
    ) -> None:
        """Store an audit entry of executed desktop tools (secrets scrubbed)."""
        now = datetime.datetime.now().isoformat(timespec="seconds")
        safe_instruction = "[REDACTED]" if contains_sensitive_secret(instruction) else instruction[:300]
        safe_detail = "[REDACTED]" if contains_sensitive_secret(detail) else detail[:500]
        with self._db.connect() as conn:
            conn.execute(
                "INSERT INTO task_audit (instruction, tool_name, status, detail, duration_ms, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (safe_instruction, tool_name, status, safe_detail, max(0, int(duration_ms)), now),
            )
            conn.commit()

    def get_task_audit(self, limit: int = 100) -> List[TaskAuditRecord]:
        """Retrieve recent tool execution records in reverse chronological order."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT id, instruction, tool_name, status, detail, duration_ms, created_at FROM task_audit ORDER BY id DESC LIMIT ?",
                (max(1, limit),),
            ).fetchall()
        return [
            TaskAuditRecord(
                id=int(r["id"]),
                instruction=str(r["instruction"]),
                tool_name=str(r["tool_name"]),
                status=str(r["status"]),
                detail=str(r["detail"]),
                duration_ms=int(r["duration_ms"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]
