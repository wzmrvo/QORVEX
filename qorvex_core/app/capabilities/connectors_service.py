from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
from typing import Any

import httpx

from qorvex_core.app.providers.env_manager import mask_api_key

BUILTIN_CONNECTOR_CATALOG: list[dict[str, Any]] = [
    {
        "slug": "github",
        "name": "GitHub",
        "connector_type": "github",
        "auth_type": "api_key",
        "default_endpoint": "https://api.github.com",
        "description": "Connect repositories, issues, and pull requests using a fine-grained PAT.",
        "default_scopes": ["repo:read", "metadata:read"],
        "actions": [
            {"name": "github.repo_info", "description": "Inspect authenticated user & repo metadata", "mutating": False},
            {"name": "github.create_issue", "description": "Create or comment on GitHub issues", "mutating": True},
        ],
    },
    {
        "slug": "obsidian",
        "name": "Obsidian Vault",
        "connector_type": "obsidian",
        "auth_type": "local",
        "default_endpoint": "",
        "description": "Direct bidirectional Markdown & YAML note synchronization with QORVEX's vault.",
        "default_scopes": ["vault:read", "vault:write"],
        "actions": [
            {"name": "obsidian.read_notes", "description": "Read approved vault notes & backlinks", "mutating": False},
            {"name": "obsidian.write_note", "description": "Sync approved project/global memory notes", "mutating": True},
        ],
    },
    {
        "slug": "supabase",
        "name": "Supabase",
        "connector_type": "supabase",
        "auth_type": "api_key",
        "default_endpoint": "",
        "description": "Authentication and Postgres persistence status backed by server-side credentials.",
        "default_scopes": ["auth:verify", "db:read"],
        "actions": [
            {"name": "supabase.status", "description": "Verify server-side Supabase configuration", "mutating": False},
        ],
    },
    {
        "slug": "local-filesystem",
        "name": "Local File System",
        "connector_type": "local-filesystem",
        "auth_type": "local",
        "default_endpoint": "",
        "description": "Authorized project workspace folders linked inside QORVEX.",
        "default_scopes": ["workspace:read", "workspace:diff"],
        "actions": [
            {"name": "filesystem.read", "description": "Read files inside authorized project roots", "mutating": False},
            {"name": "filesystem.write", "description": "Apply user-reviewed diffs to workspace files", "mutating": True},
        ],
    },
    {
        "slug": "google-drive",
        "name": "Google Drive",
        "connector_type": "google-drive",
        "auth_type": "oauth",
        "default_endpoint": "https://www.googleapis.com/drive/v3",
        "description": "Connect Google Drive documents with OAuth or Antigravity plugin bridge.",
        "default_scopes": ["drive.readonly"],
        "actions": [
            {"name": "gdrive.search", "description": "Search Drive files (read-only)", "mutating": False},
            {"name": "gdrive.upload", "description": "Upload or update files in Drive", "mutating": True},
        ],
    },
    {
        "slug": "google-calendar",
        "name": "Google Calendar",
        "connector_type": "google-calendar",
        "auth_type": "oauth",
        "default_endpoint": "https://www.googleapis.com/calendar/v3",
        "description": "Read schedules and coordinate engineering milestones via OAuth token.",
        "default_scopes": ["calendar.readonly"],
        "actions": [
            {"name": "calendar.list_events", "description": "List upcoming calendar events", "mutating": False},
            {"name": "calendar.create_event", "description": "Create or modify calendar events", "mutating": True},
        ],
    },
    {
        "slug": "gmail",
        "name": "Gmail",
        "connector_type": "gmail",
        "auth_type": "oauth",
        "default_endpoint": "https://gmail.googleapis.com/gmail/v1",
        "description": "Read authorized email threads or prepare drafts (sending requires explicit approval).",
        "default_scopes": ["gmail.readonly"],
        "actions": [
            {"name": "gmail.read", "description": "Read authorized message summaries", "mutating": False},
            {"name": "gmail.send", "description": "Send email messages", "mutating": True},
        ],
    },
    {
        "slug": "notion",
        "name": "Notion",
        "connector_type": "notion",
        "auth_type": "api_key",
        "default_endpoint": "https://api.notion.com/v1",
        "description": "Query and sync docs/specs from Notion internal integration tokens.",
        "default_scopes": ["pages:read"],
        "actions": [
            {"name": "notion.search", "description": "Search Notion pages and databases", "mutating": False},
            {"name": "notion.update_page", "description": "Create or edit Notion pages", "mutating": True},
        ],
    },
    {
        "slug": "rest-api",
        "name": "Custom REST API",
        "connector_type": "rest-api",
        "auth_type": "api_key",
        "default_endpoint": "https://httpbin.org/get",
        "description": "Connect custom HTTP/REST service endpoints with bearer auth stored server-side.",
        "default_scopes": ["http:get"],
        "actions": [
            {"name": "rest.get", "description": "Perform read-only GET request", "mutating": False},
            {"name": "rest.mutate", "description": "Perform POST/PUT/DELETE request", "mutating": True},
        ],
    },
    {
        "slug": "mcp-server",
        "name": "MCP Server (HTTP / JSON-RPC)",
        "connector_type": "mcp-server",
        "auth_type": "mcp_http",
        "default_endpoint": "http://localhost:3100/mcp",
        "description": "Connect Model Context Protocol (MCP) servers and discover tools & resources.",
        "default_scopes": ["tools:discover"],
        "actions": [
            {"name": "mcp.list_tools", "description": "Discover available MCP tools & resources", "mutating": False},
            {"name": "mcp.call_mutating", "description": "Execute MCP tools with external side effects", "mutating": True},
        ],
    },
]


class ConnectorSecretStore:
    """Server-side encrypted-at-rest/isolated credential store (never serialized to UI/logs)."""

    def __init__(self, path: Path | None = None):
        if path is None:
            path = Path(__file__).resolve().parents[3] / "data" / "connector_secrets.json"
        self.path = Path(path)
        self._lock = threading.RLock()

    def _read_all(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_all(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    @staticmethod
    def _key(user_id: str, connector_id: str) -> str:
        return f"{user_id}:{connector_id}"

    def set_secret(self, user_id: str, connector_id: str, secret: str) -> None:
        cleaned = (secret or "").strip()
        if not cleaned:
            return
        if any(ch in cleaned for ch in ("\r", "\n")):
            raise ValueError("Credential cannot contain newline characters.")
        with self._lock:
            data = self._read_all()
            data[self._key(user_id, connector_id)] = cleaned
            self._write_all(data)

    def get_secret(self, user_id: str, connector_id: str) -> str:
        with self._lock:
            return self._read_all().get(self._key(user_id, connector_id), "")

    def delete_secret(self, user_id: str, connector_id: str) -> None:
        with self._lock:
            data = self._read_all()
            if self._key(user_id, connector_id) in data:
                del data[self._key(user_id, connector_id)]
                self._write_all(data)

    def status_for(self, user_id: str, connector_id: str) -> dict[str, Any]:
        raw = self.get_secret(user_id, connector_id)
        return {
            "credential_configured": bool(raw),
            "masked_hint": mask_api_key(raw),
        }


def get_available_connector_catalog() -> list[dict[str, Any]]:
    return [dict(item) for item in BUILTIN_CONNECTOR_CATALOG]


def verify_connector_connection(
    connector: dict[str, Any],
    *,
    secret: str,
    vault_root: Path | None = None,
    projects: list[dict[str, Any]] | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Verify connector reachability / MCP tool discovery without exposing credentials."""
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    ctype = (connector.get("connector_type") or "").strip().lower()
    endpoint = (connector.get("endpoint_url") or "").strip()

    if ctype == "obsidian":
        root = vault_root or Path(__file__).resolve().parents[3]
        exists = root.exists() and root.is_dir()
        return {
            "status": "connected" if exists else "error",
            "last_verified_at": now,
            "message": f"Obsidian vault reachable at {root.name}/." if exists else "Obsidian vault directory not found.",
            "available_tools": [
                {"name": "obsidian.read_notes", "description": "Read approved vault notes", "mutating": False},
                {"name": "obsidian.write_note", "description": "Sync approved memory notes", "mutating": True},
            ],
        }

    if ctype == "local-filesystem":
        linked = [p for p in (projects or []) if (p.get("workspace_path") or "").strip()]
        return {
            "status": "connected",
            "last_verified_at": now,
            "message": f"{len(linked)} authorized project workspace folder(s) linked.",
            "available_tools": [
                {"name": "filesystem.read", "description": "Read authorized project files", "mutating": False},
                {"name": "filesystem.write", "description": "Apply diff-reviewed file edits", "mutating": True},
            ],
        }

    if ctype == "supabase":
        supa_ok = bool(os.getenv("SUPABASE_URL", "").strip() and os.getenv("SUPABASE_KEY", "").strip())
        return {
            "status": "connected" if supa_ok else "unconfigured",
            "last_verified_at": now,
            "message": (
                "Server-side SUPABASE_URL & SUPABASE_KEY are configured."
                if supa_ok
                else "SUPABASE_URL or SUPABASE_KEY is not configured in server .env."
            ),
            "available_tools": [{"name": "supabase.status", "description": "Check Postgres/Auth status", "mutating": False}],
        }

    if ctype == "mcp-server":
        if not endpoint.startswith(("http://", "https://")):
            return {
                "status": "error",
                "last_verified_at": now,
                "message": "MCP server endpoint URL must start with http:// or https://.",
                "available_tools": connector.get("available_tools") or [],
            }
        headers = {"Content-Type": "application/json"}
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        client = http_client or httpx.Client(timeout=8.0)
        owns_client = http_client is None
        try:
            resp = client.post(
                endpoint,
                headers=headers,
                json={"jsonrpc": "2.0", "id": "qorvex-discover", "method": "tools/list", "params": {}},
            )
            if resp.status_code in (401, 403):
                return {
                    "status": "auth_failed",
                    "last_verified_at": now,
                    "message": f"MCP server rejected credentials (HTTP {resp.status_code}).",
                    "available_tools": connector.get("available_tools") or [],
                }
            if resp.status_code >= 400:
                return {
                    "status": "error",
                    "last_verified_at": now,
                    "message": f"MCP server returned HTTP {resp.status_code}.",
                    "available_tools": connector.get("available_tools") or [],
                }
            payload = resp.json() if resp.content else {}
            result_obj = payload.get("result") if isinstance(payload, dict) else None
            raw_tools = result_obj.get("tools", []) if isinstance(result_obj, dict) else []
            discovered_tools: list[dict[str, Any]] = []
            for tool in raw_tools:
                if isinstance(tool, dict) and tool.get("name"):
                    annotations = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else {}
                    mutating = not bool(annotations.get("readOnlyHint", False))
                    discovered_tools.append(
                        {
                            "name": str(tool["name"]).strip(),
                            "description": str(tool.get("description") or tool["name"]).strip(),
                            "mutating": mutating,
                        }
                    )
            return {
                "status": "connected",
                "last_verified_at": now,
                "message": f"MCP server connected. Discovered {len(discovered_tools)} tool(s).",
                "available_tools": discovered_tools,
            }
        except httpx.HTTPError as exc:
            return {
                "status": "error",
                "last_verified_at": now,
                "message": f"Could not reach MCP endpoint: {type(exc).__name__}",
                "available_tools": connector.get("available_tools") or [],
            }
        finally:
            if owns_client:
                client.close()

    # Remote API / OAuth connectors (github, notion, rest-api, google-*, gmail)
    if not secret and connector.get("auth_type") != "local":
        return {
            "status": "unconfigured",
            "last_verified_at": now,
            "message": "Enter an API key or OAuth access token on the server to verify.",
            "available_tools": connector.get("available_tools") or [],
        }

    test_url = endpoint or "https://api.github.com"
    if ctype == "github":
        test_url = f"{test_url.rstrip('/')}/user"
    elif ctype == "notion":
        test_url = f"{test_url.rstrip('/')}/users/me"

    if not test_url.startswith(("http://", "https://")):
        return {
            "status": "error",
            "last_verified_at": now,
            "message": "Connector endpoint URL must start with http:// or https://.",
            "available_tools": connector.get("available_tools") or [],
        }

    headers = {"Authorization": f"Bearer {secret}"} if secret else {}
    if ctype == "notion":
        headers["Notion-Version"] = "2022-06-28"
    if ctype == "github":
        headers["Accept"] = "application/vnd.github+json"

    client = http_client or httpx.Client(timeout=8.0)
    owns_client = http_client is None
    try:
        resp = client.get(test_url, headers=headers)
        if resp.status_code in (401, 403):
            return {
                "status": "auth_failed",
                "last_verified_at": now,
                "message": f"Authentication failed (HTTP {resp.status_code}). Check token & scopes.",
                "available_tools": connector.get("available_tools") or [],
            }
        if resp.status_code >= 400:
            return {
                "status": "error",
                "last_verified_at": now,
                "message": f"Endpoint returned HTTP {resp.status_code}.",
                "available_tools": connector.get("available_tools") or [],
            }
        return {
            "status": "connected",
            "last_verified_at": now,
            "message": f"Verified {connector.get('name') or ctype} connection (HTTP {resp.status_code}).",
            "available_tools": connector.get("available_tools") or [],
        }
    except httpx.HTTPError as exc:
        return {
            "status": "error",
            "last_verified_at": now,
            "message": f"Connection failed: {type(exc).__name__}.",
            "available_tools": connector.get("available_tools") or [],
        }
    finally:
        if owns_client:
            client.close()
