"""Local agent, process supervision, health monitoring, incidents, and notifications routes."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from projectdock.agent.supervisor import (
    check_and_recover_process,
    read_process_logs,
    start_managed_process,
    stop_managed_process,
)
from projectdock.api.deps import get_current_user, require_roles
from projectdock.core.security import encrypt_secrets
from projectdock.db.models import (
    HealthCheck,
    Incident,
    LocalAgent,
    ManagedProcess,
    NotificationChannel,
    Project,
    ProjectManifestRecord,
    User,
)
from projectdock.db.session import get_db
from projectdock.monitoring.health import run_health_check
from projectdock.monitoring.scheduler import run_due_health_checks
from projectdock.schemas.api import (
    AgentHeartbeatRequest,
    AgentResponse,
    HealthCheckCreate,
    HealthCheckResponse,
    IncidentResponse,
    ManagedProcessCreate,
    ManagedProcessResponse,
    NotificationChannelCreate,
    NotificationChannelResponse,
)
from projectdock.schemas.manifest import ProjectManifest
from projectdock.services.audit import record_audit_event

router = APIRouter(prefix="/api/v1", tags=["monitoring"])


@router.post("/agents/heartbeat", response_model=AgentResponse)
def agent_heartbeat(
    payload: AgentHeartbeatRequest,
    _: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> LocalAgent:
    agent = db.scalar(select(LocalAgent).where(LocalAgent.name == payload.name))
    now = datetime.now(timezone.utc)
    if agent is None:
        agent = LocalAgent(
            name=payload.name,
            hostname=payload.hostname,
            os_name=payload.os_name,
            status="online",
            cpu_percent=payload.cpu_percent,
            memory_percent=payload.memory_percent,
            disk_percent=payload.disk_percent,
            last_heartbeat_at=now,
        )
        db.add(agent)
    else:
        agent.hostname = payload.hostname
        agent.os_name = payload.os_name
        agent.status = "online"
        agent.cpu_percent = payload.cpu_percent
        agent.memory_percent = payload.memory_percent
        agent.disk_percent = payload.disk_percent
        agent.last_heartbeat_at = now
    db.commit()
    db.refresh(agent)
    return agent


@router.get("/agents", response_model=list[AgentResponse])
def list_agents(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[LocalAgent]:
    return list(db.scalars(select(LocalAgent).order_by(LocalAgent.created_at.desc())).all())


@router.post("/processes", response_model=ManagedProcessResponse, status_code=status.HTTP_201_CREATED)
def register_process(
    payload: ManagedProcessCreate,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> ManagedProcess:
    if not db.get(Project, payload.project_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    proc = ManagedProcess(
        project_id=payload.project_id,
        command=payload.command,
        working_dir=payload.working_dir,
        port=payload.port,
        restart_policy=payload.restart_policy,
        max_restarts=payload.max_restarts,
        auto_start_on_boot=payload.auto_start_on_boot,
    )
    db.add(proc)
    db.commit()
    db.refresh(proc)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="process.register",
        resource_type="managed_process",
        resource_id=proc.id,
    )
    return proc


@router.get("/processes", response_model=list[ManagedProcessResponse])
def list_processes(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[ManagedProcess]:
    return list(db.scalars(select(ManagedProcess).order_by(ManagedProcess.created_at.desc())).all())


@router.post("/processes/{process_id}/start", response_model=ManagedProcessResponse)
def start_process_route(
    process_id: str,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> ManagedProcess:
    proc = db.get(ManagedProcess, process_id)
    if not proc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Process not found")
    ok, msg = start_managed_process(proc)
    db.commit()
    db.refresh(proc)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="process.start",
        resource_type="managed_process",
        resource_id=proc.id,
        status="success" if ok else "failed",
        detail={"message": msg},
    )
    if not ok:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
    return proc


@router.post("/processes/{process_id}/stop", response_model=ManagedProcessResponse)
def stop_process_route(
    process_id: str,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> ManagedProcess:
    proc = db.get(ManagedProcess, process_id)
    if not proc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Process not found")
    ok, msg = stop_managed_process(proc)
    db.commit()
    db.refresh(proc)
    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="process.stop",
        resource_type="managed_process",
        resource_id=proc.id,
        status="success" if ok else "failed",
        detail={"message": msg},
    )
    return proc


@router.post("/processes/{process_id}/supervise", response_model=ManagedProcessResponse)
def supervise_process_route(
    process_id: str,
    _: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> ManagedProcess:
    proc = db.get(ManagedProcess, process_id)
    if not proc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Process not found")
    check_and_recover_process(proc)
    db.commit()
    db.refresh(proc)
    return proc


@router.get("/processes/{process_id}/logs")
def get_process_logs_route(
    process_id: str,
    tail: int = 100,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    proc = db.get(ManagedProcess, process_id)
    if not proc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Process not found")
    return {"process_id": proc.id, "logs": read_process_logs(proc, tail_lines=tail)}


@router.get("/processes/{process_id}/logs/stream")
async def stream_process_logs_route(
    process_id: str,
    request: Request,
    tail: int = 50,
    once: bool = False,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Stream managed process logs in real time over Server-Sent Events (SSE)."""
    proc = db.get(ManagedProcess, process_id)
    if not proc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Process not found")

    log_path = Path(proc.log_path) if proc.log_path else None
    initial_text = read_process_logs(proc, tail_lines=tail)

    async def event_generator():
        offset = log_path.stat().st_size if log_path and log_path.exists() else 0
        if initial_text:
            for line in initial_text.splitlines():
                yield f"data: {json.dumps({'line': line})}\n\n"
        else:
            yield f"data: {json.dumps({'status': proc.status, 'line': ''})}\n\n"

        if once:
            yield "event: end\ndata: {}\n\n"
            return

        idle_ticks = 0
        while True:
            if await request.is_disconnected():
                break
            if log_path and log_path.exists():
                size = log_path.stat().st_size
                if size < offset:
                    offset = 0
                if size > offset:
                    with log_path.open("r", encoding="utf-8", errors="replace") as fh:
                        fh.seek(offset)
                        chunk = fh.read()
                        offset = fh.tell()
                    for line in chunk.splitlines():
                        yield f"data: {json.dumps({'line': line})}\n\n"
                    idle_ticks = 0
                    continue
            idle_ticks += 1
            if idle_ticks >= 10:
                yield ": keepalive\n\n"
                idle_ticks = 0
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/health-checks", response_model=list[HealthCheckResponse])
def list_health_checks_route(
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[HealthCheck]:
    return list(db.scalars(select(HealthCheck).order_by(HealthCheck.created_at.desc())).all())


@router.get("/monitoring/scheduler/status")
def get_scheduler_status(
    request: Request,
    _: User = Depends(get_current_user),
) -> dict:
    scheduler = getattr(request.app.state, "health_scheduler", None)
    if scheduler is None:
        return {"enabled": False, "running": False, "poll_seconds": 0, "total_runs": 0}
    return scheduler.status()


@router.post("/monitoring/health-checks/run-due", response_model=list[HealthCheckResponse])
def run_due_health_checks_route(
    _: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> list[HealthCheck]:
    """Immediately evaluate all health checks whose interval has elapsed."""
    return run_due_health_checks(db)


@router.post("/health-checks", response_model=HealthCheckResponse, status_code=status.HTTP_201_CREATED)
def create_health_check_route(
    payload: HealthCheckCreate,
    _: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> HealthCheck:
    if not db.get(Project, payload.project_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    hc = HealthCheck(
        project_id=payload.project_id,
        environment_name=payload.environment_name,
        target_url=payload.target_url,
        interval_seconds=payload.interval_seconds,
        failure_threshold=payload.failure_threshold,
    )
    db.add(hc)
    db.commit()
    db.refresh(hc)
    return hc


@router.post("/health-checks/{check_id}/run", response_model=HealthCheckResponse)
def run_health_check_route(
    check_id: str,
    _: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> HealthCheck:
    hc = db.get(HealthCheck, check_id)
    if not hc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Health check not found")
    return run_health_check(db, hc)


@router.get("/incidents", response_model=list[IncidentResponse])
def list_incidents_route(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[Incident]:
    return list(db.scalars(select(Incident).order_by(Incident.created_at.desc())).all())


@router.post("/notifications/channels", response_model=NotificationChannelResponse, status_code=status.HTTP_201_CREATED)
def create_notification_channel(
    payload: NotificationChannelCreate,
    _: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> NotificationChannel:
    ch = NotificationChannel(
        name=payload.name,
        channel_type=payload.channel_type,
        encrypted_config=encrypt_secrets(payload.config) if payload.config else "",
        is_enabled=payload.is_enabled,
    )
    db.add(ch)
    db.commit()
    db.refresh(ch)
    return ch


def _infer_local_launch(project: Project, db: Session) -> tuple[str, str, int | None]:
    """Infer (command, working_dir, port) from a project's manifest and local directory."""
    if not project.local_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Project has no local_path; cannot launch locally",
        )
    root = Path(project.local_path)
    if not root.is_dir():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Local directory not found: {root}")

    rec = db.scalar(
        select(ProjectManifestRecord)
        .where(ProjectManifestRecord.project_id == project.id)
        .order_by(ProjectManifestRecord.version.desc())
    )
    manifest = ProjectManifest.model_validate_json(rec.manifest_json) if rec else None

    # Prefer backend component if fullstack, else first component with a start command
    working_dir = root
    command = ""
    port: int | None = None

    if manifest:
        backend_comp = next((c for c in manifest.components if c.role == "backend" and c.start_commands), None)
        comp = backend_comp or next((c for c in manifest.components if c.start_commands), None)
        if comp:
            working_dir = (root / comp.path).resolve() if comp.path != "." else root
            command = comp.start_commands[0]
            port = comp.ports[0] if comp.ports else (manifest.ports[0] if manifest.ports else None)
        elif manifest.start_commands:
            command = manifest.start_commands[0]
            port = manifest.ports[0] if manifest.ports else None

    if not command:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No start command detected in manifest; register a ManagedProcess manually with your custom command",
        )

    # Use project's own .venv python for uvicorn/python commands if present
    for venv_py in (working_dir / ".venv" / "Scripts" / "python.exe", root / ".venv" / "Scripts" / "python.exe"):
        if venv_py.is_file() and command.startswith("uvicorn "):
            command = f'"{venv_py}" -m {command}'
            break

    return command, str(working_dir), port


@router.post("/projects/{project_id}/launch-local", response_model=ManagedProcessResponse)
def launch_project_locally(
    project_id: str,
    current_user: User = Depends(require_roles("admin", "operator")),
    db: Session = Depends(get_db),
) -> ManagedProcess:
    """Zero-touch 1-click local launch: infer command, register ManagedProcess, start detached, and add HealthCheck."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    proc = db.scalar(select(ManagedProcess).where(ManagedProcess.project_id == project.id))
    if proc is None:
        command, working_dir, port = _infer_local_launch(project, db)
        proc = ManagedProcess(
            project_id=project.id,
            command=command,
            working_dir=working_dir,
            port=port,
            restart_policy="on-failure",
            max_restarts=3,
            auto_start_on_boot=True,
        )
        db.add(proc)
        db.commit()
        db.refresh(proc)

    ok, msg = start_managed_process(proc)
    db.commit()
    db.refresh(proc)

    if ok and proc.port:
        target_url = f"http://127.0.0.1:{proc.port}"
        existing_hc = db.scalar(
            select(HealthCheck).where(HealthCheck.project_id == project.id, HealthCheck.target_url == target_url)
        )
        if existing_hc is None:
            db.add(HealthCheck(project_id=project.id, environment_name="local", target_url=target_url))
            db.commit()

    record_audit_event(
        db,
        actor_type="user",
        actor_id=current_user.id,
        action="project.launch_local",
        resource_type="managed_process",
        resource_id=proc.id,
        status="success" if ok else "failed",
        detail={"project_id": project.id, "message": msg},
    )
    if not ok:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
    return proc
