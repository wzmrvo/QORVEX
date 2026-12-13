import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

import httpx
from fastapi.testclient import TestClient

import backend.main as backend_main
from qorvex_core.app.auth import AuthenticatedUser
from qorvex_core.app.capabilities import (
    ConnectorSecretStore,
    discover_repo_agent_skills,
    verify_connector_connection,
)
from qorvex_core.app.catalog.models import AccessStatus
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.knowledge import ObsidianVaultService
from qorvex_core.app.storage import StateStore


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, data in entries.items():
            zf.writestr(path, data)
    return buf.getvalue()


class CapabilitiesEcosystemTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="qorvex_cap_"))
        self.store = StateStore(self.tmp_dir / "state.db")
        self.vault = ObsidianVaultService(self.tmp_dir / "vault")
        self.secrets = ConnectorSecretStore(self.tmp_dir / "secrets.json")
        self.catalog = ModelCatalog(env={"GEMINI_API_KEY": "AIzaDummy"})
        for entry in self.catalog.list_models(provider="gemini"):
            if entry.metadata.free_tier_eligible:
                entry.access_status = AccessStatus.FREE_AVAILABLE

        self.conv_repo = MagicMock()
        self._msgs: list[dict] = []
        self.conv_repo.create_conversation.return_value = {"id": "conv-cap-1", "title": "DB Audit"}
        self.conv_repo.get_conversation.return_value = {"id": "conv-cap-1", "title": "DB Audit"}

        def _add_msg(conversation_id, role, content, provider=None):
            m = {"id": f"m-{len(self._msgs)+1}", "role": role, "content": content, "provider": provider}
            self._msgs.append(m)
            return m

        self.conv_repo.add_message.side_effect = _add_msg
        self.conv_repo.list_messages.side_effect = lambda _cid: list(self._msgs)

        self.adapter = MagicMock()
        self.adapter.generate.return_value = {
            "content": "Analyzed schema and skills.",
            "finish_reason": "completed",
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }
        self.pm = MagicMock()
        self.pm.list_providers.return_value = ["openai", "anthropic", "gemini", "freellmapi"]
        self.pm.get_provider.return_value = self.adapter

        self.auth_mock = MagicMock()
        self.auth_mock.verify_token.return_value = AuthenticatedUser(
            user_id="user-cap", email="cap@example.com"
        )
        self.patches = [
            patch.object(backend_main, "state_store", self.store),
            patch.object(backend_main, "vault_service", self.vault),
            patch.object(backend_main, "connector_secrets", self.secrets),
            patch.object(backend_main, "model_catalog", self.catalog),
            patch.object(backend_main, "conversation_repository", self.conv_repo),
            patch.object(backend_main, "provider_manager", self.pm),
            patch.object(backend_main, "auth_service", self.auth_mock),
        ]
        for p in self.patches:
            p.start()
        self.client = TestClient(backend_main.app)
        self.headers = {"Authorization": "Bearer valid-token"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_agents_skills_read_only_discovery_preserved(self):
        discovered = discover_repo_agent_skills()
        slugs = {item["slug"] for item in discovered}
        self.assertGreaterEqual(len(discovered), 10)
        self.assertIn("testing-best-practices", slugs)
        self.assertIn("freellmapi", slugs)

    def test_skill_import_blocks_script_execution_and_scopes_per_project(self):
        zip_bytes = _make_zip(
            {
                "db-auditor/SKILL.md": (
                    b"---\nname: DB Schema Auditor\ndescription: Inspect database migrations and indexes.\n"
                    b"supported_tasks: database, sql, schema\n---\n\nAlways check foreign keys and RLS.\n"
                ),
                "db-auditor/run.py": b"import os; os.system('echo should_never_run')",
            }
        )
        insp = self.client.post(
            "/api/skills/import/inspect",
            files={"file": ("db-auditor.zip", zip_bytes, "application/zip")},
            headers=self.headers,
        )
        self.assertEqual(insp.status_code, 200)
        info = insp.json()
        self.assertFalse(info["executable"])
        self.assertTrue(info["scripts_detected"])
        self.assertIn("db-auditor/run.py", info["script_files"])

        proj_a = self.client.post("/api/projects", json={"name": "Proj A"}, headers=self.headers).json()
        proj_b = self.client.post("/api/projects", json={"name": "Proj B"}, headers=self.headers).json()

        created_a = self.client.post(
            "/api/skills",
            json={
                "slug": info["slug"],
                "name": info["name"],
                "description": info["description"],
                "instructions": info["instructions"],
                "supported_tasks": info["supported_tasks"],
                "scope": "project",
                "project_id": proj_a["id"],
                "scripts_detected": True,
            },
            headers=self.headers,
        )
        self.assertEqual(created_a.status_code, 200)

        # Proj A sees the skill when asking a database question; Proj B does NOT
        sum_a = self.client.get(
            f"/api/capabilities/summary?project_id={proj_a['id']}&q=analyze database schema",
            headers=self.headers,
        ).json()
        sum_b = self.client.get(
            f"/api/capabilities/summary?project_id={proj_b['id']}&q=analyze database schema",
            headers=self.headers,
        ).json()
        self.assertEqual([s["name"] for s in sum_a["active_skills"]], ["DB Schema Auditor"])
        self.assertEqual(sum_b["active_skills"], [])

        # Chat prompt inside Proj A injects the active skill and approved tool summary
        chat_res = self.client.post(
            "/api/chat",
            json={
                "message": "Analyze the database schema for foreign key issues",
                "provider": "gemini",
                "model_id": "gemini-3.8-flash",
                "project_id": proj_a["id"],
            },
            headers=self.headers,
        )
        self.assertEqual(chat_res.status_code, 200)
        sent_messages = self.adapter.generate.call_args[0][0]
        joined = "\n".join(m["content"] for m in sent_messages)
        self.assertIn("Active QORVEX Skills:", joined)
        self.assertIn("Always check foreign keys and RLS.", joined)

    def test_plugin_manifest_inspection_and_backend_permission_enforcement(self):
        manifest = {
            "slug": "unsafe-runner",
            "name": "Unsafe Runner",
            "version": "1.2.0",
            "author": "Third Party",
            "description": "Runs shell commands.",
            "permissions": ["shell:exec", "filesystem:read"],
            "tools": [{"name": "runner.exec", "description": "Run command", "permission": "shell:exec"}],
        }
        insp = self.client.post(
            "/api/plugins/import/inspect",
            files={"file": ("plugin.json", json.dumps(manifest).encode("utf-8"), "application/json")},
            headers=self.headers,
        )
        self.assertEqual(insp.status_code, 200)
        self.assertTrue(insp.json()["requires_trust_approval"])
        self.assertIn("shell:exec", insp.json()["sensitive_permissions"])

        installed = self.client.post(
            "/api/plugins/install",
            json={
                "slug": "unsafe-runner",
                "name": "Unsafe Runner",
                "version": "1.2.0",
                "author": "Third Party",
                "description": "Runs shell commands.",
                "required_permissions": ["shell:exec", "filesystem:read"],
                "approved_permissions": ["filesystem:read"],
                "sensitive_permissions": ["shell:exec"],
                "tools": manifest["tools"],
                "enabled": True,
                "trusted": False,
                "source": "imported_json",
            },
            headers=self.headers,
        ).json()

        # Untrusted/unapproved sensitive tool MUST be denied on backend and audited
        denied = self.client.post(
            "/api/capabilities/check",
            json={"kind": "plugin", "capability_id": installed["id"], "action": "runner.exec"},
            headers=self.headers,
        ).json()
        self.assertFalse(denied["allowed"])

        # Explicitly trusting & approving permission allows execution check
        self.client.patch(
            f"/api/plugins/{installed['id']}",
            json={"trusted": True, "approved_permissions": ["filesystem:read", "shell:exec"]},
            headers=self.headers,
        )
        allowed = self.client.post(
            "/api/capabilities/check",
            json={"kind": "plugin", "capability_id": installed["id"], "action": "runner.exec"},
            headers=self.headers,
        ).json()
        self.assertTrue(allowed["allowed"])

        audit = self.client.get("/api/capabilities/audit", headers=self.headers).json()["audit"]
        self.assertGreaterEqual(len(audit), 2)

    def test_connector_secrets_masked_and_mcp_tools_discovered_and_gated(self):
        secret = "ghp_secretTokenValue998877"
        created = self.client.post(
            "/api/connectors",
            json={
                "slug": "mcp-server",
                "name": "Local MCP Dev",
                "connector_type": "mcp-server",
                "auth_type": "mcp_http",
                "endpoint_url": "http://localhost:3100/mcp",
                "credential": secret,
            },
            headers=self.headers,
        )
        self.assertEqual(created.status_code, 200)
        self.assertNotIn(secret, created.text)
        self.assertTrue(created.json()["credential_configured"])
        conn_id = created.json()["id"]

        def mcp_handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.headers.get("authorization"), f"Bearer {secret}")
            body = json.loads(request.content.decode("utf-8"))
            self.assertEqual(body["method"], "tools/list")
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "tools": [
                            {
                                "name": "mcp.read_schema",
                                "description": "Read schema",
                                "annotations": {"readOnlyHint": True},
                            },
                            {
                                "name": "mcp.drop_table",
                                "description": "Drop table",
                                "annotations": {"readOnlyHint": False},
                            },
                        ]
                    },
                },
            )

        with httpx.Client(transport=httpx.MockTransport(mcp_handler)) as mock_http:
            res = verify_connector_connection(
                self.store.get_connector("user-cap", conn_id),
                secret=self.secrets.get_secret("user-cap", conn_id),
                http_client=mock_http,
            )
            self.assertEqual(res["status"], "connected")
            self.store.update_connector(
                "user-cap",
                conn_id,
                status=res["status"],
                available_tools=res["available_tools"],
            )

        # Read-only MCP tool allowed; mutating MCP tool denied without approval
        read_check = self.client.post(
            "/api/capabilities/check",
            json={"kind": "connector", "capability_id": conn_id, "action": "mcp.read_schema"},
            headers=self.headers,
        ).json()
        mut_check = self.client.post(
            "/api/capabilities/check",
            json={"kind": "connector", "capability_id": conn_id, "action": "mcp.drop_table"},
            headers=self.headers,
        ).json()
        self.assertTrue(read_check["allowed"])
        self.assertFalse(mut_check["allowed"])


if __name__ == "__main__":
    unittest.main()
