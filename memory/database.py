"""SQLite storage layer for conversation history, long-term memory, and task audit logs."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

from config.settings import DB_FILE


class MemoryDatabase:
    """Thread-safe SQLite connection manager and schema bootstrapper."""

    def __init__(self, db_path: Path = DB_FILE) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        """Open a configured SQLite connection with row dictionary access."""
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def initialize(self) -> None:
        """Create required tables and indexes if absent."""
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    local_date TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_messages_local_date
                ON messages(local_date);

                CREATE TABLE IF NOT EXISTS user_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    memory_key TEXT NOT NULL,
                    memory_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(category, memory_key)
                );

                CREATE TABLE IF NOT EXISTS task_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    instruction TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS todos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 2,
                    due_date TEXT NOT NULL DEFAULT '',
                    done INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS custom_commands (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trigger_phrase TEXT NOT NULL UNIQUE,
                    action_text TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            # Safely migrate existing task_audit / todos tables.
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(task_audit)").fetchall()}
            if "duration_ms" not in cols:
                conn.execute("ALTER TABLE task_audit ADD COLUMN duration_ms INTEGER NOT NULL DEFAULT 0;")
            tcols = {row["name"] for row in conn.execute("PRAGMA table_info(todos)").fetchall()}
            if "priority" not in tcols:
                conn.execute("ALTER TABLE todos ADD COLUMN priority INTEGER NOT NULL DEFAULT 2;")
            if "due_date" not in tcols:
                conn.execute("ALTER TABLE todos ADD COLUMN due_date TEXT NOT NULL DEFAULT '';")
            conn.commit()
