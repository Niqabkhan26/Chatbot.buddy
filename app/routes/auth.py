"""Authentication API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.auth import (
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    create_session_token,
    get_client_ip,
    login_rate_limiter,
    set_session_cookie,
    verify_password,
    verify_session_token,
)
from app.config import settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)


@router.get("/me")
def auth_status(request: Request) -> dict[str, bool]:
    """Return whether the current session cookie is authenticated."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    return {"authenticated": verify_session_token(token)}


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response) -> dict[str, bool]:
    """Authenticate with APP_PASSWORD and issue a signed session cookie."""
    if not settings.app_password or not settings.secret_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Server authentication is not configured.",
        )

    client_ip = get_client_ip(request)
    retry_after = login_rate_limiter.check_blocked(client_ip)
    if retry_after > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many login attempts. Please try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

    if not verify_password(payload.password):
        login_rate_limiter.record_failure(client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password. Please try again.",
        )

    login_rate_limiter.reset(client_ip)
    token = create_session_token()
    set_session_cookie(response, token, request)
    return {"authenticated": True}


@router.post("/logout")
def logout(response: Response) -> dict[str, bool]:
    """Clear the session cookie."""
    clear_session_cookie(response)
    return {"authenticated": False}
