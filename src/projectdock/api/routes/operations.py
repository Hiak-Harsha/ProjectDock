"""Cloud provider catalog, URL verification, and AI Operations routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from projectdock.ai.agent import diagnose_project_failure
from projectdock.api.deps import get_current_user, require_roles
from projectdock.db.models import Deployment, Project, User
from projectdock.db.session import get_db
from projectdock.deployment.providers import list_providers, verify_endpoint_url
from projectdock.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1", tags=["operations"])


class DiagnoseRequest(BaseModel):
    use_ollama: bool = True


@router.get("/providers")
def get_providers(_: User = Depends(get_current_user)) -> list[dict]:
    """List supported cloud & local execution providers with limits and credential status."""
    return list_providers()


@router.post("/deployments/{deployment_id}/verify-url")
def verify_deployment_url_route(
    deployment_id: str,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> dict:
    deployment = db.get(Deployment, deployment_id)
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found")
    if not deployment.endpoint_url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Deployment has no endpoint_url")
    result = verify_endpoint_url(deployment.endpoint_url)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="deployment.verify_url",
        resource_type="deployment",
        resource_id=deployment.id,
        status="success" if result["reachable"] else "failed",
        detail=result,
    )
    return result


@router.post("/ai/diagnose/{project_id}")
def ai_diagnose_project(
    project_id: str,
    payload: DiagnoseRequest | None = None,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> dict:
    """Analyze latest project deployment/logs using Ollama with deterministic fallback."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    latest_dep = db.scalar(
        select(Deployment).where(Deployment.project_id == project_id).order_by(Deployment.created_at.desc())
    )
    report = diagnose_project_failure(
        project_name=project.name,
        architecture_kind=project.architecture_kind,
        execution_target=project.execution_target,
        logs=latest_dep.build_logs if latest_dep else "",
        failure_reason=latest_dep.failure_reason if latest_dep else None,
        use_ollama=payload.use_ollama if payload else True,
    )
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="ai.diagnose",
        resource_type="project",
        resource_id=project.id,
        detail={"provider_used": report.provider_used, "model": report.model},
    )
    return report.to_dict()
