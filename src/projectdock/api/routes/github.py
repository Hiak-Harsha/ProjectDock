"""GitHub repository registration, connection management, and HMAC webhook routes."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from projectdock.api.deps import get_current_user, require_roles
from projectdock.core.config import get_settings
from projectdock.core.security import decrypt_secrets, encrypt_secrets
from projectdock.db.models import DeploymentPolicy, GitHubConnection, GitHubEvent, Project, User
from projectdock.db.session import get_db
from projectdock.deployment.service import create_deployment_plan
from projectdock.discovery.scanner import slugify
from projectdock.integrations.github import (
    evaluate_push_policy,
    fetch_github_repo_metadata,
    verify_github_webhook_signature,
)
from projectdock.schemas.api import (
    GitHubConnectionResponse,
    GitHubConnectionUpsert,
    GitHubEventResponse,
    GitHubRegisterRequest,
    ProjectResponse,
)
from projectdock.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1", tags=["github"])


@router.post("/github/register", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def register_github_repo(
    payload: GitHubRegisterRequest,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> Project:
    """Fetch real GitHub repository metadata and register the project + GitHubConnection."""
    try:
        meta = fetch_github_repo_metadata(payload.repo)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    slug = slugify(meta["name"])
    if db.scalar(select(Project).where(Project.slug == slug)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Project slug '{slug}' already exists")

    project = Project(
        slug=slug,
        name=meta["name"],
        description=meta["description"],
        source_type="github",
        repo_url=meta["html_url"],
        default_branch=meta["default_branch"],
        architecture_kind="unknown",
        execution_target=payload.execution_target,
        status="registered",
        created_by=current_user.id,
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    conn = GitHubConnection(
        project_id=project.id,
        repo_full_name=meta["full_name"],
        default_branch=meta["default_branch"],
    )
    db.add(conn)
    db.commit()

    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="github.register",
        resource_type="project",
        resource_id=project.id,
        detail={"repo_full_name": meta["full_name"], "language": meta["language"]},
    )
    return project


@router.put("/projects/{project_id}/github", response_model=GitHubConnectionResponse)
def upsert_github_connection(
    project_id: str,
    payload: GitHubConnectionUpsert,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> GitHubConnectionResponse:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    conn = db.scalar(select(GitHubConnection).where(GitHubConnection.project_id == project_id))
    encrypted = encrypt_secrets({"webhook_secret": payload.webhook_secret}) if payload.webhook_secret else ""
    if conn is None:
        conn = GitHubConnection(
            project_id=project_id,
            repo_full_name=payload.repo_full_name,
            default_branch=payload.default_branch,
            encrypted_webhook_secret=encrypted,
        )
        db.add(conn)
    else:
        conn.repo_full_name = payload.repo_full_name
        conn.default_branch = payload.default_branch
        if payload.webhook_secret:
            conn.encrypted_webhook_secret = encrypted
    db.commit()
    db.refresh(conn)
    return GitHubConnectionResponse(
        id=conn.id,
        project_id=conn.project_id,
        repo_full_name=conn.repo_full_name,
        default_branch=conn.default_branch,
        has_webhook_secret=bool(conn.encrypted_webhook_secret),
        last_event_at=conn.last_event_at,
        created_at=conn.created_at,
    )


@router.post("/github/webhook", response_model=GitHubEventResponse)
async def github_webhook_receiver(
    request: Request,
    x_github_event: str = Header(default="ping"),
    x_github_delivery: str | None = Header(default=None),
    x_hub_signature_256: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> GitHubEvent:
    """Receive GitHub webhooks, verify HMAC-SHA256 signature, and enforce deployment policies."""
    raw_body = await request.body()
    payload = json.loads(raw_body.decode("utf-8") or "{}")
    repo_full_name = (payload.get("repository") or {}).get("full_name") or "unknown/unknown"
    ref = payload.get("ref") or ""
    branch = ref.removeprefix("refs/heads/") if ref.startswith("refs/heads/") else None
    commit_sha = payload.get("after") or (payload.get("head_commit") or {}).get("id")
    sender = (payload.get("sender") or {}).get("login")

    conn = db.scalar(select(GitHubConnection).where(GitHubConnection.repo_full_name == repo_full_name))
    settings = get_settings()
    secret = ""
    if conn and conn.encrypted_webhook_secret:
        secret = decrypt_secrets(conn.encrypted_webhook_secret).get("webhook_secret", "")
    elif settings.github_webhook_secret:
        secret = settings.github_webhook_secret

    if not secret:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Webhook secret not configured")
    if not verify_github_webhook_signature(secret, raw_body, x_hub_signature_256):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook signature")

    action_taken = "recorded"
    project_id = conn.project_id if conn else None

    if conn and x_github_event == "push" and branch:
        conn.last_event_at = datetime.now(timezone.utc)
        project = db.get(Project, conn.project_id)
        prod_policy = db.scalar(
            select(DeploymentPolicy).where(
                DeploymentPolicy.project_id == conn.project_id,
                DeploymentPolicy.environment_name == "production",
            )
        )
        permitted, reason = evaluate_push_policy(prod_policy, branch)
        if project:
            create_deployment_plan(
                db,
                project=project,
                environment_name="production" if permitted else "staging",
                actor_id=f"github:{sender or 'webhook'}",
                commit_sha=commit_sha,
                branch=branch,
                triggered_by=f"github_webhook:{reason}",
            )
            action_taken = f"planned:{reason}"

    event = GitHubEvent(
        project_id=project_id,
        event_type=x_github_event,
        delivery_id=x_github_delivery,
        repo_full_name=repo_full_name,
        branch=branch,
        commit_sha=commit_sha,
        sender=sender,
        signature_verified=True,
        action_taken=action_taken,
        payload_summary_json=json.dumps({"ref": ref, "action": payload.get("action")}),
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


@router.get("/github/events", response_model=list[GitHubEventResponse])
def list_github_events(
    limit: int = 50,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[GitHubEvent]:
    capped = min(max(limit, 1), 200)
    return list(db.scalars(select(GitHubEvent).order_by(GitHubEvent.received_at.desc()).limit(capped)).all())
