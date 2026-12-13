from dataclasses import asdict, dataclass
from enum import Enum
from typing import Literal

ProviderId = Literal["openai", "anthropic", "gemini"]

SUPPORTED_PROVIDERS: tuple[ProviderId, ...] = ("openai", "anthropic", "gemini")


class AccessStatus(str, Enum):
    """Explicit account/model availability state (never collapsed to online/offline)."""

    UNCONFIGURED = "UNCONFIGURED"
    FREE_AVAILABLE = "FREE_AVAILABLE"
    FREE_QUOTA_EXHAUSTED = "FREE_QUOTA_EXHAUSTED"
    PAID_REQUIRED = "PAID_REQUIRED"
    PAID_CONFIGURED = "PAID_CONFIGURED"
    REGION_UNAVAILABLE = "REGION_UNAVAILABLE"
    AUTH_FAILED = "AUTH_FAILED"
    UNVERIFIED = "UNVERIFIED"


class CostClassification(str, Enum):
    """Billing classification for a model execution or catalog entry."""

    FREE = "FREE"
    PAID = "PAID"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ModelCapabilities:
    """Normalized capability flags supported by a specific model."""

    streaming: bool = True
    tools: bool = True
    structured_output: bool = True
    vision: bool = False
    reasoning: bool = False
    coding: bool = True

    def supports(self, required: list[str] | set[str] | tuple[str, ...]) -> bool:
        """Return True if all named capabilities are supported."""
        for cap in required:
            if not getattr(self, cap, False):
                return False
        return True

    def to_dict(self) -> dict[str, bool]:
        return asdict(self)


@dataclass(frozen=True)
class AccessDimensions:
    """Separates existence, account access, free entitlement, auth, and uptime."""

    model_exists: bool = True
    account_has_access: bool | None = None
    free_entitlement: bool | None = None
    auth_valid: bool | None = None
    operational: bool | None = None

    def to_dict(self) -> dict[str, bool | None]:
        return asdict(self)


@dataclass(frozen=True)
class ProviderDefinition:
    """Official AI provider metadata (strictly OpenAI, Anthropic, or Gemini)."""

    provider: ProviderId
    display_name: str
    env_var: str
    docs_url: str
    discovery_supported: bool
    free_tier_available: bool
    billing_summary: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class ModelMetadata:
    """Normalized metadata for a documented or dynamically discovered model."""

    provider: ProviderId
    family: str
    model_id: str
    display_name: str
    stability: Literal["stable", "preview"]
    context_window: int
    max_output_tokens: int
    capabilities: ModelCapabilities
    cost_classification: CostClassification
    free_tier_eligible: bool
    free_tier_data_use_warning: str | None
    billing_note: str
    verified_at: str
    deprecated: bool = False

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["cost_classification"] = self.cost_classification.value
        return data


@dataclass
class ModelAvailability:
    """Catalog entry combining immutable model specs with live access status."""

    metadata: ModelMetadata
    access_status: AccessStatus
    dimensions: AccessDimensions
    status_reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            **self.metadata.to_dict(),
            "access_status": self.access_status.value,
            "dimensions": self.dimensions.to_dict(),
            "status_reason": self.status_reason,
        }
