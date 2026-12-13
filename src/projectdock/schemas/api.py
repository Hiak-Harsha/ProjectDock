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


class GitHubRegisterRequest(BaseModel):
    repo: str  # URL or owner/repo
    execution_target: Literal["local", "cloud", "hybrid"] = "cloud"


class GitHubConnectionUpsert(BaseModel):
    repo_full_name: str
    default_branch: str = "main"
    webhook_secret: str = ""


class GitHubConnectionResponse(BaseModel):
    id: str
    project_id: str
    repo_full_name: str
    default_branch: str
    has_webhook_secret: bool
    last_event_at: datetime | None
    created_at: datetime


class GitHubEventResponse(BaseModel):
    id: str
    project_id: str | None
    event_type: str
    delivery_id: str | None
    repo_full_name: str
    branch: str | None
    commit_sha: str | None
    sender: str | None
    signature_verified: bool
    action_taken: str
    received_at: datetime


class DeploymentPolicyUpsert(BaseModel):
    environment_name: Literal["local", "development", "staging", "production"]
    branch_pattern: str = "main"
    auto_deploy: bool = False
    require_approval: bool = True


class DeploymentPolicyResponse(BaseModel):
    id: str
    project_id: str
    environment_name: str
    branch_pattern: str
    auto_deploy: bool
    require_approval: bool
    updated_at: datetime


class DeploymentPlanRequest(BaseModel):
    environment_name: Literal["local", "development", "staging", "production"] = "development"
    branch: str | None = None
    commit_sha: str | None = None


class DeploymentExecuteRequest(BaseModel):
    build_command_override: str | None = None


class DeploymentResponse(BaseModel):
    id: str
    project_id: str
    environment_name: str
    provider: str
    status: str
    commit_sha: str | None
    branch: str
    release_tag: str
    image_tag: str | None
    endpoint_url: str | None
    plan_json: str
    build_logs: str
    failure_reason: str | None
    triggered_by: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class AgentHeartbeatRequest(BaseModel):
    name: str
    hostname: str
    os_name: str = "Windows"
    cpu_percent: float = 0.0
    memory_percent: float = 0.0
    disk_percent: float = 0.0


class AgentResponse(BaseModel):
    id: str
    name: str
    hostname: str
    os_name: str
    status: str
    cpu_percent: float
    memory_percent: float
    disk_percent: float
    last_heartbeat_at: datetime | None


class ManagedProcessCreate(BaseModel):
    project_id: str
    command: str
    working_dir: str
    port: int | None = None
    restart_policy: Literal["always", "on-failure", "never"] = "on-failure"
    max_restarts: int = 3
    auto_start_on_boot: bool = False


class ManagedProcessResponse(BaseModel):
    id: str
    project_id: str
    command: str
    working_dir: str
    port: int | None
    pid: int | None
    status: str
    restart_policy: str
    max_restarts: int
    restart_count: int
    auto_start_on_boot: bool
    log_path: str | None
    updated_at: datetime


class HealthCheckCreate(BaseModel):
    project_id: str
    environment_name: str = "local"
    target_url: str
    interval_seconds: int = 30
    failure_threshold: int = 2


class HealthCheckResponse(BaseModel):
    id: str
    project_id: str
    environment_name: str
    target_url: str
    interval_seconds: int
    failure_threshold: int
    consecutive_failures: int
    last_status: str
    last_http_status: int | None
    last_latency_ms: float | None
    last_checked_at: datetime | None


class IncidentResponse(BaseModel):
    id: str
    project_id: str
    source: str
    severity: str
    title: str
    detail: str
    status: str
    notified_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime


class NotificationChannelCreate(BaseModel):
    name: str
    channel_type: Literal["log", "webhook", "telegram", "desktop"]
    config: dict[str, str] = Field(default_factory=dict)
    is_enabled: bool = True


class NotificationChannelResponse(BaseModel):
    id: str
    name: str
    channel_type: str
    is_enabled: bool
    created_at: datetime
