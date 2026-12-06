from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.core.auth import (
    AuthUser,
    authenticate_credentials,
    create_access_token,
    get_current_user,
)
from app.core.config import Settings, get_settings

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: AuthUser


@router.post("/login", response_model=LoginResponse)
def login(
    body: LoginRequest,
    settings: Settings = Depends(get_settings),
) -> LoginResponse:
    """Authenticate store owner or operator and return a signed JWT."""
    user = authenticate_credentials(body.username, body.password, settings)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    token = create_access_token(user, settings)
    return LoginResponse(access_token=token, user=user)


@router.get("/me", response_model=AuthUser)
def get_me(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    """Return the authenticated user's profile and role."""
    return user
