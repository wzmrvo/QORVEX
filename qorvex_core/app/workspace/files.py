import difflib
import io
from pathlib import Path, PurePosixPath
import re
from typing import Any
import uuid
import zipfile

PROJECT_TEMPLATES: dict[str, dict[str, str]] = {
    "blank": {
        "name": "Blank Project",
        "description": "Empty workspace with isolated conversations and Obsidian memory.",
        "default_instructions": "",
    },
    "web_app": {
        "name": "Web Application",
        "description": "Frontend/backend web codebase (React, TypeScript, Vite, FastAPI).",
        "default_instructions": (
            "Preserve existing architecture, keep TypeScript strict, validate API payloads, "
            "and always show unified diffs before writing files."
        ),
    },
    "python_service": {
        "name": "Python Service / API",
        "description": "Python backend service with automated unit tests and structured error handling.",
        "default_instructions": (
            "Follow PEP 8 typing, keep secrets server-side, validate inputs explicitly, "
            "and verify changes with unittest/pytest."
        ),
    },
    "research_vault": {
        "name": "Obsidian Research & Docs",
        "description": "Knowledge, documentation, and study workspace backed by Markdown notes.",
        "default_instructions": (
            "Organize notes using clear headings, concise summaries, and source attribution "
            "without inventing facts."
        ),
    },
}

MAX_PROJECT_ZIP_FILES = 2000
MAX_PROJECT_ZIP_UNPACKED_BYTES = 50 * 1024 * 1024

SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        "dist",
        "build",
        ".next",
        ".mypy_cache",
        ".pytest_cache",
    }
)

BLOCKED_FILENAMES: frozenset[str] = frozenset(
    {
        ".env",
        "id_rsa",
        "id_ed25519",
        "credentials.json",
        "secrets.json",
        "secrets.yaml",
        "secrets.yml",
    }
)

BLOCKED_SUFFIXES: frozenset[str] = frozenset({".pem", ".key", ".p12", ".pfx"})


class WorkspaceSecurityError(PermissionError):
    """Raised when a workspace operation escapes root bounds or targets secrets."""


class WorkspaceNotFoundError(FileNotFoundError):
    """Raised when a requested workspace path or file does not exist."""


def _is_sensitive_path(rel_parts: tuple[str, ...]) -> bool:
    if not rel_parts:
        return False
    lowered_parts = [part.lower() for part in rel_parts]
    if ".git" in lowered_parts:
        return True
    filename = lowered_parts[-1]
    if filename in BLOCKED_FILENAMES or filename.startswith(".env."):
        return True
    if any(filename.endswith(suffix) for suffix in BLOCKED_SUFFIXES):
        return True
    return False


def validate_workspace_path(raw_path: str) -> Path:
    """Validate an existing directory path supplied by the user for a project workspace."""
    cleaned = raw_path.strip()
    if not cleaned:
        raise ValueError("Workspace folder path cannot be empty.")
    candidate = Path(cleaned).expanduser()
    if not candidate.is_absolute():
        raise ValueError("Workspace folder path must be an absolute directory path.")
    resolved = candidate.resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise ValueError(f"Workspace folder does not exist or is not a directory: {cleaned}")
    return resolved


def resolve_safe_path(workspace_root: Path, relative_path: str) -> Path:
    """Resolve `relative_path` strictly within `workspace_root`, rejecting escapes and secrets."""
    root = workspace_root.resolve()
    raw_rel = (relative_path or "").strip()
    if not raw_rel:
        return root
    candidate = Path(raw_rel)
    if candidate.is_absolute():
        raise WorkspaceSecurityError("Absolute file paths are not allowed inside a workspace.")
    resolved = (root / candidate).resolve()
    try:
        rel = resolved.relative_to(root)
    except ValueError as exc:
        raise WorkspaceSecurityError("Path escapes the authorized project workspace.") from exc
    if _is_sensitive_path(rel.parts):
        raise WorkspaceSecurityError("Access to .env, key, certificate, and .git files is blocked.")
    return resolved


def list_workspace_tree(
    workspace_root: Path,
    rel_path: str = "",
    *,
    max_depth: int = 3,
    max_entries: int = 250,
) -> list[dict[str, Any]]:
    """List workspace directories and files up to `max_depth` and `max_entries`."""
    root = workspace_root.resolve()
    start_dir = resolve_safe_path(root, rel_path)
    if not start_dir.exists() or not start_dir.is_dir():
        raise WorkspaceNotFoundError("Workspace directory not found.")

    entries: list[dict[str, Any]] = []

    def _walk(current: Path, depth: int) -> None:
        if depth > max_depth or len(entries) >= max_entries:
            return
        try:
            children = sorted(
                current.iterdir(),
                key=lambda item: (not item.is_dir(), item.name.lower()),
            )
        except OSError:
            return

        for child in children:
            if len(entries) >= max_entries:
                return
            if child.name in SKIP_DIRS:
                continue
            try:
                resolved_child = child.resolve()
                rel = resolved_child.relative_to(root)
            except (OSError, ValueError):
                continue
            if _is_sensitive_path(rel.parts):
                continue

            is_dir = child.is_dir()
            size = 0
            if not is_dir:
                try:
                    size = child.stat().st_size
                except OSError:
                    size = 0

            entries.append(
                {
                    "name": child.name,
                    "relative_path": rel.as_posix(),
                    "kind": "dir" if is_dir else "file",
                    "size_bytes": size,
                    "depth": depth,
                }
            )
            if is_dir and depth < max_depth:
                _walk(child, depth + 1)

    _walk(start_dir, 1)
    return entries


def read_workspace_file(
    workspace_root: Path,
    rel_path: str,
    *,
    max_bytes: int = 250_000,
) -> dict[str, Any]:
    """Read a UTF-8 text file safely from within `workspace_root`."""
    if not rel_path.strip():
        raise ValueError("File path is required.")
    target = resolve_safe_path(workspace_root, rel_path)
    if not target.exists() or not target.is_file():
        raise WorkspaceNotFoundError(f"File not found: {rel_path}")
    size_bytes = target.stat().st_size
    if size_bytes > max_bytes:
        raise ValueError(f"File exceeds {max_bytes} byte preview limit ({size_bytes} bytes).")
    raw_bytes = target.read_bytes()
    try:
        content = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Binary files cannot be opened in the code editor.") from exc
    rel = target.relative_to(workspace_root.resolve()).as_posix()
    return {
        "relative_path": rel,
        "content": content,
        "size_bytes": size_bytes,
        "line_count": len(content.splitlines()),
    }


def diff_workspace_file(
    workspace_root: Path,
    rel_path: str,
    proposed_content: str,
) -> dict[str, Any]:
    """Compute a unified diff against the current file on disk (or empty for new files)."""
    if not rel_path.strip():
        raise ValueError("File path is required.")
    target = resolve_safe_path(workspace_root, rel_path)
    if target.exists() and target.is_dir():
        raise ValueError("Target path is a directory, not a file.")
    rel = target.relative_to(workspace_root.resolve()).as_posix()
    exists = target.exists()
    original_text = target.read_text(encoding="utf-8") if exists else ""
    diff_lines = list(
        difflib.unified_diff(
            original_text.splitlines(keepends=True),
            proposed_content.splitlines(keepends=True),
            fromfile=f"a/{rel}" if exists else "/dev/null",
            tofile=f"b/{rel}",
        )
    )
    diff_text = "".join(diff_lines)
    return {
        "relative_path": rel,
        "exists": exists,
        "has_changes": bool(diff_lines) or not exists,
        "diff": diff_text,
    }


def write_workspace_file(
    workspace_root: Path,
    rel_path: str,
    content: str,
) -> dict[str, Any]:
    """Write UTF-8 text safely inside `workspace_root` and return diff + metadata."""
    diff_info = diff_workspace_file(workspace_root, rel_path, content)
    target = resolve_safe_path(workspace_root, rel_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {
        "relative_path": diff_info["relative_path"],
        "size_bytes": target.stat().st_size,
        "diff": diff_info["diff"],
        "created": not diff_info["exists"],
    }


def create_subfolder(parent_dir: str, folder_name: str) -> Path:
    """Create a new project subfolder inside an authorized existing parent directory."""
    parent = validate_workspace_path(parent_dir)
    name = folder_name.strip()
    if not name:
        raise ValueError("Folder name cannot be empty.")
    if any(sep in name for sep in ("/", "\\", ":")) or name in (".", ".."):
        raise ValueError("Folder name cannot contain path separators or '..'.")
    if _is_sensitive_path((name,)):
        raise WorkspaceSecurityError("Cannot create a folder with a restricted name.")
    target = (parent / name).resolve()
    if target.parent != parent:
        raise WorkspaceSecurityError("Invalid folder path.")
    target.mkdir(parents=True, exist_ok=True)
    return target


def pick_native_folder(initial_dir: str = "") -> str | None:
    """Open the native OS directory picker dialog and return the chosen folder path."""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        raise RuntimeError("Native folder picker is unavailable on this server.") from exc

    start_dir = ""
    if initial_dir.strip():
        candidate = Path(initial_dir.strip()).expanduser()
        if candidate.exists() and candidate.is_dir():
            start_dir = str(candidate)

    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        selected = filedialog.askdirectory(
            parent=root,
            title="Select Project Folder",
            initialdir=start_dir or None,
            mustexist=True,
        )
        return str(Path(selected).resolve()) if selected else None
    except tk.TclError as exc:
        raise RuntimeError(f"Native folder picker could not open: {exc}") from exc
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass


def detect_project_type(filenames: set[str]) -> tuple[str, list[str]]:
    """Detect project stack and highlight key config files without reading secrets."""
    lower_map = {name.lower(): name for name in filenames}
    config_candidates = (
        "package.json",
        "tsconfig.json",
        "vite.config.ts",
        "pyproject.toml",
        "requirements.txt",
        "dockerfile",
        "docker-compose.yml",
        "cargo.toml",
        "go.mod",
        "pom.xml",
        "readme.md",
    )
    configs = [lower_map[c] for c in config_candidates if c in lower_map]
    if "package.json" in lower_map and ("pyproject.toml" in lower_map or "requirements.txt" in lower_map):
        return "fullstack", configs
    if "package.json" in lower_map:
        return "node_web", configs
    if "pyproject.toml" in lower_map or "requirements.txt" in lower_map:
        return "python", configs
    if "cargo.toml" in lower_map:
        return "rust", configs
    if "go.mod" in lower_map:
        return "go", configs
    if any(name.endswith(".md") for name in lower_map):
        return "knowledge_docs", configs
    return "general", configs


def inspect_workspace_folder(raw_path: str) -> dict[str, Any]:
    """Read-only inspection of a local folder before creating/importing a project."""
    root = validate_workspace_path(raw_path)
    entries = list_workspace_tree(root, max_depth=3, max_entries=250)
    top_names = {entry["name"] for entry in entries if entry["depth"] <= 2}
    skipped_found = sorted(
        child.name
        for child in root.iterdir()
        if child.is_dir() and child.name in SKIP_DIRS
    )
    project_type, config_files = detect_project_type(top_names)
    return {
        "workspace_path": str(root),
        "suggested_name": root.name,
        "project_type": project_type,
        "config_files": config_files,
        "skipped_dirs": skipped_found,
        "file_count": sum(1 for e in entries if e["kind"] == "file"),
        "dir_count": sum(1 for e in entries if e["kind"] == "dir"),
        "entries": entries[:80],
    }


def _collect_safe_zip_members(raw_bytes: bytes) -> tuple[list[tuple[zipfile.ZipInfo, tuple[str, ...]]], list[str], int]:
    if not raw_bytes:
        raise ValueError("Uploaded ZIP archive is empty.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid ZIP archive.") from exc

    with zf:
        raw_members: list[tuple[zipfile.ZipInfo, tuple[str, ...]]] = []
        skipped_items: list[str] = []
        total_unpacked = 0

        for info in zf.infolist():
            if info.is_dir():
                continue
            posix = PurePosixPath(info.filename.replace("\\", "/"))
            if posix.is_absolute() or ".." in posix.parts:
                raise WorkspaceSecurityError(
                    f"Unsafe ZIP entry path blocked: {info.filename}"
                )
            parts = tuple(p for p in posix.parts if p and p != ".")
            if not parts:
                continue
            if any(part in SKIP_DIRS for part in parts) or _is_sensitive_path(parts):
                skipped_items.append("/".join(parts))
                continue
            total_unpacked += max(0, int(info.file_size))
            if len(raw_members) >= MAX_PROJECT_ZIP_FILES:
                raise ValueError(
                    f"ZIP archive exceeds {MAX_PROJECT_ZIP_FILES} extractable file limit."
                )
            if total_unpacked > MAX_PROJECT_ZIP_UNPACKED_BYTES:
                raise ValueError("ZIP archive exceeds 50 MB unpacked size limit.")
            raw_members.append((info, parts))

    if not raw_members:
        raise ValueError("ZIP archive contains no importable project files.")

    # Strip a single shared top-level wrapper folder when present
    first_segments = {parts[0] for _, parts in raw_members}
    if len(first_segments) == 1 and all(len(parts) > 1 for _, parts in raw_members):
        stripped = [(info, parts[1:]) for info, parts in raw_members]
    else:
        stripped = raw_members
    return stripped, skipped_items[:50], total_unpacked


def inspect_zip_project(raw_bytes: bytes) -> dict[str, Any]:
    """Inspect a project ZIP archive safely before extracting it to disk."""
    members, skipped, total_bytes = _collect_safe_zip_members(raw_bytes)
    top_names = {parts[0] for _, parts in members}
    project_type, config_files = detect_project_type(top_names)
    sample_files = ["/".join(parts) for _, parts in members[:80]]
    return {
        "file_count": len(members),
        "total_size_bytes": total_bytes,
        "project_type": project_type,
        "config_files": config_files,
        "skipped_items": skipped,
        "sample_files": sample_files,
    }


def extract_zip_project(
    raw_bytes: bytes,
    dest_parent: Path,
    project_name: str,
) -> dict[str, Any]:
    """Extract a validated project ZIP safely into `dest_parent` (blocks Zip Slip)."""
    members, skipped, total_bytes = _collect_safe_zip_members(raw_bytes)
    slug = re.sub(r"[^a-z0-9]+", "-", project_name.lower()).strip("-") or "imported-project"
    target_dir = (dest_parent.resolve() / f"{slug[:32]}-{uuid.uuid4().hex[:6]}").resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        for info, rel_parts in members:
            dest_file = (target_dir / Path(*rel_parts)).resolve()
            try:
                dest_file.relative_to(target_dir)
            except ValueError as exc:
                raise WorkspaceSecurityError("ZIP extraction path escaped destination.") from exc
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(dest_file, "wb") as out:
                out.write(src.read())

    top_names = {parts[0] for _, parts in members}
    project_type, config_files = detect_project_type(top_names)
    return {
        "workspace_path": str(target_dir),
        "file_count": len(members),
        "total_size_bytes": total_bytes,
        "project_type": project_type,
        "config_files": config_files,
        "skipped_items": skipped,
    }
