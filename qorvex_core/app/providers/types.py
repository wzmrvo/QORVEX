from typing import Any, Literal, TypedDict, NotRequired

Role = Literal["system", "user", "assistant", "tool"]

class Message(TypedDict):
    role: Role
    content: str
    # Future: tool_calls, tool_call_id, name, etc.

class ProviderOptions(TypedDict):
    session_id: NotRequired[str]
    model: NotRequired[str]
    max_tokens: NotRequired[int]
    temperature: NotRequired[float]
    stream: NotRequired[bool]
    meta_out: NotRequired[dict[str, Any]]

class ProviderCapabilities(TypedDict):
    max_context_tokens: int
    supports_streaming: bool
    supports_tools: bool
    supports_vision: bool
    models: list[str]

class ProviderResponse(TypedDict):
    content: str
    finish_reason: Literal["completed", "length", "error", "cancelled"]
    usage: NotRequired[dict]  # input_tokens, output_tokens, etc.
    model: NotRequired[str]
    routed_via: NotRequired[str]
