import io
import json
from pathlib import Path, PurePosixPath
from typing import Any
import zipfile

SENSITIVE_PERMISSIONS: frozenset[str] = frozenset(
    {
        "filesystem:write",
        "shell:exec",
        "network:external",
        "credentials:access",
        "database:write",
        "external:mutate",
    }
)

BUILTIN_PLUGIN_CATALOG: list[dict[str, Any]] = [
    {
        "slug": "file-management",
        "name": "File Management",
        "version": "1.0.0",
        "author": "QORVEX Core",
        "description": "Read, diff, and safely update authorized project workspace files.",
        "required_permissions": ["filesystem:read", "filesystem:write"],
        "dependencies": [],
        "tools": [
            {"name": "workspace.list", "description": "List authorized workspace directory tree", "permission": "filesystem:read"},
            {"name": "workspace.read", "description": "Read source/Markdown files in workspace", "permission": "filesystem:read"},
            {"name": "workspace.diff", "description": "Preview unified diff before writing", "permission": "filesystem:read"},
            {"name": "workspace.write", "description": "Apply approved changes to workspace files", "permission": "filesystem:write"},
        ],
    },
    {
        "slug": "document-processing",
        "name": "Document Processing",
        "version": "1.0.0",
        "author": "QORVEX Core",
        "description": "Parse PDF, DOCX, XLSX, CSV, PPTX, and generate verified study reviewers & exports.",
        "required_permissions": ["documents:read", "documents:export"],
        "dependencies": ["pypdf", "python-docx", "openpyxl", "python-pptx", "reportlab"],
        "tools": [
            {"name": "documents.parse", "description": "Extract text and tables safely without running macros", "permission": "documents:read"},
            {"name": "documents.export", "description": "Generate PDF/DOCX/XLSX/CSV/PPTX files", "permission": "documents:export"},
        ],
    },
    {
        "slug": "pdf-tools",
        "name": "PDF Tools",
        "version": "1.0.0",
        "author": "QORVEX Core",
        "description": "Page-level PDF inspection, text recovery, and formatted PDF generation.",
        "required_permissions": ["documents:read", "documents:export"],
        "dependencies": ["pypdf", "reportlab"],
        "tools": [
            {"name": "pdf.extract", "description": "Extract page text & report unreadable pages", "permission": "documents:read"},
            {"name": "pdf.build", "description": "Render structured Markdown reports to PDF", "permission": "documents:export"},
        ],
    },
    {
        "slug": "spreadsheet-analysis",
        "name": "Spreadsheet Analysis",
        "version": "1.0.0",
        "author": "QORVEX Core",
        "description": "Structured table extraction, summary statistics, and XLSX/CSV generation.",
        "required_permissions": ["documents:read", "documents:export"],
        "dependencies": ["openpyxl"],
        "tools": [
            {"name": "sheets.analyze", "description": "Compute numeric statistics & pattern summaries", "permission": "documents:read"},
        ],
    },
    {
        "slug": "database-tools",
        "name": "Database Tools",
        "version": "1.0.0",
        "author": "QORVEX Core",
        "description": "Inspect schema files, SQLite/Supabase migration metadata, and RLS posture safely.",
        "required_permissions": ["database:read"],
        "dependencies": ["sqlite3"],
        "tools": [
            {"name": "database.inspect", "description": "Read-only schema & migration inspection", "permission": "database:read"},
        ],
    },
    {
        "slug": "github-integration",
        "name": "GitHub Integration",
        "version": "1.0.0",
        "author": "QORVEX Core",
        "description": "Expose repository metadata and diff inspection via your configured GitHub connector.",
        "required_permissions": ["network:external"],
        "dependencies": ["connector:github"],
        "tools": [
            {"name": "github.repo_info", "description": "Inspect connected GitHub account & repositories", "permission": "network:external"},
        ],
    },
    {
        "slug": "code-execution",
        "name": "Controlled Code Execution",
        "version": "1.0.0",
        "author": "QORVEX Core",
        "description": "Policy-gated test and build execution with explicit user approval.",
        "required_permissions": ["shell:exec"],
        "dependencies": [],
        "tools": [
            {"name": "terminal.run_tests", "description": "Run allow-listed project test commands with approval", "permission": "shell:exec"},
        ],
    },
    {
        "slug": "browser-automation",
        "name": "Browser Automation",
        "version": "1.0.0",
        "author": "QORVEX Core",
        "description": "Controlled headless/origin-scoped UI verification and documentation lookup.",
        "required_permissions": ["network:external"],
        "dependencies": [],
        "tools": [
            {"name": "browser.inspect", "description": "Inspect authorized local or external web pages", "permission": "network:external"},
        ],
    },
    {
        "slug": "image-processing",
        "name": "Image & OCR Tools",
        "version": "1.0.0",
        "author": "QORVEX Core",
        "description": "Image validation, metadata inspection, and optional local Tesseract OCR fallback.",
        "required_permissions": ["documents:read"],
        "dependencies": ["pillow"],
        "tools": [
            {"name": "image.ocr", "description": "Extract text from scanned images when Tesseract is installed", "permission": "documents:read"},
        ],
    },
    {
        "slug": "dev-utilities",
        "name": "Development Utilities",
        "version": "1.0.0",
        "author": "QORVEX Core",
        "description": "Project type detection, dependency audits, and JSON/YAML formatting helpers.",
        "required_permissions": ["filesystem:read"],
        "dependencies": [],
        "tools": [
            {"name": "dev.detect_stack", "description": "Detect languages, configs, and dependencies in project", "permission": "filesystem:read"},
        ],
    },
]


def _normalize_manifest(raw: dict[str, Any], *, source: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Plugin manifest must be a JSON object.")
    name = str(raw.get("name") or "").strip()
    slug = str(raw.get("slug") or raw.get("id") or "").strip().lower()
    if not slug and name:
        slug = "-".join(name.lower().split())
    version = str(raw.get("version") or "").strip()
    description = str(raw.get("description") or "").strip()
    author = str(raw.get("author") or "External Author").strip()

    if not slug or not name or not version or not description:
        raise ValueError("Plugin manifest requires 'name', 'version', and 'description'.")

    perms = [
        str(p).strip()
        for p in (raw.get("required_permissions") or raw.get("permissions") or [])
        if str(p).strip()
    ]
    deps = [str(d).strip() for d in (raw.get("dependencies") or []) if str(d).strip()]
    raw_tools = raw.get("tools") or []
    tools: list[dict[str, Any]] = []
    for t in raw_tools:
        if isinstance(t, str) and t.strip():
            tools.append({"name": t.strip(), "description": t.strip(), "permission": perms[0] if perms else "plugin:run"})
        elif isinstance(t, dict) and t.get("name"):
            tools.append(
                {
                    "name": str(t["name"]).strip(),
                    "description": str(t.get("description") or t["name"]).strip(),
                    "permission": str(t.get("permission") or (perms[0] if perms else "plugin:run")).strip(),
                }
            )

    sensitive = [p for p in perms if p in SENSITIVE_PERMISSIONS]
    return {
        "slug": slug[:64],
        "name": name[:120],
        "version": version[:40],
        "author": author[:100],
        "description": description[:500],
        "required_permissions": perms,
        "sensitive_permissions": sensitive,
        "dependencies": deps,
        "tools": tools,
        "source": source,
    }


def inspect_plugin_upload(filename: str, raw_bytes: bytes) -> dict[str, Any]:
    """Inspect a .json or .zip plugin package safely without executing any code."""
    if not raw_bytes:
        raise ValueError("Uploaded plugin file is empty.")
    lower = (filename or "plugin.json").lower()
    code_files: list[str] = []

    if lower.endswith(".json"):
        try:
            payload = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise ValueError("Invalid plugin JSON manifest.") from exc
        normalized = _normalize_manifest(payload, source="imported_json")
        return {
            **normalized,
            "code_files_detected": [],
            "requires_trust_approval": bool(normalized["sensitive_permissions"]),
            "warning": (
                f"Sensitive permission(s) requested: {', '.join(normalized['sensitive_permissions'])}. "
                "Explicit user approval is required before enabling."
                if normalized["sensitive_permissions"]
                else None
            ),
        }

    if lower.endswith(".zip"):
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
        except zipfile.BadZipFile as exc:
            raise ValueError("Invalid ZIP plugin archive.") from exc

        manifest_payload: dict[str, Any] | None = None
        total_bytes = 0
        with zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                posix = PurePosixPath(info.filename.replace("\\", "/"))
                if posix.is_absolute() or ".." in posix.parts:
                    raise ValueError(f"Unsafe ZIP path rejected: {info.filename}")
                total_bytes += max(0, int(info.file_size))
                if total_bytes > 10 * 1024 * 1024:
                    raise ValueError("Plugin ZIP package exceeds 10 MB safety limit.")
                name_lower = posix.name.lower()
                if Path(name_lower).suffix in {".py", ".js", ".ts", ".sh", ".ps1"}:
                    code_files.append(posix.as_posix())
                if manifest_payload is None and name_lower in ("plugin.json", "manifest.json"):
                    try:
                        manifest_payload = json.loads(zf.read(info).decode("utf-8"))
                    except Exception as exc:
                        raise ValueError(f"Invalid JSON in {posix.as_posix()}.") from exc

        if manifest_payload is None:
            raise ValueError("Plugin ZIP must include a valid plugin.json or manifest.json.")

        normalized = _normalize_manifest(manifest_payload, source="imported_zip")
        warnings: list[str] = []
        if normalized["sensitive_permissions"]:
            warnings.append(
                f"Requests sensitive permissions: {', '.join(normalized['sensitive_permissions'])}."
            )
        if code_files:
            warnings.append(
                f"Contains {len(code_files)} unexecuted script file(s): {', '.join(code_files[:5])}. "
                "Imported code is sandboxed/untrusted until reviewed and explicitly approved."
            )
        return {
            **normalized,
            "code_files_detected": code_files[:20],
            "requires_trust_approval": bool(normalized["sensitive_permissions"] or code_files),
            "warning": " ".join(warnings) if warnings else None,
        }

    raise ValueError("Supported plugin imports: .json manifest or .zip plugin archive.")


def get_available_plugin_catalog() -> list[dict[str, Any]]:
    return [
        {
            **p,
            "sensitive_permissions": [
                perm for perm in p["required_permissions"] if perm in SENSITIVE_PERMISSIONS
            ],
            "source": "official",
        }
        for p in BUILTIN_PLUGIN_CATALOG
    ]
