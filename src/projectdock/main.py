"""FastAPI application entrypoint for ProjectDock Control Plane."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from projectdock import __version__
from projectdock.api.deps import rate_limit_guard
from projectdock.api.routes import auth, deployments, github, monitoring, operations, projects
from projectdock.core.config import get_settings
from projectdock.monitoring.scheduler import HealthCheckScheduler


def create_app() -> FastAPI:
    settings = get_settings()
    scheduler = HealthCheckScheduler(
        enabled=settings.health_scheduler_enabled and settings.env != "test",
        poll_seconds=settings.health_scheduler_poll_seconds,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await scheduler.start()
        try:
            yield
        finally:
            await scheduler.stop()

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Personal Software Infrastructure, Deployment & Lifecycle Automation Platform",
        dependencies=[Depends(rate_limit_guard)],
        lifespan=lifespan,
    )
    app.state.health_scheduler = scheduler

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__, "env": settings.env}

    app.include_router(auth.router)
    app.include_router(projects.router)
    app.include_router(deployments.router)
    app.include_router(github.router)
    app.include_router(monitoring.router)
    app.include_router(operations.router)
    return app


app = create_app()
