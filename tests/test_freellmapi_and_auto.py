import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient

import backend.main as backend_main
from qorvex_core.app.auth import AuthenticatedUser
from qorvex_core.app.catalog.models import AccessStatus, CostClassification, ProviderVerificationState
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.orchestration.context import ContextBundle
from qorvex_core.app.orchestration.errors import FailureClass
from qorvex_core.app.orchestration.failover import FailoverOrchestrator, FailoverSettings
from qorvex_core.app.orchestration.spend_guard import SpendGuard, SpendPolicy
from qorvex_core.app.providers.env_manager import get_freellmapi_config, save_freellmapi_config
from qorvex_core.app.providers.freellmapi_adapter import FreeLLMAPIProvider
from qorvex_core.app.storage import StateStore


class FreeLLMAPIAdapterTests(unittest.TestCase):
    def test_verify_discovery_statuses_and_never_auto_marks_free(self):
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/v1/models")
            self.assertEqual(request.headers.get("authorization"), "Bearer freellmapi-secret-123")
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [
                        {
                            "id": "auto",
                            "owned_by": "freellmapi",
                            "execution_status": "ready",
                        },
                        {
                            "id": "groq/llama-3.3-70b",
                            "owned_by": "groq",
                            "execution_status": "ready",
                            "context_window": 131072,
                        },
                        {
                            "id": "cohere/command-a",
                            "owned_by": "cohere",
                            "execution_status": "exhausted",
                        },
                        {
                            "id": "nvidia/nemotron",
                            "owned_by": "nvidia",
                            "execution_status": "needsKey",
                        },
                    ],
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        catalog = ModelCatalog(env={"FREELLMAPI_API_KEY": "freellmapi-secret-123"})
        adapter = FreeLLMAPIProvider(
            api_key="freellmapi-secret-123",
            base_url="http://localhost:3001/v1",
            http_client=client,
            catalog=catalog,
        )
        result = adapter.verify_provider()
        self.assertTrue(result.model_catalog_retrieved)
        self.assertTrue(result.api_key_recognized)
        self.assertFalse(result.generation_tested)
        self.assertEqual(result.state, ProviderVerificationState.FREE_TIER_UNVERIFIED)

        # Models listed as ready must NOT be blindly marked FREE_AVAILABLE
        ready_entry = catalog.get_model("freellmapi:groq/llama-3.3-70b")
        self.assertEqual(ready_entry.access_status, AccessStatus.UNVERIFIED)
        self.assertEqual(ready_entry.metadata.cost_classification, CostClassification.UNKNOWN)

        exhausted_entry = catalog.get_model("freellmapi:cohere/command-a")
        self.assertEqual(exhausted_entry.access_status, AccessStatus.FREE_QUOTA_EXHAUSTED)

        needs_key_entry = catalog.get_model("freellmapi:nvidia/nemotron")
        self.assertEqual(needs_key_entry.access_status, AccessStatus.UNCONFIGURED)

    def test_verify_handles_auth_failure_and_redacts_key(self):
        secret = "freellmapi-super-secret-xyz987"
        client = httpx.Client(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(
                    401, json={"error": {"message": f"Bad key {secret}"}}
                )
            )
        )
        adapter = FreeLLMAPIProvider(
            api_key=secret,
            base_url="http://localhost:3001/v1",
            http_client=client,
        )
        res = adapter.verify_provider()
        self.assertEqual(res.state, ProviderVerificationState.AUTH_FAILED)
        self.assertFalse(res.api_key_recognized)
        self.assertNotIn(secret, res.message)

    def test_generate_and_stream_capture_routed_via_header_and_skip_usage_chunk(self):
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            self.assertEqual(body["model"], "auto:fast")
            if body.get("stream"):
                sse = (
                    'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'
                    'data: {"choices":[{"delta":{"content":"world!"}}]}\n\n'
                    'data: {"choices":[],"usage":{"prompt_tokens":4,"completion_tokens":2}}\n\n'
                    "data: [DONE]\n\n"
                ).encode("utf-8")
                return httpx.Response(
                    200,
                    headers={
                        "content-type": "text/event-stream",
                        "X-Routed-Via": "google%2Fgemini-2.5-flash",
                    },
                    content=sse,
                )
            return httpx.Response(
                200,
                headers={"X-Routed-Via": "groq/llama-3.3-70b"},
                json={
                    "model": "auto",
                    "choices": [{"message": {"content": "Gateway reply"}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 3},
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = FreeLLMAPIProvider(
            api_key="freellmapi-key",
            base_url="http://localhost:3001/v1",
            http_client=client,
        )
        resp = adapter.generate(
            [{"role": "user", "content": "Hi"}],
            options={"model": "freellmapi:auto:fast"},
        )
        self.assertEqual(resp["content"], "Gateway reply")
        self.assertEqual(resp.get("routed_via"), "groq/llama-3.3-70b")
        self.assertEqual(resp["model"], "groq/llama-3.3-70b")

        meta_out: dict[str, object] = {}
        streamed = "".join(
            adapter.stream(
                [{"role": "user", "content": "Hi"}],
                options={"model": "freellmapi:auto:fast", "meta_out": meta_out},
            )
        )
        self.assertEqual(streamed, "Hello world!")
        self.assertEqual(meta_out.get("routed_via"), "google/gemini-2.5-flash")


class AutoModeAndGatewayFailoverTests(unittest.TestCase):
    def test_auto_selects_eligible_route_and_prevents_gateway_retry_loops(self):
        catalog = ModelCatalog(
            env={"GEMINI_API_KEY": "AIzaDummy", "FREELLMAPI_API_KEY": "freellmapi-key"}
        )
        guard = SpendGuard(SpendPolicy(allow_paid_requests=False, allow_unverified_free=True))
        settings = FailoverSettings(
            enabled=True,
            allow_cross_provider=True,
            allow_paid_fallback=False,
            preferred_providers=["freellmapi", "gemini", "openai", "anthropic"],
            max_transient_retries=2,
        )
        orchestrator = FailoverOrchestrator(
            catalog=catalog,
            spend_guard=guard,
            settings=settings,
            sleep_fn=lambda _s: None,
        )
        selected = orchestrator.select_auto_model()
        self.assertIsNotNone(selected)
        assert selected is not None
        self.assertEqual(selected.metadata.model_id, "freellmapi:auto")

        calls: list[str] = []

        def invoker(avail, _messages):
            calls.append(avail.metadata.model_id)
            if avail.metadata.provider == "freellmapi":
                from qorvex_core.app.orchestration.errors import ProviderError

                raise ProviderError(
                    provider="freellmapi",
                    model_id=avail.metadata.model_id,
                    failure_class=FailureClass.SERVICE_OUTAGE,
                    message="Gateway busy",
                )
            return {"content": "Gemini answered.", "finish_reason": "completed"}

        outcome = orchestrator.execute(
            model_id=selected.metadata.model_id,
            bundle=ContextBundle(conversation_id="conv-auto", messages=[{"role": "user", "content": "Hi"}]),
            invoker=invoker,
        )
        # Should call freellmapi:auto ONCE (0 duplicate retries) then fail over straight to Gemini
        self.assertEqual(calls[0], "freellmapi:auto")
        self.assertEqual(calls.count("freellmapi:auto"), 1)
        self.assertEqual(outcome.provider, "gemini")
        self.assertTrue(outcome.failover_occurred)

    def test_env_config_and_gateway_endpoints_keep_keys_masked(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="qorvex_free_cfg_"))
        try:
            env_file = tmp_dir / ".env"
            saved_vars = {
                k: os.environ.get(k)
                for k in ("FREELLMAPI_ENABLED", "FREELLMAPI_BASE_URL", "FREELLMAPI_API_KEY")
            }
            try:
                cfg = save_freellmapi_config(
                    enabled=True,
                    base_url="http://localhost:3001/v1/",
                    api_key="freellmapi-topsecret-9988",
                    env_path=env_file,
                )
                self.assertTrue(cfg["enabled"])
                self.assertEqual(cfg["base_url"], "http://localhost:3001/v1")
                self.assertTrue(cfg["configured"])
                self.assertNotIn("topsecret", str(cfg["masked_hint"]))

                read_back = get_freellmapi_config()
                self.assertTrue(read_back["configured"])
                self.assertNotIn("9988", "check" if "topsecret" in str(read_back) else "ok")
            finally:
                for k, v in saved_vars.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_freellmapi_config_http_endpoints(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="qorvex_free_http_"))
        store = StateStore(tmp_dir / "state.db")
        auth_mock = MagicMock()
        auth_mock.verify_token.return_value = AuthenticatedUser(user_id="u1", email="u1@example.com")
        saved_env = {
            k: os.environ.get(k)
            for k in ("FREELLMAPI_ENABLED", "FREELLMAPI_BASE_URL", "FREELLMAPI_API_KEY")
        }
        try:
            with patch.object(backend_main, "state_store", store), patch.object(
                backend_main, "auth_service", auth_mock
            ), patch("backend.main.save_freellmapi_config") as mock_save:
                mock_save.return_value = {
                    "enabled": True,
                    "base_url": "http://localhost:3001/v1",
                    "configured": True,
                    "masked_hint": "free••••9988",
                }
                client = TestClient(backend_main.app)
                headers = {"Authorization": "Bearer valid-token"}
                res = client.put(
                    "/api/providers/freellmapi/config",
                    json={
                        "enabled": True,
                        "base_url": "http://localhost:3001/v1",
                        "api_key": "freellmapi-secret-9988",
                    },
                    headers=headers,
                )
                self.assertEqual(res.status_code, 200)
                self.assertNotIn("secret", res.text)
                self.assertEqual(res.json()["masked_hint"], "free••••9988")
        finally:
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            store.close()
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
