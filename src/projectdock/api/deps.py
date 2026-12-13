"""FastAPI authentication, RBAC, and rate-limiting dependencies."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Callable

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from projectdock.core.config import get_settings
from projectdock.core.security import decode_access_token, hash_api_token
from projectdock.db.models import ApiToken, User
from projectdock.db.session import get_db

_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def rate_limit_guard(request: Request) -> None:
    """Simple sliding-window per-client rate limiter."""
    settings = get_settings()
    if settings.env == "test":
        return
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    bucket = _RATE_BUCKETS[client_ip]
    while bucket and now - bucket[0] > 60.0:
        bucket.popleft()
    if len(bucket) >= settings.rate_limit_requests_per_minute:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Rate limit exceeded")
    bucket.append(now)


def get_current_user(
    authorization: str | None = Header(default=None),
    x_api_token: str | None = Header(default=None, alias="X-API-Token"),
    db: Session = Depends(get_db),
) -> User:
    """Authenticate request via Bearer token or X-API-Token header."""
    if x_api_token:
        token_hash = hash_api_token(x_api_token.strip())
        api_token = db.scalar(select(ApiToken).where(ApiToken.token_hash == token_hash))
        if not api_token or api_token.revoked_at is not None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked API token")
        if api_token.expires_at and api_token.expires_at < datetime.now(timezone.utc):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API token expired")
        user = db.get(User, api_token.user_id)
        if not user or not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user")
        api_token.last_used_at = datetime.now(timezone.utc)
        db.commit()
        return user

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authentication credentials")

    raw_jwt = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_access_token(raw_jwt)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    user = db.get(User, payload.get("sub"))
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    return user


def require_roles(*allowed_roles: str) -> Callable[[User], User]:
    """Dependency factory enforcing RBAC role membership."""

    def _checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role}' is not authorized for this action",
            )
        return current_user

    return _checker
