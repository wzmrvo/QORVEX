from collections.abc import Mapping
from dataclasses import replace
import os

from .models import (
    SUPPORTED_PROVIDERS,
    AccessDimensions,
    AccessStatus,
    CostClassification,
    DiscoveredModelInfo,
    ModelAvailability,
    ModelCapabilities,
    ModelMetadata,
    ProviderDefinition,
    ProviderId,
)

VERIFIED_DATE = "2026-12-13"

_GEMINI_FREE_DATA_WARNING = (
    "Google AI Studio free tier prompts and responses may be reviewed and used "
    "to improve Google products; avoid sending secrets or sensitive workspace data."
)

_PROVIDER_DEFINITIONS: dict[ProviderId, ProviderDefinition] = {
    "openai": ProviderDefinition(
        provider="openai",
        display_name="OpenAI",
        env_var="OPENAI_API_KEY",
        docs_url="https://developers.openai.com/api/docs/",
        discovery_supported=True,
        free_tier_available=False,
        billing_summary=(
            "Prepaid API credits required (typically $5 USD minimum deposit). "
            "No universal free LLM API tier; ChatGPT consumer plans do not "
            "automatically grant raw API credits."
        ),
    ),
    "anthropic": ProviderDefinition(
        provider="anthropic",
        display_name="Anthropic Claude",
        env_var="ANTHROPIC_API_KEY",
        docs_url="https://platform.claude.com/docs/",
        discovery_supported=True,
        free_tier_available=False,
        billing_summary=(
            "Prepaid Console credits / evaluation tier required. No permanent "
            "free programmatic API tier; consumer Claude plans are billed separately."
        ),
    ),
    "gemini": ProviderDefinition(
        provider="gemini",
        display_name="Google Gemini",
        env_var="GEMINI_API_KEY",
        docs_url="https://ai.google.dev/gemini-api/docs",
        discovery_supported=True,
        free_tier_available=True,
        billing_summary=(
            "Genuine $0 Free Tier available per model via Google AI Studio "
            "(subject to RPM/TPM/RPD quotas and product-improvement data review); "
            "flagship models require Cloud billing."
        ),
    ),
    "freellmapi": ProviderDefinition(
        provider="freellmapi",
        display_name="FreeLLMAPI",
        env_var="FREELLMAPI_API_KEY",
        docs_url="https://github.com/tashfeenahmed/freellmapi",
        discovery_supported=True,
        free_tier_available=True,
        billing_summary=(
            "Local OpenAI-compatible AI gateway (default http://localhost:3001/v1) "
            "routing requests across your own configured upstream provider keys."
        ),
    ),
}


def _baseline_models() -> list[ModelMetadata]:
    """Return verified baseline model metadata documented on 2026-12-13."""
    return [
        # OpenAI
        ModelMetadata(
            provider="openai",
            family="GPT-6",
            model_id="gpt-6.3-astra",
            display_name="GPT-6.3 Astra",
            stability="stable",
            context_window=400_000,
            max_output_tokens=128_000,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid API model (~$8-$10/1M input, ~$40-$50/1M output).",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="openai",
            family="GPT-6",
            model_id="gpt-6.2-sol",
            display_name="GPT-6.2 Sol",
            stability="stable",
            context_window=400_000,
            max_output_tokens=64_000,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid balanced model (~$2/1M input, ~$10/1M output).",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="openai",
            family="GPT-6",
            model_id="gpt-6.1-terra",
            display_name="GPT-6.1 Terra",
            stability="stable",
            context_window=256_000,
            max_output_tokens=32_000,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=False,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid efficiency & visual reasoning model.",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="openai",
            family="GPT-5",
            model_id="gpt-5",
            display_name="GPT-5",
            stability="stable",
            context_window=400_000,
            max_output_tokens=64_000,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid GPT-5 flagship model.",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="openai",
            family="GPT-5",
            model_id="gpt-5-mini",
            display_name="GPT-5 Mini",
            stability="stable",
            context_window=400_000,
            max_output_tokens=32_000,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid low-latency GPT-5 variant.",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="openai",
            family="GPT-5",
            model_id="gpt-5-nano",
            display_name="GPT-5 Nano",
            stability="stable",
            context_window=128_000,
            max_output_tokens=16_384,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=False,
                reasoning=False,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid lightweight routing/classification variant.",
            verified_at=VERIFIED_DATE,
        ),
        # Anthropic Claude
        ModelMetadata(
            provider="anthropic",
            family="Claude Fable",
            model_id="claude-fable-5-2",
            display_name="Claude Fable 5.2",
            stability="stable",
            context_window=1_000_000,
            max_output_tokens=128_000,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid API model ($8/1M input, $40/1M output).",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="anthropic",
            family="Claude Opus",
            model_id="claude-opus-5-5",
            display_name="Claude Opus 5.5",
            stability="stable",
            context_window=1_000_000,
            max_output_tokens=128_000,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid API model ($4/1M input, $20/1M output).",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="anthropic",
            family="Claude Sonnet",
            model_id="claude-sonnet-5-5",
            display_name="Claude Sonnet 5.5",
            stability="stable",
            context_window=1_000_000,
            max_output_tokens=128_000,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid API model ($2/1M input, $10/1M output).",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="anthropic",
            family="Claude Haiku",
            model_id="claude-haiku-5-5",
            display_name="Claude Haiku 5.5",
            stability="stable",
            context_window=1_000_000,
            max_output_tokens=128_000,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=False,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid API model ($0.10/1M input <=100K, $0.50/1M output <=100K).",
            verified_at=VERIFIED_DATE,
        ),
        # Google Gemini
        ModelMetadata(
            provider="gemini",
            family="Gemini 4",
            model_id="gemini-4-carbon",
            display_name="Gemini 4 Carbon",
            stability="stable",
            context_window=1_000_000,
            max_output_tokens=65_536,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid tier only ($4/1M input, $20/1M output).",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="gemini",
            family="Gemini 4",
            model_id="gemini-4-neon",
            display_name="Gemini 4 Neon",
            stability="stable",
            context_window=1_000_000,
            max_output_tokens=65_536,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Paid tier only ($3/1M input, $15/1M output).",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="gemini",
            family="Gemini 3.8",
            model_id="gemini-3.8-flash",
            display_name="Gemini 3.8 Flash",
            stability="stable",
            context_window=1_000_000,
            max_output_tokens=65_536,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.FREE,
            free_tier_eligible=True,
            free_tier_data_use_warning=_GEMINI_FREE_DATA_WARNING,
            billing_note="Free tier eligible via Google AI Studio (paid tier $1.50/$7.50 per 1M).",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="gemini",
            family="Gemini 3.5",
            model_id="gemini-3.5-flash-lite",
            display_name="Gemini 3.5 Flash-Lite",
            stability="stable",
            context_window=1_000_000,
            max_output_tokens=32_768,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=False,
                coding=True,
            ),
            cost_classification=CostClassification.FREE,
            free_tier_eligible=True,
            free_tier_data_use_warning=_GEMINI_FREE_DATA_WARNING,
            billing_note="Free tier eligible via Google AI Studio (paid tier $0.30/$2.50 per 1M).",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="gemini",
            family="Gemini 2.5",
            model_id="gemini-2.5-flash-lite",
            display_name="Gemini 2.5 Flash-Lite",
            stability="stable",
            context_window=1_000_000,
            max_output_tokens=16_384,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=False,
                coding=True,
            ),
            cost_classification=CostClassification.FREE,
            free_tier_eligible=True,
            free_tier_data_use_warning=_GEMINI_FREE_DATA_WARNING,
            billing_note="Free tier eligible via Google AI Studio (paid tier $0.10/$0.40 per 1M).",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="gemini",
            family="Gemini 3.1",
            model_id="gemini-3.1-pro-preview",
            display_name="Gemini 3.1 Pro (Preview)",
            stability="preview",
            context_window=1_000_000,
            max_output_tokens=65_536,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=True,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.PAID,
            free_tier_eligible=False,
            free_tier_data_use_warning=None,
            billing_note="Preview thinking model; billing required unless preview quota granted.",
            verified_at=VERIFIED_DATE,
        ),
        # FreeLLMAPI Local Gateway Router Profiles
        ModelMetadata(
            provider="freellmapi",
            family="Gateway Router",
            model_id="freellmapi:auto",
            display_name="FreeLLMAPI Auto",
            stability="stable",
            context_window=128_000,
            max_output_tokens=16_384,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=False,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.UNKNOWN,
            free_tier_eligible=True,
            free_tier_data_use_warning=(
                "Requests route to your configured FreeLLMAPI upstream providers; "
                "inspect X-Routed-Via and upstream terms in the FreeLLMAPI dashboard."
            ),
            billing_note="Routes automatically using your active FreeLLMAPI fallback chain.",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="freellmapi",
            family="Gateway Router",
            model_id="freellmapi:auto:fast",
            display_name="FreeLLMAPI Auto (Fast)",
            stability="stable",
            context_window=128_000,
            max_output_tokens=16_384,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=False,
                reasoning=False,
                coding=True,
            ),
            cost_classification=CostClassification.UNKNOWN,
            free_tier_eligible=True,
            free_tier_data_use_warning=(
                "Requests route via FreeLLMAPI auto:fast across enabled gateway models."
            ),
            billing_note="Favors lowest-latency ready model in FreeLLMAPI.",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="freellmapi",
            family="Gateway Router",
            model_id="freellmapi:auto:smart",
            display_name="FreeLLMAPI Auto (Smart)",
            stability="stable",
            context_window=128_000,
            max_output_tokens=16_384,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=False,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.UNKNOWN,
            free_tier_eligible=True,
            free_tier_data_use_warning=(
                "Requests route via FreeLLMAPI auto:smart across enabled gateway models."
            ),
            billing_note="Favors highest-capability ready model in FreeLLMAPI.",
            verified_at=VERIFIED_DATE,
        ),
        ModelMetadata(
            provider="freellmapi",
            family="Gateway Router",
            model_id="freellmapi:auto:reliable",
            display_name="FreeLLMAPI Auto (Reliable)",
            stability="stable",
            context_window=128_000,
            max_output_tokens=16_384,
            capabilities=ModelCapabilities(
                streaming=True,
                tools=True,
                structured_output=True,
                vision=False,
                reasoning=True,
                coding=True,
            ),
            cost_classification=CostClassification.UNKNOWN,
            free_tier_eligible=True,
            free_tier_data_use_warning=(
                "Requests route via FreeLLMAPI auto:reliable across enabled gateway models."
            ),
            billing_note="Favors highest recent success rate in FreeLLMAPI.",
            verified_at=VERIFIED_DATE,
        ),
    ]


class ModelCatalog:
    """Provider-independent model catalog and access-status tracker."""

    def __init__(self, env: Mapping[str, str] | None = None):
        self._env = env
        self._providers: dict[ProviderId, ProviderDefinition] = dict(_PROVIDER_DEFINITIONS)
        self._models: dict[str, ModelAvailability] = {}

        for meta in _baseline_models():
            self._models[meta.model_id] = ModelAvailability(
                metadata=meta,
                access_status=AccessStatus.UNCONFIGURED,
                dimensions=AccessDimensions(model_exists=True),
                status_reason="Not yet checked against environment credentials.",
            )

        self.refresh_access_states(env=env)

    @staticmethod
    def validate_provider(provider: str) -> ProviderId:
        normalized = provider.strip().lower()
        if normalized not in SUPPORTED_PROVIDERS:
            raise ValueError(
                f"Unsupported provider '{provider}'. Supported providers: {', '.join(SUPPORTED_PROVIDERS)}."
            )
        return normalized  # type: ignore[return-value]

    def list_providers(self) -> list[ProviderDefinition]:
        return [self._providers[pid] for pid in SUPPORTED_PROVIDERS]

    def get_provider_definition(self, provider: str) -> ProviderDefinition:
        pid = self.validate_provider(provider)
        return self._providers[pid]

    def check_configuration(
        self,
        provider: str,
        env: Mapping[str, str] | None = None,
    ) -> bool:
        """Check whether the provider's API key env var is non-empty (never exposes value)."""
        definition = self.get_provider_definition(provider)
        source = env if env is not None else (self._env if self._env is not None else os.environ)
        if definition.provider == "freellmapi":
            enabled_raw = str(source.get("FREELLMAPI_ENABLED", "true")).strip().lower()
            if enabled_raw in ("0", "false", "no", "off"):
                return False
        return bool(str(source.get(definition.env_var, "")).strip())

    def refresh_access_states(self, env: Mapping[str, str] | None = None) -> None:
        """Recompute baseline access states without treating key presence as paid credits."""
        if env is not None:
            self._env = env
        configured_by_provider = {
            pid: self.check_configuration(pid, env=env)
            for pid in SUPPORTED_PROVIDERS
        }

        for entry in self._models.values():
            pid = entry.metadata.provider
            has_key = configured_by_provider[pid]

            if not has_key:
                entry.access_status = AccessStatus.UNCONFIGURED
                entry.dimensions = AccessDimensions(
                    model_exists=True,
                    account_has_access=False,
                    free_entitlement=entry.metadata.free_tier_eligible,
                    auth_valid=None,
                    operational=None,
                )
                entry.status_reason = (
                    f"{self._providers[pid].env_var} is not configured."
                )
                continue

            if entry.dimensions.auth_valid is True:
                continue

            if entry.metadata.free_tier_eligible:
                # Never assume key presence guarantees verified free quota without verification.
                if entry.access_status in (
                    AccessStatus.FREE_AVAILABLE,
                    AccessStatus.FREE_QUOTA_EXHAUSTED,
                    AccessStatus.AUTH_FAILED,
                    AccessStatus.REGION_UNAVAILABLE,
                    AccessStatus.PAID_CONFIGURED,
                ):
                    continue
                entry.access_status = AccessStatus.UNVERIFIED
                entry.dimensions = AccessDimensions(
                    model_exists=True,
                    account_has_access=None,
                    free_entitlement=True,
                    auth_valid=None,
                    operational=None,
                )
                entry.status_reason = (
                    f"{self._providers[pid].env_var} is present; free-tier eligibility "
                    "is unverified until metadata/quota check runs."
                )
            else:
                if entry.access_status in (
                    AccessStatus.PAID_CONFIGURED,
                    AccessStatus.AUTH_FAILED,
                    AccessStatus.REGION_UNAVAILABLE,
                ):
                    continue
                entry.access_status = AccessStatus.PAID_REQUIRED
                entry.dimensions = AccessDimensions(
                    model_exists=True,
                    account_has_access=None,
                    free_entitlement=False,
                    auth_valid=None,
                    operational=None,
                )
                entry.status_reason = (
                    f"{self._providers[pid].env_var} is present, but this model "
                    "requires paid API billing/credits."
                )

    def list_models(
        self,
        provider: str | None = None,
        family: str | None = None,
    ) -> list[ModelAvailability]:
        items = list(self._models.values())
        if provider is not None:
            pid = self.validate_provider(provider)
            items = [item for item in items if item.metadata.provider == pid]
        if family is not None:
            target_family = family.strip().lower()
            items = [
                item
                for item in items
                if item.metadata.family.lower() == target_family
            ]
        return items

    def get_model(self, model_id: str) -> ModelAvailability:
        if model_id not in self._models:
            raise KeyError(f"Unknown model ID: {model_id}")
        return self._models[model_id]

    def set_model_status(
        self,
        model_id: str,
        status: AccessStatus,
        reason: str,
        dimensions: AccessDimensions | None = None,
    ) -> ModelAvailability:
        entry = self.get_model(model_id)
        entry.access_status = status
        entry.status_reason = reason
        if dimensions is not None:
            entry.dimensions = dimensions
        return entry

    def merge_discovered_models(
        self,
        provider: str,
        discovered_ids: list[str],
        *,
        verified_at: str = VERIFIED_DATE,
    ) -> list[str]:
        """Dynamically add newly discovered model IDs from provider listing APIs."""
        pid = self.validate_provider(provider)
        added: list[str] = []
        provider_def = self._providers[pid]
        has_key = self.check_configuration(pid)

        for raw_id in discovered_ids:
            model_id = raw_id.strip()
            if not model_id or model_id in self._models:
                continue

            inferred_free = pid == "gemini" and "flash" in model_id.lower()
            metadata = ModelMetadata(
                provider=pid,
                family="Discovered",
                model_id=model_id,
                display_name=model_id,
                stability="preview" if "preview" in model_id.lower() else "stable",
                context_window=128_000,
                max_output_tokens=16_384,
                capabilities=ModelCapabilities(),
                cost_classification=(
                    CostClassification.FREE if inferred_free else CostClassification.UNKNOWN
                ),
                free_tier_eligible=inferred_free,
                free_tier_data_use_warning=(
                    _GEMINI_FREE_DATA_WARNING if inferred_free else None
                ),
                billing_note=(
                    f"Dynamically discovered via {provider_def.display_name} models API; "
                    "cost and limits require verification."
                ),
                verified_at=verified_at,
            )
            status = AccessStatus.UNVERIFIED if has_key else AccessStatus.UNCONFIGURED
            self._models[model_id] = ModelAvailability(
                metadata=metadata,
                access_status=status,
                dimensions=AccessDimensions(
                    model_exists=True,
                    account_has_access=None,
                    free_entitlement=inferred_free if has_key else None,
                ),
                status_reason="Dynamically discovered; capabilities and quota unverified.",
            )
            added.append(model_id)

        return added

    def sync_verified_models(
        self,
        provider: str,
        discovered_models: list[DiscoveredModelInfo],
        *,
        verified_at: str,
        mark_paid_configured: bool = False,
    ) -> dict[str, list[str]]:
        """Update catalog metadata from a verified listing without assigning FREE_AVAILABLE."""
        pid = self.validate_provider(provider)
        updated: list[str] = []
        added: list[str] = []
        unconfirmed: list[str] = []

        generation_by_id: dict[str, DiscoveredModelInfo] = {
            info.model_id: info
            for info in discovered_models
            if info.model_id and info.supports_generate_content
        }
        all_returned_ids: set[str] = {
            info.model_id for info in discovered_models if info.model_id
        }

        for model_id, info in generation_by_id.items():
            if model_id in self._models:
                entry = self._models[model_id]
                if entry.metadata.provider != pid:
                    continue
                new_meta = replace(
                    entry.metadata,
                    display_name=info.display_name or entry.metadata.display_name,
                    context_window=(
                        info.input_token_limit
                        if info.input_token_limit and info.input_token_limit > 0
                        else entry.metadata.context_window
                    ),
                    max_output_tokens=(
                        info.output_token_limit
                        if info.output_token_limit and info.output_token_limit > 0
                        else entry.metadata.max_output_tokens
                    ),
                    verified_at=verified_at,
                )
                entry.metadata = new_meta
                if mark_paid_configured and pid in ("openai", "anthropic"):
                    entry.access_status = AccessStatus.PAID_CONFIGURED
                    entry.dimensions = AccessDimensions(
                        model_exists=True,
                        account_has_access=True,
                        free_entitlement=False,
                        auth_valid=True,
                        operational=True,
                    )
                    entry.status_reason = (
                        "Verified in live provider /v1/models catalog "
                        "(requires paid authorization to send)."
                    )
                elif pid == "freellmapi":
                    exec_status = (info.version or "").strip()
                    if exec_status == "exhausted":
                        entry.access_status = AccessStatus.FREE_QUOTA_EXHAUSTED
                        op_state: bool | None = False
                        reason = "FreeLLMAPI reports matching upstream keys are currently exhausted."
                    elif exec_status == "needsKey":
                        entry.access_status = AccessStatus.UNCONFIGURED
                        op_state = False
                        reason = "No enabled upstream provider key configured in FreeLLMAPI for this route."
                    else:
                        entry.access_status = AccessStatus.UNVERIFIED
                        op_state = True
                        reason = (
                            "Discovered via FreeLLMAPI /v1/models (not automatically marked free; "
                            "upstream routing checked at request time)."
                        )
                    entry.dimensions = AccessDimensions(
                        model_exists=True,
                        account_has_access=exec_status != "needsKey",
                        free_entitlement=entry.metadata.free_tier_eligible,
                        auth_valid=True,
                        operational=op_state,
                    )
                    entry.status_reason = reason
                else:
                    if entry.metadata.free_tier_eligible:
                        if entry.access_status in (
                            AccessStatus.UNCONFIGURED,
                            AccessStatus.UNVERIFIED,
                            AccessStatus.FREE_AVAILABLE,
                        ):
                            entry.access_status = AccessStatus.UNVERIFIED
                    else:
                        if entry.access_status in (
                            AccessStatus.UNCONFIGURED,
                            AccessStatus.UNVERIFIED,
                        ):
                            entry.access_status = AccessStatus.PAID_REQUIRED
                    entry.dimensions = AccessDimensions(
                        model_exists=True,
                        account_has_access=None,
                        free_entitlement=entry.metadata.free_tier_eligible,
                        auth_valid=True,
                        operational=True,
                    )
                    entry.status_reason = (
                        "Listed by live /v1beta/models catalog; free-tier eligibility "
                        "and generation not verified."
                    )
                updated.append(model_id)
            else:
                lower_id = model_id.lower()
                if mark_paid_configured and pid in ("openai", "anthropic"):
                    is_free_candidate = False
                    cost_class = CostClassification.PAID
                    data_warning = None
                    billing_note = (
                        f"Verified via live {self._providers[pid].display_name} /v1/models catalog; "
                        "requires paid API credits and spending authorization."
                    )
                    access_status = AccessStatus.PAID_CONFIGURED
                    dimensions = AccessDimensions(
                        model_exists=True,
                        account_has_access=True,
                        free_entitlement=False,
                        auth_valid=True,
                        operational=True,
                    )
                    reason = (
                        "Verified in live provider /v1/models catalog "
                        "(requires paid authorization to send)."
                    )
                elif pid == "gemini":
                    is_free_candidate = (
                        ("flash" in lower_id or "gemma" in lower_id)
                        and "tts" not in lower_id
                        and "image" not in lower_id
                    )
                    cost_class = (
                        CostClassification.FREE if is_free_candidate else CostClassification.PAID
                    )
                    data_warning = _GEMINI_FREE_DATA_WARNING if is_free_candidate else None
                    billing_note = (
                        "Free-tier candidate via Google AI Studio (unverified quota; "
                        "data-use terms apply)."
                        if is_free_candidate
                        else "Discovered via Gemini /v1beta/models; paid billing may be required."
                    )
                    access_status = (
                        AccessStatus.UNVERIFIED
                        if is_free_candidate
                        else AccessStatus.PAID_REQUIRED
                    )
                    dimensions = AccessDimensions(
                        model_exists=True,
                        account_has_access=None,
                        free_entitlement=is_free_candidate,
                        auth_valid=True,
                        operational=True,
                    )
                    reason = (
                        "Listed by Gemini /v1beta/models; free-tier eligibility "
                        "and generation not verified."
                        if is_free_candidate
                        else "Listed by Gemini /v1beta/models; paid billing required unless free quota granted."
                    )
                elif pid == "freellmapi":
                    exec_status = (info.version or "").strip()
                    is_free_candidate = True
                    cost_class = CostClassification.UNKNOWN
                    data_warning = (
                        "Routed via FreeLLMAPI gateway; billing tier and data use depend on the "
                        "selected upstream provider returned in X-Routed-Via."
                    )
                    billing_note = (
                        f"Discovered via FreeLLMAPI /v1/models (execution_status={exec_status or 'unknown'})."
                    )
                    if exec_status == "exhausted":
                        access_status = AccessStatus.FREE_QUOTA_EXHAUSTED
                        op_state = False
                        reason = "FreeLLMAPI reports all matching upstream keys are exhausted."
                    elif exec_status == "needsKey":
                        access_status = AccessStatus.UNCONFIGURED
                        op_state = False
                        reason = "Listed in FreeLLMAPI catalog, but needs an upstream provider key."
                    else:
                        access_status = AccessStatus.UNVERIFIED
                        op_state = True
                        reason = (
                            "Ready in FreeLLMAPI /v1/models; tier is not assumed free solely from listing."
                        )
                    dimensions = AccessDimensions(
                        model_exists=True,
                        account_has_access=exec_status != "needsKey",
                        free_entitlement=exec_status == "ready",
                        auth_valid=True,
                        operational=op_state,
                    )
                else:
                    is_free_candidate = False
                    cost_class = CostClassification.UNKNOWN
                    data_warning = None
                    billing_note = (
                        "Discovered via provider models metadata check; "
                        "billing tier requires verification."
                    )
                    access_status = AccessStatus.UNVERIFIED
                    dimensions = AccessDimensions(
                        model_exists=True,
                        account_has_access=None,
                        free_entitlement=None,
                        auth_valid=True,
                        operational=True,
                    )
                    reason = "Listed by provider models endpoint; billing and generation not verified."

                metadata = ModelMetadata(
                    provider=pid,
                    family=(
                        info.description.strip()
                        if pid == "freellmapi" and info.description.strip()
                        else "Verified Catalog"
                    ),
                    model_id=model_id,
                    display_name=info.display_name or model_id,
                    stability="preview" if "preview" in lower_id else "stable",
                    context_window=(
                        info.input_token_limit
                        if info.input_token_limit and info.input_token_limit > 0
                        else 128_000
                    ),
                    max_output_tokens=(
                        info.output_token_limit
                        if info.output_token_limit and info.output_token_limit > 0
                        else 16_384
                    ),
                    capabilities=ModelCapabilities(),
                    cost_classification=cost_class,
                    free_tier_eligible=is_free_candidate,
                    free_tier_data_use_warning=data_warning,
                    billing_note=billing_note,
                    verified_at=verified_at,
                )
                self._models[model_id] = ModelAvailability(
                    metadata=metadata,
                    access_status=access_status,
                    dimensions=dimensions,
                    status_reason=reason,
                )
                added.append(model_id)

        for model_id, entry in self._models.items():
            if entry.metadata.provider != pid:
                continue
            if model_id not in all_returned_ids:
                entry.dimensions = AccessDimensions(
                    model_exists=False,
                    account_has_access=False,
                    free_entitlement=entry.metadata.free_tier_eligible,
                    auth_valid=True,
                    operational=True,
                )
                entry.status_reason = (
                    f"Not returned in live {pid} models catalog for this API key."
                )
                unconfirmed.append(model_id)

        return {"updated": updated, "added": added, "unconfirmed": unconfirmed}
