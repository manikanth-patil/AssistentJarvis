"""Security tests for salted PIN hashing, lockout, Windows Hello hook, and 3-tier authorization."""

import json
from dataclasses import replace

from config.settings import ConfigManager
from core.assistant import JarvisAssistant
from core.auth import PinAuthManager
from core.permissions import PermissionLevel, PermissionManager
from core.security_monitor import SecurityMonitor
from memory.memory_manager import MemoryManager


def test_salted_pin_hashing_and_lockout(tmp_path):
    now = [1000.0]
    monitor = SecurityMonitor(log_path=tmp_path / "sec.log")
    auth = PinAuthManager(
        auth_file=tmp_path / "auth.json",
        security_monitor=monitor,
        reauth_ttl_seconds=60,
        time_fn=lambda: now[0],
    )

    ok, _ = auth.configure_pin("4829")
    assert ok is True

    raw = json.loads((tmp_path / "auth.json").read_text(encoding="utf-8"))
    assert raw["algo"] in {"scrypt", "pbkdf2_sha256"}
    assert "4829" not in json.dumps(raw)
    assert len(raw["salt"]) >= 16

    # Reject wake-word / voice-only authentication
    voice_res = auth.authenticate_voice_only()
    assert voice_res.ok is False

    # Lock session and trigger lockout after 5 wrong attempts
    auth.lock_session()
    assert auth.is_session_unlocked() is False
    for _ in range(5):
        bad = auth.verify_pin("0000")
        assert bad.ok is False
    assert auth.lockout_remaining_seconds() > 0

    # Even the correct PIN is blocked during active lockout
    blocked = auth.verify_pin("4829")
    assert blocked.ok is False

    # Advance clock past lockout window -> valid PIN succeeds
    now[0] += 60.0
    good = auth.verify_pin("4829")
    assert good.ok is True
    assert auth.is_session_unlocked() is True
    assert any(ev.event_type == "AUTH_LOCKOUT" for ev in monitor.get_recent_events())


def test_windows_hello_and_reauth_for_dangerous_actions(tmp_path):
    monitor = SecurityMonitor(log_path=tmp_path / "sec.log")
    auth = PinAuthManager(
        auth_file=tmp_path / "auth.json",
        security_monitor=monitor,
        hello_verifier=lambda _reason: (True, "Verified"),
    )
    auth.configure_pin("9876")
    auth.lock_session()

    perms = PermissionManager(
        confirmer=lambda _req: True,
        auth_manager=auth,
        security_monitor=monitor,
        require_auth_for_restricted=True,
    )

    # Restricted action denied without challenge handler when locked
    denied_ok, _ = perms.authorize("open_application", PermissionLevel.RESTRICTED, "open chrome")
    assert denied_ok is False

    # Windows Hello challenge unlocks restricted action
    auth.set_challenge_handler(lambda _req: "__WINDOWS_HELLO__")
    ok_r, _ = perms.authorize("open_application", PermissionLevel.RESTRICTED, "open chrome")
    assert ok_r is True

    # Dangerous action forces fresh reauth: wrong PIN fails even though session was unlocked
    auth.set_challenge_handler(lambda _req: "1111")
    ok_d_fail, _ = perms.authorize("move_item", PermissionLevel.DANGEROUS, "move file")
    assert ok_d_fail is False

    # Dangerous action succeeds only when BOTH fresh auth and confirmer approve
    auth.set_challenge_handler(lambda _req: "9876")
    ok_d_pass, _ = perms.authorize("move_item", PermissionLevel.DANGEROUS, "move file")
    assert ok_d_pass is True


def test_security_settings_change_requires_auth(tmp_path):
    cfg = ConfigManager(settings_path=tmp_path / "settings.json", secret_path=tmp_path / "key.dpapi")
    mem = MemoryManager(db_path=tmp_path / "jarvis.db")
    monitor = SecurityMonitor(log_path=tmp_path / "sec.log")
    auth = PinAuthManager(auth_file=tmp_path / "auth.json", security_monitor=monitor)
    auth.configure_pin("2468")
    auth.lock_session()

    assistant = JarvisAssistant(config_manager=cfg, memory_manager=mem, security_monitor=monitor, auth_manager=auth)
    assistant.bind_ui_callbacks(on_auth_challenge=lambda _req: "0000")

    updated = replace(assistant.settings, approved_directories=[str(tmp_path)])
    msg = assistant.reload_settings(updated)
    assert msg is not None and "blocked" in msg.lower()
    assert assistant.settings.approved_directories != [str(tmp_path)]
    assistant.shutdown()
