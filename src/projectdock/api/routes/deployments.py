"""Deployment planning, execution, rollback, history, and policy routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from projectdock.api.deps import get_current_user, require_roles
from projectdock.db.models import Deployment, DeploymentPolicy, Project, User
from projectdock.db.session import get_db
from projectdock.deployment.service import create_deployment_plan, execute_deployment, rollback_deployment
from projectdock.schemas.api import (
    DeploymentExecuteRequest,
    DeploymentPlanRequest,
    DeploymentPolicyResponse,
    DeploymentPolicyUpsert,
    DeploymentResponse,
)
from projectdock.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["deployments"])


def _get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


@router.post("/deployments/plan", response_model=DeploymentResponse, status_code=status.HTTP_201_CREATED)
def plan_deployment_route(
    project_id: str,
    payload: DeploymentPlanRequest,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> Deployment:
    project = _get_project_or_404(db, project_id)
    return create_deployment_plan(
        db,
        project=project,
        environment_name=payload.environment_name,
        actor_id=current_user.id,
        commit_sha=payload.commit_sha,
        branch=payload.branch,
        triggered_by=f"user:{current_user.username}",
    )


@router.post("/deployments/{deployment_id}/execute", response_model=DeploymentResponse)
def execute_deployment_route(
    project_id: str,
    deployment_id: str,
    payload: DeploymentExecuteRequest | None = None,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> Deployment:
    project = _get_project_or_404(db, project_id)
    deployment = db.get(Deployment, deployment_id)
    if not deployment or deployment.project_id != project.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found")
    return execute_deployment(
        db,
        project=project,
        deployment=deployment,
        actor_id=current_user.id,
        build_command_override=payload.build_command_override if payload else None,
    )


@router.post("/deployments/{deployment_id}/rollback", response_model=DeploymentResponse, status_code=status.HTTP_201_CREATED)
def rollback_deployment_route(
    project_id: str,
    deployment_id: str,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> Deployment:
    project = _get_project_or_404(db, project_id)
    target = db.get(Deployment, deployment_id)
    if not target or target.project_id != project.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found")
    try:
        return rollback_deployment(db, project=project, target_deployment=target, actor_id=current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/deployments", response_model=list[DeploymentResponse])
def list_deployments_route(
    project_id: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Deployment]:
    _get_project_or_404(db, project_id)
    return list(
        db.scalars(select(Deployment).where(Deployment.project_id == project_id).order_by(Deployment.created_at.desc())).all()
    )


@router.put("/policies", response_model=DeploymentPolicyResponse)
def upsert_policy_route(
    project_id: str,
    payload: DeploymentPolicyUpsert,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> DeploymentPolicy:
    _get_project_or_404(db, project_id)
    policy = db.scalar(
        select(DeploymentPolicy).where(
            DeploymentPolicy.project_id == project_id,
            DeploymentPolicy.environment_name == payload.environment_name,
        )
    )
    if policy is None:
        policy = DeploymentPolicy(
            project_id=project_id,
            environment_name=payload.environment_name,
            branch_pattern=payload.branch_pattern,
            auto_deploy=payload.auto_deploy,
            require_approval=payload.require_approval,
        )
        db.add(policy)
    else:
        policy.branch_pattern = payload.branch_pattern
        policy.auto_deploy = payload.auto_deploy
        policy.require_approval = payload.require_approval
    db.commit()
    db.refresh(policy)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="deployment_policy.upsert",
        resource_type="deployment_policy",
        resource_id=policy.id,
        detail={"environment": policy.environment_name, "auto_deploy": policy.auto_deploy},
    )
    return policy


@router.get("/policies", response_model=list[DeploymentPolicyResponse])
def list_policies_route(
    project_id: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DeploymentPolicy]:
    _get_project_or_404(db, project_id)
    return list(db.scalars(select(DeploymentPolicy).where(DeploymentPolicy.project_id == project_id)).all())
