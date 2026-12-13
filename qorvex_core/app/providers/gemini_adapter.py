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

GEMINI_RATE_LIMITS_URL = "https://aistudio.google.com/rate-limit"


def _sanitize_verification_message(text: str, api_key: str) -> str:
    """Scrub standard key patterns plus the exact active key value if present."""
    cleaned = redact_secrets(text or "")
    if api_key:
        cleaned = cleaned.replace(api_key, "[REDACTED_KEY]")
    return cleaned.strip()


class GeminiProvider(AIProvider):
    """Official Google Gemini Developer API adapter."""

    name = "gemini"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        default_model: str = "gemini-3.8-flash",
        timeout_seconds: float = 60.0,
        http_client: httpx.Client | None = None,
        catalog: ModelCatalog | None = None,
    ):
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._default_model = default_model
        self._timeout = timeout_seconds
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=timeout_seconds)
        self._catalog = catalog or ModelCatalog()

    def _resolve_key(self) -> str:
        if self._api_key is not None:
            return self._api_key.strip()
        return os.getenv("GEMINI_API_KEY", "").strip()

    @property
    def capabilities(self) -> ProviderCapabilities:
        models = [m.metadata.model_id for m in self._catalog.list_models(provider="gemini")]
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
            return (
                AccessStatus.UNVERIFIED
                if entry.metadata.free_tier_eligible
                else AccessStatus.PAID_REQUIRED
            )
        except KeyError:
            return AccessStatus.UNVERIFIED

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
                message="GEMINI_API_KEY is not configured.",
            )
        return {
            "x-goog-api-key": key,
            "Content-Type": "application/json",
        }

    def _parse_http_error(self, response: httpx.Response, model_id: str) -> ProviderError:
        provider_code: str | None = None
        message = f"Gemini API returned HTTP {response.status_code}"
        try:
            payload = response.json()
            err = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(err, dict):
                provider_code = err.get("status") or str(err.get("code") or "")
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
    def _format_contents(
        messages: list[Message],
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        system_parts: list[dict[str, str]] = []
        contents: list[dict[str, Any]] = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                if content.strip():
                    system_parts.append({"text": content})
            elif role == "assistant":
                contents.append({"role": "model", "parts": [{"text": content}]})
            else:
                contents.append({"role": "user", "parts": [{"text": content}]})
        system_instruction = {"parts": system_parts} if system_parts else None
        return system_instruction, contents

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
                message=f"Gemini model discovery network error: {exc}",
            ) from exc

        if response.status_code >= 400:
            raise self._parse_http_error(response, self._default_model)

        data = response.json()
        ids: list[str] = []
        for item in data.get("models", []):
            if isinstance(item, dict) and item.get("name"):
                raw_name = str(item["name"])
                ids.append(raw_name.removeprefix("models/"))
        if ids:
            self._catalog.merge_discovered_models("gemini", ids)
        return ids or super().list_models()

    def verify_provider(
        self,
        *,
        spending_authorized: bool = False,
        previous_last_verified_at: str | None = None,
        catalog: ModelCatalog | None = None,
        sync_catalog: bool = True,
    ) -> ProviderVerificationResult:
        """Verify Gemini key & catalog via metadata-only GET /v1beta/models (0 tokens)."""
        checked_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        spending_label = "Enabled" if spending_authorized else "Disabled"
        endpoint = f"GET {self._base_url}/models"
        key = self._resolve_key()
        target_catalog = catalog or self._catalog

        if not key:
            return ProviderVerificationResult(
                provider="gemini",
                provider_display_name="Google Gemini",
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
                free_tier_eligibility="Not verified",
                quota_status="Not configured",
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Not verified",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=GEMINI_RATE_LIMITS_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message="GEMINI_API_KEY is not configured on the server.",
            )

        try:
            response = self._client.get(
                f"{self._base_url}/models",
                headers={
                    "x-goog-api-key": key,
                    "Content-Type": "application/json",
                },
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            err_msg = _sanitize_verification_message(
                f"Network error contacting Gemini models endpoint: {exc}",
                key,
            )
            return ProviderVerificationResult(
                provider="gemini",
                provider_display_name="Google Gemini",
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
                free_tier_eligibility="Not verified",
                quota_status="Unavailable (network failure)",
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Not verified",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=GEMINI_RATE_LIMITS_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message=err_msg,
            )

        if response.status_code >= 400:
            raw_code = ""
            raw_msg = f"Gemini models endpoint returned HTTP {response.status_code}."
            try:
                err_payload = response.json()
                err_obj = err_payload.get("error") if isinstance(err_payload, dict) else None
                if isinstance(err_obj, dict):
                    raw_code = str(err_obj.get("status") or err_obj.get("code") or "")
                    if err_obj.get("message"):
                        raw_msg = str(err_obj["message"])
            except Exception:
                if response.text:
                    raw_msg = response.text[:300]

            clean_msg = _sanitize_verification_message(raw_msg, key)
            combined_lower = f"{raw_code} {clean_msg}".lower()
            status_code = response.status_code

            if status_code == 401 or (
                status_code == 400
                and any(
                    tok in combined_lower
                    for tok in ("api_key_invalid", "api key not valid", "unauthenticated")
                )
            ):
                state = ProviderVerificationState.AUTH_FAILED
                recognized: bool | None = False
                connection = "Authentication failed"
                free_elig = "Not verified"
                quota = "Unavailable (authentication failed)"
                billing = "Not verified"
            elif status_code == 403:
                if any(
                    tok in combined_lower
                    for tok in ("region", "country", "location", "unsupported location")
                ):
                    state = ProviderVerificationState.REGION_UNAVAILABLE
                    recognized = True
                    connection = "Region unavailable (HTTP 403)"
                    free_elig = "Not verified"
                    quota = "Unavailable in region"
                    billing = "Not verified"
                elif any(tok in combined_lower for tok in ("billing", "payment", "paid tier")):
                    state = ProviderVerificationState.PAID_REQUIRED
                    recognized = True
                    connection = "Billing required (HTTP 403)"
                    free_elig = "Not verified"
                    quota = "Billing required (HTTP 403)"
                    billing = "Required"
                else:
                    state = ProviderVerificationState.AUTH_FAILED
                    recognized = False
                    connection = "Forbidden (HTTP 403)"
                    free_elig = "Not verified"
                    quota = "Unavailable (permission denied)"
                    billing = "Not verified"
            elif status_code == 429:
                state = ProviderVerificationState.FREE_QUOTA_EXHAUSTED
                recognized = True
                connection = "Rate limited (HTTP 429)"
                free_elig = "Not verified (HTTP 429)"
                quota = "Quota or rate limit exceeded (HTTP 429)"
                billing = "Not verified"
            else:
                state = ProviderVerificationState.PROVIDER_UNAVAILABLE
                recognized = None
                connection = f"Provider error (HTTP {status_code})"
                free_elig = "Not verified"
                quota = f"Unavailable (HTTP {status_code})"
                billing = "Not verified"

            return ProviderVerificationResult(
                provider="gemini",
                provider_display_name="Google Gemini",
                endpoint=endpoint,
                state=state,
                http_status=status_code,
                api_key_configured=True,
                api_key_recognized=recognized,
                api_connection=connection,
                model_catalog_retrieved=False,
                total_models_returned=0,
                available_generation_models=[],
                non_generation_model_count=0,
                free_tier_eligibility=free_elig,
                quota_status=quota,
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status=billing,
                spending_authorization=spending_label,
                rate_limits_dashboard_url=GEMINI_RATE_LIMITS_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message=clean_msg,
            )

        try:
            payload = response.json()
        except Exception:
            payload = None

        if not isinstance(payload, dict) or not isinstance(payload.get("models", []), list):
            return ProviderVerificationResult(
                provider="gemini",
                provider_display_name="Google Gemini",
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
                quota_status="Unavailable (malformed catalog response)",
                generation_tested=False,
                generation_status="Not tested",
                paid_billing_status="Not verified",
                spending_authorization=spending_label,
                rate_limits_dashboard_url=GEMINI_RATE_LIMITS_URL,
                last_verified_at=previous_last_verified_at,
                checked_at=checked_at,
                message="Gemini /v1beta/models returned an unexpected response format.",
            )

        parsed_models: list[DiscoveredModelInfo] = []
        for item in payload.get("models", []):
            if not isinstance(item, dict):
                continue
            raw_name = str(item.get("name") or "").strip()
            model_id = raw_name.removeprefix("models/")
            if not model_id:
                continue
            raw_methods = item.get("supportedGenerationMethods") or []
            methods = [str(m) for m in raw_methods if isinstance(m, str)]
            in_limit = item.get("inputTokenLimit")
            out_limit = item.get("outputTokenLimit")
            parsed_models.append(
                DiscoveredModelInfo(
                    model_id=model_id,
                    raw_name=raw_name,
                    display_name=str(item.get("displayName") or model_id),
                    description=str(item.get("description") or ""),
                    supported_generation_methods=methods,
                    supports_generate_content="generateContent" in methods,
                    input_token_limit=in_limit if isinstance(in_limit, int) else None,
                    output_token_limit=out_limit if isinstance(out_limit, int) else None,
                    version=str(item["version"]) if item.get("version") is not None else None,
                )
            )

        generation_models = [m for m in parsed_models if m.supports_generate_content]
        non_generation_count = len(parsed_models) - len(generation_models)

        if len(parsed_models) == 0:
            state = ProviderVerificationState.API_REACHABLE
            summary = (
                "Gemini API reached and key recognized, but /v1beta/models returned 0 models. "
                "Free-tier eligibility and generation remain untested."
            )
        elif len(generation_models) == 0:
            state = ProviderVerificationState.MODEL_LISTED
            summary = (
                f"Retrieved {len(parsed_models)} model(s), but none support generateContent. "
                "Free-tier eligibility and generation remain untested."
            )
        else:
            state = ProviderVerificationState.FREE_TIER_UNVERIFIED
            summary = (
                f"API key recognized and {len(generation_models)} generateContent model(s) listed. "
                "Free-tier eligibility and generation were NOT tested (zero tokens spent)."
            )

        if sync_catalog:
            target_catalog.sync_verified_models(
                "gemini",
                generation_models,
                verified_at=checked_at,
            )

        return ProviderVerificationResult(
            provider="gemini",
            provider_display_name="Google Gemini",
            endpoint=endpoint,
            state=state,
            http_status=response.status_code,
            api_key_configured=True,
            api_key_recognized=True,
            api_connection="Successful",
            model_catalog_retrieved=True,
            total_models_returned=len(parsed_models),
            available_generation_models=generation_models,
            non_generation_model_count=non_generation_count,
            free_tier_eligibility="Not verified",
            quota_status="Not verified via model list",
            generation_tested=False,
            generation_status="Not tested",
            paid_billing_status="Not verified",
            spending_authorization=spending_label,
            rate_limits_dashboard_url=GEMINI_RATE_LIMITS_URL,
            last_verified_at=checked_at,
            checked_at=checked_at,
            message=summary,
        )

    def normalize_usage(self, raw_usage: Any) -> dict[str, int]:
        if not isinstance(raw_usage, dict):
            return {}
        inp = raw_usage.get("promptTokenCount")
        out = raw_usage.get("candidatesTokenCount")
        tot = raw_usage.get("totalTokenCount")
        result: dict[str, int] = {}
        if isinstance(inp, int):
            result["input_tokens"] = inp
        if isinstance(out, int):
            result["output_tokens"] = out
        if isinstance(tot, int):
            result["total_tokens"] = tot
        elif isinstance(inp, int) and isinstance(out, int):
            result["total_tokens"] = inp + out
        return result

    @staticmethod
    def _extract_text_from_payload(body: dict[str, Any]) -> str:
        candidates = body.get("candidates") or []
        if not candidates or not isinstance(candidates[0], dict):
            return ""
        content = candidates[0].get("content") or {}
        parts = content.get("parts") or []
        return "".join(
            str(p.get("text", ""))
            for p in parts
            if isinstance(p, dict) and p.get("text")
        )

    def generate(
        self,
        messages: list[Message],
        options: ProviderOptions | None = None,
    ) -> ProviderResponse:
        opts = options or {}
        model_id = str(opts.get("model") or self._default_model).removeprefix("models/")
        system_instruction, contents = self._format_contents(messages)
        payload: dict[str, Any] = {"contents": contents}
        if system_instruction:
            payload["systemInstruction"] = system_instruction
        gen_config: dict[str, Any] = {}
        if "temperature" in opts:
            gen_config["temperature"] = opts["temperature"]
        if "max_tokens" in opts:
            gen_config["maxOutputTokens"] = opts["max_tokens"]
        if gen_config:
            payload["generationConfig"] = gen_config

        try:
            response = self._client.post(
                f"{self._base_url}/models/{model_id}:generateContent",
                headers=self._headers(),
                json=payload,
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise classify_provider_error(
                provider=self.name,
                model_id=model_id,
                is_network_error=True,
                message=f"Gemini request network error: {exc}",
            ) from exc

        if response.status_code >= 400:
            raise self._parse_http_error(response, model_id)

        body = response.json()
        return {
            "content": self._extract_text_from_payload(body).strip(),
            "finish_reason": "completed",
            "usage": self.normalize_usage(body.get("usageMetadata")),
            "model": model_id,
        }

    def stream(
        self,
        messages: list[Message],
        options: ProviderOptions | None = None,
    ) -> Iterator[str]:
        opts = options or {}
        model_id = str(opts.get("model") or self._default_model).removeprefix("models/")
        system_instruction, contents = self._format_contents(messages)
        payload: dict[str, Any] = {"contents": contents}
        if system_instruction:
            payload["systemInstruction"] = system_instruction
        gen_config: dict[str, Any] = {}
        if "temperature" in opts:
            gen_config["temperature"] = opts["temperature"]
        if "max_tokens" in opts:
            gen_config["maxOutputTokens"] = opts["max_tokens"]
        if gen_config:
            payload["generationConfig"] = gen_config

        try:
            with self._client.stream(
                "POST",
                f"{self._base_url}/models/{model_id}:streamGenerateContent?alt=sse",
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
                        chunk = json.loads(raw_data)
                    except json.JSONDecodeError:
                        continue
                    text = self._extract_text_from_payload(chunk)
                    if text:
                        yield text
        except httpx.HTTPError as exc:
            raise classify_provider_error(
                provider=self.name,
                model_id=model_id,
                is_network_error=True,
                message=f"Gemini streaming network error: {exc}",
            ) from exc

    def close(self):
        if self._owns_client:
            self._client.close()
