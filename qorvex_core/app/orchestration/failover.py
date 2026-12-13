from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import threading
import time
import uuid

from qorvex_core.app.catalog.models import (
    SUPPORTED_PROVIDERS,
    AccessDimensions,
    AccessStatus,
    CostClassification,
    ModelAvailability,
    ProviderId,
)
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.providers.types import Message, ProviderResponse

from .context import ContextAssembler, ContextBundle, estimate_messages_tokens
from .errors import FailureClass, ProviderError, compute_backoff_seconds
from .spend_guard import SpendGuard, SpendPolicy, SpendPolicyViolation


@dataclass
class FailoverSettings:
    """User-configurable failover policy (zero-cost & cross-provider defaults)."""

    enabled: bool = True
    allow_cross_provider: bool = True
    allow_paid_fallback: bool = False
    preferred_providers: list[ProviderId] = field(
        default_factory=lambda: ["gemini", "freellmapi", "openai", "anthropic"]
    )
    preferred_models: list[str] = field(default_factory=list)
    min_capabilities: list[str] = field(default_factory=list)
    max_transient_retries: int = 2

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class FailoverEvent:
    """Observable audit record for a model switch or blocked failover (no secrets)."""

    event_id: str
    conversation_id: str
    original_provider: str
    original_model: str
    replacement_provider: str | None
    replacement_model: str | None
    failure_class: str
    failed_at: str
    retry_attempts: int
    fallback_decision: str
    cost_classification: str
    execution_result: str
    user_notice: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class ExecutionOutcome:
    """Result of an orchestrated non-streaming generation with optional failover."""

    provider: str
    model_id: str
    response: ProviderResponse
    cost_classification: CostClassification
    failover_occurred: bool
    original_provider: str
    original_model: str
    switch_notice: str | None
    failover_event: FailoverEvent | None
    context_compacted: bool
    routed_via: str | None = None


@dataclass(frozen=True)
class StreamChunk:
    """Normalized stream event emitted to Web and Expo clients."""

    kind: str  # "delta" | "switch" | "interrupted" | "cancelled" | "done"
    text: str = ""
    provider: str | None = None
    model_id: str | None = None
    notice: str | None = None
    cost_classification: str | None = None
    partial_preserved: bool = False
    routed_via: str | None = None


@dataclass(frozen=True)
class StreamOutcome:
    """Final persisted outcome of an orchestrated streaming turn."""

    provider: str
    model_id: str
    content: str
    finish_reason: str  # "completed" | "interrupted" | "cancelled"
    cost_classification: CostClassification
    failover_occurred: bool
    switch_notice: str | None
    failover_event: FailoverEvent | None
    routed_via: str | None = None


ModelInvoker = Callable[[ModelAvailability, list[Message]], ProviderResponse]
StreamInvoker = Callable[[ModelAvailability, list[Message]], Iterable[str]]


class FailoverOrchestrator:
    """Coordinates spend checks, transient retries, context continuity, and failover."""

    def __init__(
        self,
        *,
        catalog: ModelCatalog,
        spend_guard: SpendGuard | None = None,
        context_assembler: ContextAssembler | None = None,
        settings: FailoverSettings | None = None,
        events: list[FailoverEvent] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.catalog = catalog
        self.spend_guard = spend_guard or SpendGuard(SpendPolicy())
        self.context_assembler = context_assembler or ContextAssembler()
        self.settings = settings or FailoverSettings()
        self.events = events if events is not None else []
        self._sleep = sleep_fn

    def _effective_spend_guard(self, *, is_fallback: bool) -> SpendGuard:
        if not is_fallback:
            return self.spend_guard
        return SpendGuard(
            SpendPolicy(
                allow_paid_requests=(
                    self.spend_guard.policy.allow_paid_requests
                    and self.settings.allow_paid_fallback
                ),
                allow_unverified_free=self.spend_guard.policy.allow_unverified_free,
            )
        )

    def _update_catalog_from_error(
        self,
        availability: ModelAvailability,
        error: ProviderError,
    ) -> None:
        model_id = availability.metadata.model_id
        if error.failure_class == FailureClass.AUTH_FAILED:
            self.catalog.set_model_status(
                model_id,
                AccessStatus.AUTH_FAILED,
                error.sanitized_message,
                AccessDimensions(
                    model_exists=True,
                    account_has_access=False,
                    free_entitlement=availability.metadata.free_tier_eligible,
                    auth_valid=False,
                    operational=True,
                ),
            )
        elif error.failure_class == FailureClass.CREDITS_EXHAUSTED:
            self.catalog.set_model_status(
                model_id,
                AccessStatus.PAID_REQUIRED,
                error.sanitized_message,
                AccessDimensions(
                    model_exists=True,
                    account_has_access=False,
                    free_entitlement=False,
                    auth_valid=True,
                    operational=True,
                ),
            )
        elif error.failure_class in (
            FailureClass.QUOTA_REQUESTS_EXHAUSTED,
            FailureClass.QUOTA_TOKENS_EXHAUSTED,
            FailureClass.QUOTA_PERIOD_EXHAUSTED,
        ):
            next_status = (
                AccessStatus.FREE_QUOTA_EXHAUSTED
                if availability.metadata.free_tier_eligible
                else AccessStatus.PAID_REQUIRED
            )
            self.catalog.set_model_status(
                model_id,
                next_status,
                error.sanitized_message,
                AccessDimensions(
                    model_exists=True,
                    account_has_access=False,
                    free_entitlement=availability.metadata.free_tier_eligible,
                    auth_valid=True,
                    operational=True,
                ),
            )
        elif error.failure_class == FailureClass.MODEL_UNAVAILABLE:
            self.catalog.set_model_status(
                model_id,
                AccessStatus.REGION_UNAVAILABLE,
                error.sanitized_message,
                AccessDimensions(
                    model_exists=False,
                    account_has_access=False,
                    free_entitlement=availability.metadata.free_tier_eligible,
                    auth_valid=True,
                    operational=False,
                ),
            )

    def select_fallback(
        self,
        original_model_id: str,
        *,
        required_capabilities: list[str] | None = None,
        min_context_tokens: int = 0,
        excluded_models: set[str] | None = None,
        benchmark_scores: Mapping[str, float] | None = None,
    ) -> ModelAvailability | None:
        """Select the highest-ranked eligible fallback model across allowed providers."""
        origin = self.catalog.get_model(original_model_id)
        excluded = set(excluded_models or set())
        excluded.add(original_model_id)
        req_caps = set(self.settings.min_capabilities) | set(required_capabilities or [])
        fallback_guard = self._effective_spend_guard(is_fallback=True)
        scores = benchmark_scores or {}

        provider_rank = {
            pid: idx for idx, pid in enumerate(self.settings.preferred_providers)
        }
        model_rank = {
            mid: idx for idx, mid in enumerate(self.settings.preferred_models)
        }

        candidates: list[ModelAvailability] = []
        for candidate in self.catalog.list_models():
            meta = candidate.metadata
            if meta.provider not in SUPPORTED_PROVIDERS:
                continue
            if meta.model_id in excluded or meta.deprecated:
                continue
            if not self.settings.allow_cross_provider and meta.provider != origin.metadata.provider:
                continue
            if not meta.capabilities.supports(req_caps):
                continue
            if min_context_tokens > 0 and meta.context_window < min_context_tokens:
                # Allow if compaction can fit into >= 512 tokens, reject tiny unusable windows.
                if meta.context_window < 512:
                    continue
            allowed, _ = fallback_guard.check_model_allowed(candidate)
            if not allowed:
                continue
            candidates.append(candidate)

        if not candidates:
            return None

        def sort_key(item: ModelAvailability) -> tuple[int, int, int, int, float, int]:
            mid = item.metadata.model_id
            m_pref = model_rank.get(mid, 10_000)
            free_first = (
                0
                if item.access_status == AccessStatus.FREE_AVAILABLE
                else 1
                if item.access_status == AccessStatus.UNVERIFIED and item.metadata.free_tier_eligible
                else 2
            )
            p_pref = provider_rank.get(item.metadata.provider, 100)
            gateway_auto_first = 0 if mid == "freellmapi:auto" else 1
            bench = -float(scores.get(mid, 0.0))
            same_provider = 0 if item.metadata.provider == origin.metadata.provider else 1
            return (m_pref, free_first, p_pref, gateway_auto_first, bench, same_provider)

        candidates.sort(key=sort_key)
        return candidates[0]

    def select_auto_model(
        self,
        *,
        required_capabilities: list[str] | None = None,
        min_context_tokens: int = 0,
        excluded_models: set[str] | None = None,
        benchmark_scores: Mapping[str, float] | None = None,
    ) -> ModelAvailability | None:
        """Select the best eligible primary route for QORVEX Automatic AI mode."""
        excluded = set(excluded_models or set())
        req_caps = set(self.settings.min_capabilities) | set(required_capabilities or [])
        scores = benchmark_scores or {}
        provider_rank = {
            pid: idx for idx, pid in enumerate(self.settings.preferred_providers)
        }
        model_rank = {
            mid: idx for idx, mid in enumerate(self.settings.preferred_models)
        }

        candidates: list[ModelAvailability] = []
        for candidate in self.catalog.list_models():
            meta = candidate.metadata
            if meta.provider not in SUPPORTED_PROVIDERS:
                continue
            if meta.model_id in excluded or meta.deprecated:
                continue
            if not meta.capabilities.supports(req_caps):
                continue
            if min_context_tokens > 0 and meta.context_window < min_context_tokens:
                if meta.context_window < 512:
                    continue
            allowed, _ = self.spend_guard.check_model_allowed(candidate)
            if not allowed:
                continue
            candidates.append(candidate)

        if not candidates:
            return None

        def auto_sort_key(item: ModelAvailability) -> tuple[int, int, int, int, float]:
            mid = item.metadata.model_id
            m_pref = model_rank.get(mid, 10_000)
            tier_rank = (
                0
                if item.access_status == AccessStatus.FREE_AVAILABLE
                else 1
                if item.access_status == AccessStatus.UNVERIFIED and item.metadata.free_tier_eligible
                else 2
            )
            p_pref = provider_rank.get(item.metadata.provider, 100)
            gateway_auto_first = 0 if mid == "freellmapi:auto" else 1
            bench = -float(scores.get(mid, 0.0))
            return (m_pref, tier_rank, p_pref, gateway_auto_first, bench)

        candidates.sort(key=auto_sort_key)
        return candidates[0]

    def _build_switch_notice(
        self,
        original: ModelAvailability,
        replacement: ModelAvailability,
        failure_class: FailureClass,
        cost: CostClassification,
    ) -> str:
        cost_label = "free" if cost == CostClassification.FREE else "paid"
        return (
            f"{original.metadata.display_name} is unavailable ({failure_class.value}). "
            f"QORVEX switched to {replacement.metadata.display_name} ({cost_label}) "
            "to continue your conversation."
        )

    def _record_event(
        self,
        *,
        conversation_id: str,
        original: ModelAvailability,
        replacement: ModelAvailability | None,
        failure_class: FailureClass,
        retry_attempts: int,
        fallback_decision: str,
        cost_classification: CostClassification,
        execution_result: str,
        user_notice: str,
    ) -> FailoverEvent:
        event = FailoverEvent(
            event_id=f"fo-{uuid.uuid4().hex[:12]}",
            conversation_id=conversation_id,
            original_provider=original.metadata.provider,
            original_model=original.metadata.model_id,
            replacement_provider=replacement.metadata.provider if replacement else None,
            replacement_model=replacement.metadata.model_id if replacement else None,
            failure_class=failure_class.value,
            failed_at=datetime.now(timezone.utc).isoformat(),
            retry_attempts=retry_attempts,
            fallback_decision=fallback_decision,
            cost_classification=cost_classification.value,
            execution_result=execution_result,
            user_notice=user_notice,
        )
        self.events.append(event)
        return event

    def execute(
        self,
        *,
        model_id: str,
        bundle: ContextBundle,
        invoker: ModelInvoker,
        required_capabilities: list[str] | None = None,
        benchmark_scores: Mapping[str, float] | None = None,
    ) -> ExecutionOutcome:
        """Run generation with spend guard, bounded transient retries, and failover."""
        original = self.catalog.get_model(model_id)
        current = original
        excluded: set[str] = set()
        total_retries = 0
        last_failure_class: FailureClass | None = None
        last_error: ProviderError | None = None
        is_fallback = False

        while True:
            guard = self._effective_spend_guard(is_fallback=is_fallback)
            allowed, reason = guard.check_model_allowed(current)
            if not allowed:
                if not is_fallback and self.settings.enabled:
                    # Initial model is unavailable/blocked; try eligible fallback if allowed.
                    inferred_failure = (
                        FailureClass.QUOTA_REQUESTS_EXHAUSTED
                        if current.access_status == AccessStatus.FREE_QUOTA_EXHAUSTED
                        else FailureClass.CREDITS_EXHAUSTED
                        if current.access_status == AccessStatus.PAID_REQUIRED
                        else FailureClass.AUTH_FAILED
                        if current.access_status == AccessStatus.AUTH_FAILED
                        else FailureClass.MODEL_UNAVAILABLE
                    )
                    last_failure_class = inferred_failure
                    excluded.add(current.metadata.model_id)
                    next_candidate = self.select_fallback(
                        original.metadata.model_id,
                        required_capabilities=required_capabilities,
                        min_context_tokens=estimate_messages_tokens(bundle.messages),
                        excluded_models=excluded,
                        benchmark_scores=benchmark_scores,
                    )
                    if next_candidate is not None:
                        current = next_candidate
                        is_fallback = True
                        continue
                    self._record_event(
                        conversation_id=bundle.conversation_id,
                        original=original,
                        replacement=None,
                        failure_class=inferred_failure,
                        retry_attempts=total_retries,
                        fallback_decision="blocked_no_eligible_fallback",
                        cost_classification=CostClassification.UNKNOWN,
                        execution_result="blocked",
                        user_notice=reason,
                    )
                raise SpendPolicyViolation(reason)

            cost = guard.authorize(current)
            assembled = self.context_assembler.assemble(
                bundle,
                target_context_window=current.metadata.context_window,
            )

            attempt = 0
            while True:
                try:
                    response = invoker(current, assembled.messages)
                    failover_occurred = current.metadata.model_id != original.metadata.model_id
                    event = None
                    switch_notice = None
                    if failover_occurred:
                        failure_for_event = last_failure_class or FailureClass.MODEL_UNAVAILABLE
                        switch_notice = self._build_switch_notice(
                            original, current, failure_for_event, cost
                        )
                        event = self._record_event(
                            conversation_id=bundle.conversation_id,
                            original=original,
                            replacement=current,
                            failure_class=failure_for_event,
                            retry_attempts=total_retries,
                            fallback_decision="switched",
                            cost_classification=cost,
                            execution_result="completed",
                            user_notice=switch_notice,
                        )
                    return ExecutionOutcome(
                        provider=current.metadata.provider,
                        model_id=current.metadata.model_id,
                        response=response,
                        cost_classification=cost,
                        failover_occurred=failover_occurred,
                        original_provider=original.metadata.provider,
                        original_model=original.metadata.model_id,
                        switch_notice=switch_notice,
                        failover_event=event,
                        context_compacted=assembled.compacted,
                        routed_via=response.get("routed_via"),
                    )
                except ProviderError as err:
                    last_error = err
                    last_failure_class = err.failure_class
                    # FreeLLMAPI handles internal retries/fallback; avoid duplicate retry loops.
                    max_retries = (
                        0
                        if current.metadata.provider == "freellmapi"
                        else self.settings.max_transient_retries
                    )
                    if err.retryable and attempt < max_retries:
                        attempt += 1
                        total_retries += 1
                        self._sleep(
                            compute_backoff_seconds(attempt, err.retry_after_seconds)
                        )
                        continue
                    self._update_catalog_from_error(current, err)
                    break

            excluded.add(current.metadata.model_id)
            if current.metadata.provider == "freellmapi":
                excluded.update(
                    m.metadata.model_id
                    for m in self.catalog.list_models(provider="freellmapi")
                )
            if not self.settings.enabled:
                assert last_error is not None
                raise last_error

            fallback = self.select_fallback(
                original.metadata.model_id,
                required_capabilities=required_capabilities,
                min_context_tokens=estimate_messages_tokens(bundle.messages),
                excluded_models=excluded,
                benchmark_scores=benchmark_scores,
            )
            if fallback is None:
                assert last_error is not None
                self._record_event(
                    conversation_id=bundle.conversation_id,
                    original=original,
                    replacement=None,
                    failure_class=last_error.failure_class,
                    retry_attempts=total_retries,
                    fallback_decision="no_eligible_fallback",
                    cost_classification=CostClassification.UNKNOWN,
                    execution_result="failed",
                    user_notice=(
                        f"{original.metadata.display_name} failed ({last_error.failure_class.value}) "
                        "and no eligible free/authorized fallback model is available."
                    ),
                )
                raise last_error

            current = fallback
            is_fallback = True

    def execute_stream(
        self,
        *,
        model_id: str,
        bundle: ContextBundle,
        stream_invoker: StreamInvoker,
        required_capabilities: list[str] | None = None,
        benchmark_scores: Mapping[str, float] | None = None,
        controlled_continuation: bool = True,
    ) -> tuple[list[StreamChunk], StreamOutcome]:
        """Stream safely: pre-token failover restarts cleanly; post-token preserves prefix."""
        original = self.catalog.get_model(model_id)
        current = original
        excluded: set[str] = set()
        emitted_chunks: list[StreamChunk] = []
        delivered_parts: list[str] = []
        total_retries = 0
        last_failure_class: FailureClass | None = None
        switch_notice: str | None = None
        failover_event: FailoverEvent | None = None
        is_fallback = False

        while True:
            guard = self._effective_spend_guard(is_fallback=is_fallback)
            cost = guard.authorize(current)
            partial_prefix = "".join(delivered_parts)
            assembled = self.context_assembler.assemble(
                bundle,
                target_context_window=current.metadata.context_window,
                continuation_prefix=partial_prefix or None,
            )

            try:
                for delta in stream_invoker(current, assembled.messages):
                    if delta:
                        delivered_parts.append(delta)
                        emitted_chunks.append(
                            StreamChunk(
                                kind="delta",
                                text=delta,
                                provider=current.metadata.provider,
                                model_id=current.metadata.model_id,
                            )
                        )

                full_text = "".join(delivered_parts)
                failover_occurred = current.metadata.model_id != original.metadata.model_id
                if failover_occurred:
                    failure_for_event = last_failure_class or FailureClass.MODEL_UNAVAILABLE
                    switch_notice = self._build_switch_notice(
                        original, current, failure_for_event, cost
                    )
                    failover_event = self._record_event(
                        conversation_id=bundle.conversation_id,
                        original=original,
                        replacement=current,
                        failure_class=failure_for_event,
                        retry_attempts=total_retries,
                        fallback_decision=(
                            "continued_after_partial" if partial_prefix else "restarted_before_first_token"
                        ),
                        cost_classification=cost,
                        execution_result="completed",
                        user_notice=switch_notice,
                    )

                emitted_chunks.append(
                    StreamChunk(
                        kind="done",
                        provider=current.metadata.provider,
                        model_id=current.metadata.model_id,
                        cost_classification=cost.value,
                    )
                )
                return emitted_chunks, StreamOutcome(
                    provider=current.metadata.provider,
                    model_id=current.metadata.model_id,
                    content=full_text,
                    finish_reason="completed",
                    cost_classification=cost,
                    failover_occurred=failover_occurred,
                    switch_notice=switch_notice,
                    failover_event=failover_event,
                )
            except ProviderError as err:
                last_failure_class = err.failure_class
                self._update_catalog_from_error(current, err)
                excluded.add(current.metadata.model_id)
                if current.metadata.provider == "freellmapi":
                    excluded.update(
                        m.metadata.model_id
                        for m in self.catalog.list_models(provider="freellmapi")
                    )
                has_delivered_text = bool("".join(delivered_parts))

                if has_delivered_text and not controlled_continuation:
                    partial_text = "".join(delivered_parts)
                    notice = (
                        f"{current.metadata.display_name} interrupted after partial output "
                        f"({err.failure_class.value}). Partial response preserved."
                    )
                    failover_event = self._record_event(
                        conversation_id=bundle.conversation_id,
                        original=original,
                        replacement=None,
                        failure_class=err.failure_class,
                        retry_attempts=total_retries,
                        fallback_decision="preserved_partial_no_replay",
                        cost_classification=cost,
                        execution_result="interrupted",
                        user_notice=notice,
                    )
                    emitted_chunks.append(
                        StreamChunk(
                            kind="interrupted",
                            provider=current.metadata.provider,
                            model_id=current.metadata.model_id,
                            notice=notice,
                            partial_preserved=True,
                        )
                    )
                    return emitted_chunks, StreamOutcome(
                        provider=current.metadata.provider,
                        model_id=current.metadata.model_id,
                        content=partial_text,
                        finish_reason="interrupted",
                        cost_classification=cost,
                        failover_occurred=False,
                        switch_notice=notice,
                        failover_event=failover_event,
                    )

                fallback = (
                    self.select_fallback(
                        original.metadata.model_id,
                        required_capabilities=required_capabilities,
                        min_context_tokens=estimate_messages_tokens(bundle.messages),
                        excluded_models=excluded,
                        benchmark_scores=benchmark_scores,
                    )
                    if self.settings.enabled
                    else None
                )
                if fallback is None:
                    partial_text = "".join(delivered_parts)
                    if has_delivered_text:
                        notice = (
                            f"{current.metadata.display_name} interrupted ({err.failure_class.value}). "
                            "Partial output preserved; no eligible fallback available."
                        )
                        failover_event = self._record_event(
                            conversation_id=bundle.conversation_id,
                            original=original,
                            replacement=None,
                            failure_class=err.failure_class,
                            retry_attempts=total_retries,
                            fallback_decision="interrupted_no_eligible_fallback",
                            cost_classification=cost,
                            execution_result="interrupted",
                            user_notice=notice,
                        )
                        emitted_chunks.append(
                            StreamChunk(
                                kind="interrupted",
                                provider=current.metadata.provider,
                                model_id=current.metadata.model_id,
                                notice=notice,
                                partial_preserved=True,
                            )
                        )
                        return emitted_chunks, StreamOutcome(
                            provider=current.metadata.provider,
                            model_id=current.metadata.model_id,
                            content=partial_text,
                            finish_reason="interrupted",
                            cost_classification=cost,
                            failover_occurred=False,
                            switch_notice=notice,
                            failover_event=failover_event,
                        )
                    raise

                next_cost = self._effective_spend_guard(is_fallback=True).authorize(fallback)
                notice = self._build_switch_notice(original, fallback, err.failure_class, next_cost)
                emitted_chunks.append(
                    StreamChunk(
                        kind="switch",
                        provider=fallback.metadata.provider,
                        model_id=fallback.metadata.model_id,
                        notice=notice,
                        cost_classification=next_cost.value,
                        partial_preserved=has_delivered_text,
                    )
                )
                current = fallback
                is_fallback = True

    def iter_stream(
        self,
        *,
        model_id: str,
        bundle: ContextBundle,
        stream_invoker: StreamInvoker,
        cancel_event: threading.Event | None = None,
        required_capabilities: list[str] | None = None,
        benchmark_scores: Mapping[str, float] | None = None,
        controlled_continuation: bool = True,
        outcome_holder: dict[str, StreamOutcome] | None = None,
        routed_via_resolver: Callable[[], str | None] | None = None,
    ) -> Iterator[StreamChunk]:
        """Incremental streaming generator supporting real cancellation and live failover."""
        original = self.catalog.get_model(model_id)
        current = original
        excluded: set[str] = set()
        delivered_parts: list[str] = []
        total_retries = 0
        last_failure_class: FailureClass | None = None
        switch_notice: str | None = None
        failover_event: FailoverEvent | None = None
        is_fallback = False

        def _store(outcome: StreamOutcome) -> None:
            if outcome_holder is not None:
                outcome_holder["outcome"] = outcome

        while True:
            guard = self._effective_spend_guard(is_fallback=is_fallback)
            cost = guard.authorize(current)

            if cancel_event is not None and cancel_event.is_set():
                partial = "".join(delivered_parts)
                _store(
                    StreamOutcome(
                        provider=current.metadata.provider,
                        model_id=current.metadata.model_id,
                        content=partial,
                        finish_reason="cancelled",
                        cost_classification=cost,
                        failover_occurred=current.metadata.model_id != original.metadata.model_id,
                        switch_notice="Generation stopped.",
                        failover_event=failover_event,
                    )
                )
                yield StreamChunk(
                    kind="cancelled",
                    provider=current.metadata.provider,
                    model_id=current.metadata.model_id,
                    notice="Generation stopped.",
                    partial_preserved=bool(partial),
                )
                return

            partial_prefix = "".join(delivered_parts)
            assembled = self.context_assembler.assemble(
                bundle,
                target_context_window=current.metadata.context_window,
                continuation_prefix=partial_prefix or None,
            )

            try:
                raw_iter = iter(stream_invoker(current, assembled.messages))
                try:
                    for delta in raw_iter:
                        if cancel_event is not None and cancel_event.is_set():
                            close_fn = getattr(raw_iter, "close", None)
                            if callable(close_fn):
                                close_fn()
                            partial = "".join(delivered_parts)
                            _store(
                                StreamOutcome(
                                    provider=current.metadata.provider,
                                    model_id=current.metadata.model_id,
                                    content=partial,
                                    finish_reason="cancelled",
                                    cost_classification=cost,
                                    failover_occurred=current.metadata.model_id != original.metadata.model_id,
                                    switch_notice="Generation stopped.",
                                    failover_event=failover_event,
                                )
                            )
                            yield StreamChunk(
                                kind="cancelled",
                                provider=current.metadata.provider,
                                model_id=current.metadata.model_id,
                                notice="Generation stopped.",
                                partial_preserved=bool(partial),
                            )
                            return

                        if delta:
                            delivered_parts.append(delta)
                            yield StreamChunk(
                                kind="delta",
                                text=delta,
                                provider=current.metadata.provider,
                                model_id=current.metadata.model_id,
                            )
                finally:
                    close_fn = getattr(raw_iter, "close", None)
                    if callable(close_fn):
                        close_fn()

                if cancel_event is not None and cancel_event.is_set():
                    partial = "".join(delivered_parts)
                    _store(
                        StreamOutcome(
                            provider=current.metadata.provider,
                            model_id=current.metadata.model_id,
                            content=partial,
                            finish_reason="cancelled",
                            cost_classification=cost,
                            failover_occurred=current.metadata.model_id != original.metadata.model_id,
                            switch_notice="Generation stopped.",
                            failover_event=failover_event,
                        )
                    )
                    yield StreamChunk(
                        kind="cancelled",
                        provider=current.metadata.provider,
                        model_id=current.metadata.model_id,
                        notice="Generation stopped.",
                        partial_preserved=bool(partial),
                    )
                    return

                full_text = "".join(delivered_parts)
                failover_occurred = current.metadata.model_id != original.metadata.model_id
                if failover_occurred:
                    failure_for_event = last_failure_class or FailureClass.MODEL_UNAVAILABLE
                    switch_notice = self._build_switch_notice(
                        original, current, failure_for_event, cost
                    )
                    failover_event = self._record_event(
                        conversation_id=bundle.conversation_id,
                        original=original,
                        replacement=current,
                        failure_class=failure_for_event,
                        retry_attempts=total_retries,
                        fallback_decision=(
                            "continued_after_partial" if partial_prefix else "restarted_before_first_token"
                        ),
                        cost_classification=cost,
                        execution_result="completed",
                        user_notice=switch_notice,
                    )

                routed_via = routed_via_resolver() if routed_via_resolver else None
                _store(
                    StreamOutcome(
                        provider=current.metadata.provider,
                        model_id=current.metadata.model_id,
                        content=full_text,
                        finish_reason="completed",
                        cost_classification=cost,
                        failover_occurred=failover_occurred,
                        switch_notice=switch_notice,
                        failover_event=failover_event,
                        routed_via=routed_via,
                    )
                )
                yield StreamChunk(
                    kind="done",
                    provider=current.metadata.provider,
                    model_id=current.metadata.model_id,
                    cost_classification=cost.value,
                    routed_via=routed_via,
                )
                return

            except ProviderError as err:
                if cancel_event is not None and cancel_event.is_set():
                    partial = "".join(delivered_parts)
                    _store(
                        StreamOutcome(
                            provider=current.metadata.provider,
                            model_id=current.metadata.model_id,
                            content=partial,
                            finish_reason="cancelled",
                            cost_classification=cost,
                            failover_occurred=current.metadata.model_id != original.metadata.model_id,
                            switch_notice="Generation stopped.",
                            failover_event=failover_event,
                        )
                    )
                    yield StreamChunk(
                        kind="cancelled",
                        provider=current.metadata.provider,
                        model_id=current.metadata.model_id,
                        notice="Generation stopped.",
                        partial_preserved=bool(partial),
                    )
                    return

                last_failure_class = err.failure_class
                self._update_catalog_from_error(current, err)
                excluded.add(current.metadata.model_id)
                has_delivered_text = bool("".join(delivered_parts))

                if has_delivered_text and not controlled_continuation:
                    partial_text = "".join(delivered_parts)
                    notice = (
                        f"{current.metadata.display_name} interrupted after partial output "
                        f"({err.failure_class.value}). Partial response preserved."
                    )
                    failover_event = self._record_event(
                        conversation_id=bundle.conversation_id,
                        original=original,
                        replacement=None,
                        failure_class=err.failure_class,
                        retry_attempts=total_retries,
                        fallback_decision="preserved_partial_no_replay",
                        cost_classification=cost,
                        execution_result="interrupted",
                        user_notice=notice,
                    )
                    _store(
                        StreamOutcome(
                            provider=current.metadata.provider,
                            model_id=current.metadata.model_id,
                            content=partial_text,
                            finish_reason="interrupted",
                            cost_classification=cost,
                            failover_occurred=False,
                            switch_notice=notice,
                            failover_event=failover_event,
                        )
                    )
                    yield StreamChunk(
                        kind="interrupted",
                        provider=current.metadata.provider,
                        model_id=current.metadata.model_id,
                        notice=notice,
                        partial_preserved=True,
                    )
                    return

                fallback = (
                    self.select_fallback(
                        original.metadata.model_id,
                        required_capabilities=required_capabilities,
                        min_context_tokens=estimate_messages_tokens(bundle.messages),
                        excluded_models=excluded,
                        benchmark_scores=benchmark_scores,
                    )
                    if self.settings.enabled
                    else None
                )
                if fallback is None:
                    partial_text = "".join(delivered_parts)
                    if has_delivered_text:
                        notice = (
                            f"{current.metadata.display_name} interrupted ({err.failure_class.value}). "
                            "Partial output preserved; no eligible fallback available."
                        )
                        failover_event = self._record_event(
                            conversation_id=bundle.conversation_id,
                            original=original,
                            replacement=None,
                            failure_class=err.failure_class,
                            retry_attempts=total_retries,
                            fallback_decision="interrupted_no_eligible_fallback",
                            cost_classification=cost,
                            execution_result="interrupted",
                            user_notice=notice,
                        )
                        _store(
                            StreamOutcome(
                                provider=current.metadata.provider,
                                model_id=current.metadata.model_id,
                                content=partial_text,
                                finish_reason="interrupted",
                                cost_classification=cost,
                                failover_occurred=False,
                                switch_notice=notice,
                                failover_event=failover_event,
                            )
                        )
                        yield StreamChunk(
                            kind="interrupted",
                            provider=current.metadata.provider,
                            model_id=current.metadata.model_id,
                            notice=notice,
                            partial_preserved=True,
                        )
                        return
                    raise

                next_cost = self._effective_spend_guard(is_fallback=True).authorize(fallback)
                notice = self._build_switch_notice(original, fallback, err.failure_class, next_cost)
                yield StreamChunk(
                    kind="switch",
                    provider=fallback.metadata.provider,
                    model_id=fallback.metadata.model_id,
                    notice=notice,
                    cost_classification=next_cost.value,
                    partial_preserved=has_delivered_text,
                )
                current = fallback
                is_fallback = True
