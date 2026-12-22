# JARVIS Desktop Security Architecture & Threat Model (`SECURITY.md`)

> **Honest Scope:** No desktop software running under an interactive user session is hacker-proof or invulnerable. JARVIS Desktop uses defense-in-depth to reduce risk when automating Windows tasks, while clearly documenting residual threats and configuration responsibilities.

---

## 1. Threat Model & Realistic Limitations

### Defended Threat Vectors
- **Casual physical access / voice spoofing:** Protected via salted Application PIN authentication, optional Windows Hello confirmation, timed session reauthentication, and an immediate Emergency Stop kill-switch.
- **Runaway or tricked AI tool calls (Prompt Injection):** Protected via `[UNTRUSTED_EXTERNAL_DATA]` boundary wrapping, injection signal scanning, strict JSON argument schema validation (`core/prompt_guard.py`), tool allowlisting (`core/tool_manager.py`), and interactive human confirmation for dangerous operations.
- **Unintended filesystem damage or secret exfiltration:** Protected via user-approved directory confinement (`automation/files.py`), path-traversal/UNC/ADS/env-expansion blocking, explicit protection of Windows system folders, browser credential stores, SSH/cloud keys, and JARVIS configuration/DPAPI secrets.
- **SSRF & insecure network transport:** `ai/gemini_client.py` enforces HTTPS with TLS >= 1.2 certificate verification; `automation/browser.py` blocks loopback, RFC1918 private networks, and link-local cloud metadata (`169.254.169.254`) before fetching webpages.
- **Shell/command injection:** Gemini cannot invoke raw `cmd.exe` or `powershell.exe` commands; SAPI TTS passes spoken strings via child process environment variables rather than script interpolation.

### Remaining Limitations (Not "Hacker-Proof")
1. **PIN Scope vs. Local Windows OS Account Boundary:** The JARVIS Application PIN protects **JARVIS tool execution** (`RESTRICTED` / `DANGEROUS` actions, Emergency Stop reset, and security settings)—it does **not** protect or isolate the underlying Windows OS user session. Because JARVIS runs as your normal Windows user account (never elevated), any software or attacker running inside that same Windows user session can read process memory, call DPAPI `CryptUnprotectData` as that user, or edit local Python files on disk.
2. **Wake Word / Voice Is Never Authentication:** Microphone voice commands and wake-word triggers are **never** treated as authentication (`PinAuthManager.authenticate_voice_only()` always rejects). Anyone near the microphone could trigger `SAFE` read-only queries (like checking time or battery) if wake-word detection is enabled; restricted/dangerous operations remain gated by PIN/Windows Hello + confirmation dialogs.
3. **TOCTOU Symlink / Junction Races:** Path checks validate resolved targets before file operations, though an unprivileged local attacker with write access inside an approved folder could attempt a concurrent symlink race between check and file open.
4. **LLM Nondeterminism:** Prompt-injection wrapping lowers risk, but no LLM prompt delimiter guarantees 100% immunity against novel indirect injections—which is why sensitive operations rely on deterministic Python validation, path confinement, PIN reauthentication, and UI confirmation instead of trusting the model alone.
5. **Supply Chain:** Compromised third-party PyPI packages execute inside the Python interpreter. Verify wheels and run `pip-audit` regularly.

---

## 2. Authentication (`core/auth.py`)

- **Salted Password Hashing:** Application PINs (4–64 chars) are hashed with per-user 16-byte `os.urandom(16)` salts using `hashlib.scrypt` (`n=16384, r=8, p=1, dklen=32`) and verified with constant-time `hmac.compare_digest`. Stored in `data/auth_pin.json` (excluded from Git).
- **PIN Reset Procedure:** If you forget your Application PIN, close JARVIS completely and delete `data\auth_pin.json`, then restart JARVIS to set a new PIN.
- **Brute-Force Lockout:** 5 consecutive failed PIN attempts trigger an exponential cooldown lockout (30s base doubling on repeated failures), show remaining attempts in the prompt, and emit `AUTH_LOCKOUT` security events.
- **Windows Hello Integration:** Supports `Windows.Security.Credentials.UI.UserConsentVerifier` verification when enabled on Windows 11. If unavailable or cancelled, JARVIS falls back cleanly to PIN verification—never bypassing authentication.
- **Wake-Word Non-Auth Policy:** `PinAuthManager.authenticate_voice_only()` explicitly rejects voice as authentication.
- **Reauthentication:** Once authenticated at session start, `NORMAL` actions do not re-prompt for a PIN (including across tray minimize/restore). `DANGEROUS` / `CONFIRM_REQUIRED` actions require explicit interactive confirmation, while `PROTECTED` changes (Emergency Stop reset, API key updates/removals, PIN rotation, and security settings) require **fresh** PIN/Windows Hello verification (`force_fresh=True`).

---

## 3. Command Authorization Tiers (`core/permissions.py`, `core/tool_manager.py`)

| Tier | Policy | Example Tools |
|---|---|---|
| **SAFE** | Allowed immediately; logged to audit stream | `check_battery`, `system_info`, `storage_info`, `current_datetime`, `adjust_volume`, `media_control`, `find_files`, `switch_window`, `recall_memory`, `debug_error`, `minimize_assistant`, `show_assistant`, `task_control` |
| **NORMAL / RESTRICTED** | Authenticated once per session (stays unlocked across tray minimize/restore); no repeat PIN prompts | `open_application`, `open_website`, `search_web`, `summarize_webpage`, `take_screenshot`, `create_folder`, `create_text_file`, `read_document`, `copy_item`, `open_project_vscode`, `explain_code`, `read_clipboard`, `run_dev_command`, `remember_fact` |
| **CONFIRMATION REQUIRED (`DANGEROUS`)** | Uses active authenticated session AND requires explicit interactive confirmation dialog | `close_application`, `rename_item`, `move_item`, `organize_folder`, overwriting existing files (`allow_overwrite=True`) |
| **PROTECTED** | Requires **fresh** PIN / Windows Hello verification | Rotate PIN, modify security settings / approved directories, update/remove Gemini DPAPI key, reset Emergency Stop |
| **BLOCKED** | Hard-denied at parser, planner, and tool layers | Disabling Windows Defender/Firewall/UAC, silent admin elevation, shell binaries (`cmd.exe`, `powershell.exe`, `regedit`), browser credential harvesting, SSRF private/metadata IPs |

---

## 4. Windows & Filesystem Protections

- **Least Privilege:** JARVIS runs strictly under normal user privileges (`main.py` has no manifest UAC elevation and never spawns `runas`).
- **Approved Directories Only:** `FileManager` confines file search, creation, reading, renaming, moving, copying, and organizing to `settings.approved_directories` (defaults: `Desktop`, `Documents`, `Downloads`; drive roots like `D:\` are rejected).
- **Protected Targets:** Always blocks `C:\Windows`, `Program Files`, `ProgramData`, `D:\JarvisDesktop\data`, `D:\JarvisDesktop\config`, `D:\kanmani`, `.ssh`, `.gnupg`, `.aws`, `.azure`, `.kube`, Chrome/Edge/Firefox profile directories, OS credential vaults, `.env*`, and `*.key`/`*.pem`/`*.pfx`/`*.dpapi`/`*.keystore` extensions.

---

## 5. API Key, Network & AI Security

- **DPAPI Storage:** Gemini API keys are encrypted with Windows DPAPI (`CryptProtectData`, user-scoped) in `data/gemini_key.dpapi` and never stored in plaintext config or SQLite memory.
- **Log & Memory Redaction:** `SecretRedactor` scrubs both message templates and formatting arguments (`record.args`, `exc_text`), while `MemoryManager.contains_sensitive_secret` blocks credentials from entering `data/jarvis_memory.db`.
- **TLS & No Local Server:** All Gemini calls require `https://` with `ssl.CERT_REQUIRED`, hostname checks, and TLS 1.2+. JARVIS exposes zero listening network ports.
- **Microphone Privacy:** Wake-word (`openwakeword` / SAPI grammar) and STT (`faster-whisper` / `pywhispercpp` / SAPI dictation) execute locally; raw microphone audio is never transmitted over the network.

---

## 6. Monitoring & Emergency Stop (`core/security_monitor.py`)

- Structured JSONL security events are logged to `logs/security_events.log` (max 2 MB x 5 rotated files) and viewable in **Settings -> Security Audit Events**.
- Clicking **EMERGENCY STOP** in the HUD, selecting it from the tray menu, or saying/typing `"emergency stop"` immediately halts wake-word monitoring, pauses the microphone, stops TTS playback, locks the authentication session, and blocks all tool calls until reset with PIN authentication.

---

## 7. Dependency Security Review & Safe Configuration Checklist

Reviewed `requirements.txt` for ARM64 desktop hygiene:
- Upgraded minimum `pypdf>=5.1.0` and `onnxruntime>=1.19.2` to avoid older parser/runtime CVEs; included `pip-audit>=2.7.0` for live environment vulnerability scanning (`run_command` was unavailable in this session to execute `pip-audit` directly).
- Avoided unmaintained/unsafe deserializers or Intel-only shims (`pickle`, `yaml.load`, `vosk`).

### Recommended Safe Setup Steps (Run in Windows CMD)
```cmd
cd /d D:\JarvisDesktop
.venv\Scripts\activate
pip install -r requirements.txt
pip-audit -r requirements.txt
pytest -v
python main.py
```
1. Open **Settings -> Security** and configure a strong Application PIN immediately.
2. Open **Settings -> Gemini AI Brain** and save your Gemini API key (encrypted via DPAPI).
3. Review **Approved File Roots** and add only folders you want JARVIS to manage.
