"""Standalone Local Execution Agent daemon loop."""

from __future__ import annotations

import time
from datetime import datetime, timezone

from sqlalchemy import select

from projectdock.agent.supervisor import (
    check_and_recover_process,
    collect_host_metrics,
    start_managed_process,
)
from projectdock.db.models import LocalAgent, ManagedProcess
from projectdock.db.session import SessionLocal


def run_agent_tick(agent_name: str = "windows-local-primary", boot_start: bool = False) -> dict[str, object]:
    """Execute one heartbeat + process supervision cycle."""
    metrics = collect_host_metrics()
    results: list[dict[str, str]] = []
    with SessionLocal() as db:
        agent = db.scalar(select(LocalAgent).where(LocalAgent.name == agent_name))
        if agent is None:
            agent = LocalAgent(
                name=agent_name,
                hostname=str(metrics["hostname"]),
                os_name=str(metrics["os_name"]),
                status="online",
            )
            db.add(agent)
            db.commit()
            db.refresh(agent)

        agent.status = "online"
        agent.cpu_percent = float(metrics["cpu_percent"])  # type: ignore[arg-type]
        agent.memory_percent = float(metrics["memory_percent"])  # type: ignore[arg-type]
        agent.disk_percent = float(metrics["disk_percent"])  # type: ignore[arg-type]
        agent.last_heartbeat_at = datetime.now(timezone.utc)

        processes = list(db.scalars(select(ManagedProcess)).all())
        for proc in processes:
            if boot_start and proc.auto_start_on_boot and proc.status == "stopped":
                ok, msg = start_managed_process(proc)
                results.append({"process_id": proc.id, "action": "boot_start" if ok else "boot_start_failed", "detail": msg})
            elif proc.status in {"running", "crashed"}:
                state, msg = check_and_recover_process(proc)
                results.append({"process_id": proc.id, "action": state, "detail": msg})

        db.commit()
    return {"agent": agent_name, "metrics": metrics, "supervised": results}


def run_agent_loop(agent_name: str = "windows-local-primary", interval_seconds: int = 15) -> None:
    """Run continuous local supervision loop."""
    run_agent_tick(agent_name=agent_name, boot_start=True)
    while True:
        time.sleep(interval_seconds)
        run_agent_tick(agent_name=agent_name, boot_start=False)
