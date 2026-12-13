from collections.abc import Iterator
from datetime import datetime, timezone
import json
import os
from typing import Any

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

ANTHROPIC_RATE_LIMITS_URL = "https://console.anthropic.com/settings/limits"


def _sanitize_key_text(text: str, api_key: str) -> str:
    cleaned = redact_secrets(text or "")
    if api_key:
        cleaned = cleaned.replace(api_key, "[REDACTED_KEY]")
    return cleaned.strip()


class AnthropicProvider(AIProvider):
    """Official Anthropic Claude Messages API adapter."""

    name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str = "https://api.anthropic.com/v1",
        default_model: str = "claude-sonnet-5-5",
        anthropic_version: str = "2023-06-01",
        timeout_seconds: float = 60.0,
        http_client: httpx.Client | None = None,
        catalog: ModelCatalog | None = None,
    ):
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._default_model = default_model
        self._anthropic_version = anthropic_version
        self._timeout = timeout_seconds
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=timeout_seconds)
        self._catalog = catalog or ModelCatalog()

    def _resolve_key(self) -> str:
        if self._api_key is not None:
            return self._api_key.strip()
        return os.getenv("ANTHROPIC_API_KEY", "").strip()

    @property
    def capabilities(self) -> ProviderCapabilities:
        models = [m.metadata.model_id for m in self._catalog.list_models(provider="anthropic")]
        return {
            "max_context_tokens": 1_000_000,
            "supports_streaming": True,
            "supports_tools": True,
            "supports_vision": True,
            "models": models,
        }

    def check_configuration(self) -> bool:
        return bool(self._resolve_key())

    def check_access_status(self, model_id: str) -> AccessStatus:
        if not self.check_configuration():
            return AccessStatus.UNCONFIGURED
        try:
            entry = self._catalog.get_model(model_id)
            if entry.access_status != AccessStatus.UNCONFIGURED:
                return entry.access_status
        except KeyError:
            pass
        return AccessStatus.PAID_REQUIRED

    def get_model_metadata(self, model_id: str) -> ModelMetadata | None:
        try:
            return self._catalog.get_model(model_id).metadata
        except KeyError:
            return None

    def _headers(self) -> dict[str, str]:
        key = self._resolve_key()
        if not key:
            raise classify_provider_error(
                provider=self.name,
                model_id=self._default_model,
                http_status=401,
                message="ANTHROPIC_API_KEY is not configured.",
            )
        return {
            "x-api-key": key,
            "anthropic-version": self._anthropic_version,
            "Content-Type": "application/json",
        }

    def _parse_http_error(self, response: httpx.Response, model_id: str) -> ProviderError:
        provider_code: str | None = None
        message = f"Anthropic API returned HTTP {response.status_code}"
        try:
            payload = response.json()
            err = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(err, dict):
                provider_code = err.get("type")
                if err.get("message"):
                    message = str(err["message"])
        except Exception:
            if response.text:
                message = response.text[:300]
        return classify_provider_error(
            provider=self.name,
            model_id=model_id,
            http_status=response.status_code,
            provider_code=provider_code,
            message=message,
            headers=dict(response.headers),
        )

    @staticmethod
    def _format_messages(messages: list[Message]) -> tuple[str | None, list[dict[str, str]]]:
        system_parts: list[str] = []
        chat_messages: list[dict[str, str]] = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                if content.strip():
                    system_parts.append(content)
            elif role in ("user", "assistant"):
                chat_messages.append({"role": role, "content": content})
            else:
                chat_messages.append({"role": "user", "content": content})
        system_text = "\n\n".join(system_parts) if system_parts else None
        return system_text, chat_messages

    def list_models(self) -> list[str]:
        if not self.check_configuration():
            return super().list_models()
        try:
            response = self._client.get(
                f"{self._base_url}/models",
                headers=self._headers(),
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise classify_provider_error(
                provider=self.name,
                model_id=self._default_model,
                is_network_error=True,
                message=f"Anthropic model discovery network error: {exc}",
            ) from exc

        if response.status_code >= 400:
            raise self._parse_http_error(response, self._default_model)

        data = response.json()
        ids = [
            str(item["id"])
            for item in data.get("data", [])
            if isinstance(item, dict) and item.get("id")
        ]
        if ids:
            self._catalog.merge_discovered_models("anthropic", ids)
        return ids or super().list_models()

    def verify_provider(
        self,
        *,
        spending_authorized: bool = False,
        previous_last_verified_at: str | None = None,
        catalog: ModelCatalog | None = None,
        sync_catalog: bool = True,
    ) -> ProviderVerificationResult:
        """Verify Anthropic key & model catalog via metadata-only GET /v1/models (0 tokens)."""
        checked_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        spending_label = "Enabled" if spending_authorized else "Disabled"
        endpoint = f"GET {self._base_url}/models"
        key = self._resolve_key()
        target_catalog = catalog or self._catalog

        if not key:
            return ProviderVerificationResult(
                provider="anthropic",
                provider_display_name="Anthropic Claude",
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
                free_tier_eligibility="Not offered (paid API)",
                quota_status="Not configured",
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Required (paid API)",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=ANTHROPIC_RATE_LIMITS_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message="ANTHROPIC_API_KEY is not configured on the server.",
            )

        try:
            response = self._client.get(
                f"{self._base_url}/models",
                headers={
                    "x-api-key": key,
                    "anthropic-version": self._anthropic_version,
                    "Content-Type": "application/json",
                },
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            return ProviderVerificationResult(
                provider="anthropic",
                provider_display_name="Anthropic Claude",
                endpoint=endpoint,
                state=ProviderVerificationState.PROVIDER_UNAVAILABLE,
                http_status=None,
                api_key_configured=True,
                api_key_recognized=None,
                api_connection="Network failure",
                model_catalog_retrieved=False,
                total_models_returned=0,
                available_generation_models=[],
                non_generation_model_count=0,
                free_tier_eligibility="Not offered (paid API)",
                quota_status="Unavailable (network failure)",
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Required (paid API)",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=ANTHROPIC_RATE_LIMITS_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message=_sanitize_key_text(f"Anthropic network error: {exc}", key),
            )

        if response.status_code >= 400:
            raw_msg = f"Anthropic models endpoint returned HTTP {response.status_code}."
            try:
                err = response.json().get("error")
                if isinstance(err, dict) and err.get("message"):
                    raw_msg = str(err["message"])
            except Exception:
                if response.text:
                    raw_msg = response.text[:300]
            clean_msg = _sanitize_key_text(raw_msg, key)
            if response.status_code in (401, 403):
                state = ProviderVerificationState.AUTH_FAILED
                recognized: bool | None = False
                connection = f"Authentication failed (HTTP {response.status_code})"
                quota = "Unavailable (authentication failed)"
            elif response.status_code == 429:
                state = ProviderVerificationState.PAID_REQUIRED
                recognized = True
                connection = "Rate limited / quota error (HTTP 429)"
                quota = "Quota or credits limit reached (HTTP 429)"
            else:
                state = ProviderVerificationState.PROVIDER_UNAVAILABLE
                recognized = None
                connection = f"Provider error (HTTP {response.status_code})"
                quota = f"Unavailable (HTTP {response.status_code})"

            return ProviderVerificationResult(
                provider="anthropic",
                provider_display_name="Anthropic Claude",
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
                free_tier_eligibility="Not offered (paid API)",
                quota_status=quota,
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Required (paid API)",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=ANTHROPIC_RATE_LIMITS_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message=clean_msg,
            )

        try:
            payload = response.json()
        except Exception:
            payload = None

        raw_items = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(payload, dict) or not isinstance(raw_items, list):
            return ProviderVerificationResult(
                provider="anthropic",
                provider_display_name="Anthropic Claude",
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
                free_tier_eligibility="Not offered (paid API)",
                quota_status="Unavailable (malformed catalog response)",
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Required (paid API)",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=ANTHROPIC_RATE_LIMITS_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message="Anthropic /v1/models returned an unexpected response format.",
            )

        chat_models: list[DiscoveredModelInfo] = []
        for item in raw_items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            mid = str(item["id"]).strip()
            if not mid:
                continue
            chat_models.append(
                DiscoveredModelInfo(
                    model_id=mid,
                    raw_name=mid,
                    display_name=str(item.get("display_name") or mid),
                    description="",
                    supported_generation_methods=["messages"],
                    supports_generate_content=True,
                )
            )

        if len(chat_models) == 0:
            state = ProviderVerificationState.API_REACHABLE
            summary = "Anthropic API reached and key recognized, but /v1/models returned 0 models."
        else:
            state = ProviderVerificationState.PAID_REQUIRED
            summary = (
                f"API key recognized and {len(chat_models)} Claude model(s) synced. "
                "Paid spending authorization is required before sending messages."
            )

        if sync_catalog:
            target_catalog.sync_verified_models(
                "anthropic",
                chat_models,
                verified_at=checked_at,
                mark_paid_configured=True,
            )

        return ProviderVerificationResult(
            provider="anthropic",
            provider_display_name="Anthropic Claude",
            endpoint=endpoint,
            state=state,
            http_status=response.status_code,
            api_key_configured=True,
            api_key_recognized=True,
            api_connection="Successful",
            model_catalog_retrieved=True,
            total_models_returned=len(chat_models),
            available_generation_models=chat_models,
            non_generation_model_count=0,
            free_tier_eligibility="Not offered (paid API)",
            quota_status="Credits checked only on generation (not tested)",
            generation_tested=False,
            generation_status="Not tested",
            paid_billing_status="Required (paid API)",
            spending_authorization=spending_label,
            rate_limits_dashboard_url=ANTHROPIC_RATE_LIMITS_URL,
            last_verified_at=checked_at,
            checked_at=checked_at,
            message=summary,
        )

    def normalize_usage(self, raw_usage: Any) -> dict[str, int]:
        if not isinstance(raw_usage, dict):
            return {}
        inp = raw_usage.get("input_tokens")
        out = raw_usage.get("output_tokens")
        result: dict[str, int] = {}
        if isinstance(inp, int):
            result["input_tokens"] = inp
        if isinstance(out, int):
            result["output_tokens"] = out
        if isinstance(inp, int) and isinstance(out, int):
            result["total_tokens"] = inp + out
        return result

    def generate(
        self,
        messages: list[Message],
        options: ProviderOptions | None = None,
    ) -> ProviderResponse:
        opts = options or {}
        model_id = str(opts.get("model") or self._default_model)
        system_text, chat_messages = self._format_messages(messages)
        payload: dict[str, Any] = {
            "model": model_id,
            "max_tokens": int(opts.get("max_tokens") or 2048),
            "messages": chat_messages,
        }
        if system_text:
            payload["system"] = system_text
        if "temperature" in opts:
            payload["temperature"] = opts["temperature"]

        try:
            response = self._client.post(
                f"{self._base_url}/messages",
                headers=self._headers(),
                json=payload,
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise classify_provider_error(
                provider=self.name,
                model_id=model_id,
                is_network_error=True,
                message=f"Anthropic request network error: {exc}",
            ) from exc

        if response.status_code >= 400:
            raise self._parse_http_error(response, model_id)

        body = response.json()
        blocks = body.get("content") or []
        text_parts = [
            str(b.get("text", ""))
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text"
        ]
        return {
            "content": "".join(text_parts).strip(),
            "finish_reason": "completed",
            "usage": self.normalize_usage(body.get("usage")),
            "model": str(body.get("model") or model_id),
        }

    def stream(
        self,
        messages: list[Message],
        options: ProviderOptions | None = None,
    ) -> Iterator[str]:
        opts = options or {}
        model_id = str(opts.get("model") or self._default_model)
        system_text, chat_messages = self._format_messages(messages)
        payload: dict[str, Any] = {
            "model": model_id,
            "max_tokens": int(opts.get("max_tokens") or 2048),
            "messages": chat_messages,
            "stream": True,
        }
        if system_text:
            payload["system"] = system_text
        if "temperature" in opts:
            payload["temperature"] = opts["temperature"]

        try:
            with self._client.stream(
                "POST",
                f"{self._base_url}/messages",
                headers=self._headers(),
                json=payload,
                timeout=self._timeout,
            ) as response:
                if response.status_code >= 400:
                    response.read()
                    raise self._parse_http_error(response, model_id)

                for line in response.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw_data = line[5:].strip()
                    try:
                        event = json.loads(raw_data)
                    except json.JSONDecodeError:
                        continue
                    if event.get("type") == "content_block_delta":
                        delta = event.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield str(delta["text"])
        except httpx.HTTPError as exc:
            raise classify_provider_error(
                provider=self.name,
                model_id=model_id,
                is_network_error=True,
                message=f"Anthropic streaming network error: {exc}",
            ) from exc

    def close(self):
        if self._owns_client:
            self._client.close()
