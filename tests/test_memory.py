"""Tests for SQLite conversation history, yesterday recall, deduplicated memory, and secret blocking."""

import datetime

from memory.memory_manager import MemoryManager


def test_memory_persistence_deduplication_and_delete(tmp_path):
    db_file = tmp_path / "jarvis_test.db"
    mem = MemoryManager(db_path=db_file)

    ok1, _ = mem.remember("current project", "Alpha", category="preference")
    ok2, _ = mem.remember("current project", "Jarvis Desktop", category="preference")
    assert ok1 and ok2

    recalled = mem.recall(query="project")
    assert len(recalled) == 1
    assert recalled[0].value == "Jarvis Desktop"

    assert mem.delete_memory(recalled[0].id) is True
    assert mem.recall(query="project") == []


def test_yesterday_conversation_recall(tmp_path):
    db_file = tmp_path / "jarvis_test.db"
    mem = MemoryManager(db_path=db_file)

    yesterday = datetime.datetime.now() - datetime.timedelta(days=1)
    today = datetime.datetime.now()

    assert mem.save_message("user", "We planned the audio pipeline.", timestamp=yesterday) is True
    assert mem.save_message("assistant", "We selected sounddevice for ARM64.", timestamp=yesterday) is True
    assert mem.save_message("user", "Today's prompt", timestamp=today) is True

    y_msgs = mem.get_messages_for_date(yesterday.date())
    assert len(y_msgs) == 2
    assert "audio pipeline" in y_msgs[0].content


def test_secret_filtering_prevents_storing_credentials(tmp_path):
    db_file = tmp_path / "jarvis_test.db"
    mem = MemoryManager(db_path=db_file)

    ok_key, msg = mem.remember("gemini", "AIzaSyD1234567890ABCDEFGHIJKLMNOPQ", category="preference")
    assert ok_key is False
    assert "Refused" in msg

    ok_pw, _ = mem.remember("note", "my password is supersecret", category="preference")
    assert ok_pw is False

    assert mem.save_message("user", "Here is my token: ghp_1234567890abcdefghij123456") is False
    assert mem.recall() == []
