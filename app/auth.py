"""Authentication, signed session cookies, and login rate limiting."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, Response, status

from app.config import settings

SESSION_COOKIE_NAME = "buddy_session"

# Rate-limiting parameters: max 5 failed attempts per 5-minute window per IP.
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 300


class LoginRateLimiter:
    """In-memory sliding-window rate limiter for login attempts."""

    def __init__(self, max_attempts: int = MAX_LOGIN_ATTEMPTS, window_seconds: int = LOGIN_WINDOW_SECONDS) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        q = self._attempts[key]
        cutoff = now - self._window_seconds
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def check_blocked(self, key: str) -> int:
        """Return remaining cooldown seconds if blocked, else 0."""
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, now)
            if len(q) >= self._max_attempts:
                retry_after = int(max(1, self._window_seconds - (now - q[0])))
                return retry_after
            return 0

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, now)
            q.append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)


login_rate_limiter = LoginRateLimiter()


def get_client_ip(request: Request) -> str:
    """Extract client IP address for rate limiting."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def verify_password(plain_password: str) -> bool:
    """Verify user password against APP_PASSWORD in constant time."""
    if not settings.app_password:
        return False
    return hmac.compare_digest(
        plain_password.encode("utf-8"),
        settings.app_password.encode("utf-8"),
    )


def _sign(data_b64: str) -> str:
    if not settings.secret_key:
        raise RuntimeError("SECRET_KEY is not configured.")
    digest = hmac.new(
        settings.secret_key.encode("utf-8"),
        data_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def create_session_token() -> str:
    """Create a signed, expiring session token."""
    payload = {
        "exp": int(time.time()) + settings.session_ttl_seconds,
        "nonce": secrets.token_urlsafe(12),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    data_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = _sign(data_b64)
    return f"{data_b64}.{sig}"


def verify_session_token(token: str | None) -> bool:
    """Validate token signature and expiration."""
    if not token or "." not in token or not settings.secret_key:
        return False
    try:
        data_b64, sig = token.split(".", 1)
        expected_sig = _sign(data_b64)
        if not hmac.compare_digest(sig, expected_sig):
            return False
        padded = data_b64 + "=" * (-len(data_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        exp = int(payload.get("exp", 0))
        return exp > int(time.time())
    except Exception:
        return False


def set_session_cookie(response: Response, token: str, request: Request | None = None) -> None:
    """Attach the signed HttpOnly session cookie to the response."""
    is_https = settings.cookie_secure or (
        request is not None and request.url.scheme == "https"
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Remove the session cookie on logout."""
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


def require_auth(request: Request) -> None:
    """FastAPI dependency protecting API routes."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not verify_session_token(token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please log in.",
        )
