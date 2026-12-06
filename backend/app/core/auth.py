import base64
import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.schemas.common import UserRole

bearer_scheme = HTTPBearer(auto_error=False)


class AuthUser(BaseModel):
    user_id: str
    username: str
    name: str
    role: UserRole
    store_id: str


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _get_signing_key(settings: Settings) -> bytes:
    if (
        settings.app_env.lower() == "production"
        and settings.auth_secret_key.startswith("dev-only")
    ):
        raise RuntimeError(
            "AUTH_SECRET_KEY must be set to a secure random value in production."
        )
    return settings.auth_secret_key.encode("utf-8")


def authenticate_credentials(
    username: str, password: str, settings: Settings
) -> AuthUser | None:
    """Verify login username/password against configured owner & operator accounts."""
    clean_user = username.strip().lower()
    accounts = [
        (settings.auth_owner_username, settings.auth_owner_password, "user_owner_1", "Rajesh Sharma", UserRole.OWNER),
        (settings.auth_operator_username, settings.auth_operator_password, "user_staff_1", "Vikram Kumar", UserRole.OPERATOR),
        (settings.auth_judge_username, settings.auth_judge_password, "user_judge_1", "Hackathon Judge", UserRole.OWNER),
        (settings.auth_jstaff_username, settings.auth_jstaff_password, "user_jstaff_1", "Judge Staff", UserRole.OPERATOR),
    ]
    for acct_user, acct_pass, user_id, display_name, role in accounts:
        if not acct_user or not acct_pass:
            continue
        if hmac.compare_digest(clean_user, acct_user.lower()) and hmac.compare_digest(password, acct_pass):
            return AuthUser(
                user_id=user_id,
                username=acct_user,
                name=display_name,
                role=role,
                store_id=settings.default_store_id,
            )

    return None


def create_access_token(user: AuthUser, settings: Settings) -> str:
    """Issue a compact HS256-signed JWT access token."""
    now = int(time.time())
    header = _b64url_encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    )
    payload_dict: dict[str, Any] = {
        "sub": user.user_id,
        "username": user.username,
        "name": user.name,
        "role": user.role.value,
        "store_id": user.store_id,
        "iat": now,
        "exp": now + settings.auth_token_ttl_seconds,
    }
    payload = _b64url_encode(
        json.dumps(payload_dict, separators=(",", ":")).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(_get_signing_key(settings), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def verify_access_token(token: str, settings: Settings) -> AuthUser | None:
    """Validate HS256 signature and expiration, returning AuthUser or None."""
    try:
        parts = token.strip().split(".")
        if len(parts) != 3:
            return None
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(
            _get_signing_key(settings), signing_input, hashlib.sha256
        ).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None

        claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(claims.get("exp", 0)) < int(time.time()):
            return None

        return AuthUser(
            user_id=str(claims["sub"]),
            username=str(claims["username"]),
            name=str(claims["name"]),
            role=UserRole(str(claims["role"])),
            store_id=str(claims["store_id"]),
        )
    except Exception:
        return None


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthUser:
    """Require a valid Bearer token on protected REST endpoints."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = verify_access_token(credentials.credentials, settings)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_owner(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    """Restrict sensitive actions (HITL approvals, seed) to STORE OWNER role."""
    if user.role != UserRole.OWNER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Store Owner role required for this action",
        )
    return user
