import re
from collections.abc import Mapping
from enum import Enum


class FailureClass(str, Enum):
    """Normalized provider failure taxonomy for retry and failover decisions."""

    RATE_LIMIT_TEMPORARY = "rate_limit_temporary"
    QUOTA_REQUESTS_EXHAUSTED = "quota_requests_exhausted"
    QUOTA_TOKENS_EXHAUSTED = "quota_tokens_exhausted"
    QUOTA_PERIOD_EXHAUSTED = "quota_period_exhausted"
    CREDITS_EXHAUSTED = "credits_exhausted"
    AUTH_FAILED = "auth_failed"
    SERVICE_OUTAGE = "service_outage"
    MODEL_UNAVAILABLE = "model_unavailable"
    CAPABILITY_UNSUPPORTED = "capability_unsupported"
    NETWORK_ERROR = "network_error"


TRANSIENT_RETRYABLE_CLASSES: frozenset[FailureClass] = frozenset(
    {
        FailureClass.RATE_LIMIT_TEMPORARY,
        FailureClass.SERVICE_OUTAGE,
        FailureClass.NETWORK_ERROR,
    }
)

NON_RETRYABLE_FAILOVER_CLASSES: frozenset[FailureClass] = frozenset(
    {
        FailureClass.QUOTA_REQUESTS_EXHAUSTED,
        FailureClass.QUOTA_TOKENS_EXHAUSTED,
        FailureClass.QUOTA_PERIOD_EXHAUSTED,
        FailureClass.CREDITS_EXHAUSTED,
        FailureClass.AUTH_FAILED,
        FailureClass.MODEL_UNAVAILABLE,
        FailureClass.CAPABILITY_UNSUPPORTED,
    }
)

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"sk-[A-Za-z0-9_\-]{10,}"), "[REDACTED_KEY]"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{10,}"), "[REDACTED_KEY]"),
    (re.compile(r"sb_(?:secret|publishable)_[A-Za-z0-9_\-]{6,}"), "[REDACTED_KEY]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"), "Bearer [REDACTED]"),
)


def redact_secrets(text: str) -> str:
    """Scrub credential-like substrings from logs, errors, and failover events."""
    cleaned = text
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def compute_backoff_seconds(
    attempt: int,
    retry_after_seconds: float | None = None,
    base: float = 0.5,
    cap: float = 8.0,
) -> float:
    """Compute bounded exponential backoff (honoring Retry-After up to cap)."""
    if retry_after_seconds is not None and retry_after_seconds > 0:
        return min(float(retry_after_seconds), cap)
    delay = base * (2 ** max(0, attempt - 1))
    return min(delay, cap)


class ProviderError(Exception):
    """Normalized exception produced by adapters or error classifiers."""

    def __init__(
        self,
        *,
        provider: str,
        model_id: str,
        failure_class: FailureClass,
        message: str,
        http_status: int | None = None,
        provider_code: str | None = None,
        retry_after_seconds: float | None = None,
    ):
        self.provider = provider
        self.model_id = model_id
        self.failure_class = failure_class
        self.http_status = http_status
        self.provider_code = provider_code
        self.retry_after_seconds = retry_after_seconds
        self.sanitized_message = redact_secrets(message)
        self.retryable = failure_class in TRANSIENT_RETRYABLE_CLASSES
        self.triggers_failover = True
        super().__init__(self.sanitized_message)


def _parse_retry_after(headers: Mapping[str, str]) -> float | None:
    raw = headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0.0, float(raw.strip()))
    except ValueError:
        return None


def classify_provider_error(
    *,
    provider: str,
    model_id: str,
    http_status: int | None = None,
    provider_code: str | None = None,
    message: str = "",
    headers: Mapping[str, str] | None = None,
    is_network_error: bool = False,
) -> ProviderError:
    """Map HTTP statuses, provider error codes, and headers into FailureClass."""
    lowered_headers = {k.lower(): str(v) for k, v in (headers or {}).items()}
    retry_after = _parse_retry_after(lowered_headers)
    code = (provider_code or "").strip().lower()
    text = f"{code} {message}".lower()

    if is_network_error:
        return ProviderError(
            provider=provider,
            model_id=model_id,
            failure_class=FailureClass.NETWORK_ERROR,
            message=message or "Network communication error.",
            http_status=http_status,
            provider_code=provider_code,
            retry_after_seconds=retry_after,
        )

    if http_status in (401, 403) or any(
        tok in text
        for tok in ("invalid_api_key", "authentication_error", "permission_denied", "unauthorized")
    ):
        return ProviderError(
            provider=provider,
            model_id=model_id,
            failure_class=FailureClass.AUTH_FAILED,
            message=message or "Provider authentication failed.",
            http_status=http_status,
            provider_code=provider_code,
        )

    if any(
        tok in text
        for tok in (
            "unsupported capability",
            "does not support",
            "tools are not supported",
            "vision not supported",
            "structured output not supported",
        )
    ):
        return ProviderError(
            provider=provider,
            model_id=model_id,
            failure_class=FailureClass.CAPABILITY_UNSUPPORTED,
            message=message or "Requested capability is unsupported by this model.",
            http_status=http_status,
            provider_code=provider_code,
        )

    if http_status == 404 or any(
        tok in text
        for tok in (
            "model_not_found",
            "model unavailable",
            "not found",
            "deprecated",
            "region unavailable",
        )
    ):
        return ProviderError(
            provider=provider,
            model_id=model_id,
            failure_class=FailureClass.MODEL_UNAVAILABLE,
            message=message or "Model is unavailable.",
            http_status=http_status,
            provider_code=provider_code,
        )

    if http_status == 429 or any(
        tok in text for tok in ("quota", "rate_limit", "rate limit", "resource_exhausted", "credit")
    ):
        if any(
            tok in text
            for tok in (
                "insufficient_quota",
                "credit",
                "billing",
                "balance",
                "payment",
                "exceeded your current quota",
            )
        ):
            failure_class = FailureClass.CREDITS_EXHAUSTED
        elif any(
            tok in text
            for tok in ("daily", "monthly", "per day", "per month", "rpd", "month_limit")
        ):
            failure_class = FailureClass.QUOTA_PERIOD_EXHAUSTED
        elif any(
            tok in text
            for tok in ("token_quota", "tokens exhausted", "tokens_per_day", "tpm_quota")
        ) or (
            lowered_headers.get("x-ratelimit-remaining-tokens") == "0"
            and (retry_after is None or retry_after > 60)
        ):
            failure_class = FailureClass.QUOTA_TOKENS_EXHAUSTED
        elif any(
            tok in text
            for tok in (
                "request_quota",
                "requests exhausted",
                "quota_exceeded",
                "quota exhausted",
                "resource_exhausted",
            )
        ) or (
            lowered_headers.get("x-ratelimit-remaining-requests") == "0"
            and (retry_after is None or retry_after > 60)
        ):
            failure_class = FailureClass.QUOTA_REQUESTS_EXHAUSTED
        else:
            failure_class = FailureClass.RATE_LIMIT_TEMPORARY

        return ProviderError(
            provider=provider,
            model_id=model_id,
            failure_class=failure_class,
            message=message or "Rate limit or quota reached.",
            http_status=http_status or 429,
            provider_code=provider_code,
            retry_after_seconds=(
                retry_after if failure_class == FailureClass.RATE_LIMIT_TEMPORARY else None
            ),
        )

    if http_status in (500, 502, 503, 504, 529) or any(
        tok in text for tok in ("overloaded", "service unavailable", "bad gateway", "internal error")
    ):
        return ProviderError(
            provider=provider,
            model_id=model_id,
            failure_class=FailureClass.SERVICE_OUTAGE,
            message=message or "Provider service temporarily unavailable.",
            http_status=http_status,
            provider_code=provider_code,
            retry_after_seconds=retry_after,
        )

    return ProviderError(
        provider=provider,
        model_id=model_id,
        failure_class=FailureClass.SERVICE_OUTAGE,
        message=message or "Unexpected provider error.",
        http_status=http_status,
        provider_code=provider_code,
        retry_after_seconds=retry_after,
    )
