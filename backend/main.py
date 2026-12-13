from collections.abc import Iterator
from contextlib import asynccontextmanager
import json
import logging
import os
from pathlib import Path
import threading
from typing import Any, Literal
import uuid

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from qorvex_core.app.auth import AuthError, AuthService, AuthenticatedUser, SlidingWindowRateLimiter
from qorvex_core.app.capabilities import (
    ConnectorSecretStore,
    CapabilityRegistry,
    get_available_connector_catalog,
    get_available_plugin_catalog,
    get_available_skill_catalog,
    inspect_local_skill_folder,
    inspect_plugin_upload,
    inspect_skill_upload,
    verify_connector_connection,
)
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
from qorvex_core.app.providers.anthropic_adapter import (
    ANTHROPIC_RATE_LIMITS_URL,
    AnthropicProvider,
)
from qorvex_core.app.providers.env_manager import (
    get_freellmapi_config,
    list_all_provider_key_statuses,
    remove_provider_api_key,
    save_freellmapi_config,
    save_provider_api_key,
)
from qorvex_core.app.providers.freellmapi_adapter import (
    FREELLMAPI_DASHBOARD_URL,
    FreeLLMAPIProvider,
)
from qorvex_core.app.providers.gemini_adapter import GEMINI_RATE_LIMITS_URL, GeminiProvider
from qorvex_core.app.providers.manager import ProviderManager
from qorvex_core.app.providers.openai_adapter import (
    OPENAI_RATE_LIMITS_URL,
    OpenAIProvider,
)
from qorvex_core.app.providers.types import Message, ProviderResponse
from qorvex_core.app.storage import StateStore
from qorvex_core.app.workspace import (
    PROJECT_TEMPLATES,
    WorkspaceNotFoundError,
    WorkspaceSecurityError,
    create_subfolder,
    detect_project_type,
    diff_workspace_file,
    extract_zip_project,
    inspect_workspace_folder,
    inspect_zip_project,
    list_workspace_tree,
    pick_native_folder,
    read_workspace_file,
    validate_workspace_path,
    write_workspace_file,
)

logger = logging.getLogger("qorvex.api")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GENERATED_ROOT = PROJECT_ROOT / "generated"
IMPORTED_PROJECTS_ROOT = PROJECT_ROOT / "data" / "imported_projects"
load_dotenv(PROJECT_ROOT / ".env", override=False)

DEFAULT_MODEL_BY_PROVIDER: dict[str, str] = {
    "openai": "gpt-6.2-sol",
    "anthropic": "claude-sonnet-5-5",
    "gemini": "gemini-3.8-flash",
    "freellmapi": "freellmapi:auto",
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
connector_secrets = ConnectorSecretStore()
rate_limiter = SlidingWindowRateLimiter(max_requests=120, window_seconds=60)


def _get_capability_registry() -> CapabilityRegistry:
    return CapabilityRegistry(state_store, connector_secrets)
gemini_last_verification: dict[str, Any] | None = None
gemini_last_verified_at: str | None = None
provider_last_verifications: dict[str, dict[str, Any] | None] = {
    "openai": None,
    "anthropic": None,
    "freellmapi": None,
}
provider_last_verified_at: dict[str, str | None] = {
    "openai": None,
    "anthropic": None,
    "freellmapi": None,
}
active_streams_lock = threading.Lock()
active_streams: dict[str, dict[str, Any]] = {}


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
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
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
        preferred_providers=list(fo_raw.get("preferred_providers") or ["gemini", "freellmapi", "openai", "anthropic"]),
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
    document_ids: list[str] = Field(default_factory=list)
    workspace_files: list[str] = Field(default_factory=list)
    active_skill_ids: list[str] = Field(default_factory=list)


class ChatResponse(BaseModel):
    provider: str
    model_id: str
    response: str
    conversation_id: str
    cost_classification: str
    routed_via: str | None = None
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
    workspace_path: str = Field(default="", max_length=500)
    instructions: str = Field(default="", max_length=8000)
    pinned: bool = False
    template: str = Field(default="blank", max_length=60)


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    workspace_path: str | None = Field(default=None, max_length=500)
    instructions: str | None = Field(default=None, max_length=8000)
    archived: bool | None = None
    pinned: bool | None = None
    project_type: str | None = Field(default=None, max_length=60)


class FolderInspectRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)


class SkillCreateRequest(BaseModel):
    slug: str | None = Field(default=None, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    instructions: str = Field(min_length=1, max_length=16000)
    supported_tasks: list[str] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    applicable_agents: list[str] = Field(default_factory=lambda: ["openai", "anthropic", "gemini", "freellmapi"])
    scope: Literal["global", "project"] = "global"
    project_id: str | None = None
    enabled: bool = True
    source: str = Field(default="custom", max_length=40)
    scripts_detected: bool = False


class SkillUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    instructions: str | None = Field(default=None, min_length=1, max_length=16000)
    supported_tasks: list[str] | None = None
    required_tools: list[str] | None = None
    applicable_agents: list[str] | None = None
    scope: Literal["global", "project"] | None = None
    project_id: str | None = None
    enabled: bool | None = None


class PluginInstallRequest(BaseModel):
    slug: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    version: str = Field(default="1.0.0", max_length=40)
    author: str = Field(default="QORVEX", max_length=100)
    description: str = Field(default="", max_length=500)
    required_permissions: list[str] = Field(default_factory=list)
    approved_permissions: list[str] = Field(default_factory=list)
    sensitive_permissions: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    tools: list[dict[str, Any]] = Field(default_factory=list)
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = False
    trusted: bool = False
    source: str = Field(default="official", max_length=40)


class PluginUpdateRequest(BaseModel):
    enabled: bool | None = None
    trusted: bool | None = None
    approved_permissions: list[str] | None = None
    config: dict[str, Any] | None = None
    version: str | None = Field(default=None, max_length=40)
    description: str | None = Field(default=None, max_length=500)


class ConnectorCreateRequest(BaseModel):
    slug: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    connector_type: str = Field(min_length=1, max_length=60)
    auth_type: str = Field(default="api_key", max_length=40)
    endpoint_url: str = Field(default="", max_length=500)
    scopes: list[str] = Field(default_factory=list)
    approved_actions: list[str] = Field(default_factory=list)
    available_tools: list[dict[str, Any]] = Field(default_factory=list)
    credential: str | None = Field(default=None, max_length=1000)
    enabled: bool = True


class ConnectorUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    endpoint_url: str | None = Field(default=None, max_length=500)
    scopes: list[str] | None = None
    approved_actions: list[str] | None = None
    credential: str | None = Field(default=None, max_length=1000)
    clear_credential: bool = False
    enabled: bool | None = None


class CapabilityCheckRequest(BaseModel):
    kind: Literal["plugin", "connector"]
    capability_id: str = Field(min_length=1, max_length=100)
    action: str = Field(min_length=1, max_length=120)
    project_id: str | None = None


class TruncateConversationRequest(BaseModel):
    message_id: str = Field(min_length=1, max_length=200)


class CreateFolderRequest(BaseModel):
    parent_path: str = Field(min_length=1, max_length=500)
    folder_name: str = Field(min_length=1, max_length=150)


class ProjectKnowledgeNoteRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=50000)


class WorkspaceFileWriteRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str = Field(max_length=500000)


class ProviderKeyUpdateRequest(BaseModel):
    api_key: str = Field(min_length=1, max_length=500)


class FreeLLMAPIConfigUpdateRequest(BaseModel):
    enabled: bool | None = None
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=500)
    clear_key: bool = False


class MemoryCreateRequest(BaseModel):
    scope: Literal["global", "shared", "project", "procedure", "decision"] = "global"
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10000)
    project_id: str | None = None
    category: str = Field(default="note", max_length=60)
    tags: list[str] = Field(default_factory=list)
    status: Literal["candidate", "approved", "rejected"] = "approved"


class MemoryUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=10000)
    status: Literal["candidate", "approved", "rejected"] | None = None
    scope: Literal["global", "shared", "project", "procedure", "decision"] | None = None
    project_id: str | None = None
    category: str | None = Field(default=None, max_length=60)
    tags: list[str] | None = None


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


@app.get("/api/providers/keys")
def get_provider_keys(_user: AuthenticatedUser = Depends(get_current_user)):
    return {"keys": list_all_provider_key_statuses()}


@app.post("/api/providers/{provider}/key")
def update_provider_key(
    provider: str,
    request: ProviderKeyUpdateRequest,
    _user: AuthenticatedUser = Depends(get_current_user),
):
    global gemini_last_verification, gemini_last_verified_at
    try:
        status = save_provider_api_key(provider, request.api_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if status["provider"] == "gemini":
        gemini_last_verification = None
        gemini_last_verified_at = None
    else:
        provider_last_verifications[status["provider"]] = None
        provider_last_verified_at[status["provider"]] = None
    model_catalog.refresh_access_states()
    return status


@app.delete("/api/providers/{provider}/key")
def delete_provider_key(
    provider: str,
    _user: AuthenticatedUser = Depends(get_current_user),
):
    global gemini_last_verification, gemini_last_verified_at
    try:
        status = remove_provider_api_key(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if status["provider"] == "gemini":
        gemini_last_verification = None
        gemini_last_verified_at = None
    else:
        provider_last_verifications[status["provider"]] = None
        provider_last_verified_at[status["provider"]] = None
    model_catalog.refresh_access_states()
    return status


@app.get("/api/providers/gemini/verification")
def get_gemini_verification(user: AuthenticatedUser = Depends(get_current_user)):
    _, privacy = _load_user_settings(user.user_id)
    spending_auth = "Enabled" if privacy["allow_paid_requests"] else "Disabled"
    verification_copy = dict(gemini_last_verification) if gemini_last_verification else None
    if verification_copy is not None:
        verification_copy["spending_authorization"] = spending_auth
    return {
        "configured": model_catalog.check_configuration("gemini"),
        "spending_authorization": spending_auth,
        "rate_limits_dashboard_url": GEMINI_RATE_LIMITS_URL,
        "verification": verification_copy,
    }


@app.post("/api/providers/gemini/verify")
async def verify_gemini_provider(user: AuthenticatedUser = Depends(get_current_user)):
    global gemini_last_verification, gemini_last_verified_at
    _, privacy = _load_user_settings(user.user_id)
    gemini = provider_manager.get_provider("gemini")
    if not isinstance(gemini, GeminiProvider):
        raise HTTPException(status_code=500, detail="Gemini provider adapter unavailable.")
    result = await run_in_threadpool(
        gemini.verify_provider,
        spending_authorized=privacy["allow_paid_requests"],
        previous_last_verified_at=gemini_last_verified_at,
        catalog=model_catalog,
    )
    payload = result.to_dict()
    gemini_last_verification = payload
    if result.last_verified_at:
        gemini_last_verified_at = result.last_verified_at
    return payload


@app.get("/api/providers/freellmapi/config")
def get_freellmapi_gateway_config(user: AuthenticatedUser = Depends(get_current_user)):
    _, privacy = _load_user_settings(user.user_id)
    cfg = get_freellmapi_config()
    cached = provider_last_verifications.get("freellmapi")
    verification_copy = dict(cached) if cached else None
    if verification_copy is not None:
        verification_copy["spending_authorization"] = (
            "Enabled" if privacy["allow_paid_requests"] else "Disabled"
        )
    return {
        **cfg,
        "dashboard_url": FREELLMAPI_DASHBOARD_URL,
        "last_verified_at": provider_last_verified_at.get("freellmapi"),
        "verification": verification_copy,
    }


@app.put("/api/providers/freellmapi/config")
def update_freellmapi_gateway_config(
    request: FreeLLMAPIConfigUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    _, privacy = _load_user_settings(user.user_id)
    try:
        cfg = save_freellmapi_config(
            enabled=request.enabled,
            base_url=request.base_url,
            api_key=request.api_key,
            clear_key=request.clear_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    provider_last_verifications["freellmapi"] = None
    provider_last_verified_at["freellmapi"] = None
    model_catalog.refresh_access_states()
    return {
        **cfg,
        "dashboard_url": FREELLMAPI_DASHBOARD_URL,
        "last_verified_at": None,
        "spending_authorization": "Enabled" if privacy["allow_paid_requests"] else "Disabled",
        "verification": None,
    }


@app.post("/api/providers/freellmapi/verify")
@app.post("/api/providers/freellmapi/discover")
async def verify_or_discover_freellmapi(
    ready_only: bool = False,
    user: AuthenticatedUser = Depends(get_current_user),
):
    _, privacy = _load_user_settings(user.user_id)
    adapter = provider_manager.get_provider("freellmapi")
    if not isinstance(adapter, FreeLLMAPIProvider):
        raise HTTPException(status_code=500, detail="FreeLLMAPI provider adapter unavailable.")
    result = await run_in_threadpool(
        adapter.verify_provider,
        spending_authorized=privacy["allow_paid_requests"],
        previous_last_verified_at=provider_last_verified_at.get("freellmapi"),
        catalog=model_catalog,
        ready_only=ready_only,
    )
    payload = result.to_dict()
    provider_last_verifications["freellmapi"] = payload
    if result.last_verified_at:
        provider_last_verified_at["freellmapi"] = result.last_verified_at
    return payload


@app.get("/api/providers/{provider}/verification")
def get_provider_verification(
    provider: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    pid = provider.strip().lower()
    if pid not in ("openai", "anthropic", "freellmapi"):
        raise HTTPException(status_code=404, detail=f"Unsupported provider '{provider}'.")
    _, privacy = _load_user_settings(user.user_id)
    spending_auth = "Enabled" if privacy["allow_paid_requests"] else "Disabled"
    cached = provider_last_verifications.get(pid)
    verification_copy = dict(cached) if cached else None
    if verification_copy is not None:
        verification_copy["spending_authorization"] = spending_auth
    rate_url = (
        OPENAI_RATE_LIMITS_URL
        if pid == "openai"
        else ANTHROPIC_RATE_LIMITS_URL
        if pid == "anthropic"
        else FREELLMAPI_DASHBOARD_URL
    )
    return {
        "configured": model_catalog.check_configuration(pid),
        "spending_authorization": spending_auth,
        "rate_limits_dashboard_url": rate_url,
        "verification": verification_copy,
    }


@app.post("/api/providers/{provider}/verify")
async def verify_provider(
    provider: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    pid = provider.strip().lower()
    if pid not in ("openai", "anthropic", "freellmapi"):
        raise HTTPException(status_code=404, detail=f"Unsupported provider '{provider}'.")
    _, privacy = _load_user_settings(user.user_id)
    adapter = provider_manager.get_provider(pid)
    if pid == "openai" and not isinstance(adapter, OpenAIProvider):
        raise HTTPException(status_code=500, detail="OpenAI provider adapter unavailable.")
    if pid == "anthropic" and not isinstance(adapter, AnthropicProvider):
        raise HTTPException(status_code=500, detail="Anthropic provider adapter unavailable.")
    if pid == "freellmapi" and not isinstance(adapter, FreeLLMAPIProvider):
        raise HTTPException(status_code=500, detail="FreeLLMAPI provider adapter unavailable.")
    result = await run_in_threadpool(
        adapter.verify_provider,
        spending_authorized=privacy["allow_paid_requests"],
        previous_last_verified_at=provider_last_verified_at.get(pid),
        catalog=model_catalog,
    )
    payload = result.to_dict()
    provider_last_verifications[pid] = payload
    if result.last_verified_at:
        provider_last_verified_at[pid] = result.last_verified_at
    return payload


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
    project_id: str | None = None,
    personal_only: bool = False,
    user: AuthenticatedUser = Depends(get_current_user),
):
    try:
        items = state_store.list_conversations_meta(
            user.user_id,
            query=q,
            include_archived=include_archived,
            project_id=project_id,
            personal_only=personal_only,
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


@app.post("/api/conversations/{conversation_id}/truncate")
def truncate_conversation(
    conversation_id: str,
    request: TruncateConversationRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    meta = state_store.get_conversation_meta(user.user_id, conversation_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    deleted_ids = conversation_repository.delete_messages_from(
        conversation_id, request.message_id
    )
    if not deleted_ids:
        raise HTTPException(status_code=404, detail="Message not found in conversation.")
    state_store.delete_message_meta_ids(user.user_id, conversation_id, deleted_ids)
    return {
        "conversation_id": conversation_id,
        "deleted_count": len(deleted_ids),
        "deleted_ids": deleted_ids,
    }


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
    project_instructions: str = "",
    latest_query: str,
    history: list[dict[str, Any]],
    include_vault: bool,
    tool_results: list[dict[str, str]] | None = None,
    active_skill_ids: list[str] | None = None,
    provider_name: str | None = None,
) -> ContextBundle:
    messages: list[Message] = [
        {"role": msg["role"], "content": msg["content"]}
        for msg in history
    ]
    global_mems = [
        f"{m['title']}: {m['content']}"
        for m in state_store.list_memories(user_id, scope="global", status="approved")[:6]
    ]
    shared_mems = (
        [
            f"{m['title']}: {m['content']}"
            for m in state_store.list_memories(user_id, scope="shared", status="approved")[:6]
        ]
        if include_vault
        else []
    )
    proj_mems: list[str] = []
    if project_id:
        proj_mems = [
            f"{m['title']}: {m['content']}"
            for m in state_store.list_memories(user_id, project_id=project_id, status="approved")
            if m.get("scope") not in ("global", "shared")
        ][:6]
    notes = (
        vault_service.retrieve_relevant(latest_query, limit=2, project_id=project_id)
        if include_vault
        else []
    )
    cap_summary = _get_capability_registry().get_summary(
        user_id,
        project_id=project_id,
        query=latest_query,
        explicit_skill_ids=active_skill_ids,
        provider=provider_name,
    )
    tool_labels = [
        f"{t['name']} ({t['source_name']}): {t['description']}"
        for t in cap_summary.get("available_tools", [])
        if t.get("name")
    ]
    return ContextBundle(
        conversation_id=conversation_id,
        project_id=project_id,
        project_instructions=project_instructions,
        messages=messages,
        approved_user_memory=global_mems,
        shared_knowledge=shared_mems,
        project_memory=proj_mems,
        obsidian_notes=notes,
        tool_results=tool_results or [],
        active_skills=cap_summary.get("active_skills", []),
        available_tools=tool_labels,
    )


def _prepare_chat_turn(user: AuthenticatedUser, request: ChatRequest):
    message = request.message.strip()
    requested_provider = request.provider.strip().lower()
    is_auto_mode = requested_provider == "auto"
    if not message:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    if not requested_provider:
        raise HTTPException(status_code=400, detail="Provider cannot be empty.")
    if not is_auto_mode and requested_provider not in provider_manager.list_providers():
        raise HTTPException(
            status_code=404, detail=f"Provider '{requested_provider}' is not registered."
        )

    user_settings, privacy = _load_user_settings(user.user_id)
    model_catalog.refresh_access_states()
    spend_guard = SpendGuard(
        SpendPolicy(
            allow_paid_requests=privacy["allow_paid_requests"],
            allow_unverified_free=privacy["allow_unverified_free"],
        )
    )
    orchestrator = FailoverOrchestrator(
        catalog=model_catalog,
        spend_guard=spend_guard,
        context_assembler=ContextAssembler(),
        settings=user_settings,
    )

    if is_auto_mode:
        auto_choice = orchestrator.select_auto_model()
        if auto_choice is None:
            raise HTTPException(
                status_code=403,
                detail=(
                    "QORVEX Auto could not find an eligible model under current spending "
                    "permissions. Configure Gemini or FreeLLMAPI (or enable unverified free / paid "
                    "access) in Settings."
                ),
            )
        provider_name = auto_choice.metadata.provider
        model_id = auto_choice.metadata.model_id
    else:
        provider_name = requested_provider
        try:
            model_id = _resolve_target_model(provider_name, request.model_id)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        avail = model_catalog.get_model(model_id)
        allowed, reason = spend_guard.check_model_allowed(avail)
        if not allowed:
            fallback = orchestrator.select_fallback(model_id) if user_settings.enabled else None
            if fallback is None:
                raise HTTPException(status_code=403, detail=reason)

    project_id = request.project_id
    existing_conv = None
    existing_meta = None
    if request.conversation_id:
        existing_meta = state_store.get_conversation_meta(user.user_id, request.conversation_id)
        if not existing_meta:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        existing_conv = conversation_repository.get_conversation(request.conversation_id)
        if not existing_conv:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        if project_id is None:
            project_id = existing_meta.get("project_id")

    project = None
    if project_id:
        project = state_store.get_project(user.user_id, project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")

    attachment_blocks: list[dict[str, str]] = []
    for doc_id in request.document_ids[:5]:
        doc = state_store.get_document(user.user_id, doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail=f"Attached document '{doc_id}' not found.")
        excerpt = str(doc.get("extracted_text") or "")[:12000]
        attachment_blocks.append(
            {"tool": f"[Attached Document: {doc['filename']}]", "summary": excerpt}
        )

    if request.workspace_files:
        ws_path_str = (project or {}).get("workspace_path", "")
        if not ws_path_str:
            raise HTTPException(
                status_code=400,
                detail="Select a project with a workspace folder to attach project files.",
            )
        try:
            ws_root = validate_workspace_path(ws_path_str)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        for rel_file in request.workspace_files[:8]:
            try:
                file_data = read_workspace_file(ws_root, rel_file)
            except WorkspaceSecurityError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except (WorkspaceNotFoundError, ValueError) as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            attachment_blocks.append(
                {
                    "tool": f"[Project File: {file_data['relative_path']}]",
                    "summary": file_data["content"][:12000],
                }
            )

    if request.conversation_id and existing_conv is not None:
        conversation_id = request.conversation_id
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
    bundle = _build_context_bundle(
        user_id=user.user_id,
        conversation_id=conversation_id,
        project_id=project_id,
        project_instructions=(project or {}).get("instructions", ""),
        latest_query=message,
        history=history,
        include_vault=privacy["send_vault_context"],
        tool_results=attachment_blocks,
        active_skill_ids=request.active_skill_ids,
        provider_name=provider_name,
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
        recorded_model_id = outcome.routed_via or outcome.model_id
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
                model_id=recorded_model_id,
                cost_classification=outcome.cost_classification.value,
                input_tokens=int(usage.get("input_tokens") or 0),
                output_tokens=int(usage.get("output_tokens") or 0),
            )
        state_store.record_usage(
            user_id=user.user_id,
            provider=outcome.provider,
            model_id=recorded_model_id,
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
            active_model=recorded_model_id,
        )
        ev_dict = outcome.failover_event.to_dict() if outcome.failover_event else None
        if ev_dict:
            state_store.record_failover_event(user.user_id, ev_dict)

        return ChatResponse(
            provider=outcome.provider,
            model_id=recorded_model_id,
            response=reply_text,
            conversation_id=conversation_id,
            cost_classification=outcome.cost_classification.value,
            routed_via=outcome.routed_via,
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
    stream_id = f"str-{uuid.uuid4().hex[:12]}"
    cancel_event = threading.Event()
    with active_streams_lock:
        active_streams[stream_id] = {
            "user_id": user.user_id,
            "conversation_id": conversation_id,
            "cancel_event": cancel_event,
        }

    def event_stream() -> Iterator[str]:
        stream_meta: dict[str, Any] = {}

        def _stream_invoke(avail, assembled_messages: list[Message]):
            stream_meta.clear()
            adapter = provider_manager.get_provider(avail.metadata.provider)
            return adapter.stream(
                assembled_messages,
                options={"model": avail.metadata.model_id, "meta_out": stream_meta},
            )

        holder: dict[str, Any] = {}
        try:
            yield f"data: {json.dumps({'kind': 'start', 'stream_id': stream_id, 'conversation_id': conversation_id, 'model_id': model_id})}\n\n"

            for chunk in orchestrator.iter_stream(
                model_id=model_id,
                bundle=bundle,
                stream_invoker=_stream_invoke,
                cancel_event=cancel_event,
                outcome_holder=holder,
                routed_via_resolver=lambda: stream_meta.get("routed_via"),
            ):
                payload = {
                    "kind": chunk.kind,
                    "stream_id": stream_id,
                    "text": chunk.text,
                    "provider": chunk.provider,
                    "model_id": chunk.routed_via or chunk.model_id,
                    "routed_via": chunk.routed_via or stream_meta.get("routed_via"),
                    "notice": chunk.notice,
                    "cost_classification": chunk.cost_classification,
                    "partial_preserved": chunk.partial_preserved,
                    "conversation_id": conversation_id,
                }
                yield f"data: {json.dumps(payload)}\n\n"

            outcome = holder.get("outcome")
            if outcome is not None:
                recorded_model_id = outcome.routed_via or outcome.model_id
                if outcome.finish_reason in ("completed", "interrupted") and outcome.content.strip():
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
                            model_id=recorded_model_id,
                            cost_classification=outcome.cost_classification.value,
                        )
                    state_store.record_usage(
                        user_id=user.user_id,
                        provider=outcome.provider,
                        model_id=recorded_model_id,
                        cost_classification=outcome.cost_classification.value,
                    )
                    state_store.upsert_conversation_meta(
                        conversation_id=conversation_id,
                        user_id=user.user_id,
                        title="",
                        project_id=project_id,
                        active_provider=outcome.provider,
                        active_model=recorded_model_id,
                    )
                if outcome.failover_event:
                    state_store.record_failover_event(user.user_id, outcome.failover_event.to_dict())
        except GeneratorExit:
            cancel_event.set()
            raise
        except SpendPolicyViolation as exc:
            yield f"data: {json.dumps({'kind': 'error', 'stream_id': stream_id, 'detail': str(exc), 'conversation_id': conversation_id})}\n\n"
        except ProviderError as exc:
            yield f"data: {json.dumps({'kind': 'error', 'stream_id': stream_id, 'detail': exc.sanitized_message, 'conversation_id': conversation_id})}\n\n"
        except Exception:
            logger.exception("Streaming chat failed")
            yield f"data: {json.dumps({'kind': 'error', 'stream_id': stream_id, 'detail': 'Streaming failed.', 'conversation_id': conversation_id})}\n\n"
        finally:
            with active_streams_lock:
                active_streams.pop(stream_id, None)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/api/chat/stream/{stream_id}/cancel")
def cancel_chat_stream(
    stream_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    with active_streams_lock:
        entry = active_streams.get(stream_id)
        if not entry:
            return {"cancelled": False, "stream_id": stream_id, "detail": "Stream not active."}
        if entry["user_id"] != user.user_id:
            raise HTTPException(status_code=403, detail="Cannot cancel another user's session.")
        entry["cancel_event"].set()
    return {"cancelled": True, "stream_id": stream_id}


# ==========================================
# PROJECTS, SHARED MEMORY & OBSIDIAN VAULT
# ==========================================

def _sync_project_obsidian_memory(user_id: str, project_id: str | None) -> None:
    if not project_id:
        return
    proj = state_store.get_project(user_id, project_id)
    if not proj:
        return
    approved = [
        m
        for m in state_store.list_memories(user_id, project_id=project_id, status="approved")
        if m.get("scope") not in ("global", "shared")
    ]
    try:
        vault_service.sync_project_memory_note(
            project_id=project_id,
            project_name=proj["name"],
            workspace_path=proj.get("workspace_path") or "",
            memories=approved,
            description=proj.get("description") or "",
            instructions=proj.get("instructions") or "",
        )
    except OSError:
        logger.warning("Could not sync Obsidian memory note for project %s", project_id)


def _sync_memory_vault_scopes(
    user_id: str,
    *,
    scopes: set[str | None],
    project_ids: set[str | None],
) -> None:
    if "global" in scopes:
        try:
            global_mems = state_store.list_memories(user_id, scope="global", status="approved")
            vault_service.sync_global_memory_note(global_mems)
        except OSError:
            logger.warning("Could not sync Obsidian global memory note")
    if "shared" in scopes:
        try:
            shared_mems = state_store.list_memories(user_id, scope="shared", status="approved")
            vault_service.sync_shared_knowledge_note(shared_mems)
        except OSError:
            logger.warning("Could not sync Obsidian shared knowledge note")
    for pid in project_ids:
        if pid:
            _sync_project_obsidian_memory(user_id, pid)


def _require_project_workspace(user_id: str, project_id: str):
    proj = state_store.get_project(user_id, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found.")
    ws_path = (proj.get("workspace_path") or "").strip()
    if not ws_path:
        raise HTTPException(
            status_code=400,
            detail="Project does not have a configured workspace folder path.",
        )
    try:
        return proj, validate_workspace_path(ws_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/workspace/pick-folder")
async def pick_workspace_folder(user: AuthenticatedUser = Depends(get_current_user)):
    del user
    try:
        selected = await run_in_threadpool(pick_native_folder)
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    return {"path": selected, "cancelled": selected is None}


@app.post("/api/workspace/create-folder")
def create_workspace_folder(
    request: CreateFolderRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    del user
    try:
        created = create_subfolder(request.parent_path, request.folder_name)
    except WorkspaceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"path": str(created)}


@app.post("/api/workspace/inspect-folder")
def inspect_folder_endpoint(
    request: FolderInspectRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    del user
    try:
        return inspect_workspace_folder(request.path)
    except WorkspaceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/templates")
def list_project_templates(user: AuthenticatedUser = Depends(get_current_user)):
    del user
    return {
        "templates": [
            {"id": tid, **meta}
            for tid, meta in PROJECT_TEMPLATES.items()
        ]
    }


@app.get("/api/projects")
def list_projects(
    include_archived: bool = False,
    user: AuthenticatedUser = Depends(get_current_user),
):
    return {"projects": state_store.list_projects(user.user_id, include_archived=include_archived)}


@app.post("/api/projects")
def create_project(
    request: ProjectCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    ws_clean = request.workspace_path.strip()
    project_type = "general"
    if ws_clean:
        try:
            ws_root = validate_workspace_path(ws_clean)
            ws_clean = str(ws_root)
            top_names = {child.name for child in ws_root.iterdir()}
            project_type, _ = detect_project_type(top_names)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    tpl = PROJECT_TEMPLATES.get(request.template, PROJECT_TEMPLATES["blank"])
    eff_desc = request.description.strip() or (
        tpl["description"] if request.template != "blank" else ""
    )
    eff_inst = request.instructions.strip() or tpl["default_instructions"]
    if project_type == "general" and request.template in ("web_app", "python_service", "research_vault"):
        project_type = request.template

    created = state_store.create_project(
        user.user_id,
        request.name,
        eff_desc,
        ws_clean,
        eff_inst,
        pinned=request.pinned,
        template=request.template,
        project_type=project_type,
    )
    _sync_project_obsidian_memory(user.user_id, created["id"])
    return created


@app.post("/api/projects/{project_id}/open")
def open_project_workspace(
    project_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    opened = state_store.touch_project_opened(user.user_id, project_id)
    if not opened:
        raise HTTPException(status_code=404, detail="Project not found.")
    return opened


@app.post("/api/projects/import-zip/inspect")
async def inspect_project_zip_upload(
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
):
    del user
    raw_bytes = await file.read()
    try:
        return inspect_zip_project(raw_bytes)
    except WorkspaceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/import-zip")
async def import_project_from_zip(
    file: UploadFile = File(...),
    name: str = Form(default=""),
    description: str = Form(default=""),
    instructions: str = Form(default=""),
    user: AuthenticatedUser = Depends(get_current_user),
):
    raw_bytes = await file.read()
    fallback_name = Path(file.filename or "imported-project").stem
    project_name = name.strip() or fallback_name or "Imported Project"
    dest_parent = IMPORTED_PROJECTS_ROOT / user.user_id
    try:
        extracted = extract_zip_project(raw_bytes, dest_parent, project_name)
    except WorkspaceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    created = state_store.create_project(
        user.user_id,
        project_name,
        description.strip() or f"Imported ZIP project ({extracted['file_count']} files).",
        extracted["workspace_path"],
        instructions.strip(),
        template="imported_zip",
        project_type=extracted["project_type"],
    )
    _sync_project_obsidian_memory(user.user_id, created["id"])
    return {"project": created, "import_report": extracted}


@app.patch("/api/projects/{project_id}")
def update_project(
    project_id: str,
    request: ProjectUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    ws_clean: str | None = None
    inferred_type: str | None = request.project_type
    if request.workspace_path is not None:
        raw_ws = request.workspace_path.strip()
        if raw_ws:
            try:
                ws_root = validate_workspace_path(raw_ws)
                ws_clean = str(ws_root)
                if inferred_type is None:
                    inferred_type, _ = detect_project_type({c.name for c in ws_root.iterdir()})
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            ws_clean = ""
    updated = state_store.update_project(
        user.user_id,
        project_id,
        name=request.name,
        description=request.description,
        workspace_path=ws_clean,
        instructions=request.instructions,
        archived=request.archived,
        pinned=request.pinned,
        project_type=inferred_type,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Project not found.")
    _sync_project_obsidian_memory(user.user_id, project_id)
    return updated


@app.post("/api/projects/{project_id}/knowledge")
def save_project_knowledge(
    project_id: str,
    request: ProjectKnowledgeNoteRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    proj = state_store.get_project(user.user_id, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found.")
    note_path = vault_service.write_project_knowledge_note(
        project_id=project_id,
        project_name=proj["name"],
        title=request.title,
        content=request.content,
    )
    return {"message": "Knowledge note saved.", "path": str(note_path)}


@app.delete("/api/projects/{project_id}")
def delete_project(
    project_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not state_store.delete_project(user.user_id, project_id):
        raise HTTPException(status_code=404, detail="Project not found.")
    return {"message": "Project deleted.", "project_id": project_id}


@app.get("/api/projects/{project_id}/files")
def list_project_files(
    project_id: str,
    path: str = "",
    user: AuthenticatedUser = Depends(get_current_user),
):
    proj, ws_root = _require_project_workspace(user.user_id, project_id)
    try:
        entries = list_workspace_tree(ws_root, path)
    except WorkspaceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (WorkspaceNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "project_id": proj["id"],
        "workspace_path": str(ws_root),
        "entries": entries,
    }


@app.get("/api/projects/{project_id}/file")
def read_project_file(
    project_id: str,
    path: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    _, ws_root = _require_project_workspace(user.user_id, project_id)
    try:
        return read_workspace_file(ws_root, path)
    except WorkspaceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except WorkspaceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/file/diff")
def diff_project_file(
    project_id: str,
    request: WorkspaceFileWriteRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    _, ws_root = _require_project_workspace(user.user_id, project_id)
    try:
        return diff_workspace_file(ws_root, request.path, request.content)
    except WorkspaceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/projects/{project_id}/file")
def save_project_file(
    project_id: str,
    request: WorkspaceFileWriteRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    _, ws_root = _require_project_workspace(user.user_id, project_id)
    try:
        return write_workspace_file(ws_root, request.path, request.content)
    except WorkspaceSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
    title = request.title.strip()
    content = request.content.strip()
    if not title or not content:
        raise HTTPException(status_code=400, detail="Memory title and content cannot be empty.")

    effective_project_id: str | None = request.project_id
    if request.scope in ("global", "shared"):
        effective_project_id = None
    else:
        if not effective_project_id:
            raise HTTPException(
                status_code=400,
                detail="Select a project to store a project-scoped memory.",
            )
        if not state_store.get_project(user.user_id, effective_project_id):
            raise HTTPException(status_code=404, detail="Project not found.")

    created = state_store.create_memory(
        user_id=user.user_id,
        scope=request.scope,
        title=title,
        content=content,
        project_id=effective_project_id,
        status=request.status,
        category=request.category,
        tags=request.tags,
    )
    if created.get("status") == "approved":
        _sync_memory_vault_scopes(
            user.user_id,
            scopes={created.get("scope")},
            project_ids={created.get("project_id")},
        )
    return created


@app.patch("/api/memories/{memory_id}")
def update_memory(
    memory_id: str,
    request: MemoryUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    existing = state_store.get_memory(user.user_id, memory_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Memory not found.")

    if request.title is not None and not request.title.strip():
        raise HTTPException(status_code=400, detail="Memory title cannot be empty.")
    if request.content is not None and not request.content.strip():
        raise HTTPException(status_code=400, detail="Memory content cannot be empty.")

    next_scope = request.scope if request.scope is not None else existing["scope"]
    if "project_id" in request.model_fields_set:
        next_project_id = request.project_id
    else:
        next_project_id = existing.get("project_id")

    if next_scope in ("global", "shared"):
        next_project_id = None
    else:
        if not next_project_id:
            raise HTTPException(
                status_code=400,
                detail="Select a project to assign a project-scoped memory.",
            )
        if not state_store.get_project(user.user_id, next_project_id):
            raise HTTPException(status_code=404, detail="Project not found.")

    updated = state_store.update_memory(
        user.user_id,
        memory_id,
        title=request.title,
        content=request.content,
        status=request.status,
        scope=next_scope,
        project_id=next_project_id,
        category=request.category,
        tags=request.tags,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Memory not found.")
    _sync_memory_vault_scopes(
        user.user_id,
        scopes={existing.get("scope"), updated.get("scope")},
        project_ids={existing.get("project_id"), updated.get("project_id")},
    )
    return updated


@app.delete("/api/memories/{memory_id}")
def delete_memory(
    memory_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    existing = state_store.get_memory(user.user_id, memory_id)
    if not existing or not state_store.delete_memory(user.user_id, memory_id):
        raise HTTPException(status_code=404, detail="Memory not found.")
    _sync_memory_vault_scopes(
        user.user_id,
        scopes={existing.get("scope")},
        project_ids={existing.get("project_id")},
    )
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


# ==========================================
# CAPABILITIES: SKILLS, PLUGINS & CONNECTORS
# ==========================================

@app.get("/api/capabilities/summary")
def get_capabilities_summary(
    project_id: str | None = None,
    q: str = "",
    user: AuthenticatedUser = Depends(get_current_user),
):
    return _get_capability_registry().get_summary(
        user.user_id,
        project_id=project_id,
        query=q,
    )


@app.post("/api/capabilities/check")
def check_capability_permission(
    request: CapabilityCheckRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    allowed, reason = _get_capability_registry().check_permission(
        user.user_id,
        kind=request.kind,
        capability_id=request.capability_id,
        action=request.action,
        project_id=request.project_id,
    )
    return {"allowed": allowed, "reason": reason}


@app.get("/api/capabilities/audit")
def list_capability_audit_log(
    limit: int = 50,
    user: AuthenticatedUser = Depends(get_current_user),
):
    return {"audit": state_store.list_capability_audit(user.user_id, limit=min(max(1, limit), 200))}


@app.get("/api/skills/catalog")
def list_skills_catalog(user: AuthenticatedUser = Depends(get_current_user)):
    del user
    return {"catalog": get_available_skill_catalog()}


@app.get("/api/skills")
def list_installed_skills(user: AuthenticatedUser = Depends(get_current_user)):
    return {"skills": state_store.list_skills(user.user_id)}


@app.post("/api/skills")
def create_or_install_skill(
    request: SkillCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if request.scope == "project":
        if not request.project_id:
            raise HTTPException(status_code=400, detail="Select a project for project-scoped skill.")
        if not state_store.get_project(user.user_id, request.project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
    slug = (
        request.slug.strip().lower()
        if request.slug and request.slug.strip()
        else "-".join(request.name.strip().lower().split())[:60] or "custom-skill"
    )
    return state_store.create_skill(
        user_id=user.user_id,
        slug=slug,
        name=request.name,
        description=request.description,
        instructions=request.instructions,
        supported_tasks=request.supported_tasks,
        required_tools=request.required_tools,
        applicable_agents=request.applicable_agents,
        scope=request.scope,
        project_id=request.project_id,
        enabled=request.enabled,
        source=request.source,
        scripts_detected=request.scripts_detected,
    )


@app.patch("/api/skills/{skill_id}")
def update_skill_endpoint(
    skill_id: str,
    request: SkillUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    existing = state_store.get_skill(user.user_id, skill_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Skill not found.")
    next_scope = request.scope if request.scope is not None else existing["scope"]
    next_pid = (
        request.project_id
        if "project_id" in request.model_fields_set
        else existing.get("project_id")
    )
    if next_scope == "project":
        if not next_pid:
            raise HTTPException(status_code=400, detail="Select a project for project-scoped skill.")
        if not state_store.get_project(user.user_id, next_pid):
            raise HTTPException(status_code=404, detail="Project not found.")
    else:
        next_pid = None

    updated = state_store.update_skill(
        user.user_id,
        skill_id,
        name=request.name,
        description=request.description,
        instructions=request.instructions,
        supported_tasks=request.supported_tasks,
        required_tools=request.required_tools,
        applicable_agents=request.applicable_agents,
        scope=next_scope,
        project_id=next_pid,
        enabled=request.enabled,
    )
    return updated


@app.delete("/api/skills/{skill_id}")
def delete_skill_endpoint(
    skill_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not state_store.delete_skill(user.user_id, skill_id):
        raise HTTPException(status_code=404, detail="Skill not found.")
    return {"message": "Skill removed.", "skill_id": skill_id}


@app.post("/api/skills/import/inspect")
async def inspect_skill_import_upload(
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
):
    del user
    raw_bytes = await file.read()
    try:
        return inspect_skill_upload(file.filename or "SKILL.md", raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/skills/import-folder/inspect")
def inspect_skill_import_folder(
    request: FolderInspectRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    del user
    try:
        return inspect_local_skill_folder(request.path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/plugins/catalog")
def list_plugins_catalog(user: AuthenticatedUser = Depends(get_current_user)):
    del user
    return {"catalog": get_available_plugin_catalog()}


@app.get("/api/plugins")
def list_installed_plugins(user: AuthenticatedUser = Depends(get_current_user)):
    return {"plugins": state_store.list_plugins(user.user_id)}


@app.post("/api/plugins/install")
def install_plugin_endpoint(
    request: PluginInstallRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    saved = state_store.upsert_plugin(
        user_id=user.user_id,
        slug=request.slug,
        name=request.name,
        version=request.version,
        author=request.author,
        description=request.description,
        required_permissions=request.required_permissions,
        approved_permissions=request.approved_permissions,
        sensitive_permissions=request.sensitive_permissions,
        dependencies=request.dependencies,
        tools=request.tools,
        config=request.config,
        enabled=request.enabled,
        trusted=request.trusted,
        source=request.source,
    )
    state_store.record_capability_audit(
        user_id=user.user_id,
        capability_kind="plugin",
        capability_id=saved["id"],
        action="install",
        status="allowed",
        detail=f"Installed plugin {saved['name']} v{saved['version']} ({saved['source']}).",
    )
    return saved


@app.post("/api/plugins/import/inspect")
async def inspect_plugin_import_upload(
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
):
    del user
    raw_bytes = await file.read()
    try:
        return inspect_plugin_upload(file.filename or "plugin.json", raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/plugins/{plugin_id}")
def update_plugin_endpoint(
    plugin_id: str,
    request: PluginUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    updated = state_store.update_plugin(
        user.user_id,
        plugin_id,
        enabled=request.enabled,
        trusted=request.trusted,
        approved_permissions=request.approved_permissions,
        config=request.config,
        version=request.version,
        description=request.description,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Plugin not found.")
    return updated


@app.delete("/api/plugins/{plugin_id}")
def uninstall_plugin_endpoint(
    plugin_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not state_store.delete_plugin(user.user_id, plugin_id):
        raise HTTPException(status_code=404, detail="Plugin not found.")
    return {"message": "Plugin uninstalled.", "plugin_id": plugin_id}


def _enrich_connector_response(user_id: str, conn: dict[str, Any]) -> dict[str, Any]:
    return {
        **conn,
        **connector_secrets.status_for(user_id, conn["id"]),
    }


@app.get("/api/connectors/catalog")
def list_connectors_catalog(user: AuthenticatedUser = Depends(get_current_user)):
    del user
    return {"catalog": get_available_connector_catalog()}


@app.get("/api/connectors")
def list_connectors_endpoint(user: AuthenticatedUser = Depends(get_current_user)):
    items = [
        _enrich_connector_response(user.user_id, item)
        for item in state_store.list_connectors(user.user_id)
    ]
    return {"connectors": items}


@app.post("/api/connectors")
def create_connector_endpoint(
    request: ConnectorCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if request.endpoint_url.strip() and not request.endpoint_url.strip().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Endpoint URL must start with http:// or https://.")
    created = state_store.create_connector(
        user_id=user.user_id,
        slug=request.slug,
        name=request.name,
        connector_type=request.connector_type,
        auth_type=request.auth_type,
        endpoint_url=request.endpoint_url,
        scopes=request.scopes,
        approved_actions=request.approved_actions,
        available_tools=request.available_tools,
        enabled=request.enabled,
    )
    if request.credential and request.credential.strip():
        try:
            connector_secrets.set_secret(user.user_id, created["id"], request.credential)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _enrich_connector_response(user.user_id, created)


@app.patch("/api/connectors/{connector_id}")
def update_connector_endpoint(
    connector_id: str,
    request: ConnectorUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if (
        request.endpoint_url is not None
        and request.endpoint_url.strip()
        and not request.endpoint_url.strip().startswith(("http://", "https://"))
    ):
        raise HTTPException(status_code=400, detail="Endpoint URL must start with http:// or https://.")
    updated = state_store.update_connector(
        user.user_id,
        connector_id,
        name=request.name,
        endpoint_url=request.endpoint_url,
        scopes=request.scopes,
        approved_actions=request.approved_actions,
        enabled=request.enabled,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Connector not found.")
    if request.clear_credential:
        connector_secrets.delete_secret(user.user_id, connector_id)
    elif request.credential and request.credential.strip():
        try:
            connector_secrets.set_secret(user.user_id, connector_id, request.credential)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _enrich_connector_response(user.user_id, updated)


@app.post("/api/connectors/{connector_id}/verify")
async def verify_connector_endpoint(
    connector_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    conn = state_store.get_connector(user.user_id, connector_id)
    if not conn:
        raise HTTPException(status_code=404, detail="Connector not found.")
    secret = connector_secrets.get_secret(user.user_id, connector_id)
    projects = state_store.list_projects(user.user_id)
    result = await run_in_threadpool(
        verify_connector_connection,
        conn,
        secret=secret,
        vault_root=vault_service.vault_root,
        projects=projects,
    )
    updated = state_store.update_connector(
        user.user_id,
        connector_id,
        status=result["status"],
        last_verified_at=result["last_verified_at"],
        status_message=result["message"],
        available_tools=result.get("available_tools"),
    )
    return _enrich_connector_response(user.user_id, updated or conn)


@app.delete("/api/connectors/{connector_id}")
def delete_connector_endpoint(
    connector_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not state_store.delete_connector(user.user_id, connector_id):
        raise HTTPException(status_code=404, detail="Connector not found.")
    connector_secrets.delete_secret(user.user_id, connector_id)
    return {"message": "Connector disconnected.", "connector_id": connector_id}
