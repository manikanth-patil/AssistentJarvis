"""Safe Windows file and directory operations with path confinement, traversal blocks, and verification."""

from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from config.settings import APP_DIR
from core.security_monitor import SecurityMonitor

logger = logging.getLogger("jarvis.automation.files")

_TEXT_EXTENSIONS = {".txt", ".md", ".py", ".json", ".csv", ".log", ".yaml", ".yml", ".ini", ".toml", ".xml"}
_MAX_READ_CHARS = 12000

_BLOCKED_FILENAMES = {
    ".env",
    ".git-credentials",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "id_rsa",
    "id_ed25519",
    "ntuser.dat",
    "authorized_keys",
    "known_hosts",
    "gemini_key.dpapi",
    "auth_pin.json",
    "settings.json",
    "jarvis_memory.db",
}

_BLOCKED_EXTENSIONS = {".key", ".pem", ".pfx", ".p12", ".kdbx", ".dpapi", ".keystore", ".jks"}

_PROTECTED_SUBPATH_FRAGMENTS = (
    r"\windows",
    r"\program files",
    r"\program files (x86)",
    r"\programdata",
    r"\appdata\local\google\chrome",
    r"\appdata\local\microsoft\edge",
    r"\appdata\roaming\mozilla",
    r"\appdata\local\microsoft\credentials",
    r"\appdata\local\microsoft\vault",
    r"\appdata\roaming\microsoft\protect",
    r"\.ssh",
    r"\.gnupg",
    r"\.aws",
    r"\.azure",
    r"\.kube",
    r"\system volume information",
    r"\$recycle.bin",
)


@dataclass
class FileOpResult:
    """Structured result for file operations."""

    ok: bool
    message: str
    path: str = ""
    items: Optional[List[str]] = None
    content: str = ""


def _default_roots() -> List[str]:
    home = Path.home()
    return [str(p.resolve()) for p in (home / "Desktop", home / "Documents", home / "Downloads") if p.exists()]


def resolve_user_path(raw_path: str, base_dir: Optional[Path] = None) -> Path:
    """Resolve friendly location keywords (desktop, documents, downloads) or relative paths safely."""
    cleaned = raw_path.strip().strip('"').strip("'")
    home = Path.home()
    shortcuts: Dict[str, Path] = {
        "desktop": home / "Desktop",
        "documents": home / "Documents",
        "downloads": home / "Downloads",
    }
    lowered = cleaned.lower()
    if lowered in shortcuts:
        return shortcuts[lowered].resolve()
    for prefix, root in shortcuts.items():
        if lowered.startswith(f"{prefix}/") or lowered.startswith(f"{prefix}\\"):
            rel = cleaned[len(prefix) + 1 :]
            return (root / rel).resolve()

    candidate = Path(cleaned)
    if candidate.is_absolute():
        return candidate.resolve()
    anchor = base_dir if base_dir is not None else (home / "Desktop")
    return (anchor / candidate).resolve()


class FileManager:
    """Perform search, creation, reading, rename, move, copy, and organize strictly inside approved roots."""

    def __init__(
        self,
        approved_dirs_provider: Optional[Callable[[], Sequence[str]]] = None,
        security_monitor: Optional[SecurityMonitor] = None,
        protected_paths: Optional[Sequence[Path]] = None,
    ) -> None:
        self._approved_dirs_provider = approved_dirs_provider or _default_roots
        self._monitor = security_monitor
        self._extra_protected = [Path(p).resolve() for p in (protected_paths or ())]

    def _get_approved_roots(self) -> List[Path]:
        roots: List[Path] = []
        for raw in self._approved_dirs_provider():
            try:
                resolved = Path(str(raw)).resolve()
                # Never treat a filesystem root (e.g. C:\ or D:\) as an approved folder.
                if resolved.parent == resolved:
                    continue
                roots.append(resolved)
            except OSError:
                continue
        return roots

    def _is_sensitive_or_protected(self, resolved: Path) -> Optional[str]:
        norm = str(resolved).replace("/", "\\").lower()
        name_low = resolved.name.lower()

        if name_low in _BLOCKED_FILENAMES or name_low.startswith(".env."):
            return f"Access to protected credential or configuration file '{resolved.name}' is blocked."
        if resolved.suffix.lower() in _BLOCKED_EXTENSIONS:
            return f"Access to key/credential extension '{resolved.suffix}' is blocked."

        # Self-protect JARVIS internal app/config/data/logs directory and sibling D:\kanmani.
        protected_roots = [
            APP_DIR.resolve(),
            (APP_DIR / "data").resolve(),
            (APP_DIR / "config").resolve(),
            (APP_DIR / "logs").resolve(),
            Path("D:/kanmani").resolve(),
            *self._extra_protected,
        ]
        for prot in protected_roots:
            try:
                if resolved == prot or resolved.is_relative_to(prot):
                    return f"Access to protected directory '{prot}' is blocked."
            except ValueError:
                continue

        for frag in _PROTECTED_SUBPATH_FRAGMENTS:
            if frag in norm:
                return "Access to system or browser/credential directories is blocked."

        return None

    def validate_path(
        self,
        raw_path: str,
        base_dir: Optional[Path] = None,
        for_read: bool = False,
    ) -> Tuple[bool, Optional[Path], str]:
        """Validate path syntax, reject traversal/env/UNC tricks, and enforce approved directory confinement."""
        if not raw_path or not raw_path.strip():
            return False, None, "File path cannot be empty."

        cleaned = raw_path.strip().strip('"').strip("'")
        if "\x00" in cleaned:
            self._log_blocked("Null byte detected in path.", cleaned)
            return False, None, "Invalid path containing null byte."
        if "%" in cleaned or "$" in cleaned:
            self._log_blocked("Environment variable expansion rejected in path.", cleaned)
            return False, None, "Environment variables are not permitted inside file paths."
        if cleaned.startswith("\\\\") or cleaned.startswith("//"):
            self._log_blocked("UNC or device namespace path blocked.", cleaned)
            return False, None, "Network UNC or device paths are blocked."
        # Reject NTFS alternate data streams (colon outside drive prefix C:\).
        after_drive = cleaned[2:] if len(cleaned) >= 2 and cleaned[1] == ":" else cleaned
        if ":" in after_drive:
            self._log_blocked("NTFS alternate data stream syntax blocked.", cleaned)
            return False, None, "Alternate data stream paths are blocked."

        approved = self._get_approved_roots()
        default_anchor = base_dir if base_dir is not None else (approved[0] if approved else (Path.home() / "Desktop"))
        resolved = resolve_user_path(cleaned, base_dir=default_anchor)

        # Explicitly reject paths containing '..' that escape their anchor before resolving.
        if ".." in Path(cleaned).parts:
            in_approved = any(resolved == root or resolved.is_relative_to(root) for root in approved)
            if not in_approved:
                self._log_blocked("Blocked path traversal outside approved directories.", str(resolved))
                return False, None, f"Path traversal blocked: '{resolved}' is outside user-approved directories."

        prot_err = self._is_sensitive_or_protected(resolved)
        if prot_err:
            self._log_blocked(prot_err, str(resolved))
            return False, None, prot_err

        if not approved:
            return False, None, "No user-approved directories are configured."

        if not any(resolved == root or resolved.is_relative_to(root) for root in approved):
            self._log_blocked("Blocked access outside user-approved directories.", str(resolved))
            return (
                False,
                None,
                f"Access denied: '{resolved}' is outside user-approved directories.",
            )

        if for_read and resolved.is_symlink():
            real_target = resolved.resolve(strict=False)
            prot_sym = self._is_sensitive_or_protected(real_target)
            if prot_sym or not any(real_target == r or real_target.is_relative_to(r) for r in approved):
                self._log_blocked("Blocked symlink pointing outside approved directories.", str(resolved))
                return False, None, "Symbolic link target is outside approved directories."

        return True, resolved, "OK"

    def _log_blocked(self, reason: str, target_path: str) -> None:
        logger.warning("Blocked path access: %s (%s)", reason, target_path)
        if self._monitor:
            self._monitor.record("PATH_BLOCKED", reason, severity="WARNING", metadata={"path": target_path[:180]})

    def find_files(
        self,
        query: str,
        search_root: Optional[str] = None,
        folders_only: bool = False,
        max_results: int = 25,
    ) -> FileOpResult:
        """Search for files or folders strictly inside user-approved directories."""
        needle = query.strip().lower()
        if not needle:
            return FileOpResult(False, "Provide a file or folder name to search for.")

        roots: List[Path]
        if search_root:
            ok, resolved, err = self.validate_path(search_root, for_read=True)
            if not ok or resolved is None:
                return FileOpResult(False, err)
            if not resolved.exists():
                return FileOpResult(False, f"Search folder does not exist: {resolved}")
            roots = [resolved]
        else:
            roots = [p for p in self._get_approved_roots() if p.exists()]

        matches: List[str] = []
        skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "$RECYCLE.BIN"}

        for root in roots:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [
                    d
                    for d in dirnames
                    if d not in skip_dirs
                    and not d.startswith(".")
                    and not self._is_sensitive_or_protected(Path(dirpath) / d)
                ]
                for d in dirnames:
                    if needle in d.lower():
                        matches.append(str(Path(dirpath) / d))
                        if len(matches) >= max_results:
                            break
                if not folders_only and len(matches) < max_results:
                    for fname in filenames:
                        candidate = Path(dirpath) / fname
                        if needle in fname.lower() and not self._is_sensitive_or_protected(candidate):
                            matches.append(str(candidate))
                            if len(matches) >= max_results:
                                break
                if len(matches) >= max_results:
                    break

        if not matches:
            return FileOpResult(True, f"No matches found for '{query}'.", items=[])
        return FileOpResult(True, f"Found {len(matches)} match(es) for '{query}'.", path=matches[0], items=matches)

    def create_folder(self, folder_name_or_path: str, parent: Optional[str] = None) -> FileOpResult:
        """Create a directory inside user-approved directories and verify it exists."""
        anchor: Optional[Path] = None
        if parent:
            ok_p, anchor, err_p = self.validate_path(parent)
            if not ok_p or anchor is None:
                return FileOpResult(False, err_p)
        ok, target, err = self.validate_path(folder_name_or_path, base_dir=anchor)
        if not ok or target is None:
            return FileOpResult(False, err)

        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return FileOpResult(False, f"Failed to create folder '{target}': {exc}")

        if target.exists() and target.is_dir():
            return FileOpResult(True, f"Folder created and verified at {target}.", path=str(target))
        return FileOpResult(False, f"Folder creation could not be verified for {target}.")

    def create_text_file(
        self,
        file_path: str,
        content: str = "",
        parent: Optional[str] = None,
        allow_overwrite: bool = False,
    ) -> FileOpResult:
        """Create or write a text file strictly inside approved directories."""
        anchor: Optional[Path] = None
        if parent:
            ok_p, anchor, err_p = self.validate_path(parent)
            if not ok_p or anchor is None:
                return FileOpResult(False, err_p)
        ok, target, err = self.validate_path(file_path, base_dir=anchor)
        if not ok or target is None:
            return FileOpResult(False, err)

        if target.suffix.lower() not in _TEXT_EXTENSIONS:
            return FileOpResult(
                False,
                f"Creating file with extension '{target.suffix}' is not permitted; use a standard text/code extension.",
                path=str(target),
            )
        if target.exists() and not allow_overwrite:
            return FileOpResult(
                False,
                f"File '{target}' already exists. Overwrite permission is required to replace it.",
                path=str(target),
            )
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        except OSError as exc:
            return FileOpResult(False, f"Failed to write file '{target}': {exc}")

        if target.exists() and target.is_file():
            return FileOpResult(True, f"Saved text file at {target}.", path=str(target))
        return FileOpResult(False, f"File verification failed for {target}.")

    def read_document(self, file_path: str) -> FileOpResult:
        """Read supported text, code, markdown, CSV, JSON, or PDF documents inside approved directories."""
        ok, target, err = self.validate_path(file_path, for_read=True)
        if not ok or target is None:
            return FileOpResult(False, err)
        if not target.exists() or not target.is_file():
            return FileOpResult(False, f"File does not exist: {target}")

        ext = target.suffix.lower()
        try:
            if ext in _TEXT_EXTENSIONS:
                raw = target.read_text(encoding="utf-8", errors="replace")
                truncated = len(raw) > _MAX_READ_CHARS
                snippet = raw[:_MAX_READ_CHARS]
                msg = f"Read {target.name} ({len(raw)} chars)."
                if truncated:
                    msg += f" Showing first {_MAX_READ_CHARS} characters."
                return FileOpResult(True, msg, path=str(target), content=snippet)

            if ext == ".pdf":
                try:
                    from pypdf import PdfReader
                except ImportError:
                    return FileOpResult(False, "PDF reading requires pypdf to be installed.")
                reader = PdfReader(str(target))
                pages = [page.extract_text() or "" for page in reader.pages[:20]]
                text = "\n\n".join(pages).strip()
                if not text:
                    return FileOpResult(False, f"No extractable text found in PDF '{target.name}'.")
                return FileOpResult(
                    True,
                    f"Read PDF {target.name} ({len(reader.pages)} pages).",
                    path=str(target),
                    content=text[:_MAX_READ_CHARS],
                )
        except OSError as exc:
            return FileOpResult(False, f"Could not read '{target}': {exc}")

        return FileOpResult(False, f"Unsupported document type '{ext or '(no extension)'}'.")

    def rename_item(self, source_path: str, new_name: str) -> FileOpResult:
        """Rename a file or directory safely within its approved parent folder."""
        ok_s, src, err_s = self.validate_path(source_path)
        if not ok_s or src is None:
            return FileOpResult(False, err_s)
        if not src.exists():
            return FileOpResult(False, f"Source does not exist: {src}")

        cleaned_name = Path(new_name.strip()).name
        if not cleaned_name or cleaned_name in {".", ".."}:
            return FileOpResult(False, "Invalid target name.")
        dst_candidate = src.parent / cleaned_name
        ok_d, dst, err_d = self.validate_path(str(dst_candidate))
        if not ok_d or dst is None:
            return FileOpResult(False, err_d)
        if dst.exists():
            return FileOpResult(False, f"Destination already exists: {dst}")
        try:
            src.rename(dst)
            return FileOpResult(True, f"Renamed '{src.name}' to '{dst.name}'.", path=str(dst))
        except OSError as exc:
            return FileOpResult(False, f"Rename failed: {exc}")

    def move_item(self, source_path: str, destination_path: str, allow_overwrite: bool = False) -> FileOpResult:
        """Move a file or folder strictly between user-approved directories."""
        ok_s, src, err_s = self.validate_path(source_path)
        if not ok_s or src is None:
            return FileOpResult(False, err_s)
        if not src.exists():
            return FileOpResult(False, f"Source does not exist: {src}")

        ok_d, dst, err_d = self.validate_path(destination_path)
        if not ok_d or dst is None:
            return FileOpResult(False, err_d)
        if dst.exists() and dst.is_dir():
            dst = dst / src.name
            ok_d2, dst, err_d2 = self.validate_path(str(dst))
            if not ok_d2 or dst is None:
                return FileOpResult(False, err_d2)
        if dst.exists() and not allow_overwrite:
            return FileOpResult(False, f"Destination already exists: {dst}")
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return FileOpResult(True, f"Moved '{src.name}' to '{dst}'.", path=str(dst))
        except OSError as exc:
            return FileOpResult(False, f"Move failed: {exc}")

    def copy_item(self, source_path: str, destination_path: str, allow_overwrite: bool = False) -> FileOpResult:
        """Copy a file or folder strictly inside approved directories."""
        ok_s, src, err_s = self.validate_path(source_path, for_read=True)
        if not ok_s or src is None:
            return FileOpResult(False, err_s)
        if not src.exists():
            return FileOpResult(False, f"Source does not exist: {src}")

        ok_d, dst, err_d = self.validate_path(destination_path)
        if not ok_d or dst is None:
            return FileOpResult(False, err_d)
        if dst.exists() and dst.is_dir():
            dst = dst / src.name
            ok_d2, dst, err_d2 = self.validate_path(str(dst))
            if not ok_d2 or dst is None:
                return FileOpResult(False, err_d2)
        if dst.exists() and not allow_overwrite:
            return FileOpResult(False, f"Destination already exists: {dst}")
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=allow_overwrite)
            else:
                shutil.copy2(src, dst)
            return FileOpResult(True, f"Copied '{src.name}' to '{dst}'.", path=str(dst))
        except OSError as exc:
            return FileOpResult(False, f"Copy failed: {exc}")

    def organize_folder(self, folder_path: str) -> FileOpResult:
        """Organize top-level files inside an approved directory into clean category subfolders."""
        ok, root, err = self.validate_path(folder_path)
        if not ok or root is None:
            return FileOpResult(False, err)
        if not root.exists() or not root.is_dir():
            return FileOpResult(False, f"Directory does not exist: {root}")

        categories: Dict[str, set[str]] = {
            "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".csv", ".xlsx", ".pptx"},
            "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"},
            "Audio": {".mp3", ".wav", ".m4a", ".flac"},
            "Videos": {".mp4", ".mkv", ".mov", ".avi"},
            "Archives": {".zip", ".7z", ".rar", ".tar", ".gz"},
            "Code": {".py", ".js", ".ts", ".json", ".html", ".css", ".kt", ".java"},
        }
        moved = 0
        for item in list(root.iterdir()):
            if not item.is_file() or item.name.startswith(".") or self._is_sensitive_or_protected(item):
                continue
            ext = item.suffix.lower()
            bucket = "Other"
            for name, exts in categories.items():
                if ext in exts:
                    bucket = name
                    break
            target_dir = root / bucket
            target_dir.mkdir(exist_ok=True)
            target = target_dir / item.name
            if not target.exists():
                shutil.move(str(item), str(target))
                moved += 1
        return FileOpResult(True, f"Organized {moved} file(s) inside {root}.", path=str(root))
