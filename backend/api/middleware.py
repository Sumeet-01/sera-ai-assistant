"""
Donna OS — API Middleware
Auth verification, CORS, rate limiting, and request ID injection.
"""

from __future__ import annotations

import secrets
import time
import uuid
from collections import defaultdict
from typing import Optional

from fastapi import Request, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from loguru import logger

from backend.core.config import settings


# ── JWT Bearer Token Extraction ───────────────────────────────────────────────

security_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> dict:
    """
    Resolve the current user. Auth modes, in order:

    1. ``DONNA_API_TOKEN`` set → require ``Authorization: Bearer <token>``
       (constant-time compare); identity is the single local user.
    2. Supabase configured → verify the Supabase JWT.
    3. Neither → local dev mode: fixed dev user, no credentials.
       Intended for loopback-only use on the owner's machine; set
       DONNA_API_TOKEN before binding beyond 127.0.0.1.
    """
    dev_user = {
        "id": "00000000-0000-0000-0000-000000000001",
        "email": "dev@donna.local",
        "role": "authenticated",
    }

    if settings.donna_api_token:
        if credentials is None or not secrets.compare_digest(
            credentials.credentials, settings.donna_api_token
        ):
            raise HTTPException(status_code=401, detail="Missing or invalid API token")
        return dev_user

    # Dev mode: if Supabase not configured, return a mock user
    if not settings.supabase_url or not settings.supabase_anon_key:
        return dev_user

    if credentials is None:
        raise HTTPException(status_code=401, detail="Missing authorization token")

    token = credentials.credentials

    try:
        import jwt
        # Decode and verify the Supabase JWT
        # Supabase JWTs use the anon key as the secret for verification
        payload = jwt.decode(
            token,
            settings.supabase_anon_key,
            algorithms=["HS256"],
            audience="authenticated",
        )
        return {
            "id": payload.get("sub", ""),
            "email": payload.get("email", ""),
            "role": payload.get("role", "authenticated"),
        }
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError as e:
        logger.warning("Invalid JWT: {}", e)
        raise HTTPException(status_code=401, detail="Invalid token")


LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


async def require_local_or_token(request: Request) -> None:
    """Guard for biometric endpoints (templates, enrollment, heartbeat).

    When DONNA_API_TOKEN is configured, the per-route ``get_current_user``
    dependency enforces it and this passes. When no token is set (loopback
    dev mode), biometric routes are reachable only from loopback — so a
    LAN peer cannot download face templates, enroll their own face, or
    spoof the owner heartbeat while the backend simply has no credential
    configured. ("testclient" is Starlette's TestClient host.)
    """
    if settings.donna_api_token:
        return
    client_host = request.client.host if request.client else ""
    if client_host in LOOPBACK_HOSTS:
        return
    raise HTTPException(
        status_code=403,
        detail="Biometric endpoints require loopback access or DONNA_API_TOKEN",
    )


async def get_optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> Optional[dict]:
    """Like get_current_user but returns None instead of raising for unauthenticated requests."""
    try:
        return await get_current_user(credentials)
    except HTTPException:
        return None


# ── Rate Limiting ─────────────────────────────────────────────────────────────

class RateLimiter:
    """Simple in-memory rate limiter per user per endpoint."""

    def __init__(self):
        # {user_id: {endpoint: [(timestamp, ...)]}}
        self._requests: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    def _parse_limit(self, limit_str: str) -> tuple[int, int]:
        """Parse '30/minute' into (count, seconds)."""
        count, period = limit_str.split("/")
        periods = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
        return int(count), periods.get(period, 60)

    def check(self, user_id: str, endpoint: str, limit_str: str) -> bool:
        """Check if request is within rate limit. Returns True if allowed."""
        max_requests, window = self._parse_limit(limit_str)
        now = time.time()
        cutoff = now - window

        # Clean old entries
        self._requests[user_id][endpoint] = [
            t for t in self._requests[user_id][endpoint] if t > cutoff
        ]

        if len(self._requests[user_id][endpoint]) >= max_requests:
            return False

        self._requests[user_id][endpoint].append(now)
        return True


rate_limiter = RateLimiter()


# ── Request ID Middleware ─────────────────────────────────────────────────────

async def add_request_id(request: Request):
    """Add a unique request ID to each request for tracing."""
    request.state.request_id = str(uuid.uuid4())[:8]
