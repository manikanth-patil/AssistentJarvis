# JARVIS — Background-First Personal AI Desktop Assistant

A compact, background-first Windows 11 personal AI desktop assistant built in Python (`D:\JarvisDesktop`) with native Windows ARM64 compatibility (Snapdragon X / Samsung Galaxy Book 4 Edge), Google Gemini multi-turn intelligence, local voice wake-word/STT/TTS, allowlisted computer automation, once-per-session PIN authentication, live background task activity tracking, and full Windows system tray operation.

> **Project separation:** This desktop assistant lives exclusively in `D:\JarvisDesktop` and does **not** touch the Android project in `D:\kanmani`.

---

## Background-First Experience, Voice & Local Gesture Vision

- **Minimal Futuristic Floating Assistant:** Draggable, resizable frameless obsidian-glass window showing the large animated AI orb, fluid audio wave, compact command/response card, live automation task activity only when active, command input (`Ctrl+K`), and 5 essential controls (**Mic**, **Camera**, **System Audio**, **Settings**, **Stop**).
- **Local Camera & Hand Gesture Control (`vision/`):** Uses ARM64-native `PySide6.QtMultimedia` (Windows Media Foundation) + `onnxruntime` / pure-`numpy` fallback without requiring x64-only `mediapipe` or `opencv-python` wheels. Supports 12 gestures (`OPEN_PALM`, `CLOSED_FIST`, `THUMB_UP`, `THUMB_DOWN`, `INDEX_POINT`, `PINCH`, `TWO_FINGERS`, `THREE_FINGERS`, `SWIPE_LEFT`, `SWIPE_RIGHT`, `HAND_RAISED` held 2s, `HAND_REMOVED`), optional smoothed virtual mouse + click/drag/scroll, Presentation Mode, Media Mode, and an unmistakable **● CAMERA LIVE** indicator. Camera frames stay in RAM only (zero disk recordings, never uploaded to Gemini).
- **System Tray First:** Closing or minimizing hides the window into the Windows System Tray while keeping background wake-word detection, microphone listening, reminders, and active automations running.
- **Voice Visibility & Task Controls:**
  - `"JARVIS, minimize yourself."` — Hides the floating window to the tray while keeping background voice listening active.
  - `"JARVIS, show yourself."` — Restores the floating assistant window cleanly without re-asking for your PIN.
  - `"JARVIS, pause/resume/stop the current task."` — Pauses, resumes, or cancels active background operations.
  - `"JARVIS, lock yourself."` — Explicitly locks the authenticated session.
- **Once-Per-Session PIN Authentication:** Authenticate once when launching JARVIS (via salted `scrypt` PIN or Windows Hello). Normal commands (`open Chrome`, `search`, `take a screenshot`, `read approved files`, `media controls`) execute without repeated PIN prompts and stay unlocked across tray minimize/restore until explicit lock or exit. Destructive actions require explicit confirmation, and protected security/key changes verify freshly.

---

## Architecture

```text
D:\JarvisDesktop
├── main.py                       # Single-instance mutex, GUI/tray & headless CLI entrypoint
├── requirements.txt              # Windows ARM64-prioritized dependencies
├── config/settings.py            # JSON preferences, Windows DPAPI encrypted API key, secret-redacting logger
├── ai/
│   ├── gemini_client.py          # HTTPS Google Gemini REST client (gemini-2.5-flash)
│   ├── conversation.py           # Short-term multi-turn conversation buffer
│   └── prompts.py                # Assistant persona & tool-planner prompts
├── voice/
│   ├── audio_manager.py          # sounddevice 16kHz capture, RMS metering, TTS anti-feedback cooldown
│   ├── wake_word.py              # Genuine wake-word monitor (openwakeword ONNX or SAPI keyword grammar)
│   ├── speech_recognition.py     # Local STT (faster-whisper -> pywhispercpp -> Windows SAPI dictation)
│   └── text_to_speech.py         # Piper / Windows SAPI5 / pyttsx3 TTS with voice/rate/volume & interrupt
├── automation/
│   ├── applications.py           # Launch apps, switch windows, controlled graceful close
│   ├── files.py                  # Find files/folders, create+verify, read (.txt/.md/.py/.json/.csv/.pdf), move/copy/rename
│   ├── windows_control.py        # Volume/mute, battery, system specs, storage, date/time, ms-settings
│   ├── browser.py                # Open URLs, Google search, webpage text extraction & summary
│   └── developer_tools.py        # Open projects in VS Code, explain/debug code, allowlisted git/pytest checks
├── core/
│   ├── assistant.py              # Central coordinator + HKCU Windows startup registration
│   ├── intent_parser.py          # Fast deterministic local command & memory router
│   ├── nexus_events.py           # Real-time backend event bus, pipeline node states & cancellation
│   ├── system_monitor.py         # psutil + safe Windows hardware telemetry (honest N/A fallback)
│   ├── workflow_engine.py        # Visual Workflow Studio allowlisted node engine & JSON persistence
│   ├── task_planner.py           # Multi-step Gemini JSON planner + post-execution verification
│   ├── tool_manager.py           # Strict allowlist registry (never runs arbitrary AI shell strings)
│   └── permissions.py            # Confirmation gate for destructive/sensitive actions
├── memory/
│   ├── database.py               # SQLite schema (messages, user_memory, task_audit with duration_ms)
│   └── memory_manager.py         # Date-based chat recall, deduplicated facts, secret blocking
├── vision/
│   ├── camera_manager.py         # ARM64 QtMultimedia camera discovery, local RAM capture & teardown
│   ├── hand_tracking.py          # ONNX / optional MediaPipe / ARM64 contour fallback hand tracker
│   ├── gesture_recognition.py    # 12 gestures, temporal smoothing, cooldowns & 2s arming hold
│   ├── virtual_mouse.py          # Calibrated pointer smoothing, pinch click/drag, 2-finger scroll
│   └── gesture_controller.py     # Mapped actions, presentation mode, audit log & Emergency Stop
├── interface/
│   ├── assistant_window.py       # Minimal floating assistant UI, orb hero, cursor overlay & tray
│   ├── main_window.py            # Exports JarvisMainWindow = JarvisFloatingWindow
│   ├── hud_logic.py              # Pure-Python palette, state mapping & performance profiles
│   ├── theme.py                  # Frosted glass QSS styling helpers
│   ├── hud_widgets.py            # Fluid harmonic AudioWaveformWidget & spatial glass helpers
│   ├── orb.py                    # Volumetric QPainter animated AI orb across 9 states
│   └── settings.py               # Modal Settings dialog (PIN, DPAPI key, voice, approved folders, audit)
└── tests/                        # Automated pytest suite (including test_background_session.py)
```

---

## Setup on Windows 11 ARM64 (Python 3.12)

> **Python Version Requirement:** **Python 3.12 (Windows ARM64)** is required for prebuilt binary wheels (`PySide6`, `numpy`, `sounddevice`, `onnxruntime`).

1. **Create and activate a Python 3.12 virtual environment:**

   ```cmd
   cd /d D:\JarvisDesktop
   py -3.12 -m venv .venv
   .venv\Scripts\activate
   ```

2. **Upgrade pip and install core ARM64-compatible packages:**

   ```cmd
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

   **Optional voice packages & ARM64 wheel notes:**
   - `openwakeword`, `faster-whisper`, and `pywhispercpp` are optional and commented out in `requirements.txt` because `tflite-runtime`/`ctranslate2` may lack Windows ARM64 wheels on some Python 3.12 setups.
   - If a microphone, wake-word engine, TTS voice, or Windows Hello is missing on your PC, JARVIS logs a warning and degrades gracefully to **typed-command / push-to-talk mode** without crashing.

3. **Run the automated test suite:**

   ```cmd
   pytest -v
   ```

4. **Launch JARVIS:**

   - **Full HUD & System Tray:**
     ```cmd
     python main.py
     ```
   - **Visual Orb Debug State Simulator (`JARVIS_DEBUG=1`):**
     ```cmd
     set JARVIS_DEBUG=1 && python main.py
     ```
   - **Start minimized in the System Tray:**
     ```cmd
     python main.py --minimized
     ```
   - **Headless CLI mode:**
     ```cmd
     python main.py --headless
     ```

---

## First-Run PIN Setup & Recovery

- On first launch, JARVIS displays **Create Your JARVIS PIN** (4+ characters, stored as a salted `scrypt` hash in `data/auth_pin.json`).
- On subsequent launches, JARVIS prompts **once** to unlock the application session (via PIN or Windows Hello). Once authenticated, normal operations (`open Chrome`, `search`, `screenshot`, `read approved files`, `media controls`) execute without repeated PIN prompts and remain unlocked across minimizing to and restoring from the Windows System Tray.
- Repeated wrong PINs display remaining attempts and enforce an escalating cooldown lockout after 5 failures.
- **Forgotten PIN Reset:** There is no backdoor recovery. To reset a forgotten PIN, completely close JARVIS and delete `data\auth_pin.json`, then restart JARVIS to create a new PIN.
- Destructive operations (`CONFIRMATION REQUIRED`) request explicit approval, and `PROTECTED` changes (PIN change, security settings, API key changes, Emergency Stop reset) still require fresh verification.

---

## Gemini API Key Security

- Do **not** commit or hardcode your Gemini API key anywhere in the repository.
- Open **Settings -> Gemini AI Brain** in the JARVIS HUD to paste your key. It is encrypted with **Windows DPAPI** (`CryptProtectData` tied to your Windows user account) and stored outside Git in `data/gemini_key.dpapi`.
- Alternatively, set the `GEMINI_API_KEY` environment variable before launching `main.py`.
- `SecretRedactor` scrubs API keys from logs (`logs/jarvis.log`), and `MemoryManager` refuses to store passwords, tokens, or API keys in SQLite.

---

## Known Limitations

- The Application PIN protects **JARVIS tool execution** (files, apps, settings changes)—it does not isolate JARVIS from malware already running inside your Windows user session.
- Wake-word detection and voice recognition are **not** authentication; sensitive operations still prompt for PIN/Windows Hello + explicit confirmation.
- On-device `openwakeword` or `faster-whisper` require compatible Windows ARM64 wheels if enabled; otherwise Windows native `System.Speech` / typed commands are used.

---

## Safety & Permission Model

JARVIS operates through a **strict tool allowlist** (`core/tool_manager.py`) and never executes arbitrary AI-generated shell commands. See [SECURITY.md](SECURITY.md) for full details on:
- Salted `scrypt` Application PIN authentication and optional Windows Hello verification (`core/auth.py`).
- Three-tier authorization (`SAFE`, `RESTRICTED`, `DANGEROUS`, `BLOCKED`) requiring interactive confirmation and fresh reauthentication before destructive operations (`core/permissions.py`).
- Approved-directory path confinement (`automation/files.py`), SSRF/TLS checks (`automation/browser.py`, `ai/gemini_client.py`), prompt-injection defenses (`core/prompt_guard.py`), security audit logs (`logs/security_events.log`), and the **Emergency Stop** kill switch (`core/security_monitor.py`).

---

## Background Execution Notes

- Wake-word monitoring stays active while the app is open or minimized to the Windows system tray.
- Wake-word detection does **not** run when the application is completely closed or when Windows locks the screen / blocks microphone privacy access.
- Enabling **Start JARVIS automatically with Windows** in Settings registers `pythonw.exe main.py --minimized` under `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run`.

---

## Git Push Helper

Once your `origin` remote and tracking branch are configured, push changes safely (without force-pushing) using:

```cmd
D:\JarvisDesktop\scripts\git_push.cmd "Your commit message"
```
