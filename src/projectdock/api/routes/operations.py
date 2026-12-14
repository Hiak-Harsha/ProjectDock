"""Cloud provider catalog, URL verification, and AI Operations routes."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from projectdock.agent.supervisor import read_process_logs, start_managed_process
from projectdock.ai.agent import diagnose_project_failure
from projectdock.api.deps import get_current_user, require_roles
from projectdock.core.security import decrypt_secrets, encrypt_secrets, redact_secrets
from projectdock.db.models import (
    Deployment,
    HealthCheck,
    Incident,
    ManagedProcess,
    Project,
    ProjectManifestRecord,
    ProviderCredential,
    User,
)
from projectdock.db.session import get_db
from projectdock.deployment.cloud_deployers import deploy_to_render, deploy_to_vercel, select_best_cloud_provider
from projectdock.deployment.providers import PROVIDER_CATALOG, list_providers, verify_endpoint_url
from projectdock.schemas.api import DeploymentResponse
from projectdock.schemas.manifest import ProjectManifest
from projectdock.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1", tags=["operations"])


class DiagnoseRequest(BaseModel):
    use_ollama: bool = True


class ActionExecuteRequest(BaseModel):
    action_type: str
    tier: Literal["read_only", "low_risk", "destructive_requires_approval"] = "read_only"
    approved: bool = False
    title: str = ""


class ProviderCredentialsUpsert(BaseModel):
    secrets: dict[str, str] = Field(default_factory=dict)


class CloudDeployRequest(BaseModel):
    provider: str | None = None
    environment_name: str = "production"


def _load_provider_secrets(db: Session, provider_id: str) -> dict[str, str]:
    rec = db.scalar(select(ProviderCredential).where(ProviderCredential.provider_id == provider_id))
    stored = decrypt_secrets(rec.encrypted_secrets) if rec and rec.encrypted_secrets else {}
    cap = PROVIDER_CATALOG.get(provider_id)
    if cap:
        for env_var in cap.required_env_vars:
            if env_var not in stored and os.environ.get(env_var):
                stored[env_var] = os.environ[env_var]
    return stored


@router.get("/providers")
def get_providers(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    """List supported cloud & local execution providers with limits and credential status."""
    items = list_providers()
    for item in items:
        pid = item["id"]
        cap = PROVIDER_CATALOG.get(pid)
        if cap and cap.required_env_vars:
            secrets = _load_provider_secrets(db, pid)
            item["credentials_configured"] = all(bool(secrets.get(k)) for k in cap.required_env_vars)
    return items


@router.put("/providers/{provider_id}/credentials")
def upsert_provider_credentials(
    provider_id: str,
    payload: ProviderCredentialsUpsert,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> dict:
    if provider_id not in PROVIDER_CATALOG:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown provider: {provider_id}")
    rec = db.scalar(select(ProviderCredential).where(ProviderCredential.provider_id == provider_id))
    encrypted = encrypt_secrets(payload.secrets) if payload.secrets else ""
    if rec is None:
        rec = ProviderCredential(provider_id=provider_id, encrypted_secrets=encrypted)
        db.add(rec)
    else:
        rec.encrypted_secrets = encrypted
    db.commit()
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="provider.credentials_upsert",
        resource_type="provider_credential",
        resource_id=provider_id,
        detail={"keys": sorted(payload.secrets.keys())},
    )
    return {"provider_id": provider_id, "credentials_configured": bool(payload.secrets)}


@router.post("/projects/{project_id}/deploy-cloud", response_model=DeploymentResponse)
def one_click_cloud_deploy(
    project_id: str,
    payload: CloudDeployRequest | None = None,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> Deployment:
    """1-click cloud deployment matched to project architecture using encrypted provider credentials."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    if not project.repo_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Project needs a GitHub repo_url to deploy to cloud providers",
        )

    rec = db.scalar(
        select(ProjectManifestRecord)
        .where(ProjectManifestRecord.project_id == project.id)
        .order_by(ProjectManifestRecord.version.desc())
    )
    manifest = ProjectManifest.model_validate_json(rec.manifest_json) if rec else None
    provider = (payload.provider if payload and payload.provider else None) or select_best_cloud_provider(
        project.architecture_kind
    )
    env_name = payload.environment_name if payload else "production"
    secrets = _load_provider_secrets(db, provider)

    if provider == "render":
        api_key = secrets.get("RENDER_API_KEY", "")
        if not api_key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing RENDER_API_KEY. Add it in Settings -> Cloud Provider Credentials.",
            )
        result = deploy_to_render(
            api_key=api_key,
            repo_url=project.repo_url,
            branch=project.default_branch,
            service_name=project.slug,
            languages=manifest.languages if manifest else ["Python"],
            build_cmd=manifest.build_commands[0] if manifest and manifest.build_commands else "",
            start_cmd=manifest.start_commands[0] if manifest and manifest.start_commands else "",
        )
    elif provider == "vercel":
        token = secrets.get("VERCEL_TOKEN", "")
        if not token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing VERCEL_TOKEN. Add it in Settings -> Cloud Provider Credentials.",
            )
        result = deploy_to_vercel(
            token=token,
            repo_url=project.repo_url,
            branch=project.default_branch,
            project_name=project.slug,
        )
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Direct 1-click cloud API adapter not yet enabled for '{provider}' (use 'render' or 'vercel').",
        )

    count = db.scalar(select(func.count()).select_from(Deployment).where(Deployment.project_id == project.id)) or 0
    now = datetime.now(timezone.utc)
    dep = Deployment(
        project_id=project.id,
        environment_name=env_name,
        provider=provider,
        status="healthy" if result.ok else "failed",
        branch=project.default_branch,
        release_tag=f"v{count + 1}",
        endpoint_url=result.endpoint_url,
        plan_json=json.dumps({"strategy": f"cloud-{provider}", "external_id": result.external_id}),
        build_logs=result.logs,
        failure_reason=result.error,
        triggered_by=f"cloud_deploy:{current_user.username}",
        started_at=now,
        finished_at=now,
    )
    db.add(dep)
    db.commit()
    db.refresh(dep)

    if result.ok and result.endpoint_url:
        existing_hc = db.scalar(
            select(HealthCheck).where(HealthCheck.project_id == project.id, HealthCheck.target_url == result.endpoint_url)
        )
        if existing_hc is None:
            db.add(HealthCheck(project_id=project.id, environment_name=env_name, target_url=result.endpoint_url))
            db.commit()

    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="deployment.cloud_deploy",
        resource_type="deployment",
        resource_id=dep.id,
        status="success" if result.ok else "failed",
        detail={"provider": provider, "endpoint_url": result.endpoint_url},
    )
    return dep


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
    if not latest_dep or not latest_dep.failure_reason:
        failed_dep = db.scalar(
            select(Deployment)
            .where(Deployment.project_id == project_id, Deployment.status == "failed")
            .order_by(Deployment.created_at.desc())
        )
        if failed_dep:
            latest_dep = failed_dep

    open_incident = db.scalar(
        select(Incident)
        .where(Incident.project_id == project_id, Incident.status == "open")
        .order_by(Incident.created_at.desc())
    )
    logs = latest_dep.build_logs if latest_dep else ""
    failure_reason = (latest_dep.failure_reason if latest_dep else None) or (
        f"{open_incident.title}: {open_incident.detail}" if open_incident else None
    )

    report = diagnose_project_failure(
        project_name=project.name,
        architecture_kind=project.architecture_kind,
        execution_target=project.execution_target,
        logs=logs,
        failure_reason=failure_reason,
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


DESTRUCTIVE_ACTIONS = {"rollback_deployment", "restart_process"}


@router.post("/ai/execute/{project_id}")
def ai_execute_remediation(
    project_id: str,
    payload: ActionExecuteRequest,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> dict:
    """Execute a tiered AI remediation proposal with explicit approval enforcement & audit logging."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    requires_approval = payload.tier == "destructive_requires_approval" or payload.action_type in DESTRUCTIVE_ACTIONS
    if requires_approval and not payload.approved:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit operator approval (approved=true) is required for destructive remediation actions.",
        )

    result_detail: dict = {}
    message = ""

    if payload.action_type == "inspect_logs":
        latest_dep = db.scalar(
            select(Deployment).where(Deployment.project_id == project.id).order_by(Deployment.created_at.desc())
        )
        latest_proc = db.scalar(
            select(ManagedProcess).where(ManagedProcess.project_id == project.id).order_by(ManagedProcess.created_at.desc())
        )
        dep_logs = redact_secrets(latest_dep.build_logs or "") if latest_dep else ""
        proc_logs = redact_secrets(read_process_logs(latest_proc, tail_lines=80)) if latest_proc else ""
        result_detail = {
            "deployment_status": latest_dep.status if latest_dep else None,
            "failure_reason": redact_secrets(latest_dep.failure_reason or "") if latest_dep and latest_dep.failure_reason else None,
            "deployment_logs": dep_logs[-2000:],
            "process_logs": proc_logs[-2000:],
        }
        message = "Collected redacted deployment and process logs."

    elif payload.action_type == "plan_local_execution":
        project.execution_target = "windows-local"
        db.commit()
        db.refresh(project)
        result_detail = {"execution_target": project.execution_target}
        message = f"Switched '{project.name}' execution target to 'windows-local'."

    elif payload.action_type == "verify_endpoint":
        latest_dep = db.scalar(
            select(Deployment)
            .where(Deployment.project_id == project.id, Deployment.endpoint_url.is_not(None))
            .order_by(Deployment.created_at.desc())
        )
        if not latest_dep or not latest_dep.endpoint_url:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No deployment endpoint_url found to verify")
        result_detail = verify_endpoint_url(latest_dep.endpoint_url)
        message = f"Verified endpoint {latest_dep.endpoint_url}."

    elif payload.action_type == "rollback_deployment":
        healthy_dep = db.scalar(
            select(Deployment)
            .where(Deployment.project_id == project.id, Deployment.status == "healthy")
            .order_by(Deployment.created_at.desc())
        )
        if not healthy_dep:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No previous healthy deployment found to roll back to.",
            )
        count = db.scalar(select(func.count()).select_from(Deployment).where(Deployment.project_id == project.id)) or 0
        now = datetime.now(timezone.utc)
        rollback_dep = Deployment(
            project_id=project.id,
            environment_name=healthy_dep.environment_name,
            provider=healthy_dep.provider,
            status="healthy",
            branch=healthy_dep.branch,
            release_tag=f"v{count + 1}-rollback",
            endpoint_url=healthy_dep.endpoint_url,
            plan_json=healthy_dep.plan_json,
            build_logs=f"Rolled back to {healthy_dep.release_tag} ({healthy_dep.id}) via AI remediation.",
            triggered_by=f"ai_remediation:{current_user.username}",
            started_at=now,
            finished_at=now,
        )
        db.add(rollback_dep)
        open_incidents = list(
            db.scalars(select(Incident).where(Incident.project_id == project.id, Incident.status == "open")).all()
        )
        for inc in open_incidents:
            inc.status = "resolved"
            inc.resolved_at = now
        db.commit()
        db.refresh(rollback_dep)
        result_detail = {
            "rollback_deployment_id": rollback_dep.id,
            "restored_from_release": healthy_dep.release_tag,
            "resolved_incidents": len(open_incidents),
        }
        message = f"Rolled back to {healthy_dep.release_tag} and resolved {len(open_incidents)} open incident(s)."

    elif payload.action_type == "restart_process":
        proc = db.scalar(
            select(ManagedProcess).where(ManagedProcess.project_id == project.id).order_by(ManagedProcess.created_at.desc())
        )
        if not proc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No managed process found for project")
        ok, msg = start_managed_process(proc)
        db.commit()
        db.refresh(proc)
        if not ok:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
        result_detail = {"process_id": proc.id, "pid": proc.pid, "status": proc.status}
        message = msg

    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported AI action_type: '{payload.action_type}'",
        )

    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="ai.execute_action",
        resource_type="project",
        resource_id=project.id,
        detail={
            "action_type": payload.action_type,
            "title": payload.title,
            "tier": payload.tier,
            "approved": payload.approved,
            "result": result_detail,
        },
    )
    return {
        "ok": True,
        "action_type": payload.action_type,
        "tier": payload.tier,
        "approved": payload.approved,
        "message": message,
        "detail": result_detail,
    }
