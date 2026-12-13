from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any

import yaml

VAULT_FOLDERS: tuple[str, ...] = (
    "00 - Core",
    "01 - Memory",
    "02 - Projects",
    "03 - Knowledge",
    "04 - Agents",
    "05 - Skills",
    "06 - Integrations",
    "07 - Resources",
)

_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")
_INLINE_TAG_RE = re.compile(r"(?:^|\s)#([A-Za-z][A-Za-z0-9_\-/]*)")


@dataclass
class VaultNote:
    """Parsed Obsidian-compatible Markdown note (read-only index representation)."""

    slug: str
    title: str
    relative_path: str
    folder: str
    frontmatter: dict[str, Any]
    tags: list[str]
    wikilinks: list[str]
    backlinks: list[str]
    content: str

    def to_summary(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "title": self.title,
            "relative_path": self.relative_path,
            "folder": self.folder,
            "tags": self.tags,
            "wikilinks": self.wikilinks,
            "backlinks": self.backlinks,
            "frontmatter": self.frontmatter,
        }

    def to_detail(self) -> dict[str, Any]:
        data = asdict(self)
        return data


def _split_frontmatter(raw_text: str) -> tuple[dict[str, Any], str]:
    stripped = raw_text.lstrip()
    if not stripped.startswith("---"):
        return {}, raw_text
    lines = stripped.splitlines()
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, raw_text
    yaml_block = "\n".join(lines[1:end_idx])
    body = "\n".join(lines[end_idx + 1 :]).lstrip()
    try:
        parsed = yaml.safe_load(yaml_block)
        if not isinstance(parsed, dict):
            parsed = {}
    except yaml.YAMLError:
        parsed = {}
    return parsed, body


class ObsidianVaultService:
    """Read-only Obsidian Markdown vault indexer with tags, wikilinks, and backlinks."""

    def __init__(self, vault_root: str | Path | None = None):
        if vault_root is None:
            vault_root = Path(__file__).resolve().parents[3]
        self.vault_root = Path(vault_root)

    def scan_notes(self) -> list[VaultNote]:
        notes: list[VaultNote] = []
        for folder_name in VAULT_FOLDERS:
            folder_path = self.vault_root / folder_name
            if not folder_path.exists() or not folder_path.is_dir():
                continue
            for md_path in sorted(folder_path.rglob("*.md")):
                try:
                    raw = md_path.read_text(encoding="utf-8")
                except OSError:
                    continue
                frontmatter, body = _split_frontmatter(raw)
                fm_tags = frontmatter.get("tags") or []
                if isinstance(fm_tags, str):
                    fm_tags = [fm_tags]
                inline_tags = _INLINE_TAG_RE.findall(body)
                all_tags = sorted({str(t).strip().lstrip("#") for t in [*fm_tags, *inline_tags] if str(t).strip()})
                wikilinks = sorted({m.group(1).strip() for m in _WIKILINK_RE.finditer(body)})
                rel = md_path.relative_to(self.vault_root).as_posix()
                notes.append(
                    VaultNote(
                        slug=md_path.stem.lower(),
                        title=md_path.stem,
                        relative_path=rel,
                        folder=folder_name,
                        frontmatter=frontmatter,
                        tags=all_tags,
                        wikilinks=wikilinks,
                        backlinks=[],
                        content=body,
                    )
                )

        # Build backlinks graph (case-insensitive match against note title).
        by_key = {n.title.lower(): n for n in notes}
        for note in notes:
            for link_target in note.wikilinks:
                target = by_key.get(link_target.lower())
                if target is not None and note.title not in target.backlinks:
                    target.backlinks.append(note.title)

        return notes

    def list_notes(self, *, query: str = "", tag: str = "") -> list[VaultNote]:
        notes = self.scan_notes()
        q = query.strip().lower()
        t = tag.strip().lower().lstrip("#")
        filtered: list[VaultNote] = []
        for n in notes:
            if t and t not in [x.lower() for x in n.tags]:
                continue
            if q and q not in n.title.lower() and q not in n.content.lower() and q not in " ".join(n.tags).lower():
                continue
            filtered.append(n)
        return filtered

    def get_note(self, identifier: str) -> VaultNote | None:
        target = identifier.strip().lower()
        for note in self.scan_notes():
            if note.slug == target or note.relative_path.lower() == target:
                return note
        return None

    @staticmethod
    def _project_dir_name(project_id: str, project_name: str) -> str:
        safe_slug = re.sub(r"[^a-z0-9]+", "-", project_name.lower()).strip("-") or "project"
        short_id = re.sub(r"[^a-zA-Z0-9]", "", project_id)[-6:] or "000000"
        return f"qorvex-{safe_slug[:40]}-{short_id}"

    def ensure_project_structure(
        self,
        *,
        project_id: str,
        project_name: str,
        description: str = "",
        workspace_path: str = "",
        instructions: str = "",
        memories: list[dict[str, Any]] | None = None,
    ) -> dict[str, str]:
        """Initialize/sync Obsidian Markdown structure under 02 - Projects/ for a project."""
        proj_root = self.vault_root / "02 - Projects" / self._project_dir_name(project_id, project_name)
        memory_dir = proj_root / "memory"
        knowledge_dir = proj_root / "knowledge"
        summaries_dir = proj_root / "summaries"
        for d in (memory_dir, knowledge_dir, summaries_dir):
            d.mkdir(parents=True, exist_ok=True)

        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

        # 1. project.md
        proj_fm = yaml.safe_dump(
            {
                "project_id": project_id,
                "project_name": project_name,
                "workspace_path": workspace_path,
                "tags": ["qorvex", "project"],
                "updated_at": now,
            },
            sort_keys=False,
        ).strip()
        proj_lines = [
            "---",
            proj_fm,
            "---",
            "",
            f"# {project_name}",
            "",
        ]
        if description.strip():
            proj_lines.append(description.strip())
            proj_lines.append("")
        if workspace_path.strip():
            proj_lines.append(f"- **Workspace:** `{workspace_path}`")
        proj_lines.extend(
            [
                "- **Instructions:** [[instructions]]",
                "- **Approved Memory:** [[memory/approved]]",
                "",
            ]
        )
        (proj_root / "project.md").write_text("\n".join(proj_lines), encoding="utf-8")

        # 2. instructions.md
        inst_fm = yaml.safe_dump(
            {
                "project_id": project_id,
                "project_name": project_name,
                "tags": ["qorvex", "instructions"],
                "updated_at": now,
            },
            sort_keys=False,
        ).strip()
        inst_body = instructions.strip() or "_No project-specific AI instructions set yet._"
        (proj_root / "instructions.md").write_text(
            f"---\n{inst_fm}\n---\n\n# {project_name} — Instructions\n\n{inst_body}\n",
            encoding="utf-8",
        )

        # 3. memory/approved.md
        approved = [m for m in (memories or []) if m.get("status") == "approved"]
        mem_fm = yaml.safe_dump(
            {
                "project_id": project_id,
                "project_name": project_name,
                "workspace_path": workspace_path,
                "tags": ["qorvex", "project-memory"],
                "updated_at": now,
            },
            sort_keys=False,
        ).strip()
        mem_lines = [
            "---",
            mem_fm,
            "---",
            "",
            f"# {project_name} — Shared Project Memory",
            "",
        ]
        if not approved:
            mem_lines.append("_No approved memories yet for this project._")
        else:
            for item in approved:
                scope = str(item.get("scope") or "project")
                category = str(item.get("category") or "note")
                tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]
                title = str(item.get("title") or "Memory").strip()
                content = str(item.get("content") or "").strip()
                meta_line = f"- Scope: `{scope}` · Category: `{category}`"
                if tags:
                    meta_line += " · Tags: " + ", ".join(f"`#{t}`" for t in tags)
                mem_lines.extend([f"## {title}", meta_line, "", content, ""])
        approved_path = memory_dir / "approved.md"
        approved_path.write_text("\n".join(mem_lines).rstrip() + "\n", encoding="utf-8")

        return {
            "project_dir": str(proj_root),
            "project_md": str(proj_root / "project.md"),
            "instructions_md": str(proj_root / "instructions.md"),
            "approved_memory_md": str(approved_path),
        }

    def sync_global_memory_note(self, memories: list[dict[str, Any]]) -> Path:
        """Write/update Obsidian `01 - Memory/global-memory.md` with approved global memories."""
        target_dir = self.vault_root / "01 - Memory"
        target_dir.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        approved = [
            m for m in memories if m.get("status") == "approved" and m.get("scope") == "global"
        ]
        fm = yaml.safe_dump(
            {
                "scope": "global",
                "tags": ["qorvex", "global-memory"],
                "updated_at": now,
            },
            sort_keys=False,
        ).strip()
        lines = ["---", fm, "---", "", "# Global Memory", ""]
        if not approved:
            lines.append("_No approved global memories yet._")
        else:
            for item in approved:
                title = str(item.get("title") or "Memory").strip()
                category = str(item.get("category") or "note")
                tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]
                content = str(item.get("content") or "").strip()
                meta_line = f"- Scope: `global` · Category: `{category}`"
                if tags:
                    meta_line += " · Tags: " + ", ".join(f"`#{t}`" for t in tags)
                lines.extend([f"## {title}", meta_line, "", content, ""])
        target = target_dir / "global-memory.md"
        target.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        return target

    def sync_shared_knowledge_note(self, memories: list[dict[str, Any]]) -> Path:
        """Write/update Obsidian `03 - Knowledge/shared-knowledge.md` with approved shared items."""
        target_dir = self.vault_root / "03 - Knowledge"
        target_dir.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        approved = [
            m for m in memories if m.get("status") == "approved" and m.get("scope") == "shared"
        ]
        fm = yaml.safe_dump(
            {
                "scope": "shared",
                "tags": ["qorvex", "shared-knowledge"],
                "updated_at": now,
            },
            sort_keys=False,
        ).strip()
        lines = ["---", fm, "---", "", "# Shared Knowledge", ""]
        if not approved:
            lines.append("_No approved shared knowledge items yet._")
        else:
            for item in approved:
                title = str(item.get("title") or "Knowledge").strip()
                category = str(item.get("category") or "knowledge")
                tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]
                content = str(item.get("content") or "").strip()
                meta_line = f"- Scope: `shared` · Category: `{category}`"
                if tags:
                    meta_line += " · Tags: " + ", ".join(f"`#{t}`" for t in tags)
                lines.extend([f"## {title}", meta_line, "", content, ""])
        target = target_dir / "shared-knowledge.md"
        target.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        return target

    def write_project_knowledge_note(
        self,
        *,
        project_id: str,
        project_name: str,
        title: str,
        content: str,
    ) -> Path:
        """Create or update an isolated Markdown note in a project's Obsidian knowledge/ folder."""
        proj_root = self.vault_root / "02 - Projects" / self._project_dir_name(project_id, project_name)
        knowledge_dir = proj_root / "knowledge"
        knowledge_dir.mkdir(parents=True, exist_ok=True)
        note_slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "note"
        note_path = knowledge_dir / f"{note_slug[:60]}.md"
        fm = yaml.safe_dump(
            {
                "project_id": project_id,
                "project_name": project_name,
                "title": title.strip(),
                "tags": ["qorvex", "project-knowledge"],
                "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            },
            sort_keys=False,
        ).strip()
        note_path.write_text(
            f"---\n{fm}\n---\n\n# {title.strip()}\n\n{content.strip()}\n",
            encoding="utf-8",
        )
        return note_path

    def sync_project_memory_note(
        self,
        *,
        project_id: str,
        project_name: str,
        workspace_path: str,
        memories: list[dict[str, Any]],
        description: str = "",
        instructions: str = "",
    ) -> Path:
        """Write/update a project's Obsidian Markdown notes and return approved memory path."""
        paths = self.ensure_project_structure(
            project_id=project_id,
            project_name=project_name,
            description=description,
            workspace_path=workspace_path,
            instructions=instructions,
            memories=memories,
        )
        return Path(paths["approved_memory_md"])

    def retrieve_relevant(
        self,
        query: str,
        *,
        limit: int = 3,
        project_id: str | None = None,
    ) -> list[dict[str, str]]:
        """Retrieve relevant vault excerpts for ContextAssembler (project-isolated, data only)."""
        terms = [w for w in re.findall(r"[A-Za-z0-9]{3,}", query.lower()) if w]
        scored: list[tuple[int, VaultNote]] = []
        for note in self.scan_notes():
            note_project_id = note.frontmatter.get("project_id")
            if note_project_id and note_project_id != project_id:
                continue
            haystack = f"{note.title}\n{' '.join(note.tags)}\n{note.content}".lower()
            score = sum(haystack.count(term) for term in terms)
            if project_id and note_project_id == project_id:
                score += 50
            if score > 0 or not terms:
                scored.append((score, note))
        scored.sort(key=lambda item: item[0], reverse=True)
        results: list[dict[str, str]] = []
        for _, note in scored[:limit]:
            excerpt = note.content[:900].strip()
            results.append({"title": note.title, "content": excerpt})
        return results
