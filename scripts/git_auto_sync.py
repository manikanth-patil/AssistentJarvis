import os
import time
import subprocess
import logging
from pathlib import Path
from urllib.request import urlopen

REPO_PATH = Path("D:/kanmani")
LOG_FILE = REPO_PATH / "scripts/git_auto_sync.log"
PID_FILE = REPO_PATH / "scripts/git_auto_sync.pid"

logging.basicConfig(
    filename=str(LOG_FILE),
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)

def log(msg):
    print(msg)
    logging.info(msg)

def check_internet():
    try:
        urlopen("https://github.com", timeout=3)
        return True
    except Exception:
        return False

def run_git_cmd(args):
    try:
        result = subprocess.run(
            ["git"] + args,
            cwd=str(REPO_PATH),
            capture_output=True,
            text=True,
            timeout=45
        )
        return result.returncode == 0, result.stdout.strip() + "\n" + result.stderr.strip()
    except Exception as e:
        return False, str(e)

def get_current_branch():
    success, out = run_git_cmd(["rev-parse", "--abbrev-ref", "HEAD"])
    if success and out:
        return out.splitlines()[0].strip()
    return "master"

def sync_repo():
    os.chdir(str(REPO_PATH))

    success, out = run_git_cmd(["status", "--porcelain"])
    if not success:
        log(f"Git status failed: {out}")
        return

    lines = [line.strip() for line in out.splitlines() if line.strip()]
    real_changes = []
    for line in lines:
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            fpath = parts[1].strip('"')
            if any(ex in fpath for ex in ["app/build", ".gradle", "build", ".idea/workspace.xml", "scripts/git_auto_sync.log", "scripts/git_auto_sync.pid", ".env", "local.properties", "*.tmp"]):
                continue
            real_changes.append(fpath)

    if not real_changes:
        return

    log(f"Detected changes in {len(real_changes)} files. Staging...")

    success, out = run_git_cmd(["add", "-A"])
    if not success:
        log(f"Git add failed: {out}")
        return

    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    commit_msg = f"Auto-update Jarvis: {timestamp}"
    success, out = run_git_cmd(["commit", "-m", commit_msg])
    if not success:
        log(f"Git commit failed: {out}")
        return

    log(f"Committed successfully: {commit_msg}")

    branch = get_current_branch()
    log(f"Active branch: {branch}")

    if not check_internet():
        log("No internet connection detected (offline environment). Local commit created successfully and queued for push.")
        return

    log(f"Reconciling remote history with git pull --rebase origin {branch}...")
    success_pull, pull_out = run_git_cmd(["pull", "--rebase", "origin", branch])
    if not success_pull:
        log(f"Pull rebase note/error: {pull_out}. Aborting rebase to preserve local state.")
        run_git_cmd(["rebase", "--abort"])

    backoff = 2
    for attempt in range(1, 4):
        log(f"Pushing to origin {branch} (attempt {attempt}/3)...")
        success, out = run_git_cmd(["push", "origin", branch])
        if success:
            log("Successfully pushed to GitHub!")
            return
        else:
            log(f"Push failed (attempt {attempt}): {out}")
            if attempt < 3:
                time.sleep(backoff)
                backoff *= 2
            else:
                log("Max push attempts reached. Will retry on next change.")

def main():
    pid_path = PID_FILE
    if pid_path.exists():
        try:
            old_pid = int(pid_path.read_text().strip())
            res = subprocess.run(["tasklist", "/fi", f"PID eq {old_pid}"], capture_output=True, text=True)
            if str(old_pid) in res.stdout:
                log(f"Another instance of git_auto_sync.py (PID {old_pid}) is already running. Exiting.")
                return
        except Exception:
            pass

    pid_path.write_text(str(os.getpid()))
    log(f"Jarvis Git Auto-Sync Daemon started (PID {os.getpid()}).")

    ignore_dirs = {".git", "build", ".gradle", ".idea"}

    def scan_files():
        files = {}
        for p in REPO_PATH.rglob("*"):
            if p.is_file():
                if any(part in ignore_dirs for part in p.parts):
                    continue
                if p.suffix == ".tmp":
                    continue
                try:
                    files[p] = p.stat().st_mtime
                except Exception:
                    pass
        return files

    last_checked_mtime = scan_files()
    debounce_timer = 0

    try:
        while True:
            time.sleep(3)
            current_files = scan_files()

            changed = False
            if set(last_checked_mtime.keys()) != set(current_files.keys()):
                changed = True
            else:
                for p, mt in current_files.items():
                    if last_checked_mtime.get(p) != mt:
                        changed = True
                        break

            last_checked_mtime = current_files

            if changed:
                debounce_timer = time.time() + 5

            if debounce_timer > 0 and time.time() >= debounce_timer:
                debounce_timer = 0
                sync_repo()

    except Exception as e:
        log(f"Error in sync loop: {e}")
    finally:
        if pid_path.exists():
            try:
                pid_path.unlink()
            except Exception:
                pass

if __name__ == "__main__":
    main()
