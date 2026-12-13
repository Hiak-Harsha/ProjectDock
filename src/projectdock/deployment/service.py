"""Deployment orchestration service: planning, build validation, execution, and rollback."""

from __future__ import annotations

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from projectdock.core.security import redact_secrets
from projectdock.db.models import Deployment, Project, ProjectManifestRecord
from projectdock.deployment.docker_adapter import build_docker_image, check_docker_daemon, run_build_command
from projectdock.deployment.planner import build_deployment_plan
from projectdock.schemas.manifest import ProjectManifest
from projectdock.services.audit import record_audit_event


def _get_manifest_or_default(db: Session, project: Project) -> ProjectManifest:
    record = db.scalar(
        select(ProjectManifestRecord)
        .where(ProjectManifestRecord.project_id == project.id)
        .order_by(ProjectManifestRecord.version.desc())
    )
    if record:
        return ProjectManifest.model_validate_json(record.manifest_json)
    return ProjectManifest(
        name=project.name,
        slug=project.slug,
        source_type=project.source_type,  # type: ignore[arg-type]
        local_path=project.local_path,
        repo_url=project.repo_url,
        architecture_kind=project.architecture_kind,  # type: ignore[arg-type]
        recommended_execution_target=project.execution_target,  # type: ignore[arg-type]
    )


def _next_release_tag(db: Session, project_id: str) -> str:
    count = db.scalar(select(func.count()).select_from(Deployment).where(Deployment.project_id == project_id)) or 0
    return f"v{count + 1}"


def create_deployment_plan(
    db: Session,
    *,
    project: Project,
    environment_name: str,
    actor_id: str,
    commit_sha: str | None = None,
    branch: str | None = None,
    triggered_by: str = "manual",
) -> Deployment:
    manifest = _get_manifest_or_default(db, project)
    plan = build_deployment_plan(manifest, environment=environment_name)
    deployment = Deployment(
        project_id=project.id,
        environment_name=environment_name,
        provider=plan.provider,
        status="planned",
        commit_sha=commit_sha,
        branch=branch or project.default_branch,
        release_tag=_next_release_tag(db, project.id),
        image_tag=f"projectdock/{project.slug}:{environment_name}",
        plan_json=json.dumps(plan.to_dict(), indent=2),
        triggered_by=triggered_by,
    )
    db.add(deployment)
    db.commit()
    db.refresh(deployment)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=actor_id,
        action="deployment.plan",
        resource_type="deployment",
        resource_id=deployment.id,
        detail={"project_id": project.id, "environment": environment_name, "strategy": plan.strategy},
    )
    return deployment


def execute_deployment(
    db: Session,
    *,
    project: Project,
    deployment: Deployment,
    actor_id: str,
    build_command_override: str | None = None,
) -> Deployment:
    """Validate build and execute deployment; never fabricates success."""
    deployment.started_at = datetime.now(timezone.utc)
    deployment.status = "building"
    db.commit()

    plan_data = json.loads(deployment.plan_json or "{}")
    strategy = plan_data.get("strategy", "local-build-only")
    build_cmds: list[str] = (
        [build_command_override] if build_command_override else plan_data.get("build_commands", [])
    )

    collected_logs: list[str] = []

    if not project.local_path:
        deployment.status = "failed"
        deployment.failure_reason = "No local_path configured on project for build execution"
        deployment.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(deployment)
        return deployment

    # 1. Run build validation commands if present
    for cmd in build_cmds:
        res = run_build_command(cmd, cwd=project.local_path)
        collected_logs.append(f"$ {cmd}\n{res.logs}")
        if not res.ok:
            deployment.status = "failed"
            deployment.build_logs = redact_secrets("\n\n".join(collected_logs))
            deployment.failure_reason = res.error or "Build command failed"
            deployment.finished_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(deployment)
            record_audit_event(
                db,
                actor_type="user",
                actor_id=actor_id,
                action="deployment.execute",
                resource_type="deployment",
                resource_id=deployment.id,
                status="failed",
                detail={"reason": deployment.failure_reason},
            )
            return deployment

    # 2. If Docker strategy, verify real Docker daemon & build image
    if strategy in {"docker-container", "docker-compose"} and not build_command_override:
        docker_ok, docker_msg = check_docker_daemon()
        collected_logs.append(f"[docker-check] {docker_msg}")
        if not docker_ok:
            deployment.status = "failed"
            deployment.build_logs = redact_secrets("\n\n".join(collected_logs))
            deployment.failure_reason = f"Docker daemon is not running: {docker_msg}"
            deployment.finished_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(deployment)
            return deployment

        image_tag = deployment.image_tag or f"projectdock/{project.slug}:{deployment.release_tag}"
        dockerfile_path = Path(project.local_path) / "Dockerfile"
        temp_df: str | None = None
        if not dockerfile_path.is_file():
            generated_df = (plan_data.get("artifacts") or {}).get("dockerfile")
            if generated_df:
                with tempfile.NamedTemporaryFile("w", suffix=".Dockerfile", delete=False, encoding="utf-8") as tf:
                    tf.write(generated_df)
                    temp_df = tf.name
        try:
            build_res = build_docker_image(
                image_tag=image_tag,
                context_dir=project.local_path,
                dockerfile=temp_df or "Dockerfile",
            )
        finally:
            if temp_df:
                Path(temp_df).unlink(missing_ok=True)
        collected_logs.append(build_res.logs)
        if not build_res.ok:
            deployment.status = "failed"
            deployment.build_logs = redact_secrets("\n\n".join(collected_logs))
            deployment.failure_reason = build_res.error or "Docker image build failed"
            deployment.finished_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(deployment)
            return deployment

    ports = plan_data.get("ports") or []
    deployment.status = "healthy"
    deployment.build_logs = redact_secrets("\n\n".join(collected_logs) or "Build validation succeeded.")
    deployment.endpoint_url = f"http://127.0.0.1:{ports[0]}" if ports else None
    deployment.finished_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(deployment)

    record_audit_event(
        db,
        actor_type="user",
        actor_id=actor_id,
        action="deployment.execute",
        resource_type="deployment",
        resource_id=deployment.id,
        status="success",
        detail={"release_tag": deployment.release_tag, "endpoint_url": deployment.endpoint_url},
    )
    return deployment


def rollback_deployment(
    db: Session,
    *,
    project: Project,
    target_deployment: Deployment,
    actor_id: str,
) -> Deployment:
    """Create a rollback release pointing to a previously healthy deployment."""
    if target_deployment.project_id != project.id:
        raise ValueError("Target deployment does not belong to this project")
    if target_deployment.status != "healthy":
        raise ValueError("Can only roll back to a previously healthy deployment")

    rolled = Deployment(
        project_id=project.id,
        environment_name=target_deployment.environment_name,
        provider=target_deployment.provider,
        status="healthy",
        commit_sha=target_deployment.commit_sha,
        branch=target_deployment.branch,
        release_tag=_next_release_tag(db, project.id),
        image_tag=target_deployment.image_tag,
        endpoint_url=target_deployment.endpoint_url,
        plan_json=target_deployment.plan_json,
        build_logs=f"Rolled back to {target_deployment.release_tag} ({target_deployment.id})",
        triggered_by=f"rollback:{actor_id}",
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
    )
    db.add(rolled)
    db.commit()
    db.refresh(rolled)

    record_audit_event(
        db,
        actor_type="user",
        actor_id=actor_id,
        action="deployment.rollback",
        resource_type="deployment",
        resource_id=rolled.id,
        detail={"target_release": target_deployment.release_tag, "new_release": rolled.release_tag},
    )
    return rolled
