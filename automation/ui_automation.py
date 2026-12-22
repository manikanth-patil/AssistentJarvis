"""Windows UI Automation (System.Windows.Automation) and offline WinRT OCR integration."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Callable, List, Optional

from automation.windows_control import WindowsController
from memory.memory_manager import contains_sensitive_secret

logger = logging.getLogger("jarvis.automation.ui_automation")

_BLOCKED_CONTROL_KEYWORDS = (
    "password",
    "passcode",
    "pin",
    "defender",
    "firewall",
    "uac",
    "administrator",
)

CONSEQUENTIAL_UI_WORDS = (
    "send",
    "submit",
    "pay",
    "purchase",
    "buy",
    "checkout",
    "place order",
    "delete",
    "erase",
    "transfer",
    "confirm",
)


@dataclass
class UiActionResult:
    """Result from Windows UI Automation or OCR."""

    ok: bool
    message: str
    items: List[str] = field(default_factory=list)


def _powershell_exe() -> str:
    ps = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    if Path(ps).exists():
        return ps
    return shutil.which("powershell.exe") or ""


def is_consequential_control(name: str) -> bool:
    low = name.strip().lower()
    return any(w in low for w in CONSEQUENTIAL_UI_WORDS)


class WindowsUiAutomator:
    """Inspect accessible controls, perform offline OCR, and interact safely via UI Automation."""

    def __init__(
        self,
        windows: Optional[WindowsController] = None,
        ps_runner: Optional[Callable[[str, dict], tuple[int, str, str]]] = None,
    ) -> None:
        self._windows = windows or WindowsController()
        self._ps_runner = ps_runner

    def _run_ps(self, script: str, env_vars: Optional[dict] = None, timeout: int = 18) -> tuple[int, str, str]:
        if self._ps_runner is not None:
            return self._ps_runner(script, env_vars or {})
        if os.name != "nt":
            return 1, "", "Windows UI Automation requires Windows."
        ps = _powershell_exe()
        if not ps:
            return 1, "", "PowerShell runtime not found."
        env = os.environ.copy()
        if env_vars:
            for k, v in env_vars.items():
                env[str(k)] = str(v)
        proc = subprocess.run(
            [ps, "-NoProfile", "-STA", "-Command", script],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()

    def extract_screen_ocr(self) -> UiActionResult:
        """Capture current desktop on-demand and extract visible text offline using Windows OCR."""
        ok, png_bytes, msg, w, h = self._windows.capture_screenshot_bytes()
        if not ok:
            return UiActionResult(False, msg)

        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                tmp.write(png_bytes)
                tmp_path = Path(tmp.name)

            script = (
                "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
                "$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]; "
                "$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]; "
                "$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]; "
                "$file = [Windows.Storage.StorageFile]::GetFileFromPathAsync($env:JARVIS_OCR_PATH).GetAwaiter().GetResult(); "
                "$stream = $file.OpenAsync([Windows.Storage.FileAccessMode]::Read).GetAwaiter().GetResult(); "
                "$decoder = [Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream).GetAwaiter().GetResult(); "
                "$bmp = $decoder.GetSoftwareBitmapAsync().GetAwaiter().GetResult(); "
                "$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); "
                "if ($null -eq $engine) { Write-Output 'OCR_UNAVAILABLE'; exit 2 }; "
                "$res = $engine.RecognizeAsync($bmp).GetAwaiter().GetResult(); "
                "Write-Output $res.Text"
            )
            code, out, err = self._run_ps(script, {"JARVIS_OCR_PATH": str(tmp_path)}, timeout=25)
            if code != 0 or out == "OCR_UNAVAILABLE":
                return UiActionResult(False, err or "Windows OCR engine is unavailable for the active profile languages.")
            if not out:
                return UiActionResult(True, f"Scanned screen ({w}x{h}) via Windows OCR: no readable text detected.", items=[])
            lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
            return UiActionResult(True, f"Screen OCR ({w}x{h}):\n" + "\n".join(lines[:40]), items=lines[:40])
        except Exception as exc:
            return UiActionResult(False, f"Screen OCR failed: {exc}")
        finally:
            if tmp_path and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    def list_active_controls(self, max_items: int = 30) -> UiActionResult:
        """Read accessible buttons, menus, and input control names inside the foreground window."""
        script = (
            "Add-Type -AssemblyName UIAutomationClient; "
            "Add-Type -AssemblyName UIAutomationTypes; "
            "$focused = [System.Windows.Automation.AutomationElement]::FocusedElement; "
            "if ($null -eq $focused) { Write-Output 'NO_FOCUS'; exit 2 }; "
            "$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker; "
            "$win = $focused; "
            "while ($null -ne $win) { "
            "  $p = $walker.GetParent($win); "
            "  if ($null -eq $p -or $p -eq [System.Windows.Automation.AutomationElement]::RootElement) { break }; "
            "  $win = $p "
            "}; "
            "$all = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition); "
            "$count = 0; "
            "foreach ($el in $all) { "
            "  $name = ($el.Current.Name -replace '[\\r\\n]+', ' ').Trim(); "
            "  if ([string]::IsNullOrWhiteSpace($name)) { continue }; "
            "  $ctype = $el.Current.ControlType.ProgrammaticName -replace '^ControlType\\.', ''; "
            "  if ($ctype -in @('Button','MenuItem','Edit','CheckBox','TabItem','Hyperlink','ComboBox')) { "
            "    Write-Output ($ctype + ': ' + $name); "
            "    $count++; if ($count -ge "
            f"{max(5, min(60, int(max_items)))}"
            ") { break } "
            "  } "
            "}"
        )
        code, out, err = self._run_ps(script, timeout=18)
        if code != 0 or out == "NO_FOCUS":
            return UiActionResult(False, err or "No accessible foreground window element found.")
        items = [ln.strip() for ln in out.splitlines() if ln.strip()]
        if not items:
            return UiActionResult(True, "No named accessible buttons or inputs were exposed by the active window.", items=[])
        return UiActionResult(True, "Accessible UI controls:\n" + "\n".join(f"- {i}" for i in items), items=items)

    def click_control(self, control_name: str) -> UiActionResult:
        """Click an accessible UI button/menu item in the active foreground window using UI Automation."""
        cleaned = control_name.strip()
        if not cleaned:
            return UiActionResult(False, "Specify the name of the button or menu item to click.")
        low = cleaned.lower()
        if any(bad in low for bad in _BLOCKED_CONTROL_KEYWORDS):
            return UiActionResult(False, f"Clicking protected security/credential control '{cleaned}' is blocked.")

        script = (
            "Add-Type -AssemblyName UIAutomationClient; "
            "Add-Type -AssemblyName UIAutomationTypes; "
            "$focused = [System.Windows.Automation.AutomationElement]::FocusedElement; "
            "if ($null -eq $focused) { Write-Output 'ERR:No focused window.'; exit 2 }; "
            "$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker; "
            "$win = $focused; "
            "while ($null -ne $win) { $p = $walker.GetParent($win); if ($null -eq $p -or $p -eq [System.Windows.Automation.AutomationElement]::RootElement) { break }; $win = $p }; "
            "$targetName = $env:JARVIS_CTRL_NAME.ToLower(); "
            "$all = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition); "
            "foreach ($el in $all) { "
            "  $n = ($el.Current.Name -replace '[\\r\\n]+', ' ').Trim(); "
            "  if (-not $n) { continue }; "
            "  if ($n.ToLower().Contains($targetName)) { "
            "    if ($el.Current.IsPassword) { Write-Output 'ERR:Blocked password control.'; exit 3 }; "
            "    $pat = $null; "
            "    if ($el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pat)) { $pat.Invoke(); Write-Output ('CLICKED:' + $n); exit 0 }; "
            "    if ($el.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pat)) { $pat.Select(); Write-Output ('SELECTED:' + $n); exit 0 }; "
            "    if ($el.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$pat)) { $pat.Toggle(); Write-Output ('TOGGLED:' + $n); exit 0 }; "
            "  } "
            "}; "
            "Write-Output 'ERR:Control not found.'"
        )
        code, out, err = self._run_ps(script, {"JARVIS_CTRL_NAME": cleaned}, timeout=15)
        if code == 0 and out.startswith(("CLICKED:", "SELECTED:", "TOGGLED:")):
            return UiActionResult(True, f"Activated '{out.split(':', 1)[1]}' via Windows UI Automation.")
        return UiActionResult(False, out.replace("ERR:", "") or err or f"Could not activate control '{cleaned}'.")

    def type_into_control(self, text: str, control_name: str = "") -> UiActionResult:
        """Type non-secret text into an accessible Edit control via UI Automation ValuePattern."""
        if contains_sensitive_secret(text):
            return UiActionResult(False, "Refused to type credential or secret-like text automatically.")
        if any(bad in control_name.lower() for bad in _BLOCKED_CONTROL_KEYWORDS):
            return UiActionResult(False, "Blocked typing into password or security UI control.")

        script = (
            "Add-Type -AssemblyName UIAutomationClient; "
            "Add-Type -AssemblyName UIAutomationTypes; "
            "$el = [System.Windows.Automation.AutomationElement]::FocusedElement; "
            "if ($null -eq $el) { Write-Output 'ERR:No focused control.'; exit 2 }; "
            "$hint = ($env:JARVIS_CTRL_NAME).Trim().ToLower(); "
            "if ($hint) { "
            "  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker; $win = $el; "
            "  while ($null -ne $win) { $p = $walker.GetParent($win); if ($null -eq $p -or $p -eq [System.Windows.Automation.AutomationElement]::RootElement) { break }; $win = $p }; "
            "  $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit); "
            "  foreach ($c in $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)) { "
            "    if (($c.Current.Name + '').ToLower().Contains($hint)) { $el = $c; break } "
            "  } "
            "}; "
            "if ($el.Current.IsPassword) { Write-Output 'ERR:Cannot type into password fields.'; exit 3 }; "
            "$pat = $null; "
            "if ($el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pat)) { "
            "  $pat.SetValue($env:JARVIS_TYPE_TEXT); Write-Output ('TYPED:' + $el.Current.Name); exit 0 "
            "}; "
            "Write-Output 'ERR:Control does not support ValuePattern text input.'"
        )
        code, out, err = self._run_ps(script, {"JARVIS_CTRL_NAME": control_name, "JARVIS_TYPE_TEXT": text[:2000]}, timeout=15)
        if code == 0 and out.startswith("TYPED:"):
            target = out.split(":", 1)[1].strip() or control_name or "focused text field"
            return UiActionResult(True, f"Entered text into '{target}'.")
        return UiActionResult(False, out.replace("ERR:", "") or err or "Could not enter text into target control.")
