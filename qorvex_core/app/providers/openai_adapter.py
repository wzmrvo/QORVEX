from collections.abc import Iterator
import json
import os
from typing import Any

import httpx

from qorvex_core.app.catalog.models import AccessStatus, ModelMetadata
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.orchestration.errors import ProviderError, classify_provider_error

from .base import AIProvider
from .types import Message, ProviderCapabilities, ProviderOptions, ProviderResponse


class OpenAIProvider(AIProvider):
    """Official OpenAI API adapter using server-side authentication."""

    name = "openai"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str = "https://api.openai.com/v1",
        default_model: str = "gpt-6.2-sol",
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
        return os.getenv("OPENAI_API_KEY", "").strip()

    @property
    def capabilities(self) -> ProviderCapabilities:
        models = [m.metadata.model_id for m in self._catalog.list_models(provider="openai")]
        return {
            "max_context_tokens": 400_000,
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
            raise ProviderError(
                provider=self.name,
                model_id=self._default_model,
                failure_class=classify_provider_error(
                    provider=self.name,
                    model_id=self._default_model,
                    http_status=401,
                    message="OPENAI_API_KEY is not configured.",
                ).failure_class,
                message="OPENAI_API_KEY is not configured.",
                http_status=401,
            )
        return {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }

    def _parse_http_error(self, response: httpx.Response, model_id: str) -> ProviderError:
        provider_code: str | None = None
        message = f"OpenAI API returned HTTP {response.status_code}"
        try:
            payload = response.json()
            err = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(err, dict):
                provider_code = err.get("code") or err.get("type")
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
                message=f"OpenAI model discovery network error: {exc}",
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
            self._catalog.merge_discovered_models("openai", ids)
        return ids or super().list_models()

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
        model_id = str(opts.get("model") or self._default_model)
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
        }
        if "temperature" in opts:
            payload["temperature"] = opts["temperature"]
        if "max_tokens" in opts:
            payload["max_tokens"] = opts["max_tokens"]

        try:
            response = self._client.post(
                f"{self._base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise classify_provider_error(
                provider=self.name,
                model_id=model_id,
                is_network_error=True,
                message=f"OpenAI request network error: {exc}",
            ) from exc

        if response.status_code >= 400:
            raise self._parse_http_error(response, model_id)

        body = response.json()
        choices = body.get("choices") or []
        content = ""
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            content = str(msg.get("content") or "")

        return {
            "content": content.strip(),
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
        payload: dict[str, Any] = {
            "model": model_id,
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
                f"{self._base_url}/chat/completions",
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
                    if raw_data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw_data)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if choices and isinstance(choices[0], dict):
                        delta = choices[0].get("delta") or {}
                        text = delta.get("content")
                        if text:
                            yield str(text)
        except httpx.HTTPError as exc:
            raise classify_provider_error(
                provider=self.name,
                model_id=model_id,
                is_network_error=True,
                message=f"OpenAI streaming network error: {exc}",
            ) from exc

    def close(self):
        if self._owns_client:
            self._client.close()
