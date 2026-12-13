"""Project registry, local discovery, manifest, environment, and audit routes."""

from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from projectdock.api.deps import get_current_user, require_roles
from projectdock.core.security import decrypt_secrets, encrypt_secrets
from projectdock.db.models import AuditEvent, Environment, Project, ProjectManifestRecord, User
from projectdock.db.session import get_db
from projectdock.discovery.scanner import discover_local_project, slugify
from projectdock.schemas.api import (
    AuditEventResponse,
    DiscoverLocalRequest,
    DiscoverResponse,
    EnvironmentResponse,
    EnvironmentUpsert,
    ProjectCreate,
    ProjectResponse,
    ProjectUpdate,
)
from projectdock.schemas.manifest import ProjectManifest
from projectdock.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1", tags=["projects"])


def _save_manifest(db: Session, project: Project, manifest: ProjectManifest, generated_by: str) -> ProjectManifestRecord:
    latest = db.scalar(
        select(ProjectManifestRecord)
        .where(ProjectManifestRecord.project_id == project.id)
        .order_by(ProjectManifestRecord.version.desc())
    )
    next_version = (latest.version + 1) if latest else 1
    manifest_json = manifest.model_dump_json(indent=2)
    checksum = hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()
    record = ProjectManifestRecord(
        project_id=project.id,
        version=next_version,
        manifest_json=manifest_json,
        checksum=checksum,
        generated_by=generated_by,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def _register_project_record(
    db: Session,
    *,
    payload: ProjectCreate,
    actor: User,
) -> Project:
    slug = payload.slug or slugify(payload.name)
    if db.scalar(select(Project).where(Project.slug == slug)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Project slug '{slug}' already exists")

    project = Project(
        slug=slug,
        name=payload.name,
        description=payload.description,
        source_type=payload.source_type,
        local_path=payload.local_path,
        repo_url=payload.repo_url,
        default_branch=payload.default_branch,
        architecture_kind=payload.architecture_kind,
        execution_target=payload.execution_target,
        status="registered",
        created_by=actor.id,
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    if payload.manifest is not None:
        _save_manifest(db, project, payload.manifest, generated_by="registration")

    record_audit_event(
        db,
        actor_type="user",
        actor_id=actor.id,
        action="project.register",
        resource_type="project",
        resource_id=project.id,
        detail={"slug": project.slug, "source_type": project.source_type},
    )
    return project


@router.post("/discover", response_model=DiscoverResponse)
def discover_local(
    payload: DiscoverLocalRequest,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> DiscoverResponse:
    """Inspect a local project directory (read-only) and optionally register it."""
    try:
        manifest = discover_local_project(payload.path, project_name=payload.name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    registered_id: str | None = None
    if payload.register:
        create_payload = ProjectCreate(
            name=manifest.name,
            slug=manifest.slug,
            source_type=manifest.source_type,
            local_path=manifest.local_path,
            repo_url=manifest.repo_url,
            default_branch=manifest.git.default_branch,
            architecture_kind=manifest.architecture_kind,
            execution_target=manifest.recommended_execution_target,
            manifest=manifest,
        )
        project = _register_project_record(db, payload=create_payload, actor=current_user)
        registered_id = project.id

    return DiscoverResponse(manifest=manifest, registered_project_id=registered_id)


@router.post("/projects", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> Project:
    return _register_project_record(db, payload=payload, actor=current_user)


@router.get("/projects", response_model=list[ProjectResponse])
def list_projects(
    q: str | None = None,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Project]:
    stmt = select(Project).order_by(Project.created_at.desc())
    projects = list(db.scalars(stmt).all())
    if q:
        needle = q.lower()
        projects = [p for p in projects if needle in p.name.lower() or needle in p.slug.lower()]
    return projects


@router.get("/projects/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


@router.patch("/projects/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(project, field, value)
    db.commit()
    db.refresh(project)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="project.update",
        resource_type="project",
        resource_id=project.id,
    )
    return project


@router.get("/projects/{project_id}/manifest", response_model=ProjectManifest)
def get_latest_manifest(
    project_id: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectManifest:
    record = db.scalar(
        select(ProjectManifestRecord)
        .where(ProjectManifestRecord.project_id == project_id)
        .order_by(ProjectManifestRecord.version.desc())
    )
    if not record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No manifest found for project")
    return ProjectManifest.model_validate_json(record.manifest_json)


@router.put("/projects/{project_id}/environments", response_model=EnvironmentResponse)
def upsert_environment(
    project_id: str,
    payload: EnvironmentUpsert,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> EnvironmentResponse:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    env = db.scalar(
        select(Environment).where(Environment.project_id == project_id, Environment.name == payload.name)
    )
    encrypted = encrypt_secrets(payload.secrets) if payload.secrets else (env.encrypted_secrets if env else "")
    if env is None:
        env = Environment(
            project_id=project_id,
            name=payload.name,
            execution_mode=payload.execution_mode,
            provider=payload.provider,
            endpoint_url=payload.endpoint_url,
            port=payload.port,
            config_json=json.dumps(payload.config),
            encrypted_secrets=encrypted,
        )
        db.add(env)
    else:
        env.execution_mode = payload.execution_mode
        env.provider = payload.provider
        env.endpoint_url = payload.endpoint_url
        env.port = payload.port
        env.config_json = json.dumps(payload.config)
        if payload.secrets:
            env.encrypted_secrets = encrypted

    db.commit()
    db.refresh(env)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="environment.upsert",
        resource_type="environment",
        resource_id=env.id,
        detail={"project_id": project_id, "env_name": env.name, "secret_count": len(payload.secrets)},
    )
    secret_keys = sorted(decrypt_secrets(env.encrypted_secrets).keys()) if env.encrypted_secrets else []
    return EnvironmentResponse(
        id=env.id,
        project_id=env.project_id,
        name=env.name,
        execution_mode=env.execution_mode,
        provider=env.provider,
        endpoint_url=env.endpoint_url,
        port=env.port,
        config=json.loads(env.config_json),
        secret_keys=secret_keys,
        status=env.status,
        updated_at=env.updated_at,
    )


@router.get("/projects/{project_id}/environments", response_model=list[EnvironmentResponse])
def list_environments(
    project_id: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[EnvironmentResponse]:
    envs = list(db.scalars(select(Environment).where(Environment.project_id == project_id)).all())
    result: list[EnvironmentResponse] = []
    for env in envs:
        secret_keys = sorted(decrypt_secrets(env.encrypted_secrets).keys()) if env.encrypted_secrets else []
        result.append(
            EnvironmentResponse(
                id=env.id,
                project_id=env.project_id,
                name=env.name,
                execution_mode=env.execution_mode,
                provider=env.provider,
                endpoint_url=env.endpoint_url,
                port=env.port,
                config=json.loads(env.config_json),
                secret_keys=secret_keys,
                status=env.status,
                updated_at=env.updated_at,
            )
        )
    return result


@router.get("/audit", response_model=list[AuditEventResponse])
def list_audit_events(
    limit: int = 50,
    _: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> list[AuditEvent]:
    capped = min(max(limit, 1), 200)
    return list(db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(capped)).all())
