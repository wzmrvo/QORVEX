from dataclasses import asdict, dataclass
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

    def retrieve_relevant(self, query: str, *, limit: int = 3) -> list[dict[str, str]]:
        """Retrieve relevant vault excerpts for ContextAssembler (data only)."""
        terms = [w for w in re.findall(r"[A-Za-z0-9]{3,}", query.lower()) if w]
        scored: list[tuple[int, VaultNote]] = []
        for note in self.scan_notes():
            haystack = f"{note.title}\n{' '.join(note.tags)}\n{note.content}".lower()
            score = sum(haystack.count(term) for term in terms)
            if score > 0 or not terms:
                scored.append((score, note))
        scored.sort(key=lambda item: item[0], reverse=True)
        results: list[dict[str, str]] = []
        for _, note in scored[:limit]:
            excerpt = note.content[:900].strip()
            results.append({"title": note.title, "content": excerpt})
        return results
