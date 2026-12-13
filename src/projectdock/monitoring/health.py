"""HTTP health check engine, incident management, and deduplicated notifications."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from projectdock.core.security import decrypt_secrets
from projectdock.db.models import HealthCheck, Incident, NotificationChannel

logger = logging.getLogger("projectdock.monitoring")


def dispatch_notification(db: Session, incident: Incident, event_kind: str = "opened") -> None:
    """Send notifications across enabled channels without duplicating spam."""
    channels = list(db.scalars(select(NotificationChannel).where(NotificationChannel.is_enabled.is_(True))).all())
    payload = {
        "event": f"incident.{event_kind}",
        "incident_id": incident.id,
        "project_id": incident.project_id,
        "severity": incident.severity,
        "title": incident.title,
        "detail": incident.detail,
        "status": incident.status,
    }
    for ch in channels:
        if ch.channel_type == "log":
            logger.warning("NOTIFICATION [%s]: %s", ch.name, json.dumps(payload))
        elif ch.channel_type == "webhook" and ch.encrypted_config:
            cfg = decrypt_secrets(ch.encrypted_config)
            url = cfg.get("url")
            if url:
                try:
                    with httpx.Client(timeout=5.0) as client:
                        client.post(url, json=payload)
                except httpx.HTTPError as exc:
                    logger.error("Webhook notification failed for %s: %s", ch.name, exc)

    incident.notified_at = datetime.now(timezone.utc)


def run_health_check(db: Session, check: HealthCheck) -> HealthCheck:
    """Execute an HTTP health check, update state, and open/resolve deduplicated incidents."""
    start = time.perf_counter()
    healthy = False
    http_status: int | None = None
    error_detail = ""

    try:
        with httpx.Client(timeout=5.0, follow_redirects=True) as client:
            resp = client.get(check.target_url)
            http_status = resp.status_code
            healthy = 200 <= resp.status_code < 400
            if not healthy:
                error_detail = f"HTTP {resp.status_code} from {check.target_url}"
    except httpx.HTTPError as exc:
        error_detail = f"Connection error for {check.target_url}: {exc}"

    latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
    check.last_http_status = http_status
    check.last_latency_ms = latency_ms
    check.last_checked_at = datetime.now(timezone.utc)

    dedup_key = f"hc:{check.id}"
    open_incident = db.scalar(
        select(Incident).where(Incident.dedup_key == dedup_key, Incident.status == "open")
    )

    if healthy:
        check.consecutive_failures = 0
        check.last_status = "healthy"
        if open_incident:
            open_incident.status = "resolved"
            open_incident.resolved_at = datetime.now(timezone.utc)
            dispatch_notification(db, open_incident, event_kind="resolved")
    else:
        check.consecutive_failures += 1
        check.last_status = "unhealthy"
        if check.consecutive_failures >= check.failure_threshold and open_incident is None:
            inc = Incident(
                project_id=check.project_id,
                source="health_check",
                severity="critical",
                title=f"Health check failed for {check.target_url}",
                detail=error_detail,
                status="open",
                dedup_key=dedup_key,
            )
            db.add(inc)
            db.flush()
            dispatch_notification(db, inc, event_kind="opened")

    db.commit()
    db.refresh(check)
    return check
