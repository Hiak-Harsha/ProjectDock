"""Authentication and API token management routes."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from projectdock.api.deps import get_current_user, require_roles
from projectdock.core.security import (
    create_access_token,
    generate_api_token,
    hash_password,
    verify_password,
)
from projectdock.db.models import ApiToken, User
from projectdock.db.session import get_db
from projectdock.schemas.api import (
    ApiTokenCreate,
    ApiTokenCreatedResponse,
    ApiTokenResponse,
    LoginRequest,
    TokenResponse,
    UserCreate,
    UserResponse,
)
from projectdock.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/bootstrap", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def bootstrap_admin(payload: UserCreate, db: Session = Depends(get_db)) -> User:
    """Create the initial admin account when no users exist yet."""
    user_count = db.scalar(select(func.count()).select_from(User)) or 0
    if user_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Bootstrap already completed; an admin must create additional users",
        )
    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role="admin",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    record_audit_event(
        db,
        actor_type="system",
        actor_id="bootstrap",
        action="auth.bootstrap_admin",
        resource_type="user",
        resource_id=user.id,
        detail={"username": user.username},
    )
    return user


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    admin: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> User:
    """Create a new user (admin only)."""
    existing = db.scalar(select(User).where((User.username == payload.username) | (User.email == payload.email)))
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username or email already exists")
    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=admin.id,
        action="auth.create_user",
        resource_type="user",
        resource_id=user.id,
        detail={"username": user.username, "role": user.role},
    )
    return user


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Authenticate with username and password to receive a signed bearer token."""
    user = db.scalar(select(User).where(User.username == payload.username))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is disabled")

    token = create_access_token(subject=user.id, role=user.role)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=user.id,
        action="auth.login",
        resource_type="user",
        resource_id=user.id,
    )
    return TokenResponse(access_token=token, role=user.role, username=user.username)


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> User:
    return current_user


@router.post("/tokens", response_model=ApiTokenCreatedResponse, status_code=status.HTTP_201_CREATED)
def create_api_token(
    payload: ApiTokenCreate,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> ApiTokenCreatedResponse:
    """Create a long-lived scoped API token for agents or CLI automation."""
    raw, prefix, token_hash = generate_api_token()
    record = ApiToken(
        user_id=current_user.id,
        name=payload.name,
        token_prefix=prefix,
        token_hash=token_hash,
        scopes=payload.scopes,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="auth.create_api_token",
        resource_type="api_token",
        resource_id=record.id,
        detail={"name": record.name, "prefix": prefix},
    )
    return ApiTokenCreatedResponse(
        id=record.id,
        name=record.name,
        token_prefix=record.token_prefix,
        token=raw,
        scopes=record.scopes,
        created_at=record.created_at,
    )


@router.get("/tokens", response_model=list[ApiTokenResponse])
def list_api_tokens(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ApiToken]:
    return list(db.scalars(select(ApiToken).where(ApiToken.user_id == current_user.id)).all())


@router.delete("/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_api_token(
    token_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    record = db.get(ApiToken, token_id)
    if not record or (record.user_id != current_user.id and current_user.role != "admin"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API token not found")
    record.revoked_at = datetime.now(timezone.utc)
    db.commit()
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="auth.revoke_api_token",
        resource_type="api_token",
        resource_id=record.id,
    )
