from collections.abc import Iterator
from datetime import datetime, timezone
import json
import os
from typing import Any
from urllib.parse import unquote

import httpx

from qorvex_core.app.catalog.models import (
    AccessStatus,
    DiscoveredModelInfo,
    ModelMetadata,
    ProviderVerificationResult,
    ProviderVerificationState,
)
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.orchestration.errors import ProviderError, classify_provider_error, redact_secrets

from .base import AIProvider
from .types import Message, ProviderCapabilities, ProviderOptions, ProviderResponse

DEFAULT_FREELLMAPI_BASE_URL = "http://localhost:3001/v1"
FREELLMAPI_DASHBOARD_URL = "http://localhost:3001"
_ROUTER_MODEL_IDS = {"auto", "auto:fast", "auto:smart", "auto:reliable", "auto:balanced", "auto:cheap"}


def _sanitize_key_text(text: str, api_key: str) -> str:
    cleaned = redact_secrets(text or "")
    if api_key:
        cleaned = cleaned.replace(api_key, "[REDACTED_KEY]")
    return cleaned.strip()


def _catalog_model_id(wire_id: str) -> str:
    cleaned = wire_id.strip()
    if cleaned.startswith("freellmapi:"):
        return cleaned
    return f"freellmapi:{cleaned}"


def _wire_model_id(model_id: str) -> str:
    cleaned = (model_id or "auto").strip()
    if cleaned.startswith("freellmapi:"):
        return cleaned[len("freellmapi:") :] or "auto"
    return cleaned or "auto"


def _decode_routed_via(headers: httpx.Headers | dict[str, str]) -> str | None:
    raw = headers.get("x-routed-via") or headers.get("X-Routed-Via")
    if not raw or not str(raw).strip():
        return None
    return unquote(str(raw).strip())


class FreeLLMAPIProvider(AIProvider):
    """OpenAI-compatible adapter for the local FreeLLMAPI router gateway."""

    name = "freellmapi"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        default_model: str = "freellmapi:auto",
        timeout_seconds: float = 60.0,
        http_client: httpx.Client | None = None,
        catalog: ModelCatalog | None = None,
    ):
        self._api_key = api_key
        self._base_url = base_url
        self._default_model = default_model
        self._timeout = timeout_seconds
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=timeout_seconds)
        self._catalog = catalog or ModelCatalog()

    def _resolve_base_url(self) -> str:
        raw = (
            self._base_url
            if self._base_url is not None
            else os.getenv("FREELLMAPI_BASE_URL", DEFAULT_FREELLMAPI_BASE_URL)
        )
        return (raw.strip() or DEFAULT_FREELLMAPI_BASE_URL).rstrip("/")

    def _resolve_key(self) -> str:
        if self._api_key is not None:
            return self._api_key.strip()
        return os.getenv("FREELLMAPI_API_KEY", "").strip()

    def _is_enabled(self) -> bool:
        raw = os.getenv("FREELLMAPI_ENABLED", "true").strip().lower()
        return raw not in ("0", "false", "no", "off")

    @property
    def capabilities(self) -> ProviderCapabilities:
        models = [m.metadata.model_id for m in self._catalog.list_models(provider="freellmapi")]
        return {
            "max_context_tokens": 128_000,
            "supports_streaming": True,
            "supports_tools": True,
            "supports_vision": False,
            "models": models,
        }

    def check_configuration(self) -> bool:
        return self._is_enabled() and bool(self._resolve_key())

    def check_access_status(self, model_id: str) -> AccessStatus:
        if not self.check_configuration():
            return AccessStatus.UNCONFIGURED
        try:
            return self._catalog.get_model(_catalog_model_id(model_id)).access_status
        except KeyError:
            return AccessStatus.UNVERIFIED

    def get_model_metadata(self, model_id: str) -> ModelMetadata | None:
        try:
            return self._catalog.get_model(_catalog_model_id(model_id)).metadata
        except KeyError:
            return None

    def _headers(self) -> dict[str, str]:
        if not self._is_enabled():
            raise ProviderError(
                provider=self.name,
                model_id=self._default_model,
                failure_class=classify_provider_error(
                    provider=self.name,
                    model_id=self._default_model,
                    http_status=401,
                    message="FreeLLMAPI integration is disabled in Settings.",
                ).failure_class,
                message="FreeLLMAPI integration is disabled in Settings.",
                http_status=401,
            )
        key = self._resolve_key()
        if not key:
            raise ProviderError(
                provider=self.name,
                model_id=self._default_model,
                failure_class=classify_provider_error(
                    provider=self.name,
                    model_id=self._default_model,
                    http_status=401,
                    message="FREELLMAPI_API_KEY is not configured.",
                ).failure_class,
                message="FREELLMAPI_API_KEY is not configured.",
                http_status=401,
            )
        return {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }

    def _parse_http_error(self, response: httpx.Response, model_id: str) -> ProviderError:
        provider_code: str | None = None
        message = f"FreeLLMAPI gateway returned HTTP {response.status_code}"
        try:
            payload = response.json()
            err = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(err, dict):
                provider_code = err.get("code") or err.get("type")
                if err.get("message"):
                    message = str(err["message"])
            elif isinstance(payload, dict) and payload.get("message"):
                message = str(payload["message"])
        except Exception:
            if response.text:
                message = response.text[:300]
        return classify_provider_error(
            provider=self.name,
            model_id=model_id,
            http_status=response.status_code,
            provider_code=provider_code,
            message=_sanitize_key_text(message, self._resolve_key()),
            headers=dict(response.headers),
        )

    def _parse_catalog_payload(self, payload: Any) -> tuple[list[DiscoveredModelInfo], dict[str, int]]:
        raw_items = payload.get("data", []) if isinstance(payload, dict) else []
        parsed: list[DiscoveredModelInfo] = []
        counts = {"ready": 0, "needsKey": 0, "exhausted": 0}

        for item in raw_items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            wire_id = str(item["id"]).strip()
            if not wire_id:
                continue
            exec_status = str(item.get("execution_status") or "").strip()
            if exec_status in counts:
                counts[exec_status] += 1
            elif wire_id.lower() in _ROUTER_MODEL_IDS:
                exec_status = "ready"

            owned_by = str(item.get("owned_by") or "FreeLLMAPI").strip()
            ctx_raw = item.get("context_window") or item.get("context_length")
            ctx_limit = int(ctx_raw) if isinstance(ctx_raw, int) and ctx_raw > 0 else None
            supports_chat = wire_id.lower() != "fusion"
            parsed.append(
                DiscoveredModelInfo(
                    model_id=_catalog_model_id(wire_id),
                    raw_name=wire_id,
                    display_name=f"{wire_id} ({owned_by})" if wire_id.lower() not in _ROUTER_MODEL_IDS else f"FreeLLMAPI {wire_id}",
                    description=f"Gateway · {owned_by}",
                    supported_generation_methods=[
                        f"execution_status:{exec_status or 'unknown'}",
                        "chat.completions",
                    ],
                    supports_generate_content=supports_chat,
                    input_token_limit=ctx_limit,
                    version=exec_status or "unknown",
                )
            )
        return parsed, counts

    def list_models(self) -> list[str]:
        if not self.check_configuration():
            return super().list_models()
        base_url = self._resolve_base_url()
        try:
            response = self._client.get(
                f"{base_url}/models",
                headers=self._headers(),
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise classify_provider_error(
                provider=self.name,
                model_id=self._default_model,
                is_network_error=True,
                message=f"FreeLLMAPI model discovery network error: {exc}",
            ) from exc

        if response.status_code >= 400:
            raise self._parse_http_error(response, self._default_model)

        parsed, _ = self._parse_catalog_payload(response.json())
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        if parsed:
            self._catalog.sync_verified_models("freellmapi", parsed, verified_at=now)
        return [m.model_id for m in parsed] or super().list_models()

    def verify_provider(
        self,
        *,
        spending_authorized: bool = False,
        previous_last_verified_at: str | None = None,
        catalog: ModelCatalog | None = None,
        sync_catalog: bool = True,
        ready_only: bool = False,
    ) -> ProviderVerificationResult:
        """Verify local FreeLLMAPI gateway & discover models via GET /v1/models (0 tokens)."""
        checked_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        spending_label = "Enabled" if spending_authorized else "Disabled"
        base_url = self._resolve_base_url()
        endpoint = f"GET {base_url}/models"
        key = self._resolve_key()
        target_catalog = catalog or self._catalog

        if not self._is_enabled():
            return ProviderVerificationResult(
                provider="freellmapi",
                provider_display_name="FreeLLMAPI",
                endpoint=endpoint,
                state=ProviderVerificationState.UNCONFIGURED,
                http_status=None,
                api_key_configured=bool(key),
                api_key_recognized=None,
                api_connection="Disabled in Settings",
                model_catalog_retrieved=False,
                total_models_returned=0,
                available_generation_models=[],
                non_generation_model_count=0,
                free_tier_eligibility="Disabled",
                quota_status="Disabled",
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Gateway managed in FreeLLMAPI dashboard",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=FREELLMAPI_DASHBOARD_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message="FreeLLMAPI integration is disabled in Settings.",
            )

        if not key:
            return ProviderVerificationResult(
                provider="freellmapi",
                provider_display_name="FreeLLMAPI",
                endpoint=endpoint,
                state=ProviderVerificationState.UNCONFIGURED,
                http_status=None,
                api_key_configured=False,
                api_key_recognized=False,
                api_connection="Not configured",
                model_catalog_retrieved=False,
                total_models_returned=0,
                available_generation_models=[],
                non_generation_model_count=0,
                free_tier_eligibility="Unconfigured (enter unified key from FreeLLMAPI)",
                quota_status="Not configured",
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Upstream keys managed inside FreeLLMAPI",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=FREELLMAPI_DASHBOARD_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message="FREELLMAPI_API_KEY is not configured.",
            )

        query = "?execution_status=ready" if ready_only else ""
        try:
            response = self._client.get(
                f"{base_url}/models{query}",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            return ProviderVerificationResult(
                provider="freellmapi",
                provider_display_name="FreeLLMAPI",
                endpoint=endpoint,
                state=ProviderVerificationState.PROVIDER_UNAVAILABLE,
                http_status=None,
                api_key_configured=True,
                api_key_recognized=None,
                api_connection="Unreachable (start FreeLLMAPI gateway)",
                model_catalog_retrieved=False,
                total_models_returned=0,
                available_generation_models=[],
                non_generation_model_count=0,
                free_tier_eligibility="Not verified (gateway unreachable)",
                quota_status="Unavailable (connection failed)",
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Upstream keys managed inside FreeLLMAPI",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=FREELLMAPI_DASHBOARD_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message=_sanitize_key_text(
                    f"Could not reach FreeLLMAPI at {base_url}: {exc}", key
                ),
            )

        if response.status_code >= 400:
            clean_msg = _sanitize_key_text(
                f"FreeLLMAPI gateway returned HTTP {response.status_code}.", key
            )
            if response.status_code in (401, 403):
                state = ProviderVerificationState.AUTH_FAILED
                recognized: bool | None = False
                connection = f"Authentication failed (HTTP {response.status_code})"
                quota = "Unavailable (invalid unified API key)"
            elif response.status_code == 429:
                state = ProviderVerificationState.FREE_QUOTA_EXHAUSTED
                recognized = True
                connection = "Rate limited (HTTP 429)"
                quota = "Gateway quota exhausted (HTTP 429)"
            else:
                state = ProviderVerificationState.PROVIDER_UNAVAILABLE
                recognized = None
                connection = f"Gateway error (HTTP {response.status_code})"
                quota = f"Unavailable (HTTP {response.status_code})"

            return ProviderVerificationResult(
                provider="freellmapi",
                provider_display_name="FreeLLMAPI",
                endpoint=endpoint,
                state=state,
                http_status=response.status_code,
                api_key_configured=True,
                api_key_recognized=recognized,
                api_connection=connection,
                model_catalog_retrieved=False,
                total_models_returned=0,
                available_generation_models=[],
                non_generation_model_count=0,
                free_tier_eligibility="Not verified",
                quota_status=quota,
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Upstream keys managed inside FreeLLMAPI",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=FREELLMAPI_DASHBOARD_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message=clean_msg,
            )

        try:
            payload = response.json()
        except Exception:
            payload = None

        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            return ProviderVerificationResult(
                provider="freellmapi",
                provider_display_name="FreeLLMAPI",
                endpoint=endpoint,
                state=ProviderVerificationState.PROVIDER_UNAVAILABLE,
                http_status=response.status_code,
                api_key_configured=True,
                api_key_recognized=True,
                api_connection="Invalid response payload",
                model_catalog_retrieved=False,
                total_models_returned=0,
                available_generation_models=[],
                non_generation_model_count=0,
                free_tier_eligibility="Not verified",
                quota_status="Unavailable (malformed response)",
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Upstream keys managed inside FreeLLMAPI",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=FREELLMAPI_DASHBOARD_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message="FreeLLMAPI /v1/models returned an unexpected response format.",
            )

        parsed, counts = self._parse_catalog_payload(payload)
        ready_models = [
            m
            for m in parsed
            if m.supports_generate_content and m.version not in ("needsKey", "exhausted")
        ]
        non_ready_count = len(parsed) - len(ready_models)

        if len(parsed) == 0:
            state = ProviderVerificationState.API_REACHABLE
            msg = "Connected to FreeLLMAPI, but 0 models were returned."
        elif counts["ready"] == 0 and counts["needsKey"] > 0:
            state = ProviderVerificationState.MODEL_LISTED
            msg = (
                f"Connected to FreeLLMAPI ({len(parsed)} catalog entries), "
                "but 0 upstream provider keys are marked ready yet."
            )
        else:
            state = ProviderVerificationState.FREE_TIER_UNVERIFIED
            msg = (
                f"Connected to FreeLLMAPI: {counts['ready']} ready, "
                f"{counts['exhausted']} exhausted, {counts['needsKey']} awaiting upstream keys. "
                "Upstream routing is verified via X-Routed-Via on generation."
            )

        if sync_catalog and parsed:
            target_catalog.sync_verified_models(
                "freellmapi",
                parsed,
                verified_at=checked_at,
            )

        return ProviderVerificationResult(
            provider="freellmapi",
            provider_display_name="FreeLLMAPI",
            endpoint=endpoint,
            state=state,
            http_status=response.status_code,
            api_key_configured=True,
            api_key_recognized=True,
            api_connection="Successful",
            model_catalog_retrieved=True,
            total_models_returned=len(parsed),
            available_generation_models=ready_models[:60],
            non_generation_model_count=non_ready_count,
            free_tier_eligibility=(
                f"Upstream-dependent ({counts['ready']} ready route(s) reported)"
            ),
            quota_status=(
                f"Ready: {counts['ready']} · Exhausted: {counts['exhausted']} · Needs key: {counts['needsKey']}"
            ),
            generation_tested=False,
            generation_status="Not tested",
            paid_billing_status="Upstream tiers managed inside FreeLLMAPI dashboard",
            spending_authorization=spending_label,
            rate_limits_dashboard_url=FREELLMAPI_DASHBOARD_URL,
            last_verified_at=checked_at,
            checked_at=checked_at,
            message=msg,
        )

    def normalize_usage(self, raw_usage: Any) -> dict[str, int]:
        if not isinstance(raw_usage, dict):
            return {}
        input_tokens = raw_usage.get("input_tokens")
        if input_tokens is None:
            input_tokens = raw_usage.get("prompt_tokens")
        output_tokens = raw_usage.get("output_tokens")
        if output_tokens is None:
            output_tokens = raw_usage.get("completion_tokens")
        total_tokens = raw_usage.get("total_tokens")
        result: dict[str, int] = {}
        if isinstance(input_tokens, int):
            result["input_tokens"] = input_tokens
        if isinstance(output_tokens, int):
            result["output_tokens"] = output_tokens
        if isinstance(total_tokens, int):
            result["total_tokens"] = total_tokens
        elif "input_tokens" in result and "output_tokens" in result:
            result["total_tokens"] = result["input_tokens"] + result["output_tokens"]
        return result

    def generate(
        self,
        messages: list[Message],
        options: ProviderOptions | None = None,
    ) -> ProviderResponse:
        opts = options or {}
        catalog_model = str(opts.get("model") or self._default_model)
        wire_model = _wire_model_id(catalog_model)
        base_url = self._resolve_base_url()
        payload: dict[str, Any] = {
            "model": wire_model,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
        }
        if "temperature" in opts:
            payload["temperature"] = opts["temperature"]
        if "max_tokens" in opts:
            payload["max_tokens"] = opts["max_tokens"]

        try:
            response = self._client.post(
                f"{base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise classify_provider_error(
                provider=self.name,
                model_id=catalog_model,
                is_network_error=True,
                message=f"FreeLLMAPI request network error: {exc}",
            ) from exc

        if response.status_code >= 400:
            raise self._parse_http_error(response, catalog_model)

        routed_via = _decode_routed_via(response.headers)
        body = response.json()
        choices = body.get("choices") or []
        content = ""
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            content = str(msg.get("content") or "")

        out_meta = opts.get("meta_out")
        if isinstance(out_meta, dict) and routed_via:
            out_meta["routed_via"] = routed_via

        resolved_model = routed_via or str(body.get("model") or wire_model)
        result: ProviderResponse = {
            "content": content.strip(),
            "finish_reason": "completed",
            "usage": self.normalize_usage(body.get("usage")),
            "model": resolved_model,
        }
        if routed_via:
            result["routed_via"] = routed_via
        return result

    def stream(
        self,
        messages: list[Message],
        options: ProviderOptions | None = None,
    ) -> Iterator[str]:
        opts = options or {}
        catalog_model = str(opts.get("model") or self._default_model)
        wire_model = _wire_model_id(catalog_model)
        base_url = self._resolve_base_url()
        payload: dict[str, Any] = {
            "model": wire_model,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
            "stream": True,
        }
        if "temperature" in opts:
            payload["temperature"] = opts["temperature"]
        if "max_tokens" in opts:
            payload["max_tokens"] = opts["max_tokens"]

        try:
            with self._client.stream(
                "POST",
                f"{base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
                timeout=self._timeout,
            ) as response:
                if response.status_code >= 400:
                    response.read()
                    raise self._parse_http_error(response, catalog_model)

                routed_via = _decode_routed_via(response.headers)
                out_meta = opts.get("meta_out")
                if isinstance(out_meta, dict) and routed_via:
                    out_meta["routed_via"] = routed_via

                for line in response.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw_data = line[5:].strip()
                    if raw_data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw_data)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        # FreeLLMAPI sends a final usage-only chunk with choices: []
                        continue
                    if isinstance(choices[0], dict):
                        delta = choices[0].get("delta") or {}
                        text = delta.get("content")
                        if text:
                            yield str(text)
        except httpx.HTTPError as exc:
            raise classify_provider_error(
                provider=self.name,
                model_id=catalog_model,
                is_network_error=True,
                message=f"FreeLLMAPI streaming network error: {exc}",
            ) from exc

    def close(self):
        if self._owns_client:
            self._client.close()
