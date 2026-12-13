from typing import Callable

from .base import AIProvider


class ProviderRegistry:
    """Registers and stores reusable AI provider instances."""

    def __init__(self):
        self._providers: dict[str, Callable[[], AIProvider]] = {}
        self._instances: dict[str, AIProvider] = {}

    def register(
        self,
        name: str,
        provider_factory: Callable[[], AIProvider]
    ) -> None:
        name = name.lower().strip()

        if not name:
            raise ValueError("Provider name cannot be empty.")

        if name in self._providers:
            raise ValueError(f"Provider '{name}' is already registered.")

        self._providers[name] = provider_factory

    def get(self, name: str) -> AIProvider:
        name = name.lower().strip()

        if name not in self._providers:
            raise ValueError(f"Provider '{name}' is not registered.")

        if name not in self._instances:
            self._instances[name] = self._providers[name]()

        return self._instances[name]

    def list_providers(self) -> list[str]:
        return list(self._providers.keys())