"""Audit logging service for ProjectDock."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from projectdock.core.security import redact_secrets
from projectdock.db.models import AuditEvent


def record_audit_event(
    db: Session,
    *,
    actor_type: str,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    status: str = "success",
    detail: dict[str, Any] | None = None,
) -> AuditEvent:
    """Persist an auditable action with automatic secret redaction."""
    serialized = redact_secrets(json.dumps(detail or {}, separators=(",", ":")))
    event = AuditEvent(
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        status=status,
        detail_json=serialized,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event
