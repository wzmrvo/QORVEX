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
