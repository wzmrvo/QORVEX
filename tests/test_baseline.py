import logging
from pathlib import Path
import shutil
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import backend.main as backend_main
from qorvex_core.app.auth import AuthError, AuthenticatedUser
from qorvex_core.app.catalog.models import AccessDimensions, AccessStatus
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.providers.base import AIProvider
from qorvex_core.app.providers.manager import SUPPORTED_PROVIDERS, ProviderManager
from qorvex_core.app.providers.registry import ProviderRegistry
from qorvex_core.app.providers.types import Message, ProviderCapabilities, ProviderOptions, ProviderResponse
from qorvex_core.app.storage import StateStore


class InMemoryConversationRepo:
    """In-memory fake matching ConversationRepository contract for offline tests."""

    def __init__(self):
        self.conversations: dict[str, dict] = {}
        self.messages: dict[str, list[dict]] = {}
        self._counter = 0

    def create_conversation(self, title="New Conversation"):
        self._counter += 1
        conv_id = f"conv-{self._counter}"
        conv = {
            "id": conv_id,
            "title": title,
            "created_at": "2026-12-13T00:00:00Z",
            "updated_at": "2026-12-13T00:00:00Z",
        }
        self.conversations[conv_id] = conv
        self.messages[conv_id] = []
        return conv

    def list_conversations(self):
        return list(reversed(list(self.conversations.values())))

    def get_conversation(self, conversation_id):
        return self.conversations.get(conversation_id)

    def rename_conversation(self, conversation_id, title):
        title = title.strip()
        if not title:
            raise ValueError("Conversation title cannot be empty.")
        conv = self.conversations.get(conversation_id)
        if not conv:
            return None
        conv["title"] = title
        return conv

    def delete_conversation(self, conversation_id):
        if conversation_id not in self.conversations:
            return False
        del self.conversations[conversation_id]
        self.messages.pop(conversation_id, None)
        return True

    def add_message(self, conversation_id, role, content, provider=None):
        if role not in ("user", "assistant"):
            raise ValueError("Invalid message role.")
        if not content or not content.strip():
            raise ValueError("Message content cannot be empty.")
        if conversation_id not in self.conversations:
            raise ValueError("Conversation not found.")
        msg = {
            "id": f"msg-{len(self.messages[conversation_id]) + 1}",
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "provider": provider,
            "created_at": "2026-12-13T00:00:00Z",
        }
        self.messages[conversation_id].append(msg)
        return msg

    def list_messages(self, conversation_id):
        return list(self.messages.get(conversation_id, []))

    def delete_messages_from(self, conversation_id, message_id):
        msgs = self.messages.get(conversation_id, [])
        idx = next((i for i, m in enumerate(msgs) if m.get("id") == message_id), None)
        if idx is None:
            return []
        deleted = [m["id"] for m in msgs[idx:]]
        self.messages[conversation_id] = msgs[:idx]
        return deleted


class DummyProvider(AIProvider):
    name = "dummy"

    def __init__(self):
        self.init_count = 1

    @property
    def capabilities(self) -> ProviderCapabilities:
        return {
            "max_context_tokens": 8192,
            "supports_streaming": False,
            "supports_tools": False,
            "supports_vision": False,
            "models": ["dummy-1"],
        }

    def generate(
        self,
        messages: list[Message],
        options: ProviderOptions | None = None,
    ) -> ProviderResponse:
        return {"content": "ok", "finish_reason": "completed"}


class BackendBaselineTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(__file__).resolve().parent / "_tmp_baseline"
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

        self.repo = InMemoryConversationRepo()
        self.store = StateStore(self.tmp_dir / "state.db")
        self.catalog = ModelCatalog(
            env={"GEMINI_API_KEY": "AIzaDummy", "OPENAI_API_KEY": "sk-dummy", "ANTHROPIC_API_KEY": "sk-ant-dummy"}
        )
        self.catalog.set_model_status(
            "gemini-3.8-flash",
            AccessStatus.FREE_AVAILABLE,
            "Verified free test model",
            AccessDimensions(model_exists=True, account_has_access=True, free_entitlement=True, auth_valid=True, operational=True),
        )
        self.catalog.set_model_status(
            "claude-sonnet-5-5",
            AccessStatus.PAID_CONFIGURED,
            "Verified paid test model",
            AccessDimensions(model_exists=True, account_has_access=True, free_entitlement=False, auth_valid=True, operational=True),
        )

        self.gemini_adapter = MagicMock()
        self.claude_adapter = MagicMock()
        self.provider_manager = MagicMock()
        self.provider_manager.list_providers.return_value = ["openai", "anthropic", "gemini"]
        self.provider_manager.get_provider.side_effect = lambda name: (
            self.gemini_adapter if name == "gemini" else self.claude_adapter
        )

        self.auth_mock = MagicMock()
        self.auth_mock.is_configured.return_value = True

        def _verify(token: str) -> AuthenticatedUser:
            if token == "token-a":
                return AuthenticatedUser(user_id="user-a", email="a@example.com")
            raise AuthError("Invalid token", status_code=401)

        self.auth_mock.verify_token.side_effect = _verify

        self.patches = [
            patch.object(backend_main, "conversation_repository", self.repo),
            patch.object(backend_main, "state_store", self.store),
            patch.object(backend_main, "model_catalog", self.catalog),
            patch.object(backend_main, "provider_manager", self.provider_manager),
            patch.object(backend_main, "auth_service", self.auth_mock),
        ]
        for p in self.patches:
            p.start()
        self.client = TestClient(backend_main.app)
        self.headers = {"Authorization": "Bearer token-a"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_health_and_ready_endpoints(self):
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "online")

        ready = self.client.get("/api/ready")
        self.assertEqual(ready.status_code, 200)
        self.assertIn("local_ai_ollama", ready.json()["deferred"])

    def test_protected_routes_require_auth(self):
        unauth = self.client.get("/api/conversations")
        self.assertEqual(unauth.status_code, 401)

    def test_list_providers_endpoint(self):
        resp = self.client.get("/api/providers")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"providers": ["openai", "anthropic", "gemini"]})

    def test_conversation_crud_lifecycle(self):
        created = self.client.post("/api/conversations", json={"title": "  Alpha  "}, headers=self.headers)
        self.assertEqual(created.status_code, 200)
        conv = created.json()
        self.assertEqual(conv["title"], "Alpha")
        conv_id = conv["id"]

        listed = self.client.get("/api/conversations", headers=self.headers)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["conversations"]), 1)

        got = self.client.get(f"/api/conversations/{conv_id}", headers=self.headers)
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()["conversation"]["id"], conv_id)

        missing = self.client.get("/api/conversations/does-not-exist", headers=self.headers)
        self.assertEqual(missing.status_code, 404)

        renamed = self.client.patch(f"/api/conversations/{conv_id}", json={"title": "Beta"}, headers=self.headers)
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.json()["title"], "Beta")

        bad_rename = self.client.patch(f"/api/conversations/{conv_id}", json={"title": "   "}, headers=self.headers)
        self.assertEqual(bad_rename.status_code, 400)

        deleted = self.client.delete(f"/api/conversations/{conv_id}", headers=self.headers)
        self.assertEqual(deleted.status_code, 200)

    def test_chat_rejects_whitespace_and_retired_provider_without_writes(self):
        resp = self.client.post("/api/chat", json={"message": "   \n ", "provider": "gemini"}, headers=self.headers)
        self.assertEqual(resp.status_code, 400)

        retired = self.client.post("/api/chat", json={"message": "Hello", "provider": "deepseek"}, headers=self.headers)
        self.assertEqual(retired.status_code, 404)
        self.assertEqual(self.repo.conversations, {})

    def test_chat_preserves_continuity_and_shared_memory_across_providers(self):
        # Allow paid requests for this specific user so Claude switch can be verified
        self.client.patch("/api/settings/privacy", json={"allow_paid_requests": True}, headers=self.headers)
        self.client.post(
            "/api/memories",
            json={"scope": "global", "title": "Language", "content": "Use Python 3.13", "status": "approved"},
            headers=self.headers,
        )

        self.gemini_adapter.generate.return_value = {"content": "Gemini reply", "finish_reason": "completed", "usage": {"input_tokens": 10, "output_tokens": 5}}
        self.claude_adapter.generate.return_value = {"content": "Claude follow-up", "finish_reason": "completed", "usage": {"input_tokens": 20, "output_tokens": 8}}

        first = self.client.post(
            "/api/chat",
            json={"message": "Analyze this codebase", "provider": "gemini", "model_id": "gemini-3.8-flash"},
            headers=self.headers,
        )
        self.assertEqual(first.status_code, 200)
        conv_id = first.json()["conversation_id"]

        second = self.client.post(
            "/api/chat",
            json={"message": "Continue refactor", "provider": "anthropic", "model_id": "claude-sonnet-5-5", "conversation_id": conv_id},
            headers=self.headers,
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["response"], "Claude follow-up")

        claude_messages = self.claude_adapter.generate.call_args.args[0]
        joined = "\n".join(m["content"] for m in claude_messages)
        self.assertIn("Use Python 3.13", joined)
        self.assertIn("Analyze this codebase", joined)
        self.assertIn("Gemini reply", joined)

    def test_chat_sanitizes_internal_errors(self):
        logging.disable(logging.CRITICAL)
        try:
            self.gemini_adapter.generate.side_effect = KeyError("secret-db-token")
            resp_500 = self.client.post(
                "/api/chat",
                json={"message": "Hello", "provider": "gemini", "model_id": "gemini-3.8-flash"},
                headers=self.headers,
            )
            self.assertEqual(resp_500.status_code, 500)
            self.assertNotIn("secret-db-token", resp_500.text)
        finally:
            logging.disable(logging.NOTSET)


class ProviderRegistryTests(unittest.TestCase):
    def test_registry_lifecycle_and_validation(self):
        registry = ProviderRegistry()
        calls = 0

        def factory():
            nonlocal calls
            calls += 1
            return DummyProvider()

        with self.assertRaises(ValueError):
            registry.register("   ", factory)

        registry.register("  Dummy ", factory)
        self.assertEqual(registry.list_providers(), ["dummy"])
        self.assertIs(registry.get(" DUMMY "), registry.get("dummy"))
        self.assertEqual(calls, 1)


class ProviderManagerRegistrationTests(unittest.TestCase):
    def test_official_four_providers_registered_and_legacy_excluded(self):
        manager = ProviderManager()
        registered = manager.list_providers()
        self.assertEqual(registered, ["openai", "anthropic", "gemini", "freellmapi"])
        self.assertEqual(tuple(registered), SUPPORTED_PROVIDERS)
        self.assertNotIn("deepseek", registered)
        self.assertNotIn("mistral", registered)

        with self.assertRaises(ValueError):
            manager.get_provider("deepseek")


if __name__ == "__main__":
    unittest.main()
