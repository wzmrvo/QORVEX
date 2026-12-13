from .anthropic_adapter import AnthropicProvider
from .base import AIProvider
from .freellmapi_adapter import FreeLLMAPIProvider
from .gemini_adapter import GeminiProvider
from .openai_adapter import OpenAIProvider
from .registry import ProviderRegistry
from .types import Message, ProviderResponse

SUPPORTED_PROVIDERS: tuple[str, ...] = ("openai", "anthropic", "gemini", "freellmapi")


class ProviderManager:
    """Central manager for QORVEX AI providers (OpenAI, Anthropic, Gemini, FreeLLMAPI)."""

    def __init__(self):
        self.registry = ProviderRegistry()
        self.registry.register("openai", OpenAIProvider)
        self.registry.register("anthropic", AnthropicProvider)
        self.registry.register("gemini", GeminiProvider)
        self.registry.register("freellmapi", FreeLLMAPIProvider)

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
        model_id: str | None = None,
    ) -> ProviderResponse:
        provider = self.get_provider(provider_name)
        options: dict[str, object] = {}
        if session_id is not None:
            options["session_id"] = session_id
        if model_id is not None:
            options["model"] = model_id

        return provider.generate(
            messages or [{"role": "user", "content": prompt}],
            options=options or None,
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
