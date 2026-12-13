"""Typed ProjectManifest schema for portable operational metadata."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field


class ComponentSpec(BaseModel):
    """Represents a detected frontend, backend, worker, or utility component."""

    name: str
    role: Literal["frontend", "backend", "worker", "cli", "desktop", "library", "unknown"] = "unknown"
    path: str = "."
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    package_managers: list[str] = Field(default_factory=list)
    build_commands: list[str] = Field(default_factory=list)
    start_commands: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    ports: list[int] = Field(default_factory=list)


class EnvVarSpec(BaseModel):
    """Environment variable metadata (never stores actual secret values)."""

    name: str
    required: bool = True
    source_file: str = ".env.example"
    is_sensitive: bool = False


class DockerInfo(BaseModel):
    has_dockerfile: bool = False
    dockerfiles: list[str] = Field(default_factory=list)
    has_compose: bool = False
    compose_files: list[str] = Field(default_factory=list)
    has_dockerignore: bool = False


class CiCdInfo(BaseModel):
    provider: str | None = None
    workflows: list[str] = Field(default_factory=list)


class HostingInfo(BaseModel):
    detected_providers: list[str] = Field(default_factory=list)
    config_files: list[str] = Field(default_factory=list)


class GitInfo(BaseModel):
    is_git_repo: bool = False
    remote_url: str | None = None
    default_branch: str = "main"


class ProjectManifest(BaseModel):
    """Portable operational manifest generated for a ProjectDock project."""

    schema_version: str = "1.0"
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    name: str
    slug: str
    source_type: Literal["local", "github", "docker", "deployed"] = "local"
    local_path: str | None = None
    repo_url: str | None = None
    architecture_kind: Literal[
        "static_site",
        "frontend_app",
        "api_service",
        "fullstack_app",
        "worker",
        "desktop_utility",
        "cli_tool",
        "unknown",
    ] = "unknown"
    recommended_execution_target: Literal["local", "cloud", "hybrid"] = "local"
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    package_managers: list[str] = Field(default_factory=list)
    build_commands: list[str] = Field(default_factory=list)
    start_commands: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    components: list[ComponentSpec] = Field(default_factory=list)
    databases: list[str] = Field(default_factory=list)
    env_vars: list[EnvVarSpec] = Field(default_factory=list)
    ports: list[int] = Field(default_factory=list)
    docker: DockerInfo = Field(default_factory=DockerInfo)
    cicd: CiCdInfo = Field(default_factory=CiCdInfo)
    hosting: HostingInfo = Field(default_factory=HostingInfo)
    git: GitInfo = Field(default_factory=GitInfo)
    notes: list[str] = Field(default_factory=list)
