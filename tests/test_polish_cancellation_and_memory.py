import json
from pathlib import Path
import shutil
import threading
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import backend.main as backend_main
from qorvex_core.app.auth import AuthenticatedUser
from qorvex_core.app.catalog.models import AccessDimensions, AccessStatus
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.knowledge.vault import ObsidianVaultService
from qorvex_core.app.orchestration.context import ContextAssembler, ContextBundle
from qorvex_core.app.orchestration.errors import classify_provider_error
from qorvex_core.app.orchestration.failover import FailoverOrchestrator, FailoverSettings
from qorvex_core.app.orchestration.spend_guard import SpendGuard, SpendPolicy
from qorvex_core.app.providers.manager import ProviderManager
from qorvex_core.app.storage import StateStore
from tests.test_baseline import InMemoryConversationRepo


def _set_free_ready(catalog: ModelCatalog, model_id: str) -> None:
    catalog.set_model_status(
        model_id,
        AccessStatus.FREE_AVAILABLE,
        "Verified free test model.",
        AccessDimensions(
            model_exists=True,
            account_has_access=True,
            free_entitlement=True,
            auth_valid=True,
            operational=True,
        ),
    )


def _set_paid_ready(catalog: ModelCatalog, model_id: str) -> None:
    catalog.set_model_status(
        model_id,
        AccessStatus.PAID_CONFIGURED,
        "Verified paid test model.",
        AccessDimensions(
            model_exists=True,
            account_has_access=True,
            free_entitlement=False,
            auth_valid=True,
            operational=True,
        ),
    )


class PolishWorkspaceCancellationAndMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(__file__).resolve().parent / "_tmp_polish_tests"
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

        self.workspace_a = self.tmp_dir / "workspace_a"
        self.workspace_a.mkdir(parents=True)
        self.workspace_b = self.tmp_dir / "workspace_b"
        self.workspace_b.mkdir(parents=True)

        self.vault_dir = self.tmp_dir / "vault"
        (self.vault_dir / "02 - Projects").mkdir(parents=True)
        self.vault = ObsidianVaultService(vault_root=self.vault_dir)

        self.store = StateStore(self.tmp_dir / "state.db")
        self.repo = InMemoryConversationRepo()
        self.catalog = ModelCatalog(
            env={
                "GEMINI_API_KEY": "AIzaMock",
                "OPENAI_API_KEY": "sk-Mock",
                "ANTHROPIC_API_KEY": "sk-ant-Mock",
            }
        )
        self.catalog.merge_discovered_models("gemini", ["gemini-2.5-flash"])
        _set_free_ready(self.catalog, "gemini-2.5-flash")
        _set_paid_ready(self.catalog, "gpt-5-mini")
        _set_paid_ready(self.catalog, "claude-sonnet-5-5")

        self.gemini_adapter = MagicMock()
        self.openai_adapter = MagicMock()
        self.claude_adapter = MagicMock()
        self.manager = ProviderManager()
        self.manager.registry._instances["gemini"] = self.gemini_adapter
        self.manager.registry._instances["openai"] = self.openai_adapter
        self.manager.registry._instances["anthropic"] = self.claude_adapter

        self.auth_mock = MagicMock()

        def _verify(token: str) -> AuthenticatedUser:
            if token == "token-u1":
                return AuthenticatedUser(user_id="user-1", email="u1@example.com")
            if token == "token-u2":
                return AuthenticatedUser(user_id="user-2", email="u2@example.com")
            raise ValueError("Invalid token")

        self.auth_mock.verify_token.side_effect = _verify

        self.patches = [
            patch.object(backend_main, "state_store", self.store),
            patch.object(backend_main, "conversation_repository", self.repo),
            patch.object(backend_main, "model_catalog", self.catalog),
            patch.object(backend_main, "provider_manager", self.manager),
            patch.object(backend_main, "vault_service", self.vault),
            patch.object(backend_main, "auth_service", self.auth_mock),
        ]
        for p in self.patches:
            p.start()

        self.client = TestClient(backend_main.app)
        self.h1 = {"Authorization": "Bearer token-u1"}
        self.h2 = {"Authorization": "Bearer token-u2"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_real_backend_stream_cancellation_closes_upstream_and_preserves_continuity(self):
        closed_flag = {"closed": False}
        first_chunk_emitted = threading.Event()
        release_wait = threading.Event()

        def slow_stream(_messages, options=None):
            del options
            try:
                yield "Partial chunk "
                first_chunk_emitted.set()
                release_wait.wait(timeout=3.0)
                yield "Should never arrive"
            finally:
                closed_flag["closed"] = True

        self.gemini_adapter.stream.side_effect = slow_stream

        collected_lines: list[dict] = []

        def _consume_stream():
            with self.client.stream(
                "POST",
                "/api/chat/stream",
                json={
                    "message": "Write a long guide",
                    "provider": "gemini",
                    "model_id": "gemini-2.5-flash",
                },
                headers=self.h1,
            ) as resp:
                for line in resp.iter_lines():
                    if line.startswith("data:"):
                        frame = json.loads(line[5:].strip())
                        collected_lines.append(frame)

        t = threading.Thread(target=_consume_stream)
        t.start()
        self.assertTrue(first_chunk_emitted.wait(timeout=3.0))

        # Locate active stream ID and invoke real cancel endpoint
        with backend_main.active_streams_lock:
            stream_ids = list(backend_main.active_streams.keys())
        self.assertEqual(len(stream_ids), 1)
        sid = stream_ids[0]

        # Another user cannot cancel user-1's stream
        forbidden = self.client.post(f"/api/chat/stream/{sid}/cancel", headers=self.h2)
        self.assertEqual(forbidden.status_code, 403)

        cancelled = self.client.post(f"/api/chat/stream/{sid}/cancel", headers=self.h1)
        self.assertEqual(cancelled.status_code, 200)
        self.assertTrue(cancelled.json()["cancelled"])

        release_wait.set()
        t.join(timeout=3.0)

        self.assertTrue(closed_flag["closed"])
        kinds = [f["kind"] for f in collected_lines]
        self.assertIn("start", kinds)
        self.assertIn("delta", kinds)
        self.assertIn("cancelled", kinds)
        self.assertNotIn("done", kinds)

        conv_id = collected_lines[0]["conversation_id"]
        msgs = self.repo.list_messages(conv_id)
        # Only user message was persisted; cancelled incomplete output was NOT saved
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["role"], "user")

        # Conversation continues cleanly afterward
        self.gemini_adapter.stream.side_effect = None
        self.gemini_adapter.stream.return_value = iter(["Continued cleanly."])
        with self.client.stream(
            "POST",
            "/api/chat/stream",
            json={
                "message": "Try again briefly",
                "provider": "gemini",
                "model_id": "gemini-2.5-flash",
                "conversation_id": conv_id,
            },
            headers=self.h1,
        ) as resp2:
            self.assertEqual(resp2.status_code, 200)
            resp2.read()
        self.assertEqual(len(self.repo.list_messages(conv_id)), 3)
        self.assertEqual(self.repo.list_messages(conv_id)[-1]["content"], "Continued cleanly.")

    def test_truncate_conversation_supports_edit_and_enforces_ownership(self):
        self.gemini_adapter.generate.return_value = {
            "content": "First answer",
            "finish_reason": "completed",
            "usage": {"input_tokens": 5, "output_tokens": 5},
        }
        r1 = self.client.post(
            "/api/chat",
            json={"message": "Original prompt", "provider": "gemini", "model_id": "gemini-2.5-flash"},
            headers=self.h1,
        )
        conv_id = r1.json()["conversation_id"]
        msgs = self.repo.list_messages(conv_id)
        self.assertEqual(len(msgs), 2)

        # User-2 cannot truncate User-1's conversation
        bad = self.client.post(
            f"/api/conversations/{conv_id}/truncate",
            json={"message_id": msgs[0]["id"]},
            headers=self.h2,
        )
        self.assertEqual(bad.status_code, 404)

        ok = self.client.post(
            f"/api/conversations/{conv_id}/truncate",
            json={"message_id": msgs[0]["id"]},
            headers=self.h1,
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["deleted_count"], 2)
        self.assertEqual(self.repo.list_messages(conv_id), [])

    def test_project_customization_obsidian_structure_isolation_and_cross_provider_memory(self):
        # Allow paid OpenAI + Claude for user-1 so cross-provider sharing can be tested cleanly
        self.client.patch("/api/settings/privacy", json={"allow_paid_requests": True}, headers=self.h1)

        proj_a = self.client.post(
            "/api/projects",
            json={
                "name": "Project Alpha",
                "description": "Python FastAPI app",
                "workspace_path": str(self.workspace_a),
                "instructions": "Always write typed Python 3.13 code for Alpha.",
            },
            headers=self.h1,
        ).json()
        proj_b = self.client.post(
            "/api/projects",
            json={
                "name": "Project Beta",
                "workspace_path": str(self.workspace_b),
                "instructions": "Beta uses TypeScript only.",
            },
            headers=self.h1,
        ).json()

        # Obsidian directory layout created cleanly
        proj_dirs = list((self.vault_dir / "02 - Projects").glob("qorvex-project-alpha-*"))
        self.assertEqual(len(proj_dirs), 1)
        alpha_dir = proj_dirs[0]
        self.assertTrue((alpha_dir / "project.md").exists())
        self.assertTrue((alpha_dir / "instructions.md").exists())
        self.assertTrue((alpha_dir / "memory" / "approved.md").exists())
        self.assertTrue((alpha_dir / "knowledge").is_dir())
        self.assertTrue((alpha_dir / "summaries").is_dir())

        # Approved global memory + approved Project Alpha memory + Project Alpha knowledge note
        self.client.post(
            "/api/memories",
            json={
                "scope": "global",
                "title": "Tone",
                "content": "Global user rule: be concise.",
                "status": "approved",
            },
            headers=self.h1,
        )
        self.client.post(
            "/api/memories",
            json={
                "scope": "project",
                "project_id": proj_a["id"],
                "title": "Alpha Secret Decision",
                "content": "Alpha uses Redis cache port 6379.",
                "status": "approved",
            },
            headers=self.h1,
        )
        kn = self.client.post(
            f"/api/projects/{proj_a['id']}/knowledge",
            json={"title": "Auth Design", "content": "Alpha uses JWT bearer tokens."},
            headers=self.h1,
        )
        self.assertEqual(kn.status_code, 200)

        # OpenAI + Claude + Gemini inside Project Alpha all receive Alpha's instructions + memory + global memory
        self.openai_adapter.generate.return_value = {
            "content": "OpenAI reply",
            "finish_reason": "completed",
            "usage": {"input_tokens": 5, "output_tokens": 3},
        }
        self.claude_adapter.generate.return_value = {
            "content": "Claude reply",
            "finish_reason": "completed",
            "usage": {"input_tokens": 5, "output_tokens": 3},
        }
        r_openai = self.client.post(
            "/api/chat",
            json={
                "message": "Check architecture",
                "provider": "openai",
                "model_id": "gpt-5-mini",
                "project_id": proj_a["id"],
            },
            headers=self.h1,
        )
        self.assertEqual(r_openai.status_code, 200)
        openai_ctx = "\n".join(m["content"] for m in self.openai_adapter.generate.call_args.args[0])
        self.assertIn("Always write typed Python 3.13 code for Alpha.", openai_ctx)
        self.assertIn("Alpha uses Redis cache port 6379.", openai_ctx)
        self.assertIn("Global user rule: be concise.", openai_ctx)

        r_claude = self.client.post(
            "/api/chat",
            json={
                "message": "Continue in Claude",
                "provider": "anthropic",
                "model_id": "claude-sonnet-5-5",
                "conversation_id": r_openai.json()["conversation_id"],
            },
            headers=self.h1,
        )
        self.assertEqual(r_claude.status_code, 200)
        claude_ctx = "\n".join(m["content"] for m in self.claude_adapter.generate.call_args.args[0])
        self.assertIn("Always write typed Python 3.13 code for Alpha.", claude_ctx)
        self.assertIn("Alpha uses Redis cache port 6379.", claude_ctx)

        # Inside Project Beta: NO Alpha instructions, NO Alpha memory, NO Alpha knowledge note
        self.gemini_adapter.generate.return_value = {
            "content": "Beta reply",
            "finish_reason": "completed",
            "usage": {"input_tokens": 5, "output_tokens": 3},
        }
        r_beta = self.client.post(
            "/api/chat",
            json={
                "message": "Check Beta setup",
                "provider": "gemini",
                "model_id": "gemini-2.5-flash",
                "project_id": proj_b["id"],
            },
            headers=self.h1,
        )
        self.assertEqual(r_beta.status_code, 200)
        beta_ctx = "\n".join(m["content"] for m in self.gemini_adapter.generate.call_args.args[0])
        self.assertIn("Beta uses TypeScript only.", beta_ctx)
        self.assertIn("Global user rule: be concise.", beta_ctx)
        self.assertNotIn("Alpha uses Redis cache port 6379.", beta_ctx)
        self.assertNotIn("Alpha uses JWT bearer tokens.", beta_ctx)
        self.assertNotIn("Always write typed Python 3.13 code for Alpha.", beta_ctx)

        # Archive project hides it from default list but retains it under include_archived=true
        arch = self.client.patch(
            f"/api/projects/{proj_b['id']}",
            json={"archived": True},
            headers=self.h1,
        )
        self.assertEqual(arch.status_code, 200)
        active_names = [p["name"] for p in self.client.get("/api/projects", headers=self.h1).json()["projects"]]
        self.assertEqual(active_names, ["Project Alpha"])
        all_names = [
            p["name"]
            for p in self.client.get("/api/projects?include_archived=true", headers=self.h1).json()["projects"]
        ]
        self.assertIn("Project Beta", all_names)

    def test_create_folder_and_incremental_stream_failover_spend_protection(self):
        created = self.client.post(
            "/api/workspace/create-folder",
            json={"parent_path": str(self.workspace_a), "folder_name": "feature_branch"},
            headers=self.h1,
        )
        self.assertEqual(created.status_code, 200)
        self.assertTrue((self.workspace_a / "feature_branch").is_dir())

        bad = self.client.post(
            "/api/workspace/create-folder",
            json={"parent_path": str(self.workspace_a), "folder_name": "../escape"},
            headers=self.h1,
        )
        self.assertEqual(bad.status_code, 400)

        # Incremental stream failover: Claude quota exhausted -> falls back to free Gemini (paid fallback OFF)
        orchestrator = FailoverOrchestrator(
            catalog=self.catalog,
            spend_guard=SpendGuard(SpendPolicy(allow_paid_requests=True)),
            context_assembler=ContextAssembler(),
            settings=FailoverSettings(
                enabled=True,
                allow_cross_provider=True,
                allow_paid_fallback=False,
                preferred_providers=["gemini", "openai", "anthropic"],
            ),
        )
        holder = {}

        def _invoker(avail, _msgs):
            if avail.metadata.provider == "anthropic":
                raise classify_provider_error(
                    provider="anthropic",
                    model_id=avail.metadata.model_id,
                    http_status=429,
                    provider_code="request_quota_exceeded",
                    message="Quota exceeded",
                )
            yield "Fallback "
            yield "ok"

        chunks = list(
            orchestrator.iter_stream(
                model_id="claude-sonnet-5-5",
                bundle=ContextBundle(conversation_id="conv-fo", messages=[{"role": "user", "content": "Hi"}]),
                stream_invoker=_invoker,
                outcome_holder=holder,
            )
        )
        self.assertEqual(chunks[0].kind, "switch")
        self.assertEqual(chunks[0].provider, "gemini")
        self.assertEqual(holder["outcome"].finish_reason, "completed")
        self.assertEqual(holder["outcome"].content, "Fallback ok")


if __name__ == "__main__":
    unittest.main()
