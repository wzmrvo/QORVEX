from dataclasses import dataclass
import os
from typing import Any

import httpx


class AuthError(Exception):
    """Sanitized authentication failure mapped cleanly to HTTP responses."""

    def __init__(self, message: str, status_code: int = 401):
        self.status_code = status_code
        super().__init__(message)


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified QORVEX user identity from Supabase Auth."""

    user_id: str
    email: str
    created_at: str | None = None


class AuthService:
    """Server-side wrapper around Supabase Auth REST endpoints (keeps keys private)."""

    def __init__(
        self,
        *,
        supabase_url: str | None = None,
        supabase_key: str | None = None,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
    ):
        self._url = (supabase_url if supabase_url is not None else os.getenv("SUPABASE_URL", "")).rstrip("/")
        self._key = (supabase_key if supabase_key is not None else os.getenv("SUPABASE_KEY", "")).strip()
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=timeout_seconds)
        self._timeout = timeout_seconds

    def is_configured(self) -> bool:
        return bool(self._url and self._key)

    def _base_headers(self, bearer: str | None = None) -> dict[str, str]:
        if not self.is_configured():
            raise AuthError("Authentication service is not configured.", status_code=503)
        headers = {
            "apikey": self._key,
            "Content-Type": "application/json",
        }
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        return headers

    @staticmethod
    def _extract_error(response: httpx.Response, fallback: str) -> str:
        try:
            data = response.json()
            if isinstance(data, dict):
                msg = data.get("msg") or data.get("error_description") or data.get("message")
                if msg:
                    return str(msg)
        except Exception:
            pass
        return fallback

    def register(self, email: str, password: str, display_name: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "email": email.strip().lower(),
            "password": password,
        }
        if display_name and display_name.strip():
            payload["data"] = {"display_name": display_name.strip()}

        try:
            response = self._client.post(
                f"{self._url}/auth/v1/signup",
                headers=self._base_headers(),
                json=payload,
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise AuthError("Unable to reach authentication service.", status_code=503) from exc

        if response.status_code >= 400:
            raise AuthError(
                self._extract_error(response, "Registration failed."),
                status_code=400 if response.status_code < 500 else 502,
            )

        data = response.json()
        user_obj = data.get("user") if isinstance(data, dict) else None
        if user_obj is None and isinstance(data, dict) and data.get("id"):
            user_obj = data

        user_id = str((user_obj or {}).get("id") or "")
        user_email = str((user_obj or {}).get("email") or email.strip().lower())
        access_token = data.get("access_token") if isinstance(data, dict) else None
        return {
            "user": {
                "user_id": user_id,
                "email": user_email,
            },
            "access_token": access_token,
            "requires_email_confirmation": access_token is None,
        }

    def login(self, email: str, password: str) -> dict[str, Any]:
        try:
            response = self._client.post(
                f"{self._url}/auth/v1/token?grant_type=password",
                headers=self._base_headers(),
                json={"email": email.strip().lower(), "password": password},
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise AuthError("Unable to reach authentication service.", status_code=503) from exc

        if response.status_code >= 400:
            raise AuthError(
                self._extract_error(response, "Invalid email or password."),
                status_code=401,
            )

        data = response.json()
        user_obj = data.get("user") or {}
        access_token = data.get("access_token")
        if not access_token or not user_obj.get("id"):
            raise AuthError("Authentication response missing session token.", status_code=502)

        return {
            "access_token": access_token,
            "refresh_token": data.get("refresh_token"),
            "expires_in": data.get("expires_in"),
            "user": {
                "user_id": str(user_obj["id"]),
                "email": str(user_obj.get("email") or email.strip().lower()),
            },
        }

    def recover_password(self, email: str) -> None:
        try:
            response = self._client.post(
                f"{self._url}/auth/v1/recover",
                headers=self._base_headers(),
                json={"email": email.strip().lower()},
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise AuthError("Unable to reach authentication service.", status_code=503) from exc

        if response.status_code >= 400:
            raise AuthError(
                self._extract_error(response, "Password recovery request failed."),
                status_code=400,
            )

    def logout(self, token: str) -> None:
        try:
            self._client.post(
                f"{self._url}/auth/v1/logout",
                headers=self._base_headers(bearer=token),
                timeout=self._timeout,
            )
        except httpx.HTTPError:
            pass

    def verify_token(self, token: str) -> AuthenticatedUser:
        if not token or not token.strip():
            raise AuthError("Missing bearer token.", status_code=401)

        try:
            response = self._client.get(
                f"{self._url}/auth/v1/user",
                headers=self._base_headers(bearer=token.strip()),
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise AuthError("Unable to verify session token.", status_code=503) from exc

        if response.status_code >= 400:
            raise AuthError("Invalid or expired session token.", status_code=401)

        data = response.json()
        user_id = str(data.get("id") or "")
        email = str(data.get("email") or "")
        if not user_id:
            raise AuthError("Invalid user identity in token.", status_code=401)
        return AuthenticatedUser(
            user_id=user_id,
            email=email,
            created_at=data.get("created_at"),
        )

    def close(self):
        if self._owns_client:
            self._client.close()
