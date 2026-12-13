from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
import uuid
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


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
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------- Projects ----------

    def create_project(self, user_id: str, name: str, description: str = "") -> dict[str, Any]:
        project = {
            "id": f"proj-{uuid.uuid4().hex[:12]}",
            "user_id": user_id,
            "name": name.strip(),
            "description": description.strip(),
            "created_at": _utc_now(),
        }
        with self._lock:
            self._conn.execute(
                "INSERT INTO projects (id, user_id, name, description, created_at) VALUES (?, ?, ?, ?, ?)",
                (project["id"], user_id, project["name"], project["description"], project["created_at"]),
            )
            self._conn.commit()
        return project

    def list_projects(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, user_id, name, description, created_at FROM projects WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_project(self, user_id: str, project_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, user_id, name, description, created_at FROM projects WHERE id = ? AND user_id = ?",
                (project_id, user_id),
            ).fetchone()
            return dict(row) if row else None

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
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM conversation_meta WHERE user_id = ?"
        params: list[Any] = [user_id]
        if not include_archived:
            sql += " AND archived = 0"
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

    # ---------- Shared Memory ----------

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
    ) -> dict[str, Any]:
        now = _utc_now()
        item = {
            "id": f"mem-{uuid.uuid4().hex[:12]}",
            "user_id": user_id,
            "scope": scope,
            "project_id": project_id,
            "title": title.strip(),
            "content": content.strip(),
            "status": status,
            "source": source,
            "created_at": now,
            "updated_at": now,
        }
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO memories (id, user_id, scope, project_id, title, content, status, source, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["id"],
                    user_id,
                    scope,
                    project_id,
                    item["title"],
                    item["content"],
                    status,
                    source,
                    now,
                    now,
                ),
            )
            self._conn.commit()
        return item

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
            return [dict(r) for r in rows]

    def update_memory(
        self,
        user_id: str,
        memory_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memories WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            ).fetchone()
            if not row:
                return None
            next_title = title.strip() if title is not None else row["title"]
            next_content = content.strip() if content is not None else row["content"]
            next_status = status if status is not None else row["status"]
            now = _utc_now()
            self._conn.execute(
                "UPDATE memories SET title = ?, content = ?, status = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (next_title, next_content, next_status, now, memory_id, user_id),
            )
            self._conn.commit()
            updated = self._conn.execute(
                "SELECT * FROM memories WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            ).fetchone()
            return dict(updated) if updated else None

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
        )
        counts: dict[str, int] = {}
        with self._lock:
            for tbl in tables:
                cur = self._conn.execute(f"DELETE FROM {tbl} WHERE user_id = ?", (user_id,))
                counts[tbl] = cur.rowcount
            self._conn.commit()
        return counts
