import threading
from pathlib import Path

from dotenv import load_dotenv
from deepseek_harness import DeepSeekHarness, DeepSeekHarnessConfig

from .base import AIProvider
from .types import Message, ProviderResponse, ProviderCapabilities


class DeepSeekHarnessProvider(AIProvider):
    """Persistent DeepSeek Harness SDK provider for QORVEX."""

    name = "deepseek"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return {
            "max_context_tokens": 128000,
            "supports_streaming": False,
            "supports_tools": False,
            "supports_vision": False,
            "models": ["deepseek-chat", "deepseek-reasoner"],
        }

    def __init__(self):
        self._harness = None
        self._lock = threading.RLock()

        self._project_root = Path(__file__).resolve().parents[3]
        self._sdk_home = self._project_root / ".dsh-sdk"
        self._sdk_cache = self._sdk_home / "cache"

        # Load existing FreeLLMAPI credentials without displaying them.
        dsh_env = Path.home() / ".dsh" / ".env"

        if dsh_env.exists():
            load_dotenv(dsh_env, override=False)

    def _create_harness(self):
        if not self._sdk_home.exists():
            raise RuntimeError(
                f"QORVEX SDK directory not found: {self._sdk_home}"
            )

        config = DeepSeekHarnessConfig(
            provider="freellmapi",
            model="auto",
            profile="qorvex-sdk",
            dsh_home=str(self._sdk_home),
            initialize_timeout_seconds=60,
            request_timeout_seconds=180,
            env={
                "HOME": str(self._sdk_home),
                "USERPROFILE": str(self._sdk_home),
                "XDG_CACHE_HOME": str(self._sdk_cache),
                "DSH_RESOURCE_CACHE": str(
                    self._sdk_cache / "resources"
                ),
            },
        )

        return DeepSeekHarness(config)

    def _get_harness(self):
        if self._harness is None:
            self._harness = self._create_harness()

        return self._harness

    def generate(
        self,
        messages: list[Message],
        options: dict[str, object] | None = None
    ) -> ProviderResponse:

        with self._lock:
            try:
                harness = self._get_harness()

                # DeepSeek Harness SDK expects a string input (the latest user message)
                # and uses session_id for conversation history persistence
                if not messages:
                    raise ValueError("No messages provided to DeepSeek Harness provider")

                # Extract the last user message as the input string
                last_user_message = None
                for msg in reversed(messages):
                    if msg.get("role") == "user":
                        last_user_message = msg.get("content", "")
                        break

                if last_user_message is None:
                    raise ValueError("No user message found in conversation")

                result = harness.run(
                    last_user_message,
                    session_id=(options or {}).get("session_id"),
                )

                if result.finish_reason != "completed":
                    raise RuntimeError(
                        f"DeepSeek request did not complete: {result.finish_reason}"
                    )

                response = result.final_response

                if not response or not response.strip():
                    raise RuntimeError("DeepSeek returned an empty response.")

                return {
                    "content": response.strip(),
                    "finish_reason": result.finish_reason,
                    "usage": {},
                    "model": getattr(result, "final_model", None),
                }

            except RuntimeError:
                raise

            except Exception as error:
                raise RuntimeError(f"DeepSeek SDK request failed: {error}") from error

    def close(self):
        with self._lock:
            if self._harness is not None:
                self._harness.close()
                self._harness = None
