"""Application entry point for JARVIS Desktop AI Assistant (GUI, tray, and headless modes)."""

from __future__ import annotations

import argparse
import ctypes
import getpass
import logging
import sys
from pathlib import Path

from config.settings import setup_logging
from core.assistant import JarvisAssistant
from core.auth import AuthRequest
from core.permissions import PermissionRequest

_SINGLE_INSTANCE_MUTEX = "Local\\JarvisDesktopSingleInstanceMutex"


def _acquire_single_instance_lock():
    """Prevent duplicate JARVIS background instances on Windows using a named mutex."""
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.CreateMutexW(None, False, _SINGLE_INSTANCE_MUTEX)
        last_err = kernel32.GetLastError()
        ERROR_ALREADY_EXISTS = 183
        if last_err == ERROR_ALREADY_EXISTS:
            if handle:
                kernel32.CloseHandle(handle)
            return None
        return handle
    except AttributeError:
        return True


def _run_headless_cli(assistant: JarvisAssistant) -> int:
    """Interactive text fallback when running without GUI or inspecting commands."""
    def cli_confirm(req: PermissionRequest) -> bool:
        ans = input(f"[CONFIRM {req.level.value.upper()}] {req.summary} ({req.risk_reason}) [y/N]: ").strip().lower()
        return ans in {"y", "yes"}

    def cli_auth(req: AuthRequest) -> str | None:
        hint = " (or type 'hello' for Windows Hello)" if req.allow_windows_hello else ""
        try:
            entered = getpass.getpass(f"[AUTH REQUIRED] {req.reason}{hint}\nPIN: ")
        except Exception:
            return None
        if not entered.strip():
            return None
        if entered.strip().lower() == "hello" and req.allow_windows_hello:
            return "__WINDOWS_HELLO__"
        return entered

    assistant.bind_ui_callbacks(on_confirmer=cli_confirm, on_auth_challenge=cli_auth)
    print("JARVIS Desktop (Headless CLI mode). Commands: 'pin', 'reset stop', 'lock', 'exit'.")
    try:
        while True:
            try:
                user_text = input("You> ").strip()
            except EOFError:
                break
            if user_text.lower() in {"exit", "quit"}:
                break
            if user_text.lower() == "pin":
                cur = getpass.getpass("Current PIN (blank if first setup): ").strip() or None
                new = getpass.getpass("New PIN (min 4 chars): ").strip()
                _, msg = assistant.auth.configure_pin(new, current_pin=cur)
                print(f"JARVIS> {msg}")
                continue
            if user_text.lower() in {"reset stop", "reset emergency stop"}:
                _, msg = assistant.reset_emergency_stop()
                print(f"JARVIS> {msg}")
                continue
            if user_text.lower() == "lock":
                assistant.auth.lock_session()
                print("JARVIS> Session locked.")
                continue
            if not user_text:
                continue
            outcome = assistant.process_user_text(user_text, speak_reply=False)
            print(f"JARVIS> {outcome.reply}")
    finally:
        assistant.shutdown()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="JARVIS Personal Windows AI Assistant")
    parser.add_argument("--minimized", action="store_true", help="Start minimized in system tray.")
    parser.add_argument("--headless", action="store_true", help="Run interactive text CLI without PySide6 HUD.")
    args = parser.parse_args()

    logger = setup_logging(logging.INFO)
    lock_handle = _acquire_single_instance_lock()
    if lock_handle is None:
        logger.info("Another JARVIS Desktop instance is already running.")
        return 0

    assistant = JarvisAssistant()
    if args.headless:
        return _run_headless_cli(assistant)

    try:
        from PySide6.QtWidgets import QApplication
        from interface.main_window import JarvisMainWindow
    except ImportError as exc:
        logger.warning("PySide6 unavailable (%s); falling back to headless CLI mode.", exc)
        return _run_headless_cli(assistant)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    window = JarvisMainWindow(assistant=assistant, start_minimized=args.minimized)
    if not args.minimized:
        window.show()
    exit_code = app.exec()
    assistant.shutdown()
    return int(exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
