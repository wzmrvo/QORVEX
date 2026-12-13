import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import httpx

import backend.main as backend_main
from qorvex_core.app.auth import AuthenticatedUser
from qorvex_core.app.catalog.models import AccessStatus, ProviderVerificationState
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.providers.gemini_adapter import GEMINI_RATE_LIMITS_URL, GeminiProvider
from qorvex_core.app.providers.manager import ProviderManager
from qorvex_core.app.storage import StateStore


def _assert_metadata_only_requests(
    test_case: unittest.TestCase,
    requests_log: list[httpx.Request],
    expected_count: int,
) -> None:
    test_case.assertEqual(len(requests_log), expected_count)
    for req in requests_log:
        test_case.assertEqual(req.method, "GET")
        test_case.assertTrue(req.url.path.endswith("/v1beta/models"))
        test_case.assertNotIn("generateContent", str(req.url))
        test_case.assertNotIn("streamGenerateContent", str(req.url))
        test_case.assertNotIn("key=", str(req.url))


class GeminiVerificationAdapterTests(unittest.TestCase):
    def test_missing_api_key_makes_zero_http_calls_and_reports_unconfigured(self):
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return httpx.Response(200, json={"models": []})

        catalog = ModelCatalog(env={})
        adapter = GeminiProvider(
            api_key="",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            catalog=catalog,
        )
        result = adapter.verify_provider(catalog=catalog)

        _assert_metadata_only_requests(self, captured, 0)
        self.assertEqual(result.state, ProviderVerificationState.UNCONFIGURED)
        self.assertFalse(result.api_key_configured)
        self.assertFalse(result.api_key_recognized)
        self.assertFalse(result.model_catalog_retrieved)
        self.assertFalse(result.generation_tested)
        self.assertEqual(result.generation_status, "Not tested")
        self.assertEqual(result.spending_authorization, "Disabled")
        self.assertEqual(result.rate_limits_dashboard_url, GEMINI_RATE_LIMITS_URL)
        self.assertIsNone(result.last_verified_at)

    def test_invalid_api_key_401_and_400_redacts_secret_and_reports_auth_failed(self):
        for status_code, body in (
            (401, {"error": {"status": "UNAUTHENTICATED", "message": "Invalid key AIzaSecretLeak123456"}}),
            (400, {"error": {"status": "INVALID_ARGUMENT", "message": "API_KEY_INVALID for key-custom-secret"}}),
        ):
            captured: list[httpx.Request] = []

            def handler(request: httpx.Request, code=status_code, payload=body) -> httpx.Response:
                captured.append(request)
                return httpx.Response(code, json=payload)

            secret_key = "AIzaSecretLeak123456" if status_code == 401 else "key-custom-secret"
            catalog = ModelCatalog(env={"GEMINI_API_KEY": secret_key})
            adapter = GeminiProvider(
                api_key=secret_key,
                http_client=httpx.Client(transport=httpx.MockTransport(handler)),
                catalog=catalog,
            )
            result = adapter.verify_provider(catalog=catalog)

            _assert_metadata_only_requests(self, captured, 1)
            self.assertEqual(result.state, ProviderVerificationState.AUTH_FAILED)
            self.assertFalse(result.api_key_recognized)
            self.assertFalse(result.model_catalog_retrieved)
            self.assertFalse(result.generation_tested)
            self.assertNotIn(secret_key, json.dumps(result.to_dict()))
            self.assertIn("[REDACTED_KEY]", result.message)

    def test_valid_api_key_lists_generation_models_and_never_marks_free_available(self):
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            self.assertEqual(request.headers.get("x-goog-api-key"), "AIzaValidMetadataKey")
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-3.8-flash",
                            "displayName": "Gemini 3.8 Flash",
                            "supportedGenerationMethods": ["generateContent", "countTokens"],
                            "inputTokenLimit": 1048576,
                            "outputTokenLimit": 65536,
                        },
                        {
                            "name": "models/gemini-2.5-flash-lite",
                            "displayName": "Gemini 2.5 Flash-Lite",
                            "supportedGenerationMethods": ["generateContent", "countTokens"],
                            "inputTokenLimit": 1048576,
                            "outputTokenLimit": 16384,
                        },
                        {
                            "name": "models/text-embedding-004",
                            "displayName": "Text Embedding 004",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                },
            )

        catalog = ModelCatalog(env={"GEMINI_API_KEY": "AIzaValidMetadataKey"})
        adapter = GeminiProvider(
            api_key="AIzaValidMetadataKey",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            catalog=catalog,
        )
        result = adapter.verify_provider(catalog=catalog)

        _assert_metadata_only_requests(self, captured, 1)
        self.assertEqual(result.state, ProviderVerificationState.FREE_TIER_UNVERIFIED)
        self.assertNotEqual(result.state, ProviderVerificationState.FREE_AVAILABLE)
        self.assertTrue(result.api_key_recognized)
        self.assertEqual(result.api_connection, "Successful")
        self.assertTrue(result.model_catalog_retrieved)
        self.assertEqual(result.total_models_returned, 3)
        self.assertEqual(
            [m.model_id for m in result.available_generation_models],
            ["gemini-3.8-flash", "gemini-2.5-flash-lite"],
        )
        self.assertEqual(result.non_generation_model_count, 1)
        self.assertEqual(result.free_tier_eligibility, "Not verified")
        self.assertFalse(result.generation_tested)
        self.assertEqual(result.generation_status, "Not tested")
        self.assertIsNotNone(result.last_verified_at)

        # Catalog must NEVER auto-promote models to FREE_AVAILABLE or assume gemini-4-hydrogen
        self.assertEqual(catalog.get_model("gemini-3.8-flash").access_status, AccessStatus.UNVERIFIED)
        self.assertTrue(catalog.get_model("gemini-3.8-flash").dimensions.model_exists)
        self.assertEqual(catalog.get_model("gemini-3.8-flash").metadata.context_window, 1048576)
        with self.assertRaises(KeyError):
            catalog.get_model("gemini-4-hydrogen")
        # Baseline model omitted by live list is marked unconfirmed on this key
        self.assertFalse(catalog.get_model("gemini-3.5-flash-lite").dimensions.model_exists)

    def test_network_failure_returns_provider_unavailable_without_generation(self):
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            raise httpx.ConnectError("DNS lookup timed out", request=request)

        catalog = ModelCatalog(env={"GEMINI_API_KEY": "AIzaNetworkTest"})
        adapter = GeminiProvider(
            api_key="AIzaNetworkTest",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            catalog=catalog,
        )
        result = adapter.verify_provider(catalog=catalog)

        _assert_metadata_only_requests(self, captured, 1)
        self.assertEqual(result.state, ProviderVerificationState.PROVIDER_UNAVAILABLE)
        self.assertIsNone(result.http_status)
        self.assertEqual(result.api_connection, "Network failure")
        self.assertFalse(result.model_catalog_retrieved)
        self.assertFalse(result.generation_tested)

    def test_http_403_handles_permission_and_region_unavailable(self):
        cases = [
            (
                {"error": {"status": "PERMISSION_DENIED", "message": "API access denied for key"}},
                ProviderVerificationState.AUTH_FAILED,
                False,
            ),
            (
                {"error": {"status": "PERMISSION_DENIED", "message": "User location/region is unsupported"}},
                ProviderVerificationState.REGION_UNAVAILABLE,
                True,
            ),
        ]
        for body, expected_state, expected_recognized in cases:
            captured: list[httpx.Request] = []

            def handler(request: httpx.Request, payload=body) -> httpx.Response:
                captured.append(request)
                return httpx.Response(403, json=payload)

            adapter = GeminiProvider(
                api_key="AIza403Test",
                http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            )
            result = adapter.verify_provider()

            _assert_metadata_only_requests(self, captured, 1)
            self.assertEqual(result.state, expected_state)
            self.assertEqual(result.http_status, 403)
            self.assertEqual(result.api_key_recognized, expected_recognized)
            self.assertFalse(result.generation_tested)

    def test_http_429_reports_free_quota_exhausted_without_retrying_or_generating(self):
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return httpx.Response(
                429,
                json={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded for requests"}},
            )

        adapter = GeminiProvider(
            api_key="AIza429Test",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        result = adapter.verify_provider()

        _assert_metadata_only_requests(self, captured, 1)
        self.assertEqual(result.state, ProviderVerificationState.FREE_QUOTA_EXHAUSTED)
        self.assertEqual(result.http_status, 429)
        self.assertTrue(result.api_key_recognized)
        self.assertIn("429", result.quota_status)
        self.assertFalse(result.generation_tested)

    def test_empty_model_list_returns_api_reachable(self):
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return httpx.Response(200, json={"models": []})

        adapter = GeminiProvider(
            api_key="AIzaEmptyListTest",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        result = adapter.verify_provider()

        _assert_metadata_only_requests(self, captured, 1)
        self.assertEqual(result.state, ProviderVerificationState.API_REACHABLE)
        self.assertTrue(result.api_key_recognized)
        self.assertTrue(result.model_catalog_retrieved)
        self.assertEqual(result.total_models_returned, 0)
        self.assertEqual(result.available_generation_models, [])
        self.assertFalse(result.generation_tested)

    def test_models_without_generate_content_return_model_listed(self):
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/embedding-001",
                            "displayName": "Embedding 001",
                            "supportedGenerationMethods": ["embedContent"],
                        }
                    ]
                },
            )

        adapter = GeminiProvider(
            api_key="AIzaEmbedOnlyTest",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        result = adapter.verify_provider()

        _assert_metadata_only_requests(self, captured, 1)
        self.assertEqual(result.state, ProviderVerificationState.MODEL_LISTED)
        self.assertTrue(result.api_key_recognized)
        self.assertTrue(result.model_catalog_retrieved)
        self.assertEqual(result.total_models_returned, 1)
        self.assertEqual(result.available_generation_models, [])
        self.assertEqual(result.non_generation_model_count, 1)
        self.assertFalse(result.generation_tested)


class GeminiVerificationEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(__file__).resolve().parent / "_tmp_gemini_verify"
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.store = StateStore(self.tmp_dir / "state.db")

        self.catalog = ModelCatalog(
            env={
                "GEMINI_API_KEY": "AIzaEndpointKey",
                "OPENAI_API_KEY": "sk-unchanged",
            }
        )
        self.captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.captured.append(request)
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-3.8-flash",
                            "displayName": "Gemini 3.8 Flash",
                            "supportedGenerationMethods": ["generateContent", "countTokens"],
                            "inputTokenLimit": 1000000,
                            "outputTokenLimit": 65536,
                        }
                    ]
                },
            )

        self.manager = ProviderManager()
        self.mock_gemini = GeminiProvider(
            api_key="AIzaEndpointKey",
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            catalog=self.catalog,
        )
        self.manager.registry._instances["gemini"] = self.mock_gemini

        self.auth_mock = MagicMock()
        self.auth_mock.verify_token.return_value = AuthenticatedUser(
            user_id="user-gemini-test",
            email="tester@example.com",
        )

        self.patches = [
            patch.object(backend_main, "model_catalog", self.catalog),
            patch.object(backend_main, "provider_manager", self.manager),
            patch.object(backend_main, "state_store", self.store),
            patch.object(backend_main, "auth_service", self.auth_mock),
            patch.object(backend_main, "gemini_last_verification", None),
            patch.object(backend_main, "gemini_last_verified_at", None),
        ]
        for p in self.patches:
            p.start()
        self.client = TestClient(backend_main.app)
        self.headers = {"Authorization": "Bearer valid-token"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.mock_gemini.close()
        self.manager.close()
        self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_verify_endpoint_requires_auth_and_preserves_privacy_and_other_providers(self):
        unauth = self.client.post("/api/providers/gemini/verify")
        self.assertEqual(unauth.status_code, 401)

        privacy_before = self.client.get("/api/settings/privacy", headers=self.headers).json()
        failover_before = self.client.get("/api/settings/failover", headers=self.headers).json()
        openai_before = self.catalog.get_model("gpt-6.2-sol").access_status
        anthropic_before = self.catalog.get_model("claude-sonnet-5-5").access_status

        snap_before = self.client.get(
            "/api/providers/gemini/verification", headers=self.headers
        ).json()
        self.assertIsNone(snap_before["verification"])
        self.assertEqual(snap_before["spending_authorization"], "Disabled")
        self.assertEqual(snap_before["rate_limits_dashboard_url"], GEMINI_RATE_LIMITS_URL)

        resp = self.client.post("/api/providers/gemini/verify", headers=self.headers)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()

        _assert_metadata_only_requests(self, self.captured, 1)
        self.assertEqual(body["state"], "FREE_TIER_UNVERIFIED")
        self.assertTrue(body["api_key_recognized"])
        self.assertTrue(body["model_catalog_retrieved"])
        self.assertFalse(body["generation_tested"])
        self.assertEqual(body["free_tier_eligibility"], "Not verified")
        self.assertEqual(body["spending_authorization"], "Disabled")
        self.assertEqual(body["rate_limits_dashboard_url"], GEMINI_RATE_LIMITS_URL)
        self.assertIsNotNone(body["last_verified_at"])
        self.assertNotIn("AIzaEndpointKey", json.dumps(body))

        # Cached snapshot is available on subsequent GET without hitting Google again
        snap_after = self.client.get(
            "/api/providers/gemini/verification", headers=self.headers
        ).json()
        self.assertEqual(len(self.captured), 1)
        self.assertEqual(snap_after["verification"]["state"], "FREE_TIER_UNVERIFIED")

        # Privacy, spending guard, failover, and OpenAI/Anthropic states are completely unchanged
        privacy_after = self.client.get("/api/settings/privacy", headers=self.headers).json()
        failover_after = self.client.get("/api/settings/failover", headers=self.headers).json()
        self.assertEqual(privacy_before, privacy_after)
        self.assertFalse(privacy_after["allow_paid_requests"])
        self.assertFalse(privacy_after["allow_unverified_free"])
        self.assertEqual(failover_before, failover_after)
        self.assertEqual(self.catalog.get_model("gpt-6.2-sol").access_status, openai_before)
        self.assertEqual(
            self.catalog.get_model("claude-sonnet-5-5").access_status,
            anthropic_before,
        )


if __name__ == "__main__":
    unittest.main()
