from pathlib import Path
import shutil
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import backend.main as backend_main
from qorvex_core.app.auth import AuthenticatedUser
from qorvex_core.app.storage import StateStore
from qorvex_core.app.catalog.models import (
    SUPPORTED_PROVIDERS,
    AccessDimensions,
    AccessStatus,
    CostClassification,
)
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.orchestration.context import ContextAssembler, ContextBundle
from qorvex_core.app.orchestration.errors import (
    FailureClass,
    ProviderError,
    classify_provider_error,
    redact_secrets,
)
from qorvex_core.app.orchestration.failover import (
    FailoverEvent,
    FailoverOrchestrator,
    FailoverSettings,
)
from qorvex_core.app.orchestration.spend_guard import (
    SpendGuard,
    SpendPolicy,
    SpendPolicyViolation,
)


def _mark_free_available(catalog: ModelCatalog, model_id: str) -> None:
    catalog.set_model_status(
        model_id,
        AccessStatus.FREE_AVAILABLE,
        "Verified free-tier access for offline test.",
        AccessDimensions(
            model_exists=True,
            account_has_access=True,
            free_entitlement=True,
            auth_valid=True,
            operational=True,
        ),
    )


def _mark_paid_configured(catalog: ModelCatalog, model_id: str) -> None:
    catalog.set_model_status(
        model_id,
        AccessStatus.PAID_CONFIGURED,
        "Verified paid billing for offline test.",
        AccessDimensions(
            model_exists=True,
            account_has_access=True,
            free_entitlement=False,
            auth_valid=True,
            operational=True,
        ),
    )


class CatalogAndAccessStateTests(unittest.TestCase):
    def test_strictly_four_providers_and_rejects_excluded(self):
        catalog = ModelCatalog(env={})
        providers = [p.provider for p in catalog.list_providers()]
        self.assertEqual(tuple(providers), SUPPORTED_PROVIDERS)
        self.assertEqual(providers, ["openai", "anthropic", "gemini", "freellmapi"])

        for excluded in ("deepseek", "mistral", "xai"):
            with self.assertRaises(ValueError):
                catalog.get_provider_definition(excluded)
            with self.assertRaises(ValueError):
                catalog.list_models(provider=excluded)

    def test_all_eight_access_states_and_key_presence_safety(self):
        self.assertEqual(
            {s.value for s in AccessStatus},
            {
                "UNCONFIGURED",
                "FREE_AVAILABLE",
                "FREE_QUOTA_EXHAUSTED",
                "PAID_REQUIRED",
                "PAID_CONFIGURED",
                "REGION_UNAVAILABLE",
                "AUTH_FAILED",
                "UNVERIFIED",
            },
        )

        # Having keys present must NEVER auto-mark models as FREE_AVAILABLE or PAID_CONFIGURED.
        catalog = ModelCatalog(
            env={
                "OPENAI_API_KEY": "sk-dummy",
                "ANTHROPIC_API_KEY": "sk-ant-dummy",
                "GEMINI_API_KEY": "AIzaDummy",
            }
        )
        self.assertEqual(
            catalog.get_model("gpt-6.2-sol").access_status,
            AccessStatus.PAID_REQUIRED,
        )
        self.assertEqual(
            catalog.get_model("claude-sonnet-5-5").access_status,
            AccessStatus.PAID_REQUIRED,
        )
        self.assertEqual(
            catalog.get_model("gemini-3.8-flash").access_status,
            AccessStatus.UNVERIFIED,
        )
        self.assertEqual(
            catalog.get_model("gemini-4-carbon").access_status,
            AccessStatus.PAID_REQUIRED,
        )

    def test_dynamic_model_discovery_merge(self):
        catalog = ModelCatalog(env={"GEMINI_API_KEY": "AIzaDummy"})
        added = catalog.merge_discovered_models("gemini", ["gemini-4.1-flash-preview"])
        self.assertEqual(added, ["gemini-4.1-flash-preview"])
        entry = catalog.get_model("gemini-4.1-flash-preview")
        self.assertEqual(entry.metadata.provider, "gemini")
        self.assertEqual(entry.metadata.stability, "preview")
        self.assertEqual(entry.access_status, AccessStatus.UNVERIFIED)


class ErrorTaxonomyAndSpendGuardTests(unittest.TestCase):
    def test_429_subtypes_and_secret_redaction(self):
        temp = classify_provider_error(
            provider="gemini",
            model_id="gemini-3.8-flash",
            http_status=429,
            provider_code="rate_limit_exceeded",
            message="Too many requests; retry in 2s",
            headers={"Retry-After": "2"},
        )
        self.assertEqual(temp.failure_class, FailureClass.RATE_LIMIT_TEMPORARY)
        self.assertTrue(temp.retryable)

        credits = classify_provider_error(
            provider="openai",
            model_id="gpt-6.2-sol",
            http_status=429,
            provider_code="insufficient_quota",
            message="You exceeded your current quota, check billing for sk-test1234567890",
        )
        self.assertEqual(credits.failure_class, FailureClass.CREDITS_EXHAUSTED)
        self.assertFalse(credits.retryable)
        self.assertNotIn("sk-test1234567890", credits.sanitized_message)

        req_quota = classify_provider_error(
            provider="anthropic",
            model_id="claude-sonnet-5-5",
            http_status=429,
            provider_code="request_quota_exceeded",
            message="Requests exhausted for current window",
        )
        self.assertEqual(req_quota.failure_class, FailureClass.QUOTA_REQUESTS_EXHAUSTED)
        self.assertFalse(req_quota.retryable)

        tok_quota = classify_provider_error(
            provider="anthropic",
            model_id="claude-sonnet-5-5",
            http_status=429,
            message="Limit reached",
            headers={"x-ratelimit-remaining-tokens": "0"},
        )
        self.assertEqual(tok_quota.failure_class, FailureClass.QUOTA_TOKENS_EXHAUSTED)
        self.assertFalse(tok_quota.retryable)

        period_quota = classify_provider_error(
            provider="gemini",
            model_id="gemini-3.8-flash",
            http_status=429,
            message="Daily RPD quota exhausted",
        )
        self.assertEqual(period_quota.failure_class, FailureClass.QUOTA_PERIOD_EXHAUSTED)
        self.assertFalse(period_quota.retryable)

        auth = classify_provider_error(
            provider="openai",
            model_id="gpt-6.2-sol",
            http_status=401,
            message="Invalid API key",
        )
        self.assertEqual(auth.failure_class, FailureClass.AUTH_FAILED)
        self.assertFalse(auth.retryable)

        outage = classify_provider_error(
            provider="anthropic",
            model_id="claude-sonnet-5-5",
            http_status=529,
            message="Overloaded",
        )
        self.assertEqual(outage.failure_class, FailureClass.SERVICE_OUTAGE)
        self.assertTrue(outage.retryable)

        net = classify_provider_error(
            provider="gemini",
            model_id="gemini-3.8-flash",
            is_network_error=True,
            message="DNS timeout",
        )
        self.assertEqual(net.failure_class, FailureClass.NETWORK_ERROR)
        self.assertTrue(net.retryable)

        cap = classify_provider_error(
            provider="openai",
            model_id="gpt-5-nano",
            http_status=400,
            message="Vision not supported by this model",
        )
        self.assertEqual(cap.failure_class, FailureClass.CAPABILITY_UNSUPPORTED)
        self.assertFalse(cap.retryable)

        self.assertNotIn("AIzaSyDummyToken12345", redact_secrets("key=AIzaSyDummyToken12345"))

    def test_spend_guard_enforces_zero_cost_by_default(self):
        catalog = ModelCatalog(
            env={"OPENAI_API_KEY": "sk-dummy", "GEMINI_API_KEY": "AIzaDummy"}
        )
        guard = SpendGuard(SpendPolicy(allow_paid_requests=False))

        with self.assertRaises(SpendPolicyViolation):
            guard.authorize(catalog.get_model("gpt-6.2-sol"))

        with self.assertRaises(SpendPolicyViolation):
            guard.authorize(catalog.get_model("gemini-3.8-flash"))  # still UNVERIFIED

        _mark_free_available(catalog, "gemini-3.8-flash")
        self.assertEqual(
            guard.authorize(catalog.get_model("gemini-3.8-flash")),
            CostClassification.FREE,
        )

        _mark_paid_configured(catalog, "gpt-6.2-sol")
        with self.assertRaises(SpendPolicyViolation):
            guard.authorize(catalog.get_model("gpt-6.2-sol"))

        paid_guard = SpendGuard(SpendPolicy(allow_paid_requests=True))
        self.assertEqual(
            paid_guard.authorize(catalog.get_model("gpt-6.2-sol")),
            CostClassification.PAID,
        )


class FailoverOrchestrationTests(unittest.TestCase):
    def _sample_bundle(self) -> ContextBundle:
        return ContextBundle(
            conversation_id="conv-101",
            project_id="QORVEX",
            messages=[
                {"role": "user", "content": "Inspect backend architecture"},
                {"role": "assistant", "content": "FastAPI + Supabase verified."},
                {"role": "user", "content": "Plan Checkpoint 2 catalog"},
            ],
            approved_user_memory=["Target ₱0 API spending during initial dev."],
            project_memory=["Strictly three providers: OpenAI, Anthropic, Gemini."],
            obsidian_notes=[
                {"title": "QORVEX MEMORY", "content": "Obsidian is the shared knowledge layer."}
            ],
            tool_results=[{"tool": "git_status", "summary": "Working tree clean."}],
        )

    def test_claude_quota_exhaustion_fails_over_to_free_gemini_with_memory_continuity(self):
        catalog = ModelCatalog(
            env={
                "ANTHROPIC_API_KEY": "sk-ant-dummy",
                "GEMINI_API_KEY": "AIzaDummy",
                "OPENAI_API_KEY": "sk-dummy",
            }
        )
        _mark_paid_configured(catalog, "claude-sonnet-5-5")
        _mark_free_available(catalog, "gemini-3.8-flash")
        _mark_paid_configured(catalog, "gpt-6.2-sol")

        orchestrator = FailoverOrchestrator(
            catalog=catalog,
            spend_guard=SpendGuard(SpendPolicy(allow_paid_requests=True)),
            settings=FailoverSettings(
                enabled=True,
                allow_cross_provider=True,
                allow_paid_fallback=False,  # paid fallback disabled!
                preferred_providers=["gemini", "openai", "anthropic"],
            ),
            sleep_fn=lambda _: None,
        )

        observed_calls: list[tuple[str, list[dict]]] = []

        def fake_invoker(avail, messages):
            observed_calls.append((avail.metadata.model_id, messages))
            if avail.metadata.model_id == "claude-sonnet-5-5":
                raise classify_provider_error(
                    provider="anthropic",
                    model_id="claude-sonnet-5-5",
                    http_status=429,
                    provider_code="request_quota_exceeded",
                    message="Claude request quota exhausted",
                )
            return {
                "content": "Continued smoothly using Gemini 3.8 Flash.",
                "finish_reason": "completed",
                "model": avail.metadata.model_id,
            }

        outcome = orchestrator.execute(
            model_id="claude-sonnet-5-5",
            bundle=self._sample_bundle(),
            invoker=fake_invoker,
        )

        self.assertTrue(outcome.failover_occurred)
        self.assertEqual(outcome.original_provider, "anthropic")
        self.assertEqual(outcome.original_model, "claude-sonnet-5-5")
        self.assertEqual(outcome.provider, "gemini")
        self.assertEqual(outcome.model_id, "gemini-3.8-flash")
        self.assertEqual(outcome.cost_classification, CostClassification.FREE)
        self.assertIsNotNone(outcome.switch_notice)
        self.assertIn("Claude Sonnet 5.5", outcome.switch_notice or "")
        self.assertIn("Gemini 3.8 Flash", outcome.switch_notice or "")

        # Verify canonical history + approved memory + project + Obsidian note passed to Gemini
        self.assertEqual(len(observed_calls), 2)
        gemini_messages = observed_calls[1][1]
        joined = "\n".join(m["content"] for m in gemini_messages)
        self.assertIn("Target ₱0 API spending", joined)
        self.assertIn("Active Project Scope: QORVEX", joined)
        self.assertIn("QORVEX MEMORY", joined)
        self.assertIn("Inspect backend architecture", joined)

        # Verify event logged and original model status updated
        self.assertEqual(len(orchestrator.events), 1)
        ev = orchestrator.events[0]
        self.assertEqual(ev.conversation_id, "conv-101")
        self.assertEqual(ev.replacement_model, "gemini-3.8-flash")
        self.assertEqual(ev.failure_class, FailureClass.QUOTA_REQUESTS_EXHAUSTED.value)
        self.assertEqual(ev.cost_classification, CostClassification.FREE.value)
        self.assertEqual(
            catalog.get_model("claude-sonnet-5-5").access_status,
            AccessStatus.PAID_REQUIRED,
        )

    def test_paid_fallback_blocked_when_not_authorized(self):
        catalog = ModelCatalog(
            env={"ANTHROPIC_API_KEY": "sk-ant-dummy", "OPENAI_API_KEY": "sk-dummy"}
        )
        _mark_paid_configured(catalog, "claude-sonnet-5-5")
        _mark_paid_configured(catalog, "gpt-6.2-sol")  # Only paid alternative exists!

        orchestrator = FailoverOrchestrator(
            catalog=catalog,
            spend_guard=SpendGuard(SpendPolicy(allow_paid_requests=True)),
            settings=FailoverSettings(
                enabled=True,
                allow_cross_provider=True,
                allow_paid_fallback=False,
            ),
            sleep_fn=lambda _: None,
        )

        def fail_claude(avail, _messages):
            raise classify_provider_error(
                provider="anthropic",
                model_id=avail.metadata.model_id,
                http_status=429,
                provider_code="insufficient_quota",
                message="Credits exhausted",
            )

        with self.assertRaises(ProviderError):
            orchestrator.execute(
                model_id="claude-sonnet-5-5",
                bundle=self._sample_bundle(),
                invoker=fail_claude,
            )

        self.assertEqual(len(orchestrator.events), 1)
        self.assertIsNone(orchestrator.events[0].replacement_model)
        self.assertEqual(orchestrator.events[0].fallback_decision, "no_eligible_fallback")

    def test_claude_fails_over_to_openai_when_paid_fallback_explicitly_authorized(self):
        catalog = ModelCatalog(
            env={"ANTHROPIC_API_KEY": "sk-ant-dummy", "OPENAI_API_KEY": "sk-dummy"}
        )
        _mark_paid_configured(catalog, "claude-sonnet-5-5")
        _mark_paid_configured(catalog, "gpt-6.2-sol")

        orchestrator = FailoverOrchestrator(
            catalog=catalog,
            spend_guard=SpendGuard(SpendPolicy(allow_paid_requests=True)),
            settings=FailoverSettings(
                enabled=True,
                allow_cross_provider=True,
                allow_paid_fallback=True,
                preferred_providers=["openai", "gemini", "anthropic"],
                preferred_models=["gpt-6.2-sol"],
            ),
            sleep_fn=lambda _: None,
        )

        def invoker(avail, _messages):
            if avail.metadata.provider == "anthropic":
                raise classify_provider_error(
                    provider="anthropic",
                    model_id=avail.metadata.model_id,
                    http_status=429,
                    provider_code="request_quota_exceeded",
                    message="Quota exceeded",
                )
            return {"content": "OpenAI continued", "finish_reason": "completed"}

        outcome = orchestrator.execute(
            model_id="claude-sonnet-5-5",
            bundle=self._sample_bundle(),
            invoker=invoker,
        )
        self.assertEqual(outcome.provider, "openai")
        self.assertEqual(outcome.model_id, "gpt-6.2-sol")
        self.assertEqual(outcome.cost_classification, CostClassification.PAID)

    def test_transient_rate_limit_retries_with_backoff_without_switching(self):
        catalog = ModelCatalog(env={"GEMINI_API_KEY": "AIzaDummy"})
        _mark_free_available(catalog, "gemini-3.8-flash")
        sleeps: list[float] = []

        orchestrator = FailoverOrchestrator(
            catalog=catalog,
            settings=FailoverSettings(max_transient_retries=2),
            sleep_fn=sleeps.append,
        )

        attempts = 0

        def flaky_invoker(_avail, _messages):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise classify_provider_error(
                    provider="gemini",
                    model_id="gemini-3.8-flash",
                    http_status=429,
                    message="Temporary burst limit",
                    headers={"Retry-After": "1"},
                )
            return {"content": "Recovered on retry 2", "finish_reason": "completed"}

        outcome = orchestrator.execute(
            model_id="gemini-3.8-flash",
            bundle=self._sample_bundle(),
            invoker=flaky_invoker,
        )
        self.assertFalse(outcome.failover_occurred)
        self.assertEqual(attempts, 3)
        self.assertEqual(sleeps, [1.0, 1.0])

    def test_context_compaction_for_smaller_context_window(self):
        assembler = ContextAssembler()
        long_turns = [
            {"role": "user" if i % 2 == 0 else "assistant", "content": f"Turn {i}: " + ("x" * 240)}
            for i in range(20)
        ]
        bundle = ContextBundle(
            conversation_id="conv-compact",
            project_id="QORVEX",
            messages=long_turns,
            approved_user_memory=["Keep ₱0 default."],
        )
        assembled = assembler.assemble(
            bundle,
            target_context_window=1200,
            reserved_output_tokens=200,
        )
        self.assertTrue(assembled.compacted)
        self.assertGreater(assembled.dropped_turns, 0)
        self.assertLessEqual(assembled.estimated_tokens, 1050)
        joined = "\n".join(m["content"] for m in assembled.messages)
        self.assertIn("[Compressed Earlier Context", joined)
        self.assertIn("Turn 19:", joined)

    def test_streaming_failover_before_first_token_vs_after_partial_token(self):
        catalog = ModelCatalog(
            env={"ANTHROPIC_API_KEY": "sk-ant-dummy", "GEMINI_API_KEY": "AIzaDummy"}
        )
        _mark_paid_configured(catalog, "claude-sonnet-5-5")
        _mark_free_available(catalog, "gemini-3.8-flash")
        _mark_free_available(catalog, "gemini-2.5-flash-lite")

        orchestrator = FailoverOrchestrator(
            catalog=catalog,
            spend_guard=SpendGuard(SpendPolicy(allow_paid_requests=True)),
            settings=FailoverSettings(allow_paid_fallback=False),
            sleep_fn=lambda _: None,
        )

        # Case 1: Failure BEFORE any token -> clean restart on replacement
        def pre_token_fail(avail, _messages):
            if avail.metadata.model_id == "claude-sonnet-5-5":
                raise classify_provider_error(
                    provider="anthropic",
                    model_id="claude-sonnet-5-5",
                    http_status=503,
                    message="Service unavailable",
                )
            yield "Clean "
            yield "restart."

        chunks1, out1 = orchestrator.execute_stream(
            model_id="claude-sonnet-5-5",
            bundle=self._sample_bundle(),
            stream_invoker=pre_token_fail,
        )
        self.assertEqual(out1.content, "Clean restart.")
        self.assertEqual(out1.finish_reason, "completed")
        self.assertEqual(out1.failover_event.fallback_decision, "restarted_before_first_token")
        self.assertEqual(chunks1[0].kind, "switch")
        self.assertFalse(chunks1[0].partial_preserved)

        # Case 2: Failure AFTER partial output -> controlled continuation without duplicate prefix
        _mark_paid_configured(catalog, "claude-sonnet-5-5")
        captured_continuation_prompts: list[str] = []

        def post_partial_fail(avail, messages):
            if avail.metadata.model_id == "claude-sonnet-5-5":
                yield "Part 1 already sent. "
                raise classify_provider_error(
                    provider="anthropic",
                    model_id="claude-sonnet-5-5",
                    http_status=429,
                    provider_code="request_quota_exceeded",
                    message="Quota exhausted mid-stream",
                )
            captured_continuation_prompts.append("\n".join(m["content"] for m in messages))
            yield "Part 2 continued."

        chunks2, out2 = orchestrator.execute_stream(
            model_id="claude-sonnet-5-5",
            bundle=self._sample_bundle(),
            stream_invoker=post_partial_fail,
            controlled_continuation=True,
        )
        self.assertEqual(out2.content, "Part 1 already sent. Part 2 continued.")
        self.assertEqual(out2.finish_reason, "completed")
        self.assertEqual(out2.failover_event.fallback_decision, "continued_after_partial")
        self.assertIn("Part 1 already sent.", captured_continuation_prompts[0])
        switch_chunk = next(c for c in chunks2 if c.kind == "switch")
        self.assertTrue(switch_chunk.partial_preserved)

        # Case 3: Failure AFTER partial output when controlled_continuation=False -> interrupted cleanly
        def partial_stop(_avail, _messages):
            yield "Half answer "
            raise classify_provider_error(
                provider="gemini",
                model_id="gemini-2.5-flash-lite",
                http_status=503,
                message="Outage",
            )

        chunks3, out3 = orchestrator.execute_stream(
            model_id="gemini-2.5-flash-lite",
            bundle=self._sample_bundle(),
            stream_invoker=partial_stop,
            controlled_continuation=False,
        )
        self.assertEqual(out3.content, "Half answer ")
        self.assertEqual(out3.finish_reason, "interrupted")
        self.assertEqual(chunks3[-1].kind, "interrupted")
        self.assertTrue(chunks3[-1].partial_preserved)


class CatalogAndFailoverEndpointsTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(__file__).resolve().parent / "_tmp_cp2_endpoints"
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.store = StateStore(self.tmp_dir / "state.db")

        self.catalog = ModelCatalog(env={"GEMINI_API_KEY": "AIzaDummy"})
        event = FailoverEvent(
            event_id="fo-1",
            conversation_id="conv-a",
            original_provider="anthropic",
            original_model="claude-sonnet-5-5",
            replacement_provider="gemini",
            replacement_model="gemini-3.8-flash",
            failure_class="quota_requests_exhausted",
            failed_at="2026-12-13T00:00:00Z",
            retry_attempts=0,
            fallback_decision="switched",
            cost_classification="FREE",
            execution_result="completed",
            user_notice="Switched to Gemini 3.8 Flash",
        )
        self.store.record_failover_event("user-1", event.to_dict())

        self.auth_mock = MagicMock()
        self.auth_mock.verify_token.return_value = AuthenticatedUser(user_id="user-1", email="u1@example.com")

        self.patches = [
            patch.object(backend_main, "model_catalog", self.catalog),
            patch.object(backend_main, "state_store", self.store),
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

    def test_catalog_and_failover_routes(self):
        cat = self.client.get("/api/catalog")
        self.assertEqual(cat.status_code, 200)
        body = cat.json()
        self.assertEqual(
            [p["provider"] for p in body["providers"]],
            ["openai", "anthropic", "gemini", "freellmapi"],
        )
        self.assertGreater(len(body["models"]), 10)

        gem = self.client.get("/api/catalog/gemini")
        self.assertEqual(gem.status_code, 200)
        self.assertEqual(gem.json()["provider"]["provider"], "gemini")

        bad_provider = self.client.get("/api/catalog/deepseek")
        self.assertEqual(bad_provider.status_code, 404)

        get_settings = self.client.get("/api/settings/failover", headers=self.headers)
        self.assertEqual(get_settings.status_code, 200)
        self.assertFalse(get_settings.json()["allow_paid_fallback"])

        patch_settings = self.client.patch(
            "/api/settings/failover",
            json={
                "preferred_providers": ["gemini", "anthropic", "openai"],
                "min_capabilities": ["tools", "coding"],
            },
            headers=self.headers,
        )
        self.assertEqual(patch_settings.status_code, 200)
        self.assertEqual(
            patch_settings.json()["preferred_providers"],
            ["gemini", "anthropic", "openai"],
        )

        reject_fourth = self.client.patch(
            "/api/settings/failover",
            json={"preferred_providers": ["deepseek"]},
            headers=self.headers,
        )
        self.assertEqual(reject_fourth.status_code, 422)

        ev_all = self.client.get("/api/failover/events", headers=self.headers)
        self.assertEqual(ev_all.status_code, 200)
        self.assertEqual(len(ev_all.json()["events"]), 1)

        ev_none = self.client.get("/api/failover/events?conversation_id=other", headers=self.headers)
        self.assertEqual(ev_none.status_code, 200)
        self.assertEqual(ev_none.json()["events"], [])


if __name__ == "__main__":
    unittest.main()
