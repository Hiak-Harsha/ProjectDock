"""Autonomous background health-check scheduler."""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from projectdock.db.models import HealthCheck
from projectdock.db.session import SessionLocal
from projectdock.monitoring.health import run_health_check

logger = logging.getLogger("projectdock.monitoring.scheduler")


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_health_check_due(check: HealthCheck, now: datetime) -> bool:
    """Return True when a health check has never run or its interval has elapsed."""
    last = _as_utc(check.last_checked_at)
    if last is None:
        return True
    return now >= last + timedelta(seconds=max(1, check.interval_seconds))


def run_due_health_checks(db: Session, now: datetime | None = None) -> list[HealthCheck]:
    """Evaluate all due HealthCheck records in one pass."""
    current = _as_utc(now) or datetime.now(timezone.utc)
    checks = list(db.scalars(select(HealthCheck).order_by(HealthCheck.created_at.asc())).all())
    evaluated: list[HealthCheck] = []
    for hc in checks:
        if is_health_check_due(hc, current):
            evaluated.append(run_health_check(db, hc))
    return evaluated


@dataclass
class SchedulerStats:
    enabled: bool
    running: bool
    poll_seconds: int
    total_runs: int = 0
    last_run_at: str | None = None
    last_checks_evaluated: int = 0
    last_error: str | None = None


class HealthCheckScheduler:
    """Async background loop that executes due HTTP health checks with jitter."""

    def __init__(self, *, enabled: bool = True, poll_seconds: int = 15) -> None:
        self.enabled = enabled
        self.poll_seconds = max(1, poll_seconds)
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._stats = SchedulerStats(
            enabled=enabled,
            running=False,
            poll_seconds=self.poll_seconds,
        )

    def status(self) -> dict:
        return {
            "enabled": self._stats.enabled,
            "running": self._stats.running,
            "poll_seconds": self._stats.poll_seconds,
            "total_runs": self._stats.total_runs,
            "last_run_at": self._stats.last_run_at,
            "last_checks_evaluated": self._stats.last_checks_evaluated,
            "last_error": self._stats.last_error,
        }

    async def start(self) -> None:
        if not self.enabled or (self._task and not self._task.done()):
            return
        self._stop_event.clear()
        self._stats.running = True
        self._task = asyncio.create_task(self._loop(), name="projectdock-health-scheduler")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._stats.running = False

    def run_once_sync(self) -> int:
        with SessionLocal() as db:
            evaluated = run_due_health_checks(db)
            return len(evaluated)

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                count = await asyncio.to_thread(self.run_once_sync)
                self._stats.total_runs += 1
                self._stats.last_run_at = datetime.now(timezone.utc).isoformat()
                self._stats.last_checks_evaluated = count
                self._stats.last_error = None
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - defensive loop guard
                logger.exception("HealthCheckScheduler iteration failed: %s", exc)
                self._stats.last_error = str(exc)

            jitter = random.uniform(0.0, min(2.0, self.poll_seconds * 0.2))
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_seconds + jitter)
            except asyncio.TimeoutError:
                continue
