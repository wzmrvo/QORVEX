from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
import uuid
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


_UNSET = object()


def _normalize_tags(tags: list[str] | None) -> list[str]:
    if not tags:
        return []
    seen: list[str] = []
    for raw in tags:
        cleaned = str(raw).strip().lstrip("#")
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return seen


def _normalize_category(category: str | None) -> str:
    cleaned = (category or "").strip()
    return cleaned or "note"


class StateStore:
    """User-isolated SQLite operational store for QORVEX metadata, memory, and documents."""

    def __init__(self, db_path: str | Path | None = None):
        if db_path is None:
            project_root = Path(__file__).resolve().parents[3]
            db_path = project_root / "data" / "qorvex_state.db"
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                PRAGMA journal_mode=WAL;

                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    workspace_path TEXT NOT NULL DEFAULT '',
                    instructions TEXT NOT NULL DEFAULT '',
                    archived INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversation_meta (
                    conversation_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    project_id TEXT,
                    active_provider TEXT,
                    active_model TEXT,
                    archived INTEGER NOT NULL DEFAULT 0,
                    summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS message_meta (
                    message_id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    provider TEXT,
                    model_id TEXT,
                    cost_classification TEXT,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    project_id TEXT,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'candidate',
                    source TEXT NOT NULL DEFAULT 'user',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    project_id TEXT,
                    filename TEXT NOT NULL,
                    extension TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    confidential INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    extracted_text TEXT NOT NULL,
                    tables_json TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    warnings_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS generated_files (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    document_id TEXT,
                    title TEXT NOT NULL,
                    format TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_settings (
                    user_id TEXT PRIMARY KEY,
                    failover_json TEXT NOT NULL,
                    privacy_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS failover_events (
                    event_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    conversation_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS usage_records (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    cost_classification TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS beta_feedback (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS skills (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    instructions TEXT NOT NULL DEFAULT '',
                    supported_tasks_json TEXT NOT NULL DEFAULT '[]',
                    required_tools_json TEXT NOT NULL DEFAULT '[]',
                    applicable_agents_json TEXT NOT NULL DEFAULT '[]',
                    scope TEXT NOT NULL DEFAULT 'global',
                    project_id TEXT,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    source TEXT NOT NULL DEFAULT 'custom',
                    scripts_detected INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS plugins (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    name TEXT NOT NULL,
                    version TEXT NOT NULL DEFAULT '1.0.0',
                    author TEXT NOT NULL DEFAULT 'QORVEX',
                    description TEXT NOT NULL DEFAULT '',
                    required_permissions_json TEXT NOT NULL DEFAULT '[]',
                    approved_permissions_json TEXT NOT NULL DEFAULT '[]',
                    sensitive_permissions_json TEXT NOT NULL DEFAULT '[]',
                    dependencies_json TEXT NOT NULL DEFAULT '[]',
                    tools_json TEXT NOT NULL DEFAULT '[]',
                    config_json TEXT NOT NULL DEFAULT '{}',
                    enabled INTEGER NOT NULL DEFAULT 0,
                    trusted INTEGER NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'official',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS connectors (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    name TEXT NOT NULL,
                    connector_type TEXT NOT NULL,
                    auth_type TEXT NOT NULL DEFAULT 'api_key',
                    endpoint_url TEXT NOT NULL DEFAULT '',
                    scopes_json TEXT NOT NULL DEFAULT '[]',
                    approved_actions_json TEXT NOT NULL DEFAULT '[]',
                    available_tools_json TEXT NOT NULL DEFAULT '[]',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'unverified',
                    last_verified_at TEXT NOT NULL DEFAULT '',
                    status_message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS capability_audit_log (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    capability_kind TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    project_id TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )
            cols = {
                row["name"]
                for row in cur.execute("PRAGMA table_info(projects)").fetchall()
            }
            if "workspace_path" not in cols:
                cur.execute(
                    "ALTER TABLE projects ADD COLUMN workspace_path TEXT NOT NULL DEFAULT ''"
                )
            if "instructions" not in cols:
                cur.execute(
                    "ALTER TABLE projects ADD COLUMN instructions TEXT NOT NULL DEFAULT ''"
                )
            if "archived" not in cols:
                cur.execute(
                    "ALTER TABLE projects ADD COLUMN archived INTEGER NOT NULL DEFAULT 0"
                )
            if "pinned" not in cols:
                cur.execute(
                    "ALTER TABLE projects ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0"
                )
            if "template" not in cols:
                cur.execute(
                    "ALTER TABLE projects ADD COLUMN template TEXT NOT NULL DEFAULT 'blank'"
                )
            if "project_type" not in cols:
                cur.execute(
                    "ALTER TABLE projects ADD COLUMN project_type TEXT NOT NULL DEFAULT 'general'"
                )
            if "last_opened_at" not in cols:
                cur.execute(
                    "ALTER TABLE projects ADD COLUMN last_opened_at TEXT NOT NULL DEFAULT ''"
                )
            if "updated_at" not in cols:
                cur.execute(
                    "ALTER TABLE projects ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''"
                )
            mem_cols = {
                row["name"]
                for row in cur.execute("PRAGMA table_info(memories)").fetchall()
            }
            if "category" not in mem_cols:
                cur.execute(
                    "ALTER TABLE memories ADD COLUMN category TEXT NOT NULL DEFAULT 'note'"
                )
            if "tags_json" not in mem_cols:
                cur.execute(
                    "ALTER TABLE memories ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'"
                )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------- Projects ----------

    @staticmethod
    def _decode_project(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["archived"] = bool(d.get("archived", 0))
        d["pinned"] = bool(d.get("pinned", 0))
        d["template"] = d.get("template") or "blank"
        d["project_type"] = d.get("project_type") or "general"
        d["last_opened_at"] = d.get("last_opened_at") or d.get("created_at", "")
        d["updated_at"] = d.get("updated_at") or d.get("created_at", "")
        return d

    def create_project(
        self,
        user_id: str,
        name: str,
        description: str = "",
        workspace_path: str = "",
        instructions: str = "",
        *,
        pinned: bool = False,
        template: str = "blank",
        project_type: str = "general",
    ) -> dict[str, Any]:
        now = _utc_now()
        project_id = f"proj-{uuid.uuid4().hex[:12]}"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO projects (
                    id, user_id, name, description, workspace_path, instructions,
                    archived, pinned, template, project_type, last_opened_at, updated_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    user_id,
                    name.strip(),
                    description.strip(),
                    workspace_path.strip(),
                    instructions.strip(),
                    int(bool(pinned)),
                    (template or "blank").strip(),
                    (project_type or "general").strip(),
                    now,
                    now,
                    now,
                ),
            )
            self._conn.commit()
        return self.get_project(user_id, project_id)  # type: ignore[return-value]

    def list_projects(
        self,
        user_id: str,
        *,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM projects WHERE user_id = ?"
        if not include_archived:
            sql += " AND archived = 0"
        sql += " ORDER BY pinned DESC, COALESCE(NULLIF(last_opened_at, ''), created_at) DESC"
        with self._lock:
            rows = self._conn.execute(sql, (user_id,)).fetchall()
            return [self._decode_project(r) for r in rows]

    def get_project(self, user_id: str, project_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM projects WHERE id = ? AND user_id = ?",
                (project_id, user_id),
            ).fetchone()
            return self._decode_project(row) if row else None

    def update_project(
        self,
        user_id: str,
        project_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        workspace_path: str | None = None,
        instructions: str | None = None,
        archived: bool | None = None,
        pinned: bool | None = None,
        project_type: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self.get_project(user_id, project_id)
            if not existing:
                return None
            next_name = name.strip() if name is not None and name.strip() else existing["name"]
            next_desc = description.strip() if description is not None else existing["description"]
            next_ws = workspace_path.strip() if workspace_path is not None else existing["workspace_path"]
            next_inst = instructions.strip() if instructions is not None else existing["instructions"]
            next_arch = int(archived) if archived is not None else int(existing["archived"])
            next_pinned = int(pinned) if pinned is not None else int(existing.get("pinned", False))
            next_type = (
                project_type.strip()
                if project_type is not None and project_type.strip()
                else existing.get("project_type", "general")
            )
            now = _utc_now()
            self._conn.execute(
                """
                UPDATE projects
                SET name = ?, description = ?, workspace_path = ?, instructions = ?,
                    archived = ?, pinned = ?, project_type = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    next_name,
                    next_desc,
                    next_ws,
                    next_inst,
                    next_arch,
                    next_pinned,
                    next_type,
                    now,
                    project_id,
                    user_id,
                ),
            )
            self._conn.commit()
            return self.get_project(user_id, project_id)

    def touch_project_opened(self, user_id: str, project_id: str) -> dict[str, Any] | None:
        now = _utc_now()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE projects SET last_opened_at = ? WHERE id = ? AND user_id = ?",
                (now, project_id, user_id),
            )
            self._conn.commit()
            if cur.rowcount == 0:
                return None
            return self.get_project(user_id, project_id)

    def delete_project(self, user_id: str, project_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM projects WHERE id = ? AND user_id = ?",
                (project_id, user_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- Conversation Metadata (Ownership Isolation) ----------

    def upsert_conversation_meta(
        self,
        *,
        conversation_id: str,
        user_id: str,
        title: str,
        project_id: str | None = None,
        active_provider: str | None = None,
        active_model: str | None = None,
        archived: bool | None = None,
        summary: str | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM conversation_meta WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            if existing is not None:
                if existing["user_id"] != user_id:
                    raise PermissionError("Conversation belongs to another user.")
                next_title = title.strip() if title else existing["title"]
                next_project = project_id if project_id is not None else existing["project_id"]
                next_provider = active_provider if active_provider is not None else existing["active_provider"]
                next_model = active_model if active_model is not None else existing["active_model"]
                next_archived = int(archived) if archived is not None else existing["archived"]
                next_summary = summary if summary is not None else existing["summary"]
                self._conn.execute(
                    """
                    UPDATE conversation_meta
                    SET title = ?, project_id = ?, active_provider = ?, active_model = ?,
                        archived = ?, summary = ?, updated_at = ?
                    WHERE conversation_id = ? AND user_id = ?
                    """,
                    (
                        next_title,
                        next_project,
                        next_provider,
                        next_model,
                        next_archived,
                        next_summary,
                        now,
                        conversation_id,
                        user_id,
                    ),
                )
            else:
                self._conn.execute(
                    """
                    INSERT INTO conversation_meta
                    (conversation_id, user_id, title, project_id, active_provider, active_model, archived, summary, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        conversation_id,
                        user_id,
                        title.strip() or "New Conversation",
                        project_id,
                        active_provider,
                        active_model,
                        int(bool(archived)),
                        summary or "",
                        now,
                        now,
                    ),
                )
            self._conn.commit()
            return self.get_conversation_meta(user_id, conversation_id)  # type: ignore[return-value]

    def get_conversation_meta(self, user_id: str, conversation_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM conversation_meta WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            item["archived"] = bool(item["archived"])
            return item

    def list_conversations_meta(
        self,
        user_id: str,
        *,
        query: str = "",
        include_archived: bool = False,
        project_id: str | None = None,
        personal_only: bool = False,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM conversation_meta WHERE user_id = ?"
        params: list[Any] = [user_id]
        if not include_archived:
            sql += " AND archived = 0"
        if project_id is not None:
            sql += " AND project_id = ?"
            params.append(project_id)
        elif personal_only:
            sql += " AND project_id IS NULL"
        if query.strip():
            sql += " AND (LOWER(title) LIKE ? OR LOWER(summary) LIKE ?)"
            q = f"%{query.strip().lower()}%"
            params.extend([q, q])
        sql += " ORDER BY updated_at DESC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            items = []
            for r in rows:
                d = dict(r)
                d["archived"] = bool(d["archived"])
                d["id"] = d["conversation_id"]
                items.append(d)
            return items

    def delete_conversation_meta(self, user_id: str, conversation_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM conversation_meta WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
            self._conn.execute(
                "DELETE FROM message_meta WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def record_message_meta(
        self,
        *,
        message_id: str,
        conversation_id: str,
        user_id: str,
        provider: str | None = None,
        model_id: str | None = None,
        cost_classification: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO message_meta
                (message_id, conversation_id, user_id, provider, model_id, cost_classification, input_tokens, output_tokens, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    conversation_id,
                    user_id,
                    provider,
                    model_id,
                    cost_classification,
                    input_tokens,
                    output_tokens,
                    _utc_now(),
                ),
            )
            self._conn.commit()

    def get_message_meta_map(self, user_id: str, conversation_id: str) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM message_meta WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchall()
            return {r["message_id"]: dict(r) for r in rows}

    def delete_message_meta_ids(
        self,
        user_id: str,
        conversation_id: str,
        message_ids: list[str],
    ) -> None:
        if not message_ids:
            return
        placeholders = ",".join("?" for _ in message_ids)
        with self._lock:
            self._conn.execute(
                f"DELETE FROM message_meta WHERE user_id = ? AND conversation_id = ? AND message_id IN ({placeholders})",
                [user_id, conversation_id, *message_ids],
            )
            self._conn.commit()

    # ---------- Shared Memory ----------

    @staticmethod
    def _decode_memory(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        raw_tags = d.pop("tags_json", "[]")
        try:
            parsed_tags = json.loads(raw_tags or "[]")
            d["tags"] = _normalize_tags(parsed_tags if isinstance(parsed_tags, list) else [])
        except Exception:
            d["tags"] = []
        d["category"] = _normalize_category(d.get("category"))
        return d

    def create_memory(
        self,
        *,
        user_id: str,
        scope: str,
        title: str,
        content: str,
        project_id: str | None = None,
        status: str = "candidate",
        source: str = "user",
        category: str = "note",
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        clean_category = _normalize_category(category)
        clean_tags = _normalize_tags(tags)
        effective_project_id = None if scope in ("global", "shared") else project_id
        mem_id = f"mem-{uuid.uuid4().hex[:12]}"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO memories (id, user_id, scope, project_id, title, content, status, source, category, tags_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mem_id,
                    user_id,
                    scope,
                    effective_project_id,
                    title.strip(),
                    content.strip(),
                    status,
                    source,
                    clean_category,
                    json.dumps(clean_tags),
                    now,
                    now,
                ),
            )
            self._conn.commit()
        return self.get_memory(user_id, mem_id)  # type: ignore[return-value]

    def list_memories(
        self,
        user_id: str,
        *,
        scope: str | None = None,
        project_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM memories WHERE user_id = ?"
        params: list[Any] = [user_id]
        if scope is not None:
            sql += " AND scope = ?"
            params.append(scope)
        if project_id is not None:
            sql += " AND project_id = ?"
            params.append(project_id)
        if status is not None:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY updated_at DESC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._decode_memory(r) for r in rows]

    def update_memory(
        self,
        user_id: str,
        memory_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        status: str | None = None,
        scope: str | None = None,
        project_id: Any = _UNSET,
        category: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memories WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            ).fetchone()
            if not row:
                return None
            existing = self._decode_memory(row)
            next_title = title.strip() if title is not None else existing["title"]
            next_content = content.strip() if content is not None else existing["content"]
            next_status = status if status is not None else existing["status"]
            next_scope = scope if scope is not None else existing["scope"]
            next_project_id = (
                existing["project_id"] if project_id is _UNSET else project_id
            )
            if next_scope in ("global", "shared"):
                next_project_id = None
            next_category = (
                _normalize_category(category)
                if category is not None
                else existing["category"]
            )
            next_tags = (
                _normalize_tags(tags)
                if tags is not None
                else existing["tags"]
            )
            now = _utc_now()
            self._conn.execute(
                """
                UPDATE memories
                SET title = ?, content = ?, status = ?, scope = ?, project_id = ?,
                    category = ?, tags_json = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    next_title,
                    next_content,
                    next_status,
                    next_scope,
                    next_project_id,
                    next_category,
                    json.dumps(next_tags),
                    now,
                    memory_id,
                    user_id,
                ),
            )
            self._conn.commit()
            return self.get_memory(user_id, memory_id)

    def get_memory(self, user_id: str, memory_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memories WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            ).fetchone()
            return self._decode_memory(row) if row else None

    def delete_memory(self, user_id: str, memory_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM memories WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- Documents & Generated Files ----------

    def save_document(
        self,
        *,
        user_id: str,
        project_id: str | None,
        filename: str,
        extension: str,
        mime_type: str,
        size_bytes: int,
        sha256: str,
        confidential: bool,
        status: str,
        extracted_text: str,
        tables: list[dict[str, Any]],
        metadata: dict[str, Any],
        warnings: list[str],
    ) -> dict[str, Any]:
        doc_id = f"doc-{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO documents
                (id, user_id, project_id, filename, extension, mime_type, size_bytes, sha256,
                 confidential, status, extracted_text, tables_json, metadata_json, warnings_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    user_id,
                    project_id,
                    filename,
                    extension,
                    mime_type,
                    size_bytes,
                    sha256,
                    int(confidential),
                    status,
                    extracted_text,
                    json.dumps(tables),
                    json.dumps(metadata),
                    json.dumps(warnings),
                    now,
                ),
            )
            self._conn.commit()
        return self.get_document(user_id, doc_id)  # type: ignore[return-value]

    @staticmethod
    def _decode_doc(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["confidential"] = bool(d["confidential"])
        d["tables"] = json.loads(d.pop("tables_json") or "[]")
        d["metadata"] = json.loads(d.pop("metadata_json") or "{}")
        d["warnings"] = json.loads(d.pop("warnings_json") or "[]")
        return d

    def list_documents(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM documents WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [self._decode_doc(r) for r in rows]

    def get_document(self, user_id: str, doc_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM documents WHERE id = ? AND user_id = ?",
                (doc_id, user_id),
            ).fetchone()
            return self._decode_doc(row) if row else None

    def delete_document(self, user_id: str, doc_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM documents WHERE id = ? AND user_id = ?",
                (doc_id, user_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def save_generated_file(
        self,
        *,
        user_id: str,
        document_id: str | None,
        title: str,
        fmt: str,
        file_path: str,
        size_bytes: int,
        revision: int = 1,
    ) -> dict[str, Any]:
        file_id = f"gen-{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO generated_files
                (id, user_id, document_id, title, format, file_path, size_bytes, revision, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (file_id, user_id, document_id, title, fmt, file_path, size_bytes, revision, now),
            )
            self._conn.commit()
        return self.get_generated_file(user_id, file_id)  # type: ignore[return-value]

    def list_generated_files(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, user_id, document_id, title, format, size_bytes, revision, created_at FROM generated_files WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_generated_file(self, user_id: str, file_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM generated_files WHERE id = ? AND user_id = ?",
                (file_id, user_id),
            ).fetchone()
            return dict(row) if row else None

    # ---------- Settings, Failover Events, Usage & Feedback ----------

    def get_user_settings(self, user_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM user_settings WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "failover": json.loads(row["failover_json"]),
                "privacy": json.loads(row["privacy_json"]),
                "updated_at": row["updated_at"],
            }

    def save_user_settings(
        self,
        user_id: str,
        *,
        failover: dict[str, Any],
        privacy: dict[str, Any],
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO user_settings (user_id, failover_json, privacy_json, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (user_id, json.dumps(failover), json.dumps(privacy), now),
            )
            self._conn.commit()
        return {"failover": failover, "privacy": privacy, "updated_at": now}

    def record_failover_event(self, user_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO failover_events (event_id, user_id, conversation_id, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    event["event_id"],
                    user_id,
                    event["conversation_id"],
                    json.dumps(event),
                    event.get("failed_at") or _utc_now(),
                ),
            )
            self._conn.commit()

    def list_failover_events(
        self,
        user_id: str,
        *,
        conversation_id: str | None = None,
    ) -> list[dict[str, Any]]:
        sql = "SELECT payload_json FROM failover_events WHERE user_id = ?"
        params: list[Any] = [user_id]
        if conversation_id is not None:
            sql += " AND conversation_id = ?"
            params.append(conversation_id)
        sql += " ORDER BY created_at DESC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [json.loads(r["payload_json"]) for r in rows]

    def record_usage(
        self,
        *,
        user_id: str,
        provider: str,
        model_id: str,
        cost_classification: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO usage_records (id, user_id, provider, model_id, cost_classification, input_tokens, output_tokens, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"use-{uuid.uuid4().hex[:12]}",
                    user_id,
                    provider,
                    model_id,
                    cost_classification,
                    input_tokens,
                    output_tokens,
                    _utc_now(),
                ),
            )
            self._conn.commit()

    def get_usage_summary(self, user_id: str) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT provider, model_id, cost_classification, input_tokens, output_tokens, created_at FROM usage_records WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            records = [dict(r) for r in rows]
            return {
                "total_requests": len(records),
                "total_input_tokens": sum(r["input_tokens"] for r in records),
                "total_output_tokens": sum(r["output_tokens"] for r in records),
                "records": records[:50],
            }

    def create_feedback(self, user_id: str, category: str, message: str) -> dict[str, Any]:
        item = {
            "id": f"fb-{uuid.uuid4().hex[:12]}",
            "user_id": user_id,
            "category": category.strip() or "general",
            "message": message.strip(),
            "created_at": _utc_now(),
        }
        with self._lock:
            self._conn.execute(
                "INSERT INTO beta_feedback (id, user_id, category, message, created_at) VALUES (?, ?, ?, ?, ?)",
                (item["id"], user_id, item["category"], item["message"], item["created_at"]),
            )
            self._conn.commit()
        return item

    def list_feedback(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, category, message, created_at FROM beta_feedback WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ---------- Skills, Plugins, Connectors & Capability Audit ----------

    @staticmethod
    def _decode_json_list(raw: Any) -> list[Any]:
        try:
            parsed = json.loads(raw or "[]")
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []

    @staticmethod
    def _decode_json_dict(raw: Any) -> dict[str, Any]:
        try:
            parsed = json.loads(raw or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def _decode_skill(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["supported_tasks"] = self._decode_json_list(d.pop("supported_tasks_json", "[]"))
        d["required_tools"] = self._decode_json_list(d.pop("required_tools_json", "[]"))
        d["applicable_agents"] = self._decode_json_list(d.pop("applicable_agents_json", "[]"))
        d["enabled"] = bool(d.get("enabled", 1))
        d["scripts_detected"] = bool(d.get("scripts_detected", 0))
        return d

    def create_skill(
        self,
        *,
        user_id: str,
        slug: str,
        name: str,
        description: str,
        instructions: str,
        supported_tasks: list[str] | None = None,
        required_tools: list[str] | None = None,
        applicable_agents: list[str] | None = None,
        scope: str = "global",
        project_id: str | None = None,
        enabled: bool = True,
        source: str = "custom",
        scripts_detected: bool = False,
    ) -> dict[str, Any]:
        skill_id = f"skl-{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        effective_pid = None if scope == "global" else project_id
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO skills (
                    id, user_id, slug, name, description, instructions,
                    supported_tasks_json, required_tools_json, applicable_agents_json,
                    scope, project_id, enabled, source, scripts_detected, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    skill_id,
                    user_id,
                    slug.strip().lower(),
                    name.strip(),
                    description.strip(),
                    instructions.strip(),
                    json.dumps(list(supported_tasks or [])),
                    json.dumps(list(required_tools or [])),
                    json.dumps(list(applicable_agents or ["openai", "anthropic", "gemini", "freellmapi"])),
                    scope,
                    effective_pid,
                    int(bool(enabled)),
                    source,
                    int(bool(scripts_detected)),
                    now,
                    now,
                ),
            )
            self._conn.commit()
        return self.get_skill(user_id, skill_id)  # type: ignore[return-value]

    def list_skills(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM skills WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
            return [self._decode_skill(r) for r in rows]

    def get_skill(self, user_id: str, skill_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM skills WHERE id = ? AND user_id = ?",
                (skill_id, user_id),
            ).fetchone()
            return self._decode_skill(row) if row else None

    def update_skill(
        self,
        user_id: str,
        skill_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        instructions: str | None = None,
        supported_tasks: list[str] | None = None,
        required_tools: list[str] | None = None,
        applicable_agents: list[str] | None = None,
        scope: str | None = None,
        project_id: Any = _UNSET,
        enabled: bool | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self.get_skill(user_id, skill_id)
            if not existing:
                return None
            next_scope = scope if scope is not None else existing["scope"]
            next_pid = existing["project_id"] if project_id is _UNSET else project_id
            if next_scope == "global":
                next_pid = None
            now = _utc_now()
            self._conn.execute(
                """
                UPDATE skills
                SET name = ?, description = ?, instructions = ?,
                    supported_tasks_json = ?, required_tools_json = ?, applicable_agents_json = ?,
                    scope = ?, project_id = ?, enabled = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    name.strip() if name is not None else existing["name"],
                    description.strip() if description is not None else existing["description"],
                    instructions.strip() if instructions is not None else existing["instructions"],
                    json.dumps(supported_tasks if supported_tasks is not None else existing["supported_tasks"]),
                    json.dumps(required_tools if required_tools is not None else existing["required_tools"]),
                    json.dumps(applicable_agents if applicable_agents is not None else existing["applicable_agents"]),
                    next_scope,
                    next_pid,
                    int(bool(enabled)) if enabled is not None else int(existing["enabled"]),
                    now,
                    skill_id,
                    user_id,
                ),
            )
            self._conn.commit()
            return self.get_skill(user_id, skill_id)

    def delete_skill(self, user_id: str, skill_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM skills WHERE id = ? AND user_id = ?",
                (skill_id, user_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def _decode_plugin(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["required_permissions"] = self._decode_json_list(d.pop("required_permissions_json", "[]"))
        d["approved_permissions"] = self._decode_json_list(d.pop("approved_permissions_json", "[]"))
        d["sensitive_permissions"] = self._decode_json_list(d.pop("sensitive_permissions_json", "[]"))
        d["dependencies"] = self._decode_json_list(d.pop("dependencies_json", "[]"))
        d["tools"] = self._decode_json_list(d.pop("tools_json", "[]"))
        d["config"] = self._decode_json_dict(d.pop("config_json", "{}"))
        d["enabled"] = bool(d.get("enabled", 0))
        d["trusted"] = bool(d.get("trusted", 0))
        return d

    def upsert_plugin(
        self,
        *,
        user_id: str,
        slug: str,
        name: str,
        version: str,
        author: str,
        description: str,
        required_permissions: list[str],
        approved_permissions: list[str],
        sensitive_permissions: list[str],
        dependencies: list[str],
        tools: list[dict[str, Any]],
        config: dict[str, Any] | None = None,
        enabled: bool = False,
        trusted: bool = False,
        source: str = "official",
    ) -> dict[str, Any]:
        now = _utc_now()
        clean_slug = slug.strip().lower()
        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM plugins WHERE user_id = ? AND slug = ?",
                (user_id, clean_slug),
            ).fetchone()
            plugin_id = existing["id"] if existing else f"plg-{uuid.uuid4().hex[:12]}"
            if existing:
                self._conn.execute(
                    """
                    UPDATE plugins
                    SET name = ?, version = ?, author = ?, description = ?,
                        required_permissions_json = ?, approved_permissions_json = ?,
                        sensitive_permissions_json = ?, dependencies_json = ?, tools_json = ?,
                        config_json = ?, enabled = ?, trusted = ?, source = ?, updated_at = ?
                    WHERE id = ? AND user_id = ?
                    """,
                    (
                        name.strip(),
                        version.strip(),
                        author.strip(),
                        description.strip(),
                        json.dumps(required_permissions),
                        json.dumps(approved_permissions),
                        json.dumps(sensitive_permissions),
                        json.dumps(dependencies),
                        json.dumps(tools),
                        json.dumps(config or {}),
                        int(bool(enabled)),
                        int(bool(trusted)),
                        source,
                        now,
                        plugin_id,
                        user_id,
                    ),
                )
            else:
                self._conn.execute(
                    """
                    INSERT INTO plugins (
                        id, user_id, slug, name, version, author, description,
                        required_permissions_json, approved_permissions_json, sensitive_permissions_json,
                        dependencies_json, tools_json, config_json, enabled, trusted, source, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        plugin_id,
                        user_id,
                        clean_slug,
                        name.strip(),
                        version.strip(),
                        author.strip(),
                        description.strip(),
                        json.dumps(required_permissions),
                        json.dumps(approved_permissions),
                        json.dumps(sensitive_permissions),
                        json.dumps(dependencies),
                        json.dumps(tools),
                        json.dumps(config or {}),
                        int(bool(enabled)),
                        int(bool(trusted)),
                        source,
                        now,
                        now,
                    ),
                )
            self._conn.commit()
            return self.get_plugin(user_id, plugin_id)  # type: ignore[return-value]

    def list_plugins(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM plugins WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
            return [self._decode_plugin(r) for r in rows]

    def get_plugin(self, user_id: str, plugin_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM plugins WHERE id = ? AND user_id = ?",
                (plugin_id, user_id),
            ).fetchone()
            return self._decode_plugin(row) if row else None

    def update_plugin(
        self,
        user_id: str,
        plugin_id: str,
        *,
        enabled: bool | None = None,
        trusted: bool | None = None,
        approved_permissions: list[str] | None = None,
        config: dict[str, Any] | None = None,
        version: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self.get_plugin(user_id, plugin_id)
            if not existing:
                return None
            now = _utc_now()
            self._conn.execute(
                """
                UPDATE plugins
                SET enabled = ?, trusted = ?, approved_permissions_json = ?, config_json = ?,
                    version = ?, description = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    int(bool(enabled)) if enabled is not None else int(existing["enabled"]),
                    int(bool(trusted)) if trusted is not None else int(existing["trusted"]),
                    json.dumps(
                        approved_permissions
                        if approved_permissions is not None
                        else existing["approved_permissions"]
                    ),
                    json.dumps(config if config is not None else existing["config"]),
                    version.strip() if version is not None else existing["version"],
                    description.strip() if description is not None else existing["description"],
                    now,
                    plugin_id,
                    user_id,
                ),
            )
            self._conn.commit()
            return self.get_plugin(user_id, plugin_id)

    def delete_plugin(self, user_id: str, plugin_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM plugins WHERE id = ? AND user_id = ?",
                (plugin_id, user_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def _decode_connector(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["scopes"] = self._decode_json_list(d.pop("scopes_json", "[]"))
        d["approved_actions"] = self._decode_json_list(d.pop("approved_actions_json", "[]"))
        d["available_tools"] = self._decode_json_list(d.pop("available_tools_json", "[]"))
        d["enabled"] = bool(d.get("enabled", 1))
        return d

    def create_connector(
        self,
        *,
        user_id: str,
        slug: str,
        name: str,
        connector_type: str,
        auth_type: str,
        endpoint_url: str = "",
        scopes: list[str] | None = None,
        approved_actions: list[str] | None = None,
        available_tools: list[dict[str, Any]] | None = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        conn_id = f"con-{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO connectors (
                    id, user_id, slug, name, connector_type, auth_type, endpoint_url,
                    scopes_json, approved_actions_json, available_tools_json, enabled,
                    status, last_verified_at, status_message, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unverified', '', '', ?, ?)
                """,
                (
                    conn_id,
                    user_id,
                    slug.strip().lower(),
                    name.strip(),
                    connector_type.strip().lower(),
                    auth_type.strip().lower(),
                    endpoint_url.strip(),
                    json.dumps(list(scopes or [])),
                    json.dumps(list(approved_actions or [])),
                    json.dumps(list(available_tools or [])),
                    int(bool(enabled)),
                    now,
                    now,
                ),
            )
            self._conn.commit()
        return self.get_connector(user_id, conn_id)  # type: ignore[return-value]

    def list_connectors(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM connectors WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
            return [self._decode_connector(r) for r in rows]

    def get_connector(self, user_id: str, connector_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM connectors WHERE id = ? AND user_id = ?",
                (connector_id, user_id),
            ).fetchone()
            return self._decode_connector(row) if row else None

    def update_connector(
        self,
        user_id: str,
        connector_id: str,
        *,
        name: str | None = None,
        endpoint_url: str | None = None,
        scopes: list[str] | None = None,
        approved_actions: list[str] | None = None,
        available_tools: list[dict[str, Any]] | None = None,
        enabled: bool | None = None,
        status: str | None = None,
        last_verified_at: str | None = None,
        status_message: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self.get_connector(user_id, connector_id)
            if not existing:
                return None
            now = _utc_now()
            self._conn.execute(
                """
                UPDATE connectors
                SET name = ?, endpoint_url = ?, scopes_json = ?, approved_actions_json = ?,
                    available_tools_json = ?, enabled = ?, status = ?, last_verified_at = ?,
                    status_message = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    name.strip() if name is not None else existing["name"],
                    endpoint_url.strip() if endpoint_url is not None else existing["endpoint_url"],
                    json.dumps(scopes if scopes is not None else existing["scopes"]),
                    json.dumps(
                        approved_actions
                        if approved_actions is not None
                        else existing["approved_actions"]
                    ),
                    json.dumps(
                        available_tools
                        if available_tools is not None
                        else existing["available_tools"]
                    ),
                    int(bool(enabled)) if enabled is not None else int(existing["enabled"]),
                    status if status is not None else existing["status"],
                    last_verified_at if last_verified_at is not None else existing["last_verified_at"],
                    status_message if status_message is not None else existing["status_message"],
                    now,
                    connector_id,
                    user_id,
                ),
            )
            self._conn.commit()
            return self.get_connector(user_id, connector_id)

    def delete_connector(self, user_id: str, connector_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM connectors WHERE id = ? AND user_id = ?",
                (connector_id, user_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def record_capability_audit(
        self,
        *,
        user_id: str,
        capability_kind: str,
        capability_id: str,
        action: str,
        status: str,
        detail: str = "",
        project_id: str | None = None,
    ) -> dict[str, Any]:
        entry = {
            "id": f"aud-{uuid.uuid4().hex[:12]}",
            "user_id": user_id,
            "capability_kind": capability_kind,
            "capability_id": capability_id,
            "action": action,
            "status": status,
            "detail": detail[:400],
            "project_id": project_id,
            "created_at": _utc_now(),
        }
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO capability_audit_log
                (id, user_id, capability_kind, capability_id, action, status, detail, project_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry["id"],
                    user_id,
                    capability_kind,
                    capability_id,
                    action,
                    status,
                    entry["detail"],
                    project_id,
                    entry["created_at"],
                ),
            )
            self._conn.commit()
        return entry

    def list_capability_audit(self, user_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM capability_audit_log WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_all_user_data(self, user_id: str) -> dict[str, int]:
        tables = (
            "projects",
            "conversation_meta",
            "message_meta",
            "memories",
            "documents",
            "generated_files",
            "user_settings",
            "failover_events",
            "usage_records",
            "beta_feedback",
            "skills",
            "plugins",
            "connectors",
            "capability_audit_log",
        )
        counts: dict[str, int] = {}
        with self._lock:
            for tbl in tables:
                cur = self._conn.execute(f"DELETE FROM {tbl} WHERE user_id = ?", (user_id,))
                counts[tbl] = cur.rowcount
            self._conn.commit()
        return counts
