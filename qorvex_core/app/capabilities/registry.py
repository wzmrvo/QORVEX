from typing import Any

from qorvex_core.app.storage import StateStore

from .connectors_service import ConnectorSecretStore
from .plugins_service import SENSITIVE_PERMISSIONS
from .skills_service import select_relevant_skills


class CapabilityRegistry:
    """Centralized, permission-aware registry across Skills, Plugins, and Connectors."""

    def __init__(self, state_store: StateStore, secret_store: ConnectorSecretStore):
        self.state_store = state_store
        self.secret_store = secret_store

    def get_summary(
        self,
        user_id: str,
        *,
        project_id: str | None = None,
        query: str = "",
        explicit_skill_ids: list[str] | None = None,
        provider: str | None = None,
    ) -> dict[str, Any]:
        all_skills = self.state_store.list_skills(user_id)
        all_plugins = self.state_store.list_plugins(user_id)
        all_connectors = self.state_store.list_connectors(user_id)

        selected_skills = select_relevant_skills(
            all_skills,
            query,
            project_id=project_id,
            provider=provider,
            explicit_ids=explicit_skill_ids,
            limit=3,
        )

        active_plugins = []
        available_tools: list[dict[str, Any]] = []

        for plg in all_plugins:
            if not plg.get("enabled"):
                continue
            approved = set(plg.get("approved_permissions") or [])
            sensitive = set(plg.get("sensitive_permissions") or [])
            if sensitive and not plg.get("trusted"):
                # Untrusted plugin with sensitive perms cannot expose sensitive tools
                allowed_tools = [
                    t for t in (plg.get("tools") or [])
                    if t.get("permission") not in SENSITIVE_PERMISSIONS
                ]
            else:
                allowed_tools = [
                    t for t in (plg.get("tools") or [])
                    if not t.get("permission")
                    or t.get("permission") in approved
                    or t.get("permission") not in SENSITIVE_PERMISSIONS
                ]
            active_plugins.append(
                {
                    "id": plg["id"],
                    "slug": plg["slug"],
                    "name": plg["name"],
                    "version": plg["version"],
                    "tools": allowed_tools,
                }
            )
            for tool in allowed_tools:
                available_tools.append(
                    {
                        "source_kind": "plugin",
                        "source_id": plg["id"],
                        "source_name": plg["name"],
                        "name": tool.get("name", ""),
                        "description": tool.get("description", ""),
                        "permission": tool.get("permission", ""),
                    }
                )

        active_connectors = []
        for conn in all_connectors:
            if not conn.get("enabled"):
                continue
            approved_actions = set(conn.get("approved_actions") or [])
            tools_for_conn = []
            for tool in conn.get("available_tools") or []:
                tname = str(tool.get("name") or "")
                mutating = bool(tool.get("mutating", False))
                if not mutating or tname in approved_actions:
                    tools_for_conn.append(tool)
                    available_tools.append(
                        {
                            "source_kind": "connector",
                            "source_id": conn["id"],
                            "source_name": conn["name"],
                            "name": tname,
                            "description": str(tool.get("description") or tname),
                            "permission": "approved_action" if mutating else "read_only",
                        }
                    )
            active_connectors.append(
                {
                    "id": conn["id"],
                    "slug": conn["slug"],
                    "name": conn["name"],
                    "connector_type": conn["connector_type"],
                    "status": conn["status"],
                    "tools": tools_for_conn,
                }
            )

        return {
            "active_skills": [
                {
                    "id": s["id"],
                    "slug": s["slug"],
                    "name": s["name"],
                    "scope": s["scope"],
                    "instructions": str(s.get("instructions") or "")[:1200],
                }
                for s in selected_skills
            ],
            "active_plugins": active_plugins,
            "active_connectors": active_connectors,
            "available_tools": available_tools,
        }

    def check_permission(
        self,
        user_id: str,
        *,
        kind: str,
        capability_id: str,
        action: str,
        project_id: str | None = None,
    ) -> tuple[bool, str]:
        """Backend-enforced permission & trust check with audit logging."""
        if kind == "plugin":
            plg = self.state_store.get_plugin(user_id, capability_id)
            if not plg:
                return False, "Plugin not found."
            if not plg.get("enabled"):
                self.state_store.record_capability_audit(
                    user_id=user_id,
                    capability_kind="plugin",
                    capability_id=capability_id,
                    action=action,
                    status="denied",
                    detail="Plugin is disabled.",
                    project_id=project_id,
                )
                return False, f"Plugin '{plg['name']}' is disabled."
            matching = next((t for t in (plg.get("tools") or []) if t.get("name") == action), None)
            req_perm = str((matching or {}).get("permission") or "")
            if req_perm in SENSITIVE_PERMISSIONS:
                if not plg.get("trusted") or req_perm not in set(plg.get("approved_permissions") or []):
                    self.state_store.record_capability_audit(
                        user_id=user_id,
                        capability_kind="plugin",
                        capability_id=capability_id,
                        action=action,
                        status="denied",
                        detail=f"Missing approval for sensitive permission '{req_perm}'.",
                        project_id=project_id,
                    )
                    return False, f"Permission '{req_perm}' is not approved for plugin '{plg['name']}'."
            self.state_store.record_capability_audit(
                user_id=user_id,
                capability_kind="plugin",
                capability_id=capability_id,
                action=action,
                status="allowed",
                detail="Executed under approved plugin policy.",
                project_id=project_id,
            )
            return True, "Allowed."

        if kind == "connector":
            conn = self.state_store.get_connector(user_id, capability_id)
            if not conn:
                return False, "Connector not found."
            if not conn.get("enabled"):
                self.state_store.record_capability_audit(
                    user_id=user_id,
                    capability_kind="connector",
                    capability_id=capability_id,
                    action=action,
                    status="denied",
                    detail="Connector is disabled.",
                    project_id=project_id,
                )
                return False, f"Connector '{conn['name']}' is disabled."
            matching = next(
                (t for t in (conn.get("available_tools") or []) if t.get("name") == action), None
            )
            if matching and matching.get("mutating") and action not in set(conn.get("approved_actions") or []):
                self.state_store.record_capability_audit(
                    user_id=user_id,
                    capability_kind="connector",
                    capability_id=capability_id,
                    action=action,
                    status="denied",
                    detail=f"Mutating action '{action}' requires explicit approval.",
                    project_id=project_id,
                )
                return False, f"Mutating action '{action}' requires approval on connector '{conn['name']}'."
            self.state_store.record_capability_audit(
                user_id=user_id,
                capability_kind="connector",
                capability_id=capability_id,
                action=action,
                status="allowed",
                detail="Connector action authorized.",
                project_id=project_id,
            )
            return True, "Allowed."

        return False, "Unknown capability kind."
