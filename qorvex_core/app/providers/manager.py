from .registry import ProviderRegistry
from .types import Message, ProviderResponse
from .base import AIProvider

SUPPORTED_PROVIDERS: tuple[str, ...] = ("openai", "anthropic", "gemini")


class ProviderManager:
    """Central manager for QORVEX AI providers."""

    def __init__(self):
        self.registry = ProviderRegistry()

    def get_provider(self, name: str):
        return self.registry.get(name)

    def list_providers(self) -> list[str]:
        return self.registry.list_providers()

    def generate(
        self,
        provider_name: str,
        prompt: str,
        messages: list[Message] | None = None,
        session_id: str | None = None,
    ) -> ProviderResponse:
        provider = self.get_provider(provider_name)

        return provider.generate(
            messages or [{"role": "user", "content": prompt}],
            options={
                "session_id": session_id,
            } if session_id is not None else None,
        )

    def close(self):
        """Close all initialized provider instances."""

        for provider_name in self.list_providers():
            instance = self._get_instance(provider_name)

            if instance is not None:
                instance.close()

    def _get_instance(self, name: str) -> AIProvider | None:
        """Return the initialized instance for `name`, or None if never created."""
        if name not in self.registry._instances:
            return None
        return self.registry._instances[name]
