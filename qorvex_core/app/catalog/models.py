from dataclasses import asdict, dataclass
from enum import Enum
from typing import Literal

ProviderId = Literal["openai", "anthropic", "gemini", "freellmapi"]

SUPPORTED_PROVIDERS: tuple[ProviderId, ...] = (
    "openai",
    "anthropic",
    "gemini",
    "freellmapi",
)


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


class ProviderVerificationState(str, Enum):
    """Explicit provider metadata-verification state (distinct from free-tier entitlement)."""

    UNCONFIGURED = "UNCONFIGURED"
    AUTH_FAILED = "AUTH_FAILED"
    API_REACHABLE = "API_REACHABLE"
    MODEL_LISTED = "MODEL_LISTED"
    FREE_TIER_UNVERIFIED = "FREE_TIER_UNVERIFIED"
    FREE_AVAILABLE = "FREE_AVAILABLE"
    FREE_QUOTA_EXHAUSTED = "FREE_QUOTA_EXHAUSTED"
    PAID_REQUIRED = "PAID_REQUIRED"
    REGION_UNAVAILABLE = "REGION_UNAVAILABLE"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"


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


@dataclass(frozen=True)
class DiscoveredModelInfo:
    """Metadata returned by a provider's model listing endpoint."""

    model_id: str
    raw_name: str
    display_name: str
    description: str
    supported_generation_methods: list[str]
    supports_generate_content: bool
    input_token_limit: int | None = None
    output_token_limit: int | None = None
    version: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class ProviderVerificationResult:
    """Result of a metadata-only provider verification check (zero generation tokens)."""

    provider: ProviderId
    provider_display_name: str
    endpoint: str
    state: ProviderVerificationState
    http_status: int | None
    api_key_configured: bool
    api_key_recognized: bool | None
    api_connection: str
    model_catalog_retrieved: bool
    total_models_returned: int
    available_generation_models: list[DiscoveredModelInfo]
    non_generation_model_count: int
    free_tier_eligibility: str
    quota_status: str
    generation_tested: bool
    generation_status: str
    paid_billing_status: str
    spending_authorization: str
    rate_limits_dashboard_url: str
    last_verified_at: str | None
    checked_at: str
    message: str

    def to_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "provider_display_name": self.provider_display_name,
            "endpoint": self.endpoint,
            "state": self.state.value,
            "http_status": self.http_status,
            "api_key_configured": self.api_key_configured,
            "api_key_recognized": self.api_key_recognized,
            "api_connection": self.api_connection,
            "model_catalog_retrieved": self.model_catalog_retrieved,
            "total_models_returned": self.total_models_returned,
            "available_generation_models": [
                m.to_dict() for m in self.available_generation_models
            ],
            "non_generation_model_count": self.non_generation_model_count,
            "free_tier_eligibility": self.free_tier_eligibility,
            "quota_status": self.quota_status,
            "generation_tested": self.generation_tested,
            "generation_status": self.generation_status,
            "paid_billing_status": self.paid_billing_status,
            "spending_authorization": self.spending_authorization,
            "rate_limits_dashboard_url": self.rate_limits_dashboard_url,
            "last_verified_at": self.last_verified_at,
            "checked_at": self.checked_at,
            "message": self.message,
        }
