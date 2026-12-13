from abc import ABC, abstractmethod

from .types import Message, ProviderOptions, ProviderResponse, ProviderCapabilities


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

    def close(self):
        """Release provider resources when supported."""
        pass
