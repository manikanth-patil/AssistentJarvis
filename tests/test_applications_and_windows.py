"""Tests for ApplicationController, WindowsController, BrowserController, and DeveloperTools."""

import datetime

from automation.applications import AppActionResult, ApplicationController
from automation.browser import BrowserController
from automation.developer_tools import DeveloperTools
from automation.files import FileManager
from automation.windows_control import WindowsController


def test_application_launcher_normalization():
    calls = []

    def fake_launcher(key, display_name, extra_args):
        calls.append((key, display_name, extra_args))
        return AppActionResult(True, f"Opening {display_name}.", target=key)

    apps = ApplicationController(launcher=fake_launcher)
    res1 = apps.open_application("Visual Studio Code")
    res2 = apps.open_application("Google Chrome")

    assert res1.ok and calls[0][0] == "vscode"
    assert res2.ok and calls[1][0] == "chrome"


def test_windows_datetime_and_storage():
    win = WindowsController()
    fixed_dt = datetime.datetime(2026, 5, 14, 9, 5, 0)
    dt_res = win.get_datetime_summary(now=fixed_dt)
    assert dt_res.ok is True
    assert "May 14, 2026" in dt_res.message

    storage = win.get_storage_info()
    assert storage.ok is True
    assert "GB free" in storage.message


def test_browser_and_developer_project_lookup(tmp_path):
    opened_urls = []
    browser = BrowserController(opener=lambda u: opened_urls.append(u) or True)
    s_res = browser.search_google("Windows 11 ARM64 Python")
    assert s_res.ok is True
    assert "google.com/search?q=" in opened_urls[0]

    proj_dir = tmp_path / "student_management_app"
    proj_dir.mkdir()
    launched = []
    apps = ApplicationController(
        launcher=lambda key, disp, args: launched.append((key, args)) or AppActionResult(True, f"Opening {disp}.")
    )
    dev = DeveloperTools(
        project_dirs_provider=lambda: [str(tmp_path)],
        app_controller=apps,
        file_manager=FileManager(approved_dirs_provider=lambda: [str(tmp_path)]),
    )
    dev_res = dev.open_project_in_vscode("student management project")
    assert dev_res.ok is True
    assert launched[0] == ("vscode", [str(proj_dir)])
