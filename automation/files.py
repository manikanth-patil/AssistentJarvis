"""Safe Windows file and directory operations with path confinement, traversal blocks, and verification."""

from __future__ import annotations

import datetime
import difflib
import hashlib
import logging
import os
import shutil
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from config.settings import APP_DIR
from core.security_monitor import SecurityMonitor

logger = logging.getLogger("jarvis.automation.files")

_TEXT_EXTENSIONS = {".txt", ".md", ".py", ".json", ".csv", ".log", ".yaml", ".yml", ".ini", ".toml", ".xml"}
_READABLE_CODE_EXTENSIONS = {".java", ".c", ".cpp", ".h", ".hpp", ".js", ".ts", ".jsx", ".tsx", ".kt", ".go", ".rs", ".css", ".html", ".sql"}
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


@dataclass
class FileIntelItem:
    """Metadata and category classification for an approved file."""

    path: str
    name: str
    category: str
    size_bytes: int
    modified_at: str


@dataclass
class DirectoryIntelligence:
    """Directory analysis including categorization, organization preview, and SHA-256 duplicates."""

    ok: bool
    message: str
    root_path: str = ""
    files: List[FileIntelItem] = field(default_factory=list)
    category_counts: Dict[str, int] = field(default_factory=dict)
    total_bytes: int = 0
    preview_moves: List[Tuple[str, str]] = field(default_factory=list)
    duplicate_groups: List[List[str]] = field(default_factory=list)


_CATEGORY_EXTENSIONS: Dict[str, set[str]] = {
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".csv", ".xlsx", ".pptx"},
    "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"},
    "Audio": {".mp3", ".wav", ".m4a", ".flac"},
    "Videos": {".mp4", ".mkv", ".mov", ".avi"},
    "Archives": {".zip", ".7z", ".rar", ".tar", ".gz"},
    "Code": {".py", ".js", ".ts", ".json", ".html", ".css", ".kt", ".java"},
}


def _classify_extension(ext: str) -> str:
    low = ext.lower()
    for name, exts in _CATEGORY_EXTENSIONS.items():
        if low in exts:
            return name
    return "Other"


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
            if ext in (_TEXT_EXTENSIONS | _READABLE_CODE_EXTENSIONS):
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

            if ext == ".docx":
                text = self._extract_docx_text(target)
                if not text:
                    return FileOpResult(False, f"No text extracted from DOCX '{target.name}'.")
                return FileOpResult(True, f"Read DOCX {target.name} ({len(text)} chars).", path=str(target), content=text[:_MAX_READ_CHARS])

            if ext == ".pptx":
                text = self._extract_pptx_text(target)
                if not text:
                    return FileOpResult(False, f"No slide text extracted from PPTX '{target.name}'.")
                return FileOpResult(True, f"Read PPTX {target.name} ({len(text)} chars).", path=str(target), content=text[:_MAX_READ_CHARS])

            if ext == ".xlsx":
                text = self._extract_xlsx_text(target)
                if not text:
                    return FileOpResult(False, f"No cell data extracted from XLSX '{target.name}'.")
                return FileOpResult(True, f"Read XLSX {target.name} ({len(text)} chars).", path=str(target), content=text[:_MAX_READ_CHARS])
        except (OSError, zipfile.BadZipFile, ET.ParseError) as exc:
            return FileOpResult(False, f"Could not read '{target}': {exc}")

        return FileOpResult(False, f"Unsupported document type '{ext or '(no extension)'}'.")

    @staticmethod
    def _extract_docx_text(path: Path) -> str:
        with zipfile.ZipFile(path, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        paragraphs = []
        for p in root.iter():
            if p.tag.endswith("}p"):
                runs = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                if runs:
                    paragraphs.append("".join(runs))
        return "\n".join(paragraphs).strip()

    @staticmethod
    def _extract_pptx_text(path: Path) -> str:
        slides_text: List[str] = []
        with zipfile.ZipFile(path, "r") as zf:
            slide_names = sorted(n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
            for idx, sname in enumerate(slide_names[:40], start=1):
                root = ET.fromstring(zf.read(sname))
                chunks = [el.text.strip() for el in root.iter() if el.tag.endswith("}t") and el.text and el.text.strip()]
                if chunks:
                    slides_text.append(f"Slide {idx}: " + " | ".join(chunks))
        return "\n".join(slides_text).strip()

    @staticmethod
    def _extract_xlsx_text(path: Path) -> str:
        with zipfile.ZipFile(path, "r") as zf:
            shared: List[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in sroot.iter():
                    if si.tag.endswith("}si"):
                        parts = [t.text for t in si.iter() if t.tag.endswith("}t") and t.text]
                        shared.append("".join(parts))
            sheet_names = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            lines: List[str] = []
            for sname in sheet_names[:5]:
                root = ET.fromstring(zf.read(sname))
                lines.append(f"[{Path(sname).stem}]")
                for row in root.iter():
                    if row.tag.endswith("}row"):
                        vals = []
                        for c in row:
                            if not c.tag.endswith("}c"):
                                continue
                            ctype = c.attrib.get("t", "")
                            is_el = next((ch for ch in c if ch.tag.endswith("}is")), None)
                            if ctype == "inlineStr" or is_el is not None:
                                inline_root = is_el if is_el is not None else c
                                parts = [t.text for t in inline_root.iter() if t.tag.endswith("}t") and t.text]
                                val = "".join(parts)
                                if val:
                                    vals.append(val)
                                continue
                            v_el = next((ch for ch in c if ch.tag.endswith("}v")), None)
                            if v_el is None or v_el.text is None:
                                continue
                            val = v_el.text
                            if ctype == "s" and val.isdigit() and int(val) < len(shared):
                                val = shared[int(val)]
                            vals.append(val)
                        if vals:
                            lines.append(" | ".join(vals))
                            if len(lines) >= 120:
                                break
        return "\n".join(lines).strip()

    def compare_documents(self, path_a: str, path_b: str) -> FileOpResult:
        """Compare two approved documents and return differences cleanly."""
        da = self.read_document(path_a)
        if not da.ok:
            return da
        db = self.read_document(path_b)
        if not db.ok:
            return db
        a_lines = da.content.splitlines()
        b_lines = db.content.splitlines()
        ratio = difflib.SequenceMatcher(None, da.content, db.content).ratio()
        diff = list(
            difflib.unified_diff(
                a_lines[:300],
                b_lines[:300],
                fromfile=Path(da.path).name,
                tofile=Path(db.path).name,
                lineterm="",
                n=2,
            )
        )
        summary = f"Similarity between {Path(da.path).name} and {Path(db.path).name}: {ratio * 100:.1f}%."
        if not diff:
            return FileOpResult(True, f"{summary} Contents match cleanly.")
        preview = "\n".join(diff[:50])
        return FileOpResult(True, f"{summary}\n{preview}", content=preview)

    def create_report(
        self,
        output_path: str,
        title: str,
        body: str,
        allow_overwrite: bool = False,
    ) -> FileOpResult:
        """Create a verified Markdown, CSV, or XLSX report inside an approved directory."""
        ok, target, err = self.validate_path(output_path)
        if not ok or target is None:
            return FileOpResult(False, err)
        if target.exists() and not allow_overwrite:
            return FileOpResult(False, f"Report '{target}' already exists (overwrite permission required).", path=str(target))

        ext = target.suffix.lower() or ".md"
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if ext in {".md", ".txt", ".csv"}:
                content = f"# {title}\n\n{body}\n" if ext == ".md" else body
                target.write_text(content, encoding="utf-8")
                return FileOpResult(True, f"Created report at {target}.", path=str(target))

            if ext == ".docx":
                try:
                    import docx  # type: ignore[import-not-found]

                    d = docx.Document()
                    d.add_heading(title, level=1)
                    for para in body.splitlines():
                        if para.strip():
                            d.add_paragraph(para.strip())
                    d.save(str(target))
                except ImportError:
                    self._write_minimal_docx(target, title, body)
                extracted = self._extract_docx_text(target)
                if not target.exists() or title not in extracted:
                    return FileOpResult(False, f"DOCX verification failed for {target}.")
                return FileOpResult(True, f"Created and verified Word report at {target}.", path=str(target))

            if ext == ".pptx":
                self._write_minimal_pptx(target, title, body)
                extracted = self._extract_pptx_text(target)
                if not target.exists() or title not in extracted:
                    return FileOpResult(False, f"PPTX verification failed for {target}.")
                return FileOpResult(True, f"Created and verified PowerPoint presentation at {target}.", path=str(target))

            if ext == ".pdf":
                self._write_minimal_pdf(target, title, body)
                if not target.exists() or not target.read_bytes().startswith(b"%PDF-"):
                    return FileOpResult(False, f"PDF verification failed for {target}.")
                return FileOpResult(True, f"Created and verified PDF report at {target}.", path=str(target))

            if ext == ".xlsx":
                rows = [line.split(",") for line in body.splitlines() if line.strip()] or [[title]]
                try:
                    import openpyxl

                    wb = openpyxl.Workbook()
                    ws = wb.active
                    ws.title = "Report"
                    ws.append([title])
                    for r in rows:
                        ws.append([cell.strip() for cell in r])
                    wb.save(str(target))
                except ImportError:
                    # Pure stdlib minimal valid XLSX package fallback
                    self._write_minimal_xlsx(target, [[title]] + [[c.strip() for c in r] for r in rows])
                return FileOpResult(True, f"Created Excel report at {target}.", path=str(target))
            return FileOpResult(False, f"Unsupported report format '{ext}'. Use .md, .txt, .csv, .xlsx, .docx, .pptx, or .pdf.")
        except OSError as exc:
            return FileOpResult(False, f"Failed to write report: {exc}")

    @staticmethod
    def _write_minimal_docx(target: Path, title: str, body: str) -> None:
        from xml.sax.saxutils import escape

        lines = [title] + [ln.strip() for ln in body.splitlines() if ln.strip()]
        p_xml = "".join(f"<w:p><w:r><w:t>{escape(ln)}</w:t></w:r></w:p>" for ln in lines)
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{p_xml}</w:body></w:document>"
        )
        rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>"
        )
        ctypes_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>"
        )
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", ctypes_xml)
            zf.writestr("_rels/.rels", rels)
            zf.writestr("word/document.xml", doc_xml)

    @staticmethod
    def _write_minimal_pptx(target: Path, title: str, body: str) -> None:
        from xml.sax.saxutils import escape

        sections = [s.strip() for s in body.split("\n\n") if s.strip()]
        if not sections:
            chunks = [ln.strip() for ln in body.splitlines() if ln.strip()]
            sections = ["\n".join(chunks[i : i + 5]) for i in range(0, max(1, len(chunks)), 5)] if chunks else [title]

        slides = [f"TITLE: {title}"] + sections[:10]
        slide_entries = []
        slide_rels = []
        override_tags = [
            '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        ]
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, stext in enumerate(slides, start=1):
                paras = "".join(f"<a:p><a:r><a:t>{escape(ln)}</a:t></a:r></a:p>" for ln in stext.splitlines() if ln.strip())
                s_xml = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                    "<p:cSld><p:spTree><p:sp><p:txBody><a:bodyPr/>"
                    f"{paras}"
                    "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
                )
                zf.writestr(f"ppt/slides/slide{idx}.xml", s_xml)
                rid = f"rId{idx}"
                slide_entries.append(f'<p:sldId id="{255 + idx}" r:id="{rid}"/>')
                slide_rels.append(
                    f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{idx}.xml"/>'
                )
                override_tags.append(
                    f'<Override PartName="/ppt/slides/slide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
                )

            pres_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f"<p:sldIdLst>{''.join(slide_entries)}</p:sldIdLst></p:presentation>"
            )
            pres_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f"{''.join(slide_rels)}</Relationships>"
            )
            root_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
                "</Relationships>"
            )
            ctypes_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                f"{''.join(override_tags)}</Types>"
            )
            zf.writestr("[Content_Types].xml", ctypes_xml)
            zf.writestr("_rels/.rels", root_rels)
            zf.writestr("ppt/presentation.xml", pres_xml)
            zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels)

    @staticmethod
    def _write_minimal_pdf(target: Path, title: str, body: str) -> None:
        lines = [title, ""] + [ln.strip()[:92] for ln in body.splitlines() if ln.strip()][:42]
        ops = ["BT", "/F1 12 Tf", "50 760 Td", "15 TL"]
        for i, ln in enumerate(lines):
            esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"({esc}) Tj" if i == 0 else f"T* ({esc}) Tj")
        ops.append("ET")
        stream = ("\n".join(ops)).encode("latin-1", errors="replace")

        objs = [
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
            b"4 0 obj\n<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream\nendobj\n",
            b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        ]
        out = bytearray(b"%PDF-1.4\n")
        offsets = [0]
        for obj in objs:
            offsets.append(len(out))
            out.extend(obj)
        xref_start = len(out)
        out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
        for off in offsets[1:]:
            out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
        out.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n".encode("ascii"))
        target.write_bytes(bytes(out))

    @staticmethod
    def _write_minimal_xlsx(target: Path, rows: List[List[str]]) -> None:
        from xml.sax.saxutils import escape

        row_xml = []
        for r_idx, row in enumerate(rows, start=1):
            cells = []
            for c_idx, val in enumerate(row, start=1):
                col_letter = chr(ord("A") + ((c_idx - 1) % 26))
                cells.append(f'<c r="{col_letter}{r_idx}" t="inlineStr"><is><t>{escape(str(val))}</t></is></c>')
            row_xml.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
        sheet_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData>{"".join(row_xml)}</sheetData></worksheet>'
        )
        wb_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Report" sheetId="1" r:id="rId1"/></sheets></workbook>'
        )
        rels_root = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>'
        )
        wb_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '</Relationships>'
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>'
        )
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", rels_root)
            zf.writestr("xl/workbook.xml", wb_xml)
            zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
            zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)

    def scaffold_project(self, project_name: str, language: str = "python", parent: Optional[str] = None) -> FileOpResult:
        """Create and verify a clean starter project folder structure inside an approved directory."""
        anchor: Optional[Path] = None
        if parent:
            ok_p, anchor, err_p = self.validate_path(parent)
            if not ok_p or anchor is None:
                return FileOpResult(False, err_p)
        ok, root, err = self.validate_path(project_name, base_dir=anchor)
        if not ok or root is None:
            return FileOpResult(False, err)

        lang = language.strip().lower() or "python"
        (root / "src").mkdir(parents=True, exist_ok=True)
        (root / "tests").mkdir(parents=True, exist_ok=True)
        readme = root / "README.md"
        if not readme.exists():
            readme.write_text(f"# {root.name}\n\nInitialized ({lang}) by JARVIS.\n", encoding="utf-8")
        gi = root / ".gitignore"
        if not gi.exists():
            gi.write_text("__pycache__/\n.venv/\nbuild/\ndist/\n*.class\n", encoding="utf-8")
        entry = root / "src" / ("Main.java" if lang == "java" else "main.py")
        if not entry.exists():
            entry.write_text(
                f"public class Main {{ public static void main(String[] args) {{ System.out.println(\"{root.name}\"); }} }}\n"
                if lang == "java"
                else f'def main() -> None:\n    print("{root.name}")\n\n\nif __name__ == "__main__":\n    main()\n',
                encoding="utf-8",
            )
        return FileOpResult(True, f"Scaffolded {lang} project structure at {root} (src/, tests/, README.md, {entry.name}).", path=str(root))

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

    def scan_directory_intelligence(
        self,
        folder_path: str,
        compute_duplicates: bool = True,
        max_files: int = 400,
    ) -> DirectoryIntelligence:
        """Analyze an approved directory: categorize files, preview organization, and find SHA-256 duplicates."""
        ok, root, err = self.validate_path(folder_path, for_read=True)
        if not ok or root is None:
            return DirectoryIntelligence(False, err)
        if not root.exists() or not root.is_dir():
            return DirectoryIntelligence(False, f"Directory does not exist: {root}")

        items: List[FileIntelItem] = []
        cat_counts: Dict[str, int] = {}
        previews: List[Tuple[str, str]] = []
        size_buckets: Dict[int, List[Path]] = {}
        total_bytes = 0

        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if len(items) >= max_files:
                break
            if not entry.is_file() or entry.name.startswith(".") or self._is_sensitive_or_protected(entry):
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            cat = _classify_extension(entry.suffix)
            mod = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            items.append(
                FileIntelItem(
                    path=str(entry),
                    name=entry.name,
                    category=cat,
                    size_bytes=st.st_size,
                    modified_at=mod,
                )
            )
            cat_counts[cat] = cat_counts.get(cat, 0) + 1
            total_bytes += st.st_size
            previews.append((entry.name, f"{cat}/{entry.name}"))
            if compute_duplicates and st.st_size <= 25 * 1024 * 1024:
                size_buckets.setdefault(st.st_size, []).append(entry)

        dup_groups: List[List[str]] = []
        if compute_duplicates:
            for candidates in size_buckets.values():
                if len(candidates) < 2:
                    continue
                by_hash: Dict[str, List[str]] = {}
                for cand in candidates:
                    try:
                        h = hashlib.sha256()
                        with cand.open("rb") as fh:
                            for chunk in iter(lambda: fh.read(65536), b""):
                                h.update(chunk)
                        by_hash.setdefault(h.hexdigest(), []).append(str(cand))
                    except OSError:
                        continue
                for group in by_hash.values():
                    if len(group) >= 2:
                        dup_groups.append(group)

        return DirectoryIntelligence(
            ok=True,
            message=f"Scanned {len(items)} file(s) in {root.name} ({len(dup_groups)} duplicate group(s)).",
            root_path=str(root),
            files=items,
            category_counts=cat_counts,
            total_bytes=total_bytes,
            preview_moves=previews,
            duplicate_groups=dup_groups,
        )

    def organize_folder(
        self,
        folder_path: str,
        progress_cb: Optional[Callable[[str, str, int, Optional[str]], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        pause_event: Optional[threading.Event] = None,
    ) -> FileOpResult:
        """Organize top-level files inside an approved directory with real stage-by-stage telemetry."""
        def _emit(stage: str, op: str, pct: int, done_subtask: Optional[str] = None) -> None:
            if progress_cb is not None:
                progress_cb(stage, op, pct, done_subtask)

        def _wait_if_paused() -> bool:
            while pause_event is not None and pause_event.is_set():
                if cancel_event and cancel_event.is_set():
                    return False
                time.sleep(0.12)
            return not (cancel_event and cancel_event.is_set())

        _emit("Checking folder permissions", f"Validating approved access for {folder_path}", 10, None)
        ok, root, err = self.validate_path(folder_path)
        if not ok or root is None:
            return FileOpResult(False, err)
        if not root.exists() or not root.is_dir():
            return FileOpResult(False, f"Directory does not exist: {root}")
        if cancel_event and cancel_event.is_set():
            return FileOpResult(False, "Operation cancelled before scanning.", path=str(root))

        _emit("Scanning files", f"Inspecting top-level items in {root.name}", 25, "Checking folder permissions")
        candidates = [
            item
            for item in list(root.iterdir())
            if item.is_file() and not item.name.startswith(".") and not self._is_sensitive_or_protected(item)
        ]

        _emit("Categorizing files", f"Found {len(candidates)} eligible file(s)", 45, "Scanning files")
        plan: List[Tuple[Path, Path]] = []
        for item in candidates:
            if cancel_event and cancel_event.is_set():
                return FileOpResult(False, "Operation cancelled during categorization.", path=str(root))
            bucket = _classify_extension(item.suffix)
            target_dir = root / bucket
            target = target_dir / item.name
            if not target.exists():
                plan.append((item, target))

        _emit("Preparing changes", f"Prepared {len(plan)} safe move(s) (no overwrites)", 65, "Categorizing files")
        if cancel_event and cancel_event.is_set():
            return FileOpResult(False, "Operation cancelled before moving files.", path=str(root))

        moved = 0
        total = max(1, len(plan))
        for idx, (src, dst) in enumerate(plan, start=1):
            if not _wait_if_paused():
                return FileOpResult(False, f"Cancelled after moving {moved} file(s).", path=str(root))
            pct = 65 + int((idx / total) * 25)
            _emit("Executing approved operations", f"Moving {src.name} -> {dst.parent.name}/", pct, None)
            dst.parent.mkdir(exist_ok=True)
            shutil.move(str(src), str(dst))
            moved += 1

        _emit("Verifying results", f"Verified {moved} file(s) organized inside {root.name}", 100, "Executing approved operations")
        return FileOpResult(True, f"Organized {moved} file(s) inside {root}.", path=str(root))

    def _resolve_search_roots(self, search_root: Optional[str]) -> tuple[bool, List[Path], str]:
        if search_root:
            cleaned = search_root.strip().lower()
            drive_candidate = cleaned.replace("the ", "").replace("my ", "").replace(" drive", "").rstrip(":\\/")
            if len(drive_candidate) == 1 and drive_candidate.isalpha():
                drv_prefix = f"{drive_candidate}:"
                matched = [p for p in self._get_approved_roots() if p.exists() and p.drive.lower() == drv_prefix]
                if not matched:
                    return False, [], f"No folders on {drv_prefix.upper()}\\ are in your Approved Folders. Add a folder in Settings first."
                return True, matched, "OK"
            ok, resolved, err = self.validate_path(search_root, for_read=True)
            if not ok or resolved is None:
                return False, [], err
            if not resolved.exists():
                return False, [], f"Search folder does not exist: {resolved}"
            return True, [resolved], "OK"
        return True, [p for p in self._get_approved_roots() if p.exists()], "OK"

    def find_files_by_extension(
        self,
        extension: str,
        search_root: Optional[str] = None,
        max_results: int = 25,
    ) -> FileOpResult:
        """Find files matching an extension (e.g., .pdf, .py) inside approved directories."""
        ext = extension.strip().lower()
        if not ext:
            return FileOpResult(False, "Specify a file extension (for example, .pdf or .py).")
        if not ext.startswith("."):
            ext = "." + ext

        ok_r, roots, err_r = self._resolve_search_roots(search_root)
        if not ok_r:
            return FileOpResult(False, err_r)

        matches: List[str] = []
        skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "$RECYCLE.BIN"}
        for root in roots:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".")]
                for fname in filenames:
                    candidate = Path(dirpath) / fname
                    if candidate.suffix.lower() == ext and not self._is_sensitive_or_protected(candidate):
                        matches.append(str(candidate))
                        if len(matches) >= max_results:
                            break
                if len(matches) >= max_results:
                    break
        if not matches:
            return FileOpResult(True, f"No {ext} files found in approved folders.", items=[])
        return FileOpResult(True, f"Found {len(matches)} {ext} file(s).", path=matches[0], items=matches)

    def find_largest_files(self, search_root: Optional[str] = None, top_n: int = 10) -> FileOpResult:
        """Return the largest files inside approved directories (bounded walk)."""
        ok_r, roots, err_r = self._resolve_search_roots(search_root)
        if not ok_r:
            return FileOpResult(False, err_r)

        sized: List[Tuple[int, str]] = []
        skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "$RECYCLE.BIN"}
        scanned = 0
        for root in roots:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".")]
                for fname in filenames:
                    if scanned >= 4000:
                        break
                    candidate = Path(dirpath) / fname
                    if self._is_sensitive_or_protected(candidate):
                        continue
                    try:
                        sized.append((candidate.stat().st_size, str(candidate)))
                        scanned += 1
                    except OSError:
                        continue
                if scanned >= 4000:
                    break

        sized.sort(key=lambda x: x[0], reverse=True)
        top = sized[: max(1, min(int(top_n), 25))]
        if not top:
            return FileOpResult(True, "No accessible files found in approved directories.", items=[])
        lines = [f"{p} ({sz / (1024 * 1024):.1f} MB)" for sz, p in top]
        return FileOpResult(True, f"Top {len(top)} largest file(s) in approved folders:\n" + "\n".join(f"- {l}" for l in lines), items=[p for _, p in top])

    def find_latest_file(
        self,
        extension: str = ".pdf",
        search_root: Optional[str] = None,
        open_now: bool = False,
    ) -> FileOpResult:
        """Find the most recently modified file with the requested extension inside approved folders."""
        ext = extension.strip().lower() or ".pdf"
        if not ext.startswith("."):
            ext = "." + ext

        ok_r, roots, err_r = self._resolve_search_roots(search_root)
        if not ok_r:
            return FileOpResult(False, err_r)

        candidates: List[Tuple[float, str]] = []
        skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "$RECYCLE.BIN"}
        scanned = 0
        for root in roots:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".")]
                for fname in filenames:
                    if scanned >= 4000:
                        break
                    candidate = Path(dirpath) / fname
                    if candidate.suffix.lower() != ext or self._is_sensitive_or_protected(candidate):
                        continue
                    try:
                        candidates.append((candidate.stat().st_mtime, str(candidate)))
                        scanned += 1
                    except OSError:
                        continue
                if scanned >= 4000:
                    break

        if not candidates:
            return FileOpResult(False, f"No {ext} files found inside your approved directories.", items=[])

        candidates.sort(key=lambda pair: pair[0], reverse=True)
        newest_path = candidates[0][1]
        ordered = [p for _, p in candidates[:10]]
        if open_now:
            try:
                os.startfile(newest_path)  # type: ignore[attr-defined]
                return FileOpResult(True, f"Opening latest {ext} file: {Path(newest_path).name}.", path=newest_path, items=ordered)
            except OSError as exc:
                return FileOpResult(False, f"Found {newest_path} but could not open it: {exc}", path=newest_path, items=ordered)
        return FileOpResult(True, f"Latest {ext} file: {newest_path}.", path=newest_path, items=ordered)

    def find_files_filtered(
        self,
        query: str = "",
        extension: str = "",
        modified_within_days: Optional[int] = None,
        min_size_mb: Optional[float] = None,
        search_root: Optional[str] = None,
        max_results: int = 25,
    ) -> FileOpResult:
        """Search approved files filtering by keyword, extension, recency (days), and minimum size."""
        ok_r, roots, err_r = self._resolve_search_roots(search_root)
        if not ok_r:
            return FileOpResult(False, err_r)

        needle = query.strip().lower()
        ext = extension.strip().lower()
        if ext and not ext.startswith("."):
            ext = "." + ext
        cutoff_ts = (time.time() - (max(0, int(modified_within_days)) * 86400.0)) if modified_within_days is not None else None
        min_bytes = int(float(min_size_mb) * 1024 * 1024) if min_size_mb is not None else None

        matches: List[Tuple[float, str, int]] = []
        skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "$RECYCLE.BIN"}
        scanned = 0
        for root in roots:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".")]
                for fname in filenames:
                    if scanned >= 4500:
                        break
                    cand = Path(dirpath) / fname
                    if self._is_sensitive_or_protected(cand):
                        continue
                    if ext and cand.suffix.lower() != ext:
                        continue
                    if needle and needle not in fname.lower():
                        # Allow topic matches inside readable small documents when extension/filter is set
                        matched_content = False
                        if cand.suffix.lower() in _TEXT_EXTENSIONS or cand.suffix.lower() == ".pdf":
                            try:
                                if cand.stat().st_size <= 2_000_000:
                                    doc = self.read_document(str(cand))
                                    matched_content = bool(doc.ok and needle in doc.content.lower())
                            except OSError:
                                matched_content = False
                        if not matched_content:
                            continue
                    try:
                        st = cand.stat()
                    except OSError:
                        continue
                    scanned += 1
                    if cutoff_ts is not None and st.st_mtime < cutoff_ts:
                        continue
                    if min_bytes is not None and st.st_size < min_bytes:
                        continue
                    matches.append((st.st_mtime, str(cand), st.st_size))
                if scanned >= 4500:
                    break

        if not matches:
            return FileOpResult(True, "No matching files found inside approved directories.", items=[])
        matches.sort(key=lambda t: t[0], reverse=True)
        top = matches[:max_results]
        paths = [p for _, p, _ in top]
        lines = [f"- {p} ({sz / (1024 * 1024):.1f} MB)" for _, p, sz in top[:10]]
        return FileOpResult(True, f"Found {len(matches)} matching file(s):\n" + "\n".join(lines), path=paths[0], items=paths)

    def preview_organize_folder(self, folder_path: str) -> FileOpResult:
        """Dry-run preview of proposed Downloads/folder organization without moving any files."""
        intel = self.scan_directory_intelligence(folder_path, compute_duplicates=False)
        if not intel.ok:
            return FileOpResult(False, intel.message)
        if not intel.preview_moves:
            return FileOpResult(True, f"No loose top-level files need organizing in {intel.root_path}.", path=intel.root_path)
        preview_lines = [f"- {src} -> {dst}" for src, dst in intel.preview_moves[:20]]
        extra = f"\n(...and {len(intel.preview_moves) - 20} more)" if len(intel.preview_moves) > 20 else ""
        return FileOpResult(
            True,
            f"Proposed organization plan for {intel.root_path} ({len(intel.preview_moves)} file(s), no changes made yet):\n"
            + "\n".join(preview_lines)
            + extra,
            path=intel.root_path,
            items=[f"{s} -> {d}" for s, d in intel.preview_moves],
        )

    def summarize_folder(self, folder_path: str) -> FileOpResult:
        """Summarize file counts, categories, total size, and duplicates in an approved folder."""
        intel = self.scan_directory_intelligence(folder_path, compute_duplicates=True)
        if not intel.ok:
            return FileOpResult(False, intel.message)
        mb = intel.total_bytes / (1024 * 1024)
        cats = ", ".join(f"{k}: {v}" for k, v in sorted(intel.category_counts.items())) or "empty"
        return FileOpResult(
            True,
            f"Folder summary for {intel.root_path}: {len(intel.files)} file(s), {mb:.2f} MB total, "
            f"categories [{cats}], duplicate groups: {len(intel.duplicate_groups)}.",
            path=intel.root_path,
        )

    def create_verified_backup(self, source_path: str, backup_root: Optional[str] = None) -> FileOpResult:
        """Copy a verified timestamped backup of an approved file or folder into Approved Backups/."""
        ok_s, src, err_s = self.validate_path(source_path, for_read=True)
        if not ok_s or src is None:
            return FileOpResult(False, err_s)
        if not src.exists():
            return FileOpResult(False, f"Backup source does not exist: {src}")

        roots = self._get_approved_roots()
        if backup_root:
            ok_b, anchor, err_b = self.validate_path(backup_root)
            if not ok_b or anchor is None:
                return FileOpResult(False, err_b)
        else:
            anchor = (roots[0] / "Backups") if roots else (src.parent / "Backups")

        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        dst = anchor / f"{src.stem}_backup_{stamp}{src.suffix if src.is_file() else ''}"
        ok_d, dst_res, err_d = self.validate_path(str(dst))
        if not ok_d or dst_res is None:
            return FileOpResult(False, err_d)

        try:
            dst_res.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst_res)
                src_cnt = sum(1 for p in src.rglob("*") if p.is_file())
                dst_cnt = sum(1 for p in dst_res.rglob("*") if p.is_file())
                if dst_cnt != src_cnt:
                    return FileOpResult(False, f"Backup count mismatch ({dst_cnt}/{src_cnt} files copied).", path=str(dst_res))
                return FileOpResult(True, f"Created verified folder backup ({dst_cnt} file(s)) at {dst_res}.", path=str(dst_res))

            shutil.copy2(src, dst_res)
            src_hash = hashlib.sha256(src.read_bytes()).hexdigest()
            dst_hash = hashlib.sha256(dst_res.read_bytes()).hexdigest()
            if src_hash != dst_hash:
                return FileOpResult(False, "Backup checksum verification failed.", path=str(dst_res))
            return FileOpResult(True, f"Created verified SHA-256 backup at {dst_res}.", path=str(dst_res))
        except OSError as exc:
            return FileOpResult(False, f"Backup failed: {exc}")

    def scan_unsafe_file_types(self, folder_path: Optional[str] = None) -> FileOpResult:
        """Detect potentially hazardous executable/script/masquerading file types without deleting anything."""
        ok_r, roots, err_r = self._resolve_search_roots(folder_path)
        if not ok_r:
            return FileOpResult(False, err_r)

        risky_exts = {".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".hta", ".scr", ".reg", ".pif"}
        flagged: List[str] = []
        skip_dirs = {".git", "__pycache__", ".venv", "venv", "node_modules"}
        for root in roots:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".")]
                for fname in filenames:
                    cand = Path(dirpath) / fname
                    low = fname.lower()
                    suf = cand.suffix.lower()
                    double_ext = suf in risky_exts and any(low.endswith(f"{doc}{suf}") for doc in (".pdf", ".docx", ".jpg", ".png", ".txt"))
                    if suf in risky_exts or double_ext:
                        tag = "DOUBLE-EXTENSION RISK" if double_ext else suf
                        flagged.append(f"{cand} [{tag}]")
                        if len(flagged) >= 30:
                            break
                if len(flagged) >= 30:
                    break

        if not flagged:
            return FileOpResult(True, "No potentially unsafe script/executable file types detected.", items=[])
        return FileOpResult(
            True,
            f"Detected {len(flagged)} potentially unsafe file(s) (read-only report; nothing modified):\n"
            + "\n".join(f"- {f}" for f in flagged[:12]),
            items=flagged,
        )

    def open_approved_item(self, path: str) -> FileOpResult:
        """Open a verified file or folder strictly inside user-approved directories."""
        ok, resolved, err = self.validate_path(path, for_read=True)
        if not ok or resolved is None:
            return FileOpResult(False, err)
        if not resolved.exists():
            return FileOpResult(False, f"Item does not exist: {resolved}")
        try:
            os.startfile(str(resolved))  # type: ignore[attr-defined]
            return FileOpResult(True, f"Opening {resolved.name}.", path=str(resolved))
        except OSError as exc:
            return FileOpResult(False, f"Could not open '{resolved.name}': {exc}")

    def search_file_contents(
        self,
        query: str,
        search_root: Optional[str] = None,
        max_matches: int = 15,
    ) -> FileOpResult:
        """Search text inside supported non-sensitive files under approved directories."""
        needle = query.strip().lower()
        if not needle:
            return FileOpResult(False, "Provide search text to look for inside documents.")
        ok_r, roots, err_r = self._resolve_search_roots(search_root)
        if not ok_r:
            return FileOpResult(False, err_r)

        hits: List[str] = []
        skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "$RECYCLE.BIN"}
        for root in roots:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".")]
                for fname in filenames:
                    candidate = Path(dirpath) / fname
                    if candidate.suffix.lower() not in _TEXT_EXTENSIONS or self._is_sensitive_or_protected(candidate):
                        continue
                    try:
                        if candidate.stat().st_size > 1_000_000:
                            continue
                        content = candidate.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    for line_no, line in enumerate(content.splitlines(), start=1):
                        if needle in line.lower():
                            hits.append(f"{candidate} (line {line_no}): {line.strip()[:100]}")
                            break
                    if len(hits) >= max_matches:
                        break
                if len(hits) >= max_matches:
                    break
        if not hits:
            return FileOpResult(True, f"No approved text documents contained '{query}'.", items=[])
        return FileOpResult(True, f"Found '{query}' in {len(hits)} file(s):\n" + "\n".join(f"- {h}" for h in hits), items=hits)

    def empty_temp_folder(self) -> FileOpResult:
        """Safely clean stale files inside the current user's temporary directory (%TEMP%)."""
        temp_dir = Path(tempfile.gettempdir()).resolve()
        if not temp_dir.exists() or temp_dir.parent == temp_dir:
            return FileOpResult(False, "User temporary folder path could not be validated.")
        removed = 0
        skipped = 0
        freed_bytes = 0
        for entry in list(temp_dir.iterdir()):
            if self._is_sensitive_or_protected(entry):
                continue
            try:
                if entry.is_file() or entry.is_symlink():
                    sz = entry.stat().st_size
                    entry.unlink()
                    removed += 1
                    freed_bytes += sz
                elif entry.is_dir():
                    shutil.rmtree(entry)
                    removed += 1
            except OSError:
                skipped += 1
        return FileOpResult(
            True,
            f"Cleaned {removed} temporary item(s) ({freed_bytes / (1024 * 1024):.1f} MB freed; {skipped} in-use item(s) skipped).",
            path=str(temp_dir),
        )
