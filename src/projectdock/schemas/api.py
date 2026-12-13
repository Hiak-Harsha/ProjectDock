"""API request and response schemas for ProjectDock Phase 1."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from projectdock.schemas.manifest import ProjectManifest


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["admin", "operator", "viewer"] = "operator"


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    username: str


class UserResponse(BaseModel):
    id: str
    username: str
    email: str
    role: str
    is_active: bool
    created_at: datetime


class ApiTokenCreate(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    scopes: str = "read,write"


class ApiTokenCreatedResponse(BaseModel):
    id: str
    name: str
    token_prefix: str
    token: str  # Shown once at creation
    scopes: str
    created_at: datetime


class ApiTokenResponse(BaseModel):
    id: str
    name: str
    token_prefix: str
    scopes: str
    revoked_at: datetime | None
    created_at: datetime


class DiscoverLocalRequest(BaseModel):
    path: str
    register: bool = False
    name: str | None = None


class DiscoverResponse(BaseModel):
    manifest: ProjectManifest
    registered_project_id: str | None = None


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    slug: str | None = None
    description: str = ""
    source_type: Literal["local", "github", "docker", "deployed"] = "local"
    local_path: str | None = None
    repo_url: str | None = None
    default_branch: str = "main"
    architecture_kind: str = "unknown"
    execution_target: Literal["local", "cloud", "hybrid"] = "local"
    manifest: ProjectManifest | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    repo_url: str | None = None
    default_branch: str | None = None
    architecture_kind: str | None = None
    execution_target: Literal["local", "cloud", "hybrid"] | None = None
    status: str | None = None


class ProjectResponse(BaseModel):
    id: str
    slug: str
    name: str
    description: str
    source_type: str
    local_path: str | None
    repo_url: str | None
    default_branch: str
    architecture_kind: str
    execution_target: str
    status: str
    created_at: datetime
    updated_at: datetime


class EnvironmentUpsert(BaseModel):
    name: Literal["local", "development", "staging", "production"]
    execution_mode: Literal["local", "cloud"] = "local"
    provider: str = "windows-local"
    endpoint_url: str | None = None
    port: int | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, str] = Field(default_factory=dict)


class EnvironmentResponse(BaseModel):
    id: str
    project_id: str
    name: str
    execution_mode: str
    provider: str
    endpoint_url: str | None
    port: int | None
    config: dict[str, Any]
    secret_keys: list[str]
    status: str
    updated_at: datetime


class AuditEventResponse(BaseModel):
    id: str
    actor_type: str
    actor_id: str
    action: str
    resource_type: str
    resource_id: str
    status: str
    detail_json: str
    created_at: datetime
