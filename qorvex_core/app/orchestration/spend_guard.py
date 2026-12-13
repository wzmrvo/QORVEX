from dataclasses import dataclass

from qorvex_core.app.catalog.models import (
    AccessStatus,
    CostClassification,
    ModelAvailability,
)


class SpendPolicyViolation(PermissionError):
    """Raised when a model execution violates QORVEX spend protection."""


@dataclass(frozen=True)
class SpendPolicy:
    """Default zero-cost spend policy (no paid requests without explicit approval)."""

    allow_paid_requests: bool = False
    allow_unverified_free: bool = False


class SpendGuard:
    """Enforces zero-cost-first rules before any provider request can run."""

    def __init__(self, policy: SpendPolicy | None = None):
        self.policy = policy or SpendPolicy()

    def check_model_allowed(
        self,
        availability: ModelAvailability,
        *,
        allow_paid_override: bool | None = None,
    ) -> tuple[bool, str]:
        allow_paid = (
            self.policy.allow_paid_requests
            if allow_paid_override is None
            else allow_paid_override
        )
        status = availability.access_status
        meta = availability.metadata

        if status == AccessStatus.UNCONFIGURED:
            return False, f"Provider '{meta.provider}' is not configured."

        if status == AccessStatus.AUTH_FAILED:
            return False, f"Authentication failed for provider '{meta.provider}'."

        if status == AccessStatus.REGION_UNAVAILABLE:
            return False, f"Model '{meta.model_id}' is unavailable in this region."

        if status == AccessStatus.FREE_QUOTA_EXHAUSTED:
            return False, f"Free-tier quota exhausted for '{meta.model_id}'."

        if status == AccessStatus.UNVERIFIED:
            if self.policy.allow_unverified_free and meta.free_tier_eligible:
                return True, "Allowed under explicit unverified-free override."
            return False, f"Free-tier eligibility for '{meta.model_id}' is unverified."

        if status in (AccessStatus.PAID_REQUIRED, AccessStatus.PAID_CONFIGURED):
            if not allow_paid:
                return (
                    False,
                    f"Spend guard blocked paid model '{meta.model_id}' "
                    "(paid API requests require explicit authorization).",
                )
            if status == AccessStatus.PAID_REQUIRED:
                return (
                    False,
                    f"Model '{meta.model_id}' requires paid credits/billing setup.",
                )
            return True, "Authorized paid model."

        if status == AccessStatus.FREE_AVAILABLE:
            if not meta.free_tier_eligible:
                return (
                    False,
                    f"Model '{meta.model_id}' is not verified as free-tier eligible.",
                )
            return True, "Authorized free-tier model."

        return False, f"Model '{meta.model_id}' has unsupported status '{status.value}'."

    def authorize(
        self,
        availability: ModelAvailability,
        *,
        allow_paid_override: bool | None = None,
    ) -> CostClassification:
        allowed, reason = self.check_model_allowed(
            availability,
            allow_paid_override=allow_paid_override,
        )
        if not allowed:
            raise SpendPolicyViolation(reason)

        if availability.access_status == AccessStatus.FREE_AVAILABLE:
            return CostClassification.FREE
        if availability.access_status == AccessStatus.PAID_CONFIGURED:
            return CostClassification.PAID
        return CostClassification.UNKNOWN
