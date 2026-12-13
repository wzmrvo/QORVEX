from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Any

from qorvex_core.app.catalog.models import AccessStatus, ModelMetadata
from qorvex_core.app.orchestration.errors import ProviderError, classify_provider_error

from .types import Message, ProviderCapabilities, ProviderOptions, ProviderResponse


class AIProvider(ABC):
    """Common interface that all QORVEX AI providers must follow."""

    name = "unknown"

    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities:
        """Declare what this provider supports (max tokens, streaming, tools, etc.)."""
        pass

    @abstractmethod
    def generate(
        self,
        messages: list[Message],
        options: ProviderOptions | None = None
    ) -> ProviderResponse:
        """Send a conversation (array of messages) and return the provider's response."""
        pass

    def list_models(self) -> list[str]:
        """Return model IDs exposed by this provider (metadata-only when supported)."""
        return list(self.capabilities.get("models", []))

    def get_model_metadata(self, model_id: str) -> ModelMetadata | None:
        """Return normalized metadata for `model_id` when supported by the adapter."""
        return None

    def check_configuration(self) -> bool:
        """Verify server-side credential presence without revealing secrets."""
        return False

    def check_access_status(self, model_id: str) -> AccessStatus:
        """Report model access status without executing paid generation calls."""
        return AccessStatus.UNCONFIGURED if not self.check_configuration() else AccessStatus.UNVERIFIED

    def stream(
        self,
        messages: list[Message],
        options: ProviderOptions | None = None,
    ) -> Iterator[str]:
        """Yield response text chunks; subclasses override for native streaming."""
        result = self.generate(messages, options=options)
        content = result.get("content", "")
        if content:
            yield content

    def normalize_usage(self, raw_usage: Any) -> dict[str, int]:
        """Normalize provider token usage dictionaries into QORVEX canonical keys."""
        if not isinstance(raw_usage, dict):
            return {}
        normalized: dict[str, int] = {}
        for key in ("input_tokens", "output_tokens", "total_tokens"):
            val = raw_usage.get(key)
            if isinstance(val, int):
                normalized[key] = val
        return normalized

    def normalize_error(
        self,
        error: Exception,
        *,
        model_id: str = "unknown",
        http_status: int | None = None,
        provider_code: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> ProviderError:
        """Translate a provider SDK/HTTP exception into a QORVEX ProviderError."""
        if isinstance(error, ProviderError):
            return error
        return classify_provider_error(
            provider=self.name,
            model_id=model_id,
            http_status=http_status,
            provider_code=provider_code,
            message=str(error),
            headers=headers,
        )

    def close(self):
        """Release provider resources when supported."""
        pass
