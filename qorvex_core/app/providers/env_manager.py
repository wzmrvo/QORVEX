import os
from pathlib import Path
from typing import Any

PROVIDER_ENV_MAP: dict[str, str] = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "freellmapi": "FREELLMAPI_API_KEY",
}

DEFAULT_FREELLMAPI_BASE_URL = "http://localhost:3001/v1"


def _default_env_path() -> Path:
    return Path(__file__).resolve().parents[3] / ".env"


def _normalize_provider(provider: str) -> tuple[str, str]:
    pid = provider.strip().lower()
    if pid not in PROVIDER_ENV_MAP:
        raise ValueError(
            f"Unsupported provider '{provider}'. Supported: {', '.join(PROVIDER_ENV_MAP)}."
        )
    return pid, PROVIDER_ENV_MAP[pid]


def mask_api_key(value: str) -> str | None:
    """Return a non-sensitive masked preview of an API key (never the full secret)."""
    cleaned = (value or "").strip()
    if not cleaned:
        return None
    if len(cleaned) <= 8:
        return "••••"
    return f"{cleaned[:4]}••••{cleaned[-4:]}"


def get_provider_key_status(provider: str) -> dict[str, Any]:
    """Return server-side key presence and masked hint without exposing secrets."""
    pid, env_var = _normalize_provider(provider)
    raw = os.environ.get(env_var, "").strip()
    return {
        "provider": pid,
        "env_var": env_var,
        "configured": bool(raw),
        "masked_hint": mask_api_key(raw),
    }


def list_all_provider_key_statuses() -> list[dict[str, Any]]:
    """Return masked key status for OpenAI, Anthropic, Gemini, and FreeLLMAPI."""
    return [get_provider_key_status(pid) for pid in ("gemini", "openai", "anthropic", "freellmapi")]


def _upsert_env_vars(updates: dict[str, str | None], *, env_path: Path | None = None) -> None:
    target = env_path or _default_env_path()
    lines = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    new_lines: list[str] = []
    seen: set[str] = set()

    for line in lines:
        stripped = line.lstrip()
        matched_key: str | None = None
        for key in updates:
            prefix = f"{key}="
            if stripped.startswith(prefix) or stripped.startswith(f"export {prefix}"):
                matched_key = key
                break
        if matched_key is None:
            new_lines.append(line)
            continue
        if matched_key in seen:
            continue
        seen.add(matched_key)
        val = updates[matched_key]
        if val is not None:
            new_lines.append(f"{matched_key}={val}")

    for key, val in updates.items():
        if key not in seen and val is not None:
            new_lines.append(f"{key}={val}")

    target.parent.mkdir(parents=True, exist_ok=True)
    rendered = "\n".join(new_lines).rstrip()
    target.write_text((rendered + "\n") if rendered else "", encoding="utf-8")

    for key, val in updates.items():
        if val is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = val


def get_freellmapi_config() -> dict[str, Any]:
    """Return non-secret FreeLLMAPI gateway configuration from runtime environment."""
    raw_key = os.environ.get("FREELLMAPI_API_KEY", "").strip()
    base_url = (
        os.environ.get("FREELLMAPI_BASE_URL", DEFAULT_FREELLMAPI_BASE_URL).strip()
        or DEFAULT_FREELLMAPI_BASE_URL
    ).rstrip("/")
    enabled_raw = os.environ.get("FREELLMAPI_ENABLED", "").strip().lower()
    if enabled_raw in ("0", "false", "no", "off"):
        enabled = False
    elif enabled_raw in ("1", "true", "yes", "on"):
        enabled = True
    else:
        enabled = bool(raw_key)
    return {
        "enabled": enabled,
        "base_url": base_url,
        "configured": bool(raw_key),
        "masked_hint": mask_api_key(raw_key),
    }


def save_freellmapi_config(
    *,
    enabled: bool | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    clear_key: bool = False,
    env_path: Path | None = None,
) -> dict[str, Any]:
    """Persist FreeLLMAPI gateway settings without exposing secrets or altering other vars."""
    updates: dict[str, str | None] = {}
    if base_url is not None:
        cleaned_url = base_url.strip().rstrip("/")
        if not cleaned_url.startswith(("http://", "https://")):
            raise ValueError("FreeLLMAPI Base URL must start with http:// or https://.")
        updates["FREELLMAPI_BASE_URL"] = cleaned_url
    elif "FREELLMAPI_BASE_URL" not in os.environ:
        updates["FREELLMAPI_BASE_URL"] = DEFAULT_FREELLMAPI_BASE_URL

    if clear_key:
        updates["FREELLMAPI_API_KEY"] = None
    elif api_key is not None:
        cleaned_key = api_key.strip()
        if any(ch in cleaned_key for ch in ("\r", "\n")):
            raise ValueError("API key cannot contain newlines.")
        if cleaned_key:
            updates["FREELLMAPI_API_KEY"] = cleaned_key

    if enabled is not None:
        updates["FREELLMAPI_ENABLED"] = "true" if enabled else "false"

    if updates:
        _upsert_env_vars(updates, env_path=env_path)
    return get_freellmapi_config()


def save_provider_api_key(
    provider: str,
    api_key: str,
    *,
    env_path: Path | None = None,
) -> dict[str, Any]:
    """Persist a provider API key into `.env` and update `os.environ` in-process."""
    pid, env_var = _normalize_provider(provider)
    cleaned = api_key.strip()
    if not cleaned:
        raise ValueError("API key cannot be empty.")
    if any(ch in cleaned for ch in ("\r", "\n")):
        raise ValueError("API key cannot contain newlines.")

    target = env_path or _default_env_path()
    lines = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    new_lines: list[str] = []
    replaced = False
    prefix = f"{env_var}="
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith(prefix) or stripped.startswith(f"export {prefix}"):
            if not replaced:
                new_lines.append(f"{env_var}={cleaned}")
                replaced = True
        else:
            new_lines.append(line)
    if not replaced:
        new_lines.append(f"{env_var}={cleaned}")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(new_lines).rstrip() + "\n", encoding="utf-8")
    os.environ[env_var] = cleaned
    return {
        "provider": pid,
        "env_var": env_var,
        "configured": True,
        "masked_hint": mask_api_key(cleaned),
    }


def remove_provider_api_key(
    provider: str,
    *,
    env_path: Path | None = None,
) -> dict[str, Any]:
    """Remove a provider API key from `.env` and `os.environ` without touching other keys."""
    pid, env_var = _normalize_provider(provider)
    target = env_path or _default_env_path()
    if target.exists():
        lines = target.read_text(encoding="utf-8").splitlines()
        prefix = f"{env_var}="
        kept = [
            line
            for line in lines
            if not line.lstrip().startswith(prefix)
            and not line.lstrip().startswith(f"export {prefix}")
        ]
        content = ("\n".join(kept).rstrip() + "\n") if kept else ""
        target.write_text(content, encoding="utf-8")
    os.environ.pop(env_var, None)
    return {
        "provider": pid,
        "env_var": env_var,
        "configured": False,
        "masked_hint": None,
    }
