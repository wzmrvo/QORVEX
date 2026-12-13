from collections.abc import Iterator
from contextlib import asynccontextmanager
import json
import logging
import os
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from qorvex_core.app.auth import AuthError, AuthService, AuthenticatedUser, SlidingWindowRateLimiter
from qorvex_core.app.catalog.models import AccessStatus, ProviderId
from qorvex_core.app.catalog.registry import ModelCatalog
from qorvex_core.app.database.repository import ConversationRepository
from qorvex_core.app.documents import (
    DocumentValidationError,
    analyze_spreadsheet_data,
    export_document,
    generate_study_materials,
    parse_document,
)
from qorvex_core.app.knowledge import ObsidianVaultService
from qorvex_core.app.orchestration.context import ContextAssembler, ContextBundle
from qorvex_core.app.orchestration.errors import ProviderError, redact_secrets
from qorvex_core.app.orchestration.failover import FailoverEvent, FailoverOrchestrator, FailoverSettings
from qorvex_core.app.orchestration.spend_guard import SpendGuard, SpendPolicy, SpendPolicyViolation
from qorvex_core.app.providers.manager import ProviderManager
from qorvex_core.app.providers.types import Message, ProviderResponse
from qorvex_core.app.storage import StateStore

logger = logging.getLogger("qorvex.api")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GENERATED_ROOT = PROJECT_ROOT / "generated"

DEFAULT_MODEL_BY_PROVIDER: dict[str, str] = {
    "openai": "gpt-6.2-sol",
    "anthropic": "claude-sonnet-5-5",
    "gemini": "gemini-3.8-flash",
}


# ==========================================
# CORE SERVICES
# ==========================================

provider_manager = ProviderManager()
conversation_repository = ConversationRepository()
model_catalog = ModelCatalog()
failover_settings = FailoverSettings()
failover_events: list[FailoverEvent] = []
auth_service = AuthService()
state_store = StateStore()
vault_service = ObsidianVaultService()
rate_limiter = SlidingWindowRateLimiter(max_requests=120, window_seconds=60)


# ==========================================
# LIFECYCLE & APP
# ==========================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        provider_manager.close()
        auth_service.close()
        state_store.close()


app = FastAPI(
    title="QORVEX API",
    description="Central API for the QORVEX AI ecosystem",
    version="0.4.0",
    lifespan=lifespan,
)


def _cors_origins() -> list[str]:
    raw = os.getenv("QORVEX_CORS_ORIGINS", "").strip()
    if raw:
        return [origin.strip() for origin in raw.split(",") if origin.strip()]
    return [
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


# ==========================================
# AUTH & RATE LIMIT DEPENDENCIES
# ==========================================

def _extract_bearer(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(status_code=401, detail="Authentication required.")
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(status_code=401, detail="Invalid authorization header.")
    return parts[1].strip()


def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
) -> AuthenticatedUser:
    token = _extract_bearer(authorization)
    try:
        user = auth_service.verify_token(token)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    allowed, retry_after = rate_limiter.check(f"user:{user.user_id}")
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Retry after {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )
    return user


def _enforce_ip_rate_limit(request: Request, scope: str = "public", limit: int = 30) -> None:
    ip = request.client.host if request.client else "unknown"
    allowed, retry_after = rate_limiter.check(f"{scope}:{ip}", limit=limit)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many requests. Retry after {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )


def _load_user_settings(user_id: str) -> tuple[FailoverSettings, dict[str, Any]]:
    stored = state_store.get_user_settings(user_id)
    if not stored:
        return FailoverSettings(), {
            "allow_paid_requests": False,
            "allow_unverified_free": False,
            "send_vault_context": True,
        }
    fo_raw = stored.get("failover") or {}
    priv_raw = stored.get("privacy") or {}
    settings = FailoverSettings(
        enabled=bool(fo_raw.get("enabled", True)),
        allow_cross_provider=bool(fo_raw.get("allow_cross_provider", True)),
        allow_paid_fallback=bool(fo_raw.get("allow_paid_fallback", False)),
        preferred_providers=list(fo_raw.get("preferred_providers") or ["gemini", "openai", "anthropic"]),
        preferred_models=list(fo_raw.get("preferred_models") or []),
        min_capabilities=list(fo_raw.get("min_capabilities") or []),
        max_transient_retries=int(fo_raw.get("max_transient_retries", 2)),
    )
    privacy = {
        "allow_paid_requests": bool(priv_raw.get("allow_paid_requests", False)),
        "allow_unverified_free": bool(priv_raw.get("allow_unverified_free", False)),
        "send_vault_context": bool(priv_raw.get("send_vault_context", True)),
    }
    return settings, privacy


# ==========================================
# REQUEST & RESPONSE SCHEMAS
# ==========================================

class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=8, max_length=200)
    display_name: str | None = Field(default=None, max_length=100)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class RecoverRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    provider: str = Field(min_length=1)
    model_id: str | None = None
    conversation_id: str | None = None
    project_id: str | None = None


class ChatResponse(BaseModel):
    provider: str
    model_id: str
    response: str
    conversation_id: str
    cost_classification: str
    failover_occurred: bool = False
    switch_notice: str | None = None
    failover_event: dict[str, Any] | None = None


class ConversationCreateRequest(BaseModel):
    title: str = Field(default="New Conversation", min_length=1, max_length=200)
    project_id: str | None = None
    active_provider: str | None = None
    active_model: str | None = None


class ConversationUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    archived: bool | None = None
    project_id: str | None = None
    active_provider: str | None = None
    active_model: str | None = None


CapabilityName = Literal[
    "streaming",
    "tools",
    "structured_output",
    "vision",
    "reasoning",
    "coding",
]


class FailoverSettingsUpdateRequest(BaseModel):
    enabled: bool | None = None
    allow_cross_provider: bool | None = None
    allow_paid_fallback: bool | None = None
    preferred_providers: list[ProviderId] | None = None
    preferred_models: list[str] | None = None
    min_capabilities: list[CapabilityName] | None = None
    max_transient_retries: int | None = Field(default=None, ge=0, le=5)


class PrivacySettingsUpdateRequest(BaseModel):
    allow_paid_requests: bool | None = None
    allow_unverified_free: bool | None = None
    send_vault_context: bool | None = None


class ProjectCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)


class MemoryCreateRequest(BaseModel):
    scope: Literal["global", "project", "procedure", "decision"] = "global"
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10000)
    project_id: str | None = None
    status: Literal["candidate", "approved", "rejected"] = "candidate"


class MemoryUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=10000)
    status: Literal["candidate", "approved", "rejected"] | None = None


class StudyGenerateRequest(BaseModel):
    mode: str = Field(default="reviewer", min_length=2, max_length=50)
    use_ai: bool = False
    model_id: str | None = None


class DocumentExportRequest(BaseModel):
    format: Literal["pdf", "docx", "xlsx", "csv", "pptx", "md", "txt"]
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=200000)
    structured_data: list[dict[str, Any]] | None = None
    revision: int = Field(default=1, ge=1)


class FeedbackCreateRequest(BaseModel):
    category: str = Field(default="general", max_length=50)
    message: str = Field(min_length=3, max_length=4000)


# ==========================================
# HEALTH, READINESS & PROVIDERS
# ==========================================

@app.get("/api/health")
def health_check():
    return {
        "status": "online",
        "application": "QORVEX API",
        "version": "0.4.0",
    }


@app.get("/api/ready")
def readiness_check():
    provider_status = {
        p.provider: {
            "configured": model_catalog.check_configuration(p.provider),
            "free_tier_available": p.free_tier_available,
        }
        for p in model_catalog.list_providers()
    }
    return {
        "status": "ready",
        "auth_configured": auth_service.is_configured(),
        "providers": provider_status,
        "deferred": ["local_ai_ollama", "local_ai_llamacpp", "offline_mode", "meta_live_generation"],
    }


@app.get("/api/providers")
def list_providers():
    return {"providers": provider_manager.list_providers()}


@app.get("/api/catalog")
def get_model_catalog(provider: str | None = None, family: str | None = None):
    try:
        model_catalog.refresh_access_states()
        providers = [p.to_dict() for p in model_catalog.list_providers()]
        models = [m.to_dict() for m in model_catalog.list_models(provider=provider, family=family)]
        return {"providers": providers, "models": models}
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error))


@app.get("/api/catalog/{provider}")
def get_provider_catalog(provider: str):
    try:
        model_catalog.refresh_access_states()
        definition = model_catalog.get_provider_definition(provider)
        models = [m.to_dict() for m in model_catalog.list_models(provider=provider)]
        return {"provider": definition.to_dict(), "models": models}
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error))


# ==========================================
# AUTHENTICATION
# ==========================================

@app.post("/api/auth/register")
def register_user(request: RegisterRequest, req: Request):
    _enforce_ip_rate_limit(req, scope="auth", limit=20)
    try:
        return auth_service.register(request.email, request.password, request.display_name)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/api/auth/login")
def login_user(request: LoginRequest, req: Request):
    _enforce_ip_rate_limit(req, scope="auth", limit=30)
    try:
        return auth_service.login(request.email, request.password)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/api/auth/recover")
def recover_password(request: RecoverRequest, req: Request):
    _enforce_ip_rate_limit(req, scope="auth", limit=10)
    try:
        auth_service.recover_password(request.email)
        return {"message": "If an account exists for that email, recovery instructions were sent."}
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/api/auth/logout")
def logout_user(
    user: AuthenticatedUser = Depends(get_current_user),
    authorization: str | None = Header(default=None),
):
    token = _extract_bearer(authorization)
    auth_service.logout(token)
    return {"message": "Signed out.", "user_id": user.user_id}


@app.get("/api/auth/me")
def get_me(user: AuthenticatedUser = Depends(get_current_user)):
    return {
        "user_id": user.user_id,
        "email": user.email,
        "created_at": user.created_at,
        "beta_notice": "QORVEX is in controlled beta. AI outputs may contain errors; verify critical work.",
    }


@app.delete("/api/auth/account-data")
def delete_my_account_data(user: AuthenticatedUser = Depends(get_current_user)):
    for conv in state_store.list_conversations_meta(user.user_id, include_archived=True):
        try:
            conversation_repository.delete_conversation(conv["conversation_id"])
        except Exception:
            logger.warning("Could not delete remote conversation %s", conv["conversation_id"])
    counts = state_store.delete_all_user_data(user.user_id)
    return {"message": "All user operational data deleted.", "deleted": counts}


# ==========================================
# SETTINGS, USAGE & FAILOVER OBSERVABILITY
# ==========================================

@app.get("/api/settings/failover")
def get_failover_settings(user: AuthenticatedUser = Depends(get_current_user)):
    settings, _ = _load_user_settings(user.user_id)
    return settings.to_dict()


@app.patch("/api/settings/failover")
def update_failover_settings(
    request: FailoverSettingsUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    settings, privacy = _load_user_settings(user.user_id)
    if request.enabled is not None:
        settings.enabled = request.enabled
    if request.allow_cross_provider is not None:
        settings.allow_cross_provider = request.allow_cross_provider
    if request.allow_paid_fallback is not None:
        settings.allow_paid_fallback = request.allow_paid_fallback
    if request.preferred_providers is not None:
        settings.preferred_providers = list(request.preferred_providers)
    if request.preferred_models is not None:
        settings.preferred_models = [m.strip() for m in request.preferred_models if m.strip()]
    if request.min_capabilities is not None:
        settings.min_capabilities = list(request.min_capabilities)
    if request.max_transient_retries is not None:
        settings.max_transient_retries = request.max_transient_retries
    state_store.save_user_settings(user.user_id, failover=settings.to_dict(), privacy=privacy)
    return settings.to_dict()


@app.get("/api/settings/privacy")
def get_privacy_settings(user: AuthenticatedUser = Depends(get_current_user)):
    _, privacy = _load_user_settings(user.user_id)
    return privacy


@app.patch("/api/settings/privacy")
def update_privacy_settings(
    request: PrivacySettingsUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    settings, privacy = _load_user_settings(user.user_id)
    if request.allow_paid_requests is not None:
        privacy["allow_paid_requests"] = request.allow_paid_requests
    if request.allow_unverified_free is not None:
        privacy["allow_unverified_free"] = request.allow_unverified_free
    if request.send_vault_context is not None:
        privacy["send_vault_context"] = request.send_vault_context
    state_store.save_user_settings(user.user_id, failover=settings.to_dict(), privacy=privacy)
    return privacy


@app.get("/api/failover/events")
def list_failover_events(
    conversation_id: str | None = None,
    user: AuthenticatedUser = Depends(get_current_user),
):
    return {
        "events": state_store.list_failover_events(
            user.user_id,
            conversation_id=conversation_id,
        )
    }


@app.get("/api/usage")
def get_usage(user: AuthenticatedUser = Depends(get_current_user)):
    return state_store.get_usage_summary(user.user_id)


# ==========================================
# CONVERSATION MANAGEMENT (USER-ISOLATED)
# ==========================================

@app.post("/api/conversations")
def create_conversation(
    request: ConversationCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        conversation = conversation_repository.create_conversation(request.title.strip())
        if not conversation:
            raise HTTPException(status_code=500, detail="Failed to create conversation.")
        meta = state_store.upsert_conversation_meta(
            conversation_id=conversation["id"],
            user_id=user.user_id,
            title=conversation["title"],
            project_id=request.project_id,
            active_provider=request.active_provider,
            active_model=request.active_model,
        )
        return {**conversation, **meta, "id": conversation["id"]}
    except HTTPException:
        raise
    except Exception:
        logger.exception("Conversation creation failed")
        raise HTTPException(status_code=500, detail="Conversation creation failed.")


@app.get("/api/conversations")
def list_conversations(
    q: str = "",
    include_archived: bool = False,
    user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        items = state_store.list_conversations_meta(
            user.user_id,
            query=q,
            include_archived=include_archived,
        )
        return {"conversations": items}
    except Exception:
        logger.exception("Failed to retrieve conversations")
        raise HTTPException(status_code=500, detail="Failed to retrieve conversations.")


@app.get("/api/conversations/{conversation_id}")
def get_conversation(
    conversation_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        meta = state_store.get_conversation_meta(user.user_id, conversation_id)
        if not meta:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        conversation = conversation_repository.get_conversation(conversation_id)
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found.")

        messages = conversation_repository.list_messages(conversation_id)
        meta_map = state_store.get_message_meta_map(user.user_id, conversation_id)
        enriched = []
        for msg in messages:
            m_meta = meta_map.get(msg["id"], {})
            enriched.append(
                {
                    **msg,
                    "model_id": m_meta.get("model_id"),
                    "cost_classification": m_meta.get("cost_classification"),
                }
            )
        return {
            "conversation": {**conversation, **meta, "id": conversation["id"]},
            "messages": enriched,
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to retrieve conversation %s", conversation_id)
        raise HTTPException(status_code=500, detail="Failed to retrieve conversation.")


@app.patch("/api/conversations/{conversation_id}")
def update_conversation(
    conversation_id: str,
    request: ConversationUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        existing = state_store.get_conversation_meta(user.user_id, conversation_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        conversation = None
        if request.title is not None:
            conversation = conversation_repository.rename_conversation(
                conversation_id,
                request.title,
            )
            if not conversation:
                raise HTTPException(status_code=404, detail="Conversation not found.")
        else:
            conversation = conversation_repository.get_conversation(conversation_id) or {}

        meta = state_store.upsert_conversation_meta(
            conversation_id=conversation_id,
            user_id=user.user_id,
            title=request.title.strip() if request.title else existing["title"],
            project_id=request.project_id,
            active_provider=request.active_provider,
            active_model=request.active_model,
            archived=request.archived,
        )
        return {**conversation, **meta, "id": conversation_id}
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to update conversation %s", conversation_id)
        raise HTTPException(status_code=500, detail="Failed to update conversation.")


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        meta = state_store.get_conversation_meta(user.user_id, conversation_id)
        if not meta:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        deleted = conversation_repository.delete_conversation(conversation_id)
        state_store.delete_conversation_meta(user.user_id, conversation_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {
            "message": "Conversation deleted successfully.",
            "conversation_id": conversation_id,
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to delete conversation %s", conversation_id)
        raise HTTPException(status_code=500, detail="Failed to delete conversation.")


# ==========================================
# SHARED CONTEXT & ORCHESTRATED AI CHAT
# ==========================================

def _resolve_target_model(provider_name: str, requested_model: str | None) -> str:
    if requested_model and requested_model.strip():
        mid = requested_model.strip()
        avail = model_catalog.get_model(mid)
        if avail.metadata.provider != provider_name:
            raise ValueError(f"Model '{mid}' does not belong to provider '{provider_name}'.")
        return mid
    return DEFAULT_MODEL_BY_PROVIDER[provider_name]


def _build_context_bundle(
    *,
    user_id: str,
    conversation_id: str,
    project_id: str | None,
    latest_query: str,
    history: list[dict[str, Any]],
    include_vault: bool,
) -> ContextBundle:
    messages: list[Message] = [
        {"role": msg["role"], "content": msg["content"]}
        for msg in history
    ]
    global_mems = [
        f"{m['title']}: {m['content']}"
        for m in state_store.list_memories(user_id, scope="global", status="approved")[:6]
    ]
    proj_mems: list[str] = []
    if project_id:
        proj_mems = [
            f"{m['title']}: {m['content']}"
            for m in state_store.list_memories(user_id, project_id=project_id, status="approved")[:6]
        ]
    notes = vault_service.retrieve_relevant(latest_query, limit=2) if include_vault else []
    return ContextBundle(
        conversation_id=conversation_id,
        project_id=project_id,
        messages=messages,
        approved_user_memory=global_mems,
        project_memory=proj_mems,
        obsidian_notes=notes,
    )


def _prepare_chat_turn(user: AuthenticatedUser, request: ChatRequest):
    message = request.message.strip()
    provider_name = request.provider.strip().lower()
    if not message:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    if not provider_name:
        raise HTTPException(status_code=400, detail="Provider cannot be empty.")
    if provider_name not in provider_manager.list_providers():
        raise HTTPException(status_code=404, detail=f"Provider '{provider_name}' is not registered.")

    try:
        model_id = _resolve_target_model(provider_name, request.model_id)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    project_id = request.project_id
    if project_id and not state_store.get_project(user.user_id, project_id):
        raise HTTPException(status_code=404, detail="Project not found.")

    if request.conversation_id:
        meta = state_store.get_conversation_meta(user.user_id, request.conversation_id)
        if not meta:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        conv = conversation_repository.get_conversation(request.conversation_id)
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        conversation_id = request.conversation_id
        if project_id is None:
            project_id = meta.get("project_id")
    else:
        title = message[:60].strip() + ("..." if len(message) > 60 else "")
        conv = conversation_repository.create_conversation(title)
        if not conv:
            raise RuntimeError("Failed to create conversation.")
        conversation_id = conv["id"]
        state_store.upsert_conversation_meta(
            conversation_id=conversation_id,
            user_id=user.user_id,
            title=title,
            project_id=project_id,
            active_provider=provider_name,
            active_model=model_id,
        )

    user_msg = conversation_repository.add_message(
        conversation_id=conversation_id,
        role="user",
        content=message,
        provider=provider_name,
    )
    if user_msg:
        state_store.record_message_meta(
            message_id=user_msg["id"],
            conversation_id=conversation_id,
            user_id=user.user_id,
            provider=provider_name,
            model_id=model_id,
        )

    history = conversation_repository.list_messages(conversation_id)
    user_settings, privacy = _load_user_settings(user.user_id)
    model_catalog.refresh_access_states()
    bundle = _build_context_bundle(
        user_id=user.user_id,
        conversation_id=conversation_id,
        project_id=project_id,
        latest_query=message,
        history=history,
        include_vault=privacy["send_vault_context"],
    )
    orchestrator = FailoverOrchestrator(
        catalog=model_catalog,
        spend_guard=SpendGuard(
            SpendPolicy(
                allow_paid_requests=privacy["allow_paid_requests"],
                allow_unverified_free=privacy["allow_unverified_free"],
            )
        ),
        context_assembler=ContextAssembler(),
        settings=user_settings,
    )
    return conversation_id, project_id, model_id, bundle, orchestrator


@app.post("/api/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        conversation_id, project_id, model_id, bundle, orchestrator = _prepare_chat_turn(user, request)

        def _invoke(avail, assembled_messages: list[Message]) -> ProviderResponse:
            adapter = provider_manager.get_provider(avail.metadata.provider)
            return adapter.generate(
                assembled_messages,
                options={"model": avail.metadata.model_id},
            )

        outcome = await run_in_threadpool(
            orchestrator.execute,
            model_id=model_id,
            bundle=bundle,
            invoker=_invoke,
        )

        reply_text = outcome.response["content"]
        assistant_msg = conversation_repository.add_message(
            conversation_id=conversation_id,
            role="assistant",
            content=reply_text,
            provider=outcome.provider,
        )
        usage = outcome.response.get("usage") or {}
        if assistant_msg:
            state_store.record_message_meta(
                message_id=assistant_msg["id"],
                conversation_id=conversation_id,
                user_id=user.user_id,
                provider=outcome.provider,
                model_id=outcome.model_id,
                cost_classification=outcome.cost_classification.value,
                input_tokens=int(usage.get("input_tokens") or 0),
                output_tokens=int(usage.get("output_tokens") or 0),
            )
        state_store.record_usage(
            user_id=user.user_id,
            provider=outcome.provider,
            model_id=outcome.model_id,
            cost_classification=outcome.cost_classification.value,
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
        )
        state_store.upsert_conversation_meta(
            conversation_id=conversation_id,
            user_id=user.user_id,
            title="",
            project_id=project_id,
            active_provider=outcome.provider,
            active_model=outcome.model_id,
        )
        ev_dict = outcome.failover_event.to_dict() if outcome.failover_event else None
        if ev_dict:
            state_store.record_failover_event(user.user_id, ev_dict)

        return ChatResponse(
            provider=outcome.provider,
            model_id=outcome.model_id,
            response=reply_text,
            conversation_id=conversation_id,
            cost_classification=outcome.cost_classification.value,
            failover_occurred=outcome.failover_occurred,
            switch_notice=outcome.switch_notice,
            failover_event=ev_dict,
        )
    except HTTPException:
        raise
    except SpendPolicyViolation as error:
        raise HTTPException(status_code=402, detail=str(error))
    except ProviderError as error:
        logger.warning("Provider failure: %s (%s)", error.failure_class.value, redact_secrets(str(error)))
        raise HTTPException(status_code=502, detail=error.sanitized_message)
    except RuntimeError:
        logger.exception("AI provider request failed")
        raise HTTPException(status_code=502, detail="AI provider request failed.")
    except Exception:
        logger.exception("Chat operation failed")
        raise HTTPException(status_code=500, detail="Chat operation failed.")


@app.post("/api/chat/stream")
def chat_stream(
    request: ChatRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    conversation_id, project_id, model_id, bundle, orchestrator = _prepare_chat_turn(user, request)

    def event_stream() -> Iterator[str]:
        def _stream_invoke(avail, assembled_messages: list[Message]):
            adapter = provider_manager.get_provider(avail.metadata.provider)
            return adapter.stream(
                assembled_messages,
                options={"model": avail.metadata.model_id},
            )

        try:
            chunks, outcome = orchestrator.execute_stream(
                model_id=model_id,
                bundle=bundle,
                stream_invoker=_stream_invoke,
            )
            for chunk in chunks:
                payload = {
                    "kind": chunk.kind,
                    "text": chunk.text,
                    "provider": chunk.provider,
                    "model_id": chunk.model_id,
                    "notice": chunk.notice,
                    "cost_classification": chunk.cost_classification,
                    "partial_preserved": chunk.partial_preserved,
                    "conversation_id": conversation_id,
                }
                yield f"data: {json.dumps(payload)}\n\n"

            if outcome.content.strip():
                assistant_msg = conversation_repository.add_message(
                    conversation_id=conversation_id,
                    role="assistant",
                    content=outcome.content,
                    provider=outcome.provider,
                )
                if assistant_msg:
                    state_store.record_message_meta(
                        message_id=assistant_msg["id"],
                        conversation_id=conversation_id,
                        user_id=user.user_id,
                        provider=outcome.provider,
                        model_id=outcome.model_id,
                        cost_classification=outcome.cost_classification.value,
                    )
            state_store.record_usage(
                user_id=user.user_id,
                provider=outcome.provider,
                model_id=outcome.model_id,
                cost_classification=outcome.cost_classification.value,
            )
            state_store.upsert_conversation_meta(
                conversation_id=conversation_id,
                user_id=user.user_id,
                title="",
                project_id=project_id,
                active_provider=outcome.provider,
                active_model=outcome.model_id,
            )
            if outcome.failover_event:
                state_store.record_failover_event(user.user_id, outcome.failover_event.to_dict())
        except SpendPolicyViolation as exc:
            yield f"data: {json.dumps({'kind': 'error', 'detail': str(exc), 'conversation_id': conversation_id})}\n\n"
        except ProviderError as exc:
            yield f"data: {json.dumps({'kind': 'error', 'detail': exc.sanitized_message, 'conversation_id': conversation_id})}\n\n"
        except Exception:
            logger.exception("Streaming chat failed")
            yield f"data: {json.dumps({'kind': 'error', 'detail': 'Streaming failed.', 'conversation_id': conversation_id})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ==========================================
# PROJECTS, SHARED MEMORY & OBSIDIAN VAULT
# ==========================================

@app.get("/api/projects")
def list_projects(user: AuthenticatedUser = Depends(get_current_user)):
    return {"projects": state_store.list_projects(user.user_id)}


@app.post("/api/projects")
def create_project(
    request: ProjectCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    return state_store.create_project(user.user_id, request.name, request.description)


@app.delete("/api/projects/{project_id}")
def delete_project(
    project_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not state_store.delete_project(user.user_id, project_id):
        raise HTTPException(status_code=404, detail="Project not found.")
    return {"message": "Project deleted.", "project_id": project_id}


@app.get("/api/memories")
def list_memories(
    scope: str | None = None,
    project_id: str | None = None,
    status: str | None = None,
    user: AuthenticatedUser = Depends(get_current_user),
):
    return {
        "memories": state_store.list_memories(
            user.user_id,
            scope=scope,
            project_id=project_id,
            status=status,
        )
    }


@app.post("/api/memories")
def create_memory(
    request: MemoryCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if request.project_id and not state_store.get_project(user.user_id, request.project_id):
        raise HTTPException(status_code=404, detail="Project not found.")
    return state_store.create_memory(
        user_id=user.user_id,
        scope=request.scope,
        title=request.title,
        content=request.content,
        project_id=request.project_id,
        status=request.status,
    )


@app.patch("/api/memories/{memory_id}")
def update_memory(
    memory_id: str,
    request: MemoryUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    updated = state_store.update_memory(
        user.user_id,
        memory_id,
        title=request.title,
        content=request.content,
        status=request.status,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Memory not found.")
    return updated


@app.delete("/api/memories/{memory_id}")
def delete_memory(
    memory_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not state_store.delete_memory(user.user_id, memory_id):
        raise HTTPException(status_code=404, detail="Memory not found.")
    return {"message": "Memory deleted.", "memory_id": memory_id}


@app.get("/api/vault/notes")
def list_vault_notes(
    q: str = "",
    tag: str = "",
    _user: AuthenticatedUser = Depends(get_current_user),
):
    notes = vault_service.list_notes(query=q, tag=tag)
    return {"notes": [n.to_summary() for n in notes]}


@app.get("/api/vault/notes/{note_name}")
def get_vault_note(
    note_name: str,
    _user: AuthenticatedUser = Depends(get_current_user),
):
    note = vault_service.get_note(note_name)
    if not note:
        raise HTTPException(status_code=404, detail="Vault note not found.")
    return note.to_detail()


# ==========================================
# DOCUMENT INTELLIGENCE
# ==========================================

@app.post("/api/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    project_id: str | None = Form(default=None),
    confidential: bool = Form(default=False),
    user: AuthenticatedUser = Depends(get_current_user),
):
    if project_id and not state_store.get_project(user.user_id, project_id):
        raise HTTPException(status_code=404, detail="Project not found.")
    content = await file.read()
    try:
        parsed = parse_document(file.filename or "upload", content)
    except DocumentValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return state_store.save_document(
        user_id=user.user_id,
        project_id=project_id,
        filename=parsed.filename,
        extension=parsed.extension,
        mime_type=parsed.mime_type,
        size_bytes=parsed.size_bytes,
        sha256=parsed.sha256,
        confidential=confidential,
        status=parsed.status,
        extracted_text=parsed.extracted_text,
        tables=parsed.tables,
        metadata=parsed.metadata,
        warnings=parsed.warnings,
    )


@app.get("/api/documents")
def list_documents(user: AuthenticatedUser = Depends(get_current_user)):
    return {"documents": state_store.list_documents(user.user_id)}


@app.get("/api/documents/{document_id}")
def get_document(
    document_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    doc = state_store.get_document(user.user_id, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return doc


@app.delete("/api/documents/{document_id}")
def delete_document(
    document_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not state_store.delete_document(user.user_id, document_id):
        raise HTTPException(status_code=404, detail="Document not found.")
    return {"message": "Document deleted.", "document_id": document_id}


@app.post("/api/documents/{document_id}/analyze-data")
def analyze_document_data(
    document_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    doc = state_store.get_document(user.user_id, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return analyze_spreadsheet_data(doc.get("tables") or [])


@app.post("/api/documents/{document_id}/generate-study")
async def generate_document_study(
    document_id: str,
    request: StudyGenerateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    doc = state_store.get_document(user.user_id, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    ai_generator = None
    has_training_warning = False
    if request.use_ai and request.model_id:
        try:
            avail = model_catalog.get_model(request.model_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        has_training_warning = bool(avail.metadata.free_tier_data_use_warning)
        _, privacy = _load_user_settings(user.user_id)
        guard = SpendGuard(
            SpendPolicy(
                allow_paid_requests=privacy["allow_paid_requests"],
                allow_unverified_free=privacy["allow_unverified_free"],
            )
        )
        try:
            guard.authorize(avail)
        except SpendPolicyViolation as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc

        adapter = provider_manager.get_provider(avail.metadata.provider)

        def _ai_fn(prompt: str) -> str:
            res = adapter.generate(
                [{"role": "user", "content": prompt}],
                options={"model": avail.metadata.model_id},
            )
            return res.get("content", "")

        ai_generator = _ai_fn

    try:
        result = await run_in_threadpool(
            generate_study_materials,
            title=doc["filename"],
            extracted_text=doc["extracted_text"],
            mode=request.mode,
            ai_generator=ai_generator,
            confidential=bool(doc["confidential"]),
            model_has_training_warning=has_training_warning,
        )
        return result.to_dict()
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=exc.sanitized_message) from exc


@app.post("/api/documents/{document_id}/export")
def export_document_artifact(
    document_id: str,
    request: DocumentExportRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    doc = state_store.get_document(user.user_id, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        artifact = export_document(
            title=request.title,
            content_markdown=request.content,
            fmt=request.format,
            output_dir=GENERATED_ROOT / user.user_id,
            structured_data=request.structured_data,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    saved = state_store.save_generated_file(
        user_id=user.user_id,
        document_id=document_id,
        title=request.title,
        fmt=artifact.format,
        file_path=artifact.file_path,
        size_bytes=artifact.size_bytes,
        revision=request.revision,
    )
    return {
        **saved,
        "download_url": f"/api/generated-files/{saved['id']}/download",
    }


@app.get("/api/generated-files")
def list_generated_files(user: AuthenticatedUser = Depends(get_current_user)):
    files = state_store.list_generated_files(user.user_id)
    return {
        "files": [
            {**f, "download_url": f"/api/generated-files/{f['id']}/download"}
            for f in files
        ]
    }


@app.get("/api/generated-files/{file_id}/download")
def download_generated_file(
    file_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    record = state_store.get_generated_file(user.user_id, file_id)
    if not record:
        raise HTTPException(status_code=404, detail="Generated file not found.")
    resolved = Path(record["file_path"]).resolve()
    allowed_root = (GENERATED_ROOT / user.user_id).resolve()
    if allowed_root not in resolved.parents or not resolved.exists():
        raise HTTPException(status_code=404, detail="Generated file not found on disk.")
    return FileResponse(
        path=str(resolved),
        filename=resolved.name,
    )


# ==========================================
# BETA TRIAL FEEDBACK
# ==========================================

@app.post("/api/feedback")
def submit_feedback(
    request: FeedbackCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    return state_store.create_feedback(user.user_id, request.category, request.message)


@app.get("/api/feedback")
def list_feedback(user: AuthenticatedUser = Depends(get_current_user)):
    return {"feedback": state_store.list_feedback(user.user_id)}
