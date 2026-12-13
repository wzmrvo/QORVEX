import json
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import httpx

import backend.main as backend_main
from qorvex_core.app.auth import AuthenticatedUser
from qorvex_core.app.catalog.models import AccessDimensions, AccessStatus, CostClassification
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.knowledge.vault import ObsidianVaultService
from qorvex_core.app.orchestration.spend_guard import SpendGuard, SpendPolicy, SpendPolicyViolation
from qorvex_core.app.providers import env_manager
from qorvex_core.app.providers.anthropic_adapter import AnthropicProvider
from qorvex_core.app.providers.gemini_adapter import GeminiProvider
from qorvex_core.app.providers.manager import ProviderManager
from qorvex_core.app.providers.openai_adapter import OpenAIProvider
from qorvex_core.app.storage import StateStore
from tests.test_baseline import InMemoryConversationRepo


class WorkspaceObsidianAndEnvTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(__file__).resolve().parent / "_tmp_workspace_env"
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

        self.workspace_dir = self.tmp_dir / "sample_project"
        (self.workspace_dir / "src").mkdir(parents=True)
        (self.workspace_dir / "src" / "app.py").write_text("print('hello')\n", encoding="utf-8")
        (self.workspace_dir / ".env").write_text("SECRET_TOKEN=do-not-read\n", encoding="utf-8")
        (self.workspace_dir / "private.pem").write_text("PRIVATE KEY\n", encoding="utf-8")

        self.vault_dir = self.tmp_dir / "vault"
        (self.vault_dir / "02 - Projects").mkdir(parents=True)
        self.vault = ObsidianVaultService(vault_root=self.vault_dir)

        self.test_env_file = self.tmp_dir / ".env"
        self.test_env_file.write_text("SUPABASE_URL=https://example.supabase.co\n", encoding="utf-8")
        self._orig_gemini = os.environ.get("GEMINI_API_KEY")
        self._orig_openai = os.environ.get("OPENAI_API_KEY")

        self.store = StateStore(self.tmp_dir / "state.db")
        self.repo = InMemoryConversationRepo()
        self.catalog = ModelCatalog(env={})

        self.gemini_adapter = MagicMock()
        self.gemini_adapter.generate.return_value = {
            "content": "Context ok",
            "finish_reason": "completed",
            "usage": {"input_tokens": 5, "output_tokens": 3},
        }
        self.manager = ProviderManager()
        self.manager.registry._instances["gemini"] = self.gemini_adapter

        self.auth_mock = MagicMock()
        self.auth_mock.verify_token.return_value = AuthenticatedUser(
            user_id="user-ws-1",
            email="dev@example.com",
        )

        self.patches = [
            patch.object(backend_main, "state_store", self.store),
            patch.object(backend_main, "conversation_repository", self.repo),
            patch.object(backend_main, "model_catalog", self.catalog),
            patch.object(backend_main, "provider_manager", self.manager),
            patch.object(backend_main, "vault_service", self.vault),
            patch.object(backend_main, "auth_service", self.auth_mock),
            patch.object(env_manager, "_default_env_path", return_value=self.test_env_file),
        ]
        for p in self.patches:
            p.start()

        self.client = TestClient(backend_main.app)
        self.headers = {"Authorization": "Bearer valid-token"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        if self._orig_gemini is None:
            os.environ.pop("GEMINI_API_KEY", None)
        else:
            os.environ["GEMINI_API_KEY"] = self._orig_gemini
        if self._orig_openai is None:
            os.environ.pop("OPENAI_API_KEY", None)
        else:
            os.environ["OPENAI_API_KEY"] = self._orig_openai
        self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_project_workspace_files_diff_edit_and_security_boundaries(self):
        created = self.client.post(
            "/api/projects",
            json={
                "name": "QORVEX Sample",
                "description": "Local Python project",
                "workspace_path": str(self.workspace_dir),
            },
            headers=self.headers,
        )
        self.assertEqual(created.status_code, 200)
        proj = created.json()
        proj_id = proj["id"]
        self.assertEqual(Path(proj["workspace_path"]), self.workspace_dir.resolve())

        tree = self.client.get(f"/api/projects/{proj_id}/files", headers=self.headers)
        self.assertEqual(tree.status_code, 200)
        rel_paths = [e["relative_path"] for e in tree.json()["entries"]]
        self.assertIn("src/app.py", rel_paths)
        self.assertNotIn(".env", rel_paths)
        self.assertNotIn("private.pem", rel_paths)

        read_ok = self.client.get(
            f"/api/projects/{proj_id}/file",
            params={"path": "src/app.py"},
            headers=self.headers,
        )
        self.assertEqual(read_ok.status_code, 200)
        self.assertIn("print('hello')", read_ok.json()["content"])

        diff_res = self.client.post(
            f"/api/projects/{proj_id}/file/diff",
            json={"path": "src/app.py", "content": "print('updated')\n"},
            headers=self.headers,
        )
        self.assertEqual(diff_res.status_code, 200)
        self.assertTrue(diff_res.json()["has_changes"])
        self.assertIn("-print('hello')", diff_res.json()["diff"])
        self.assertIn("+print('updated')", diff_res.json()["diff"])

        save_res = self.client.put(
            f"/api/projects/{proj_id}/file",
            json={"path": "src/app.py", "content": "print('updated')\n"},
            headers=self.headers,
        )
        self.assertEqual(save_res.status_code, 200)
        self.assertEqual(
            (self.workspace_dir / "src" / "app.py").read_text(encoding="utf-8"),
            "print('updated')\n",
        )

        # Path traversal and secret file access must be rejected with 403
        escape = self.client.get(
            f"/api/projects/{proj_id}/file",
            params={"path": "../../backend/main.py"},
            headers=self.headers,
        )
        self.assertEqual(escape.status_code, 403)

        read_env = self.client.get(
            f"/api/projects/{proj_id}/file",
            params={"path": ".env"},
            headers=self.headers,
        )
        self.assertEqual(read_env.status_code, 403)

        write_pem = self.client.put(
            f"/api/projects/{proj_id}/file",
            json={"path": "private.pem", "content": "overwritten"},
            headers=self.headers,
        )
        self.assertEqual(write_pem.status_code, 403)

    def test_project_chat_isolation_and_obsidian_memory_sync(self):
        proj_a = self.client.post(
            "/api/projects",
            json={"name": "Alpha App", "workspace_path": str(self.workspace_dir)},
            headers=self.headers,
        ).json()
        proj_b = self.client.post(
            "/api/projects",
            json={"name": "Beta App"},
            headers=self.headers,
        ).json()

        self.client.post(
            "/api/conversations",
            json={"title": "Personal Chat"},
            headers=self.headers,
        )
        self.client.post(
            "/api/conversations",
            json={"title": "Alpha Architecture", "project_id": proj_a["id"]},
            headers=self.headers,
        )
        self.client.post(
            "/api/conversations",
            json={"title": "Beta Planning", "project_id": proj_b["id"]},
            headers=self.headers,
        )

        personal_chats = self.client.get(
            "/api/conversations", params={"personal_only": True}, headers=self.headers
        ).json()["conversations"]
        self.assertEqual([c["title"] for c in personal_chats], ["Personal Chat"])

        alpha_chats = self.client.get(
            "/api/conversations", params={"project_id": proj_a["id"]}, headers=self.headers
        ).json()["conversations"]
        self.assertEqual([c["title"] for c in alpha_chats], ["Alpha Architecture"])

        # Approving a project memory writes an Obsidian note isolated to that project
        mem = self.client.post(
            "/api/memories",
            json={
                "scope": "project",
                "project_id": proj_a["id"],
                "title": "Database Rule",
                "content": "Alpha uses PostgreSQL with RLS.",
                "status": "candidate",
            },
            headers=self.headers,
        ).json()
        self.client.patch(
            f"/api/memories/{mem['id']}",
            json={"status": "approved"},
            headers=self.headers,
        )

        alpha_notes = self.vault.retrieve_relevant("PostgreSQL", project_id=proj_a["id"])
        self.assertTrue(any("Alpha uses PostgreSQL with RLS." in n["content"] for n in alpha_notes))

        beta_notes = self.vault.retrieve_relevant("PostgreSQL", project_id=proj_b["id"])
        self.assertFalse(any("Alpha uses PostgreSQL with RLS." in n["content"] for n in beta_notes))

    def test_provider_env_key_management_masks_secrets(self):
        save = self.client.post(
            "/api/providers/gemini/key",
            json={"api_key": "AIzaTestKey1234567890ABCD"},
            headers=self.headers,
        )
        self.assertEqual(save.status_code, 200)
        body = save.json()
        self.assertTrue(body["configured"])
        self.assertEqual(body["masked_hint"], "AIza••••ABCD")
        self.assertNotIn("AIzaTestKey1234567890ABCD", json.dumps(body))
        self.assertIn("GEMINI_API_KEY=AIzaTestKey1234567890ABCD", self.test_env_file.read_text())

        keys = self.client.get("/api/providers/keys", headers=self.headers).json()["keys"]
        gemini_row = next(k for k in keys if k["provider"] == "gemini")
        self.assertTrue(gemini_row["configured"])
        self.assertEqual(gemini_row["masked_hint"], "AIza••••ABCD")
        self.assertNotIn("AIzaTestKey1234567890ABCD", json.dumps(keys))

        bad = self.client.post(
            "/api/providers/deepseek/key",
            json={"api_key": "sk-bad"},
            headers=self.headers,
        )
        self.assertEqual(bad.status_code, 400)

        removed = self.client.delete("/api/providers/gemini/key", headers=self.headers)
        self.assertEqual(removed.status_code, 200)
        self.assertFalse(removed.json()["configured"])
        self.assertNotIn("GEMINI_API_KEY=", self.test_env_file.read_text())

    def test_preflight_spend_guard_prevents_orphan_conversations_and_attaches_context(self):
        # All providers unconfigured / paid -> preflight 403 and zero conversations created
        blocked = self.client.post(
            "/api/chat",
            json={"message": "Try blocked model", "provider": "openai", "model_id": "gpt-6.2-sol"},
            headers=self.headers,
        )
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(self.repo.conversations, {})
        self.assertEqual(self.store.list_conversations_meta("user-ws-1"), [])

        # Enable free Gemini and verify attached document + workspace file reach context
        self.catalog.refresh_access_states(env={"GEMINI_API_KEY": "AIzaMockFree"})
        self.catalog.set_model_status(
            "gemini-3.8-flash",
            AccessStatus.FREE_AVAILABLE,
            "Verified free test",
            AccessDimensions(
                model_exists=True,
                account_has_access=True,
                free_entitlement=True,
                auth_valid=True,
                operational=True,
            ),
        )
        proj = self.client.post(
            "/api/projects",
            json={"name": "Code Context Project", "workspace_path": str(self.workspace_dir)},
            headers=self.headers,
        ).json()
        doc = self.client.post(
            "/api/documents/upload",
            files={"file": ("spec.md", b"# Architecture Spec\nUse FastAPI.", "text/markdown")},
            headers=self.headers,
        ).json()

        ok = self.client.post(
            "/api/chat",
            json={
                "message": "Review attached code and spec",
                "provider": "gemini",
                "model_id": "gemini-3.8-flash",
                "project_id": proj["id"],
                "document_ids": [doc["id"]],
                "workspace_files": ["src/app.py"],
            },
            headers=self.headers,
        )
        self.assertEqual(ok.status_code, 200)
        sent_messages = self.gemini_adapter.generate.call_args.args[0]
        joined = "\n".join(m["content"] for m in sent_messages)
        self.assertIn("[Attached Document: spec.md]", joined)
        self.assertIn("Architecture Spec", joined)
        self.assertIn("[Project File: src/app.py]", joined)
        self.assertIn("print('hello')", joined)

    def test_openai_anthropic_and_gemini_live_catalog_sync_and_spend_guard(self):
        openai_reqs: list[httpx.Request] = []

        def openai_handler(request: httpx.Request) -> httpx.Response:
            openai_reqs.append(request)
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "gpt-5-mini"},
                        {"id": "gpt-4o-mini-tts"},
                        {"id": "text-embedding-3-small"},
                    ]
                },
            )

        anthropic_reqs: list[httpx.Request] = []

        def anthropic_handler(request: httpx.Request) -> httpx.Response:
            anthropic_reqs.append(request)
            return httpx.Response(
                200,
                json={"data": [{"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5"}]},
            )

        gemini_reqs: list[httpx.Request] = []

        def gemini_handler(request: httpx.Request) -> httpx.Response:
            gemini_reqs.append(request)
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash",
                            "displayName": "Gemini 2.5 Flash",
                            "supportedGenerationMethods": ["generateContent", "countTokens"],
                            "inputTokenLimit": 1048576,
                            "outputTokenLimit": 65536,
                        }
                    ]
                },
            )

        self.catalog.refresh_access_states(
            env={
                "OPENAI_API_KEY": "sk-mock-openai",
                "ANTHROPIC_API_KEY": "sk-ant-mock",
                "GEMINI_API_KEY": "AIzaMockGemini",
            }
        )
        openai_adapter = OpenAIProvider(
            api_key="sk-mock-openai",
            http_client=httpx.Client(transport=httpx.MockTransport(openai_handler)),
            catalog=self.catalog,
        )
        anthropic_adapter = AnthropicProvider(
            api_key="sk-ant-mock",
            http_client=httpx.Client(transport=httpx.MockTransport(anthropic_handler)),
            catalog=self.catalog,
        )
        gemini_adapter = GeminiProvider(
            api_key="AIzaMockGemini",
            http_client=httpx.Client(transport=httpx.MockTransport(gemini_handler)),
            catalog=self.catalog,
        )
        self.manager.registry._instances["openai"] = openai_adapter
        self.manager.registry._instances["anthropic"] = anthropic_adapter
        self.manager.registry._instances["gemini"] = gemini_adapter

        try:
            res_o = self.client.post("/api/providers/openai/verify", headers=self.headers)
            self.assertEqual(res_o.status_code, 200)
            self.assertEqual(len(openai_reqs), 1)
            self.assertEqual(openai_reqs[0].method, "GET")
            self.assertTrue(openai_reqs[0].url.path.endswith("/v1/models"))
            o_ids = [m["model_id"] for m in res_o.json()["available_generation_models"]]
            self.assertEqual(o_ids, ["gpt-5-mini"])
            self.assertEqual(
                self.catalog.get_model("gpt-5-mini").access_status,
                AccessStatus.PAID_CONFIGURED,
            )

            res_a = self.client.post("/api/providers/anthropic/verify", headers=self.headers)
            self.assertEqual(res_a.status_code, 200)
            self.assertEqual(len(anthropic_reqs), 1)
            self.assertEqual(anthropic_reqs[0].method, "GET")
            self.assertEqual(
                self.catalog.get_model("claude-sonnet-5-5").access_status,
                AccessStatus.PAID_CONFIGURED,
            )

            res_g = self.client.post("/api/providers/gemini/verify", headers=self.headers)
            self.assertEqual(res_g.status_code, 200)
            self.assertEqual(len(gemini_reqs), 1)
            self.assertEqual(gemini_reqs[0].method, "GET")
            g_entry = self.catalog.get_model("gemini-2.5-flash")
            self.assertEqual(g_entry.access_status, AccessStatus.UNVERIFIED)
            self.assertTrue(g_entry.metadata.free_tier_eligible)
            self.assertEqual(g_entry.metadata.cost_classification, CostClassification.FREE)

            # Default ₱0 guard still blocks both PAID_CONFIGURED and UNVERIFIED
            default_guard = SpendGuard(SpendPolicy())
            with self.assertRaises(SpendPolicyViolation):
                default_guard.authorize(self.catalog.get_model("gpt-5-mini"))
            with self.assertRaises(SpendPolicyViolation):
                default_guard.authorize(self.catalog.get_model("gemini-2.5-flash"))

            # Enabling explicit permissions allows each respective mode
            unverified_guard = SpendGuard(SpendPolicy(allow_unverified_free=True))
            self.assertEqual(
                unverified_guard.authorize(self.catalog.get_model("gemini-2.5-flash")),
                CostClassification.UNKNOWN,
            )
            paid_guard = SpendGuard(SpendPolicy(allow_paid_requests=True))
            self.assertEqual(
                paid_guard.authorize(self.catalog.get_model("gpt-5-mini")),
                CostClassification.PAID,
            )
        finally:
            openai_adapter.close()
            anthropic_adapter.close()
            gemini_adapter.close()


if __name__ == "__main__":
    unittest.main()
