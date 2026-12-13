import io
from pathlib import Path, PurePosixPath
import re
from typing import Any
import zipfile

import yaml

ALL_AGENTS: tuple[str, ...] = ("openai", "anthropic", "gemini", "freellmapi")
SCRIPT_EXTENSIONS: frozenset[str] = frozenset({".py", ".sh", ".ps1", ".bat", ".cmd", ".js", ".ts"})

BUILTIN_SKILL_CATALOG: list[dict[str, Any]] = [
    {
        "slug": "software-development",
        "name": "Software Development",
        "description": "Clean architecture, modular helpers, incremental diffs, and regression verification.",
        "supported_tasks": ["architecture", "refactor", "feature", "code", "bugfix"],
        "required_tools": ["workspace.read", "workspace.diff", "workspace.write"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Inspect related existing modules and dependencies before editing. Keep functions modular, "
            "avoid duplicate logic, show clear unified diffs, and run unit tests after edits."
        ),
    },
    {
        "slug": "frontend-development",
        "name": "Frontend Development",
        "description": "React, TypeScript, accessible forms, responsive dark UI, and Vite builds.",
        "supported_tasks": ["react", "typescript", "css", "ui", "frontend", "component", "vite"],
        "required_tools": ["workspace.read", "workspace.write"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Maintain strict TypeScript typing, keyboard/ARIA accessibility, consistent spacing, and "
            "verify with oxlint + tsc + vite build."
        ),
    },
    {
        "slug": "backend-development",
        "name": "Backend Development",
        "description": "FastAPI endpoints, Pydantic validation, auth isolation, and clean HTTP errors.",
        "supported_tasks": ["api", "backend", "fastapi", "endpoint", "auth", "python"],
        "required_tools": ["workspace.read", "workspace.write"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Enforce explicit Pydantic schemas, user ownership checks on every query, sanitized error "
            "responses without leaking internal stack traces or credentials."
        ),
    },
    {
        "slug": "database-design",
        "name": "Database Design",
        "description": "Schema analysis, non-destructive migrations, indexing, and Postgres RLS safety.",
        "supported_tasks": ["database", "sql", "schema", "migration", "postgres", "sqlite", "rls", "query"],
        "required_tools": ["workspace.read", "database.inspect"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Audit foreign keys, ownership columns, N+1 queries, and RLS policies. Prefer additive, "
            "non-destructive migrations and flag destructive SQL before execution."
        ),
    },
    {
        "slug": "cybersecurity",
        "name": "Cybersecurity",
        "description": "OWASP review, secret protection, path traversal defense, and upload validation.",
        "supported_tasks": ["security", "vulnerability", "xss", "traversal", "secret", "audit", "auth"],
        "required_tools": ["workspace.read"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Check authentication boundaries, user isolation, path traversal guards, script execution "
            "risks, and ensure secrets never appear in logs, browser responses, or AI prompts."
        ),
    },
    {
        "slug": "document-analysis",
        "name": "Document Analysis",
        "description": "Grounded extraction, tabular analysis, and study material synthesis.",
        "supported_tasks": ["document", "pdf", "docx", "xlsx", "csv", "reviewer", "summary", "flashcards"],
        "required_tools": ["documents.parse", "documents.export"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Distinguish strictly between facts present in the source document and supplemental AI "
            "explanations; note unreadable or missing sections explicitly."
        ),
    },
    {
        "slug": "academic-research",
        "name": "Academic Research",
        "description": "Structured literature synthesis, citation discipline, and practice exams.",
        "supported_tasks": ["research", "academic", "exam", "citation", "study", "paper"],
        "required_tools": ["documents.parse"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Never fabricate citations or claims. State uncertainty directly when evidence is absent "
            "from provided sources."
        ),
    },
    {
        "slug": "technical-writing",
        "name": "Technical Writing",
        "description": "Clear engineering reports, READMEs, runbooks, and Obsidian Markdown specs.",
        "supported_tasks": ["report", "documentation", "readme", "markdown", "spec", "write"],
        "required_tools": ["workspace.read", "workspace.write", "obsidian.notes"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Structure technical reports with verified scope, findings grounded in observed code/data, "
            "concise tables, and concrete next steps."
        ),
    },
    {
        "slug": "ui-ux-design",
        "name": "UI/UX Design",
        "description": "Minimalist developer-tool ergonomics, clear hierarchy, and responsive flows.",
        "supported_tasks": ["design", "ux", "layout", "navigation", "modal", "responsive"],
        "required_tools": ["workspace.read"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Favor clean minimalist layouts, clear labels, subtle borders, and keyboard accessibility. "
            "Avoid decorative gradients or cluttered dashboards."
        ),
    },
    {
        "slug": "testing-and-debugging",
        "name": "Testing & Debugging",
        "description": "Root-cause isolation, security-boundary tests, and deterministic mocks.",
        "supported_tasks": ["test", "debug", "error", "bug", "regression", "unittest", "mock"],
        "required_tools": ["workspace.read"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Reproduce failures cleanly, test negative and cross-user isolation cases, avoid paid API "
            "calls in automated suites, and verify exact command output after fixes."
        ),
    },
    {
        "slug": "git-github-workflows",
        "name": "Git & GitHub Workflows",
        "description": "Clean commit scoping, diff inspection, PR summaries, and secret-free history.",
        "supported_tasks": ["git", "github", "commit", "diff", "branch", "pull request"],
        "required_tools": ["workspace.diff", "github.api"],
        "applicable_agents": list(ALL_AGENTS),
        "instructions": (
            "Verify .gitignore rules, inspect git diff before committing, keep secrets out of commits, "
            "and write focused, verifiable change descriptions."
        ),
    },
]


def _default_agents_dir() -> Path:
    return Path(__file__).resolve().parents[3] / ".agents" / "skills"


def parse_skill_markdown(raw_text: str, *, fallback_name: str = "custom-skill") -> dict[str, Any]:
    """Parse Markdown or SKILL.md YAML frontmatter into structured skill metadata."""
    stripped = (raw_text or "").lstrip()
    frontmatter: dict[str, Any] = {}
    body = raw_text.strip()

    if stripped.startswith("---"):
        lines = stripped.splitlines()
        end_idx = None
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                end_idx = idx
                break
        if end_idx is not None:
            yaml_block = "\n".join(lines[1:end_idx])
            body = "\n".join(lines[end_idx + 1 :]).strip()
            try:
                parsed = yaml.safe_load(yaml_block)
                if isinstance(parsed, dict):
                    frontmatter = parsed
            except yaml.YAMLError:
                frontmatter = {}

    raw_name = str(frontmatter.get("name") or "").strip()
    if not raw_name:
        heading_match = re.search(r"^#\s+(.+)$", body, flags=re.MULTILINE)
        raw_name = heading_match.group(1).strip() if heading_match else fallback_name

    slug = re.sub(r"[^a-z0-9]+", "-", raw_name.lower()).strip("-") or "custom-skill"
    description = str(frontmatter.get("description") or "").strip()
    if not description:
        first_para = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        description = first_para[0][:220] if first_para else "Imported Markdown skill package."

    tasks = frontmatter.get("supported_tasks") or frontmatter.get("tasks") or []
    if isinstance(tasks, str):
        tasks = [t.strip() for t in tasks.split(",") if t.strip()]
    tools = frontmatter.get("required_tools") or frontmatter.get("tools") or []
    if isinstance(tools, str):
        tools = [t.strip() for t in tools.split(",") if t.strip()]
    agents = frontmatter.get("applicable_agents") or list(ALL_AGENTS)
    if isinstance(agents, str):
        agents = [a.strip().lower() for a in agents.split(",") if a.strip()]

    return {
        "slug": slug[:60],
        "name": raw_name[:120],
        "description": description[:400],
        "instructions": body[:16000],
        "supported_tasks": [str(t).strip() for t in tasks if str(t).strip()],
        "required_tools": [str(t).strip() for t in tools if str(t).strip()],
        "applicable_agents": [str(a).strip().lower() for a in agents if str(a).strip()] or list(ALL_AGENTS),
    }


def discover_repo_agent_skills(agents_dir: Path | None = None) -> list[dict[str, Any]]:
    """Read-only scan of preserved `.agents/skills/*/SKILL.md` without modifying them."""
    root = agents_dir or _default_agents_dir()
    if not root.exists() or not root.is_dir():
        return []
    discovered: list[dict[str, Any]] = []
    for folder in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not folder.is_dir():
            continue
        skill_md = folder / "SKILL.md"
        if not skill_md.exists() or not skill_md.is_file():
            continue
        try:
            raw = skill_md.read_text(encoding="utf-8")
        except OSError:
            continue
        parsed = parse_skill_markdown(raw, fallback_name=folder.name)
        has_scripts = any(
            child.is_file() and child.suffix.lower() in SCRIPT_EXTENSIONS
            for child in folder.rglob("*")
        )
        discovered.append(
            {
                **parsed,
                "slug": folder.name.lower(),
                "source": "agents_repo",
                "scripts_detected": has_scripts,
                "path": f".agents/skills/{folder.name}/SKILL.md",
            }
        )
    return discovered


def get_available_skill_catalog(agents_dir: Path | None = None) -> list[dict[str, Any]]:
    """Combine built-in QORVEX skills with read-only discovered `.agents` skills."""
    items: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()
    for item in BUILTIN_SKILL_CATALOG:
        seen_slugs.add(item["slug"])
        items.append({**item, "source": "builtin", "scripts_detected": False})
    for agent_skill in discover_repo_agent_skills(agents_dir):
        if agent_skill["slug"] in seen_slugs:
            continue
        items.append(agent_skill)
    return items


def inspect_skill_upload(filename: str, raw_bytes: bytes) -> dict[str, Any]:
    """Validate an uploaded .md / SKILL.md / .zip skill package safely (never executes scripts)."""
    if not raw_bytes:
        raise ValueError("Uploaded skill file is empty.")
    lower = (filename or "skill.md").lower()

    if lower.endswith((".md", ".markdown", ".txt")):
        text = raw_bytes.decode("utf-8", errors="replace")
        parsed = parse_skill_markdown(text, fallback_name=Path(filename).stem or "imported-skill")
        return {
            **parsed,
            "source": "imported_md",
            "scripts_detected": False,
            "script_files": [],
            "executable": False,
            "warning": None,
        }

    if lower.endswith(".zip"):
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
        except zipfile.BadZipFile as exc:
            raise ValueError("Invalid ZIP skill archive.") from exc

        skill_md_content: str | None = None
        skill_md_path: str | None = None
        script_files: list[str] = []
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
                    raise ValueError("Skill ZIP package exceeds 10 MB safety limit.")
                name_lower = posix.name.lower()
                if Path(name_lower).suffix in SCRIPT_EXTENSIONS:
                    script_files.append(posix.as_posix())
                if skill_md_content is None and (
                    name_lower == "skill.md" or name_lower.endswith(".md")
                ):
                    skill_md_content = zf.read(info).decode("utf-8", errors="replace")
                    skill_md_path = posix.as_posix()

        if not skill_md_content:
            raise ValueError("Skill ZIP must contain SKILL.md or a Markdown instructions file.")

        fallback = Path(skill_md_path or filename).stem
        if fallback.lower() == "skill":
            fallback = Path(filename).stem
        parsed = parse_skill_markdown(skill_md_content, fallback_name=fallback)
        warning = (
            f"Detected non-executable script file(s): {', '.join(script_files[:5])}. "
            "QORVEX treats imported skills strictly as instructions and will never execute bundled scripts."
            if script_files
            else None
        )
        return {
            **parsed,
            "source": "imported_zip",
            "scripts_detected": bool(script_files),
            "script_files": script_files[:20],
            "executable": False,
            "warning": warning,
        }

    raise ValueError("Supported skill imports: .md, SKILL.md, .txt, or .zip skill archives.")


def inspect_local_skill_folder(raw_path: str) -> dict[str, Any]:
    """Read-only inspection of a local skill folder containing SKILL.md or *.md."""
    cleaned = raw_path.strip()
    if not cleaned:
        raise ValueError("Skill folder path is required.")
    root = Path(cleaned).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Skill directory not found: {cleaned}")

    skill_file = root / "SKILL.md"
    if not skill_file.exists():
        md_files = sorted(root.glob("*.md"))
        if not md_files:
            raise ValueError("Directory must contain SKILL.md or a Markdown skill file.")
        skill_file = md_files[0]

    parsed = parse_skill_markdown(
        skill_file.read_text(encoding="utf-8", errors="replace"),
        fallback_name=root.name,
    )
    script_files = [
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in SCRIPT_EXTENSIONS
    ]
    return {
        **parsed,
        "source": "local_folder",
        "scripts_detected": bool(script_files),
        "script_files": script_files[:20],
        "executable": False,
        "warning": (
            f"Non-executable script(s) present ({', '.join(script_files[:5])}); "
            "QORVEX loads instructions only and blocks automatic script execution."
            if script_files
            else None
        ),
    }


def select_relevant_skills(
    skills: list[dict[str, Any]],
    query: str,
    *,
    project_id: str | None,
    provider: str | None = None,
    explicit_ids: list[str] | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Select only relevant, enabled skills matching project/global scope and active provider."""
    explicit_set = set(explicit_ids or [])
    tokens = set(re.findall(r"[a-z0-9]{3,}", (query or "").lower()))
    target_provider = (provider or "").strip().lower()

    eligible: list[tuple[int, dict[str, Any]]] = []
    for skl in skills:
        if not skl.get("enabled", True):
            continue
        scope = skl.get("scope", "global")
        skl_pid = skl.get("project_id")
        if scope == "project" and skl_pid != project_id:
            continue
        agents = [str(a).lower() for a in (skl.get("applicable_agents") or [])]
        if target_provider and target_provider != "auto" and agents and target_provider not in agents:
            continue

        is_explicit = skl.get("id") in explicit_set or skl.get("slug") in explicit_set
        haystack = " ".join(
            [
                str(skl.get("name") or ""),
                str(skl.get("description") or ""),
                " ".join(str(t) for t in (skl.get("supported_tasks") or [])),
                str(skl.get("instructions") or "")[:600],
            ]
        ).lower()

        overlap = sum(1 for tok in tokens if tok in haystack)
        score = overlap
        if is_explicit:
            score += 100
        elif scope == "project" and skl_pid == project_id and overlap > 0:
            score += 5

        if score > 0:
            eligible.append((score, skl))

    eligible.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in eligible[:limit]]
