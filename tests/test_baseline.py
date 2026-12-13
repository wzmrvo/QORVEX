import logging
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import backend.main as backend_main
from qorvex_core.app.providers.base import AIProvider
from qorvex_core.app.providers.deepseek_harness import DeepSeekHarnessProvider
from qorvex_core.app.providers.registry import ProviderRegistry
from qorvex_core.app.providers.types import Message, ProviderCapabilities, ProviderOptions, ProviderResponse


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
        self.repo = InMemoryConversationRepo()
        self.provider_manager = MagicMock()
        self.provider_manager.list_providers.return_value = ["gemini", "openai", "claude"]

        self.repo_patch = patch.object(backend_main, "conversation_repository", self.repo)
        self.pm_patch = patch.object(backend_main, "provider_manager", self.provider_manager)
        self.repo_patch.start()
        self.pm_patch.start()
        self.client = TestClient(backend_main.app)

    def tearDown(self):
        self.repo_patch.stop()
        self.pm_patch.stop()

    def test_health_endpoint(self):
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "online")
        self.assertEqual(data["application"], "QORVEX API")

    def test_list_providers_endpoint(self):
        resp = self.client.get("/api/providers")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"providers": ["gemini", "openai", "claude"]})

    def test_conversation_crud_lifecycle(self):
        # Create
        created = self.client.post("/api/conversations", json={"title": "  Alpha  "})
        self.assertEqual(created.status_code, 200)
        conv = created.json()
        self.assertEqual(conv["title"], "Alpha")
        conv_id = conv["id"]

        # List
        listed = self.client.get("/api/conversations")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["conversations"]), 1)

        # Get 200 & 404
        got = self.client.get(f"/api/conversations/{conv_id}")
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()["conversation"]["id"], conv_id)
        self.assertEqual(got.json()["messages"], [])

        missing = self.client.get("/api/conversations/does-not-exist")
        self.assertEqual(missing.status_code, 404)

        # Rename 200, 400 whitespace, 404
        renamed = self.client.patch(f"/api/conversations/{conv_id}", json={"title": "Beta"})
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.json()["title"], "Beta")

        bad_rename = self.client.patch(f"/api/conversations/{conv_id}", json={"title": "   "})
        self.assertEqual(bad_rename.status_code, 400)

        missing_rename = self.client.patch("/api/conversations/missing", json={"title": "Gamma"})
        self.assertEqual(missing_rename.status_code, 404)

        # Delete 200 & 404
        deleted = self.client.delete(f"/api/conversations/{conv_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json()["conversation_id"], conv_id)

        missing_delete = self.client.delete(f"/api/conversations/{conv_id}")
        self.assertEqual(missing_delete.status_code, 404)

    def test_chat_rejects_whitespace_only_message(self):
        resp = self.client.post("/api/chat", json={"message": "   \n\t ", "provider": "gemini"})
        self.assertEqual(resp.status_code, 400)

    def test_chat_creates_conversation_and_preserves_continuity_across_providers(self):
        self.provider_manager.generate.side_effect = [
            {"content": "Gemini reply", "finish_reason": "completed"},
            {"content": "Claude follow-up", "finish_reason": "completed"},
        ]

        first = self.client.post(
            "/api/chat",
            json={"message": "Analyze this codebase", "provider": "gemini"},
        )
        self.assertEqual(first.status_code, 200)
        first_data = first.json()
        conv_id = first_data["conversation_id"]
        self.assertEqual(first_data["provider"], "gemini")
        self.assertEqual(first_data["response"], "Gemini reply")

        # Switch to Claude on the same conversation_id
        second = self.client.post(
            "/api/chat",
            json={
                "message": "Now propose refactors",
                "provider": "claude",
                "conversation_id": conv_id,
            },
        )
        self.assertEqual(second.status_code, 200)
        second_data = second.json()
        self.assertEqual(second_data["conversation_id"], conv_id)
        self.assertEqual(second_data["provider"], "claude")
        self.assertEqual(second_data["response"], "Claude follow-up")

        # Verify canonical message history passed to second provider
        self.assertEqual(self.provider_manager.generate.call_count, 2)
        _, second_prompt, second_messages, second_session = self.provider_manager.generate.call_args_list[1].args
        self.assertEqual(second_prompt, "Now propose refactors")
        self.assertEqual(second_session, f"qorvex-{conv_id}")
        self.assertEqual(
            second_messages,
            [
                {"role": "user", "content": "Analyze this codebase"},
                {"role": "assistant", "content": "Gemini reply"},
                {"role": "user", "content": "Now propose refactors"},
            ],
        )

    def test_chat_sanitizes_runtime_and_internal_errors(self):
        logging.disable(logging.CRITICAL)
        try:
            self.provider_manager.generate.side_effect = RuntimeError("secret-provider-header-leak")
            resp_502 = self.client.post("/api/chat", json={"message": "Hello", "provider": "openai"})
            self.assertEqual(resp_502.status_code, 502)
            self.assertNotIn("secret-provider-header-leak", resp_502.text)
            self.assertEqual(resp_502.json()["detail"], "AI provider request failed.")

            self.provider_manager.generate.side_effect = KeyError("secret-db-token")
            resp_500 = self.client.post("/api/chat", json={"message": "Hello", "provider": "openai"})
            self.assertEqual(resp_500.status_code, 500)
            self.assertNotIn("secret-db-token", resp_500.text)
            self.assertEqual(resp_500.json()["detail"], "Chat operation failed.")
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

        with self.assertRaises(ValueError):
            registry.register("DUMMY", factory)

        with self.assertRaises(ValueError):
            registry.get("missing")

        first = registry.get(" DUMMY ")
        second = registry.get("dummy")
        self.assertIs(first, second)
        self.assertEqual(calls, 1)


class DeepSeekHarnessProviderTests(unittest.TestCase):
    def test_generate_with_none_options_passes_session_id_none(self):
        provider = DeepSeekHarnessProvider()
        fake_harness = MagicMock()
        fake_harness.run.return_value = SimpleNamespace(
            finish_reason="completed",
            final_response="  Hello from mock harness  ",
            final_model="auto",
        )

        with patch.object(provider, "_get_harness", return_value=fake_harness):
            result = provider.generate([{"role": "user", "content": "Hi"}], options=None)

        fake_harness.run.assert_called_once_with("Hi", session_id=None)
        self.assertEqual(result["content"], "Hello from mock harness")
        self.assertEqual(result["finish_reason"], "completed")


if __name__ == "__main__":
    unittest.main()
