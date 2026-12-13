"""ProjectDock CLI entrypoint."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer
import uvicorn

from projectdock.agent.runner import run_agent_loop, run_agent_tick
from projectdock.core.config import get_settings
from projectdock.deployment.planner import build_deployment_plan
from projectdock.discovery.scanner import discover_local_project

app = typer.Typer(name="projectdock", help="ProjectDock infrastructure CLI")


@app.command()
def discover(
    path: Path = typer.Argument(..., help="Path to a local project directory"),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Override project name"),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Write manifest JSON to file"),
) -> None:
    """Inspect a local directory and output its ProjectManifest JSON."""
    manifest = discover_local_project(path, project_name=name)
    json_str = manifest.model_dump_json(indent=2)
    if output:
        output.write_text(json_str, encoding="utf-8")
        typer.echo(f"Manifest written to {output}")
    else:
        typer.echo(json_str)


@app.command()
def plan(
    path: Path = typer.Argument(..., help="Path to a local project directory"),
    environment: str = typer.Option("development", "--env", "-e", help="Target environment"),
) -> None:
    """Analyze a local project and output a deployment plan + portable config previews."""
    manifest = discover_local_project(path)
    deployment_plan = build_deployment_plan(manifest, environment=environment)
    typer.echo(json.dumps(deployment_plan.to_dict(), indent=2))


@app.command()
def serve(
    host: Optional[str] = typer.Option(None, help="Bind host"),
    port: Optional[int] = typer.Option(None, help="Bind port"),
    reload: bool = typer.Option(False, help="Enable auto-reload for development"),
) -> None:
    """Start the ProjectDock Control Plane API server."""
    settings = get_settings()
    uvicorn.run(
        "projectdock.main:app",
        host=host or settings.host,
        port=port or settings.port,
        reload=reload,
    )


@app.command("agent-tick")
def agent_tick(name: str = typer.Option("windows-local-primary", help="Agent name")) -> None:
    """Run a single local agent heartbeat + process supervision cycle."""
    result = run_agent_tick(agent_name=name, boot_start=False)
    typer.echo(json.dumps(result, indent=2))


@app.command("agent-run")
def agent_run(
    name: str = typer.Option("windows-local-primary", help="Agent name"),
    interval: int = typer.Option(15, help="Supervision interval in seconds"),
) -> None:
    """Run the continuous Windows Local Execution Agent daemon."""
    run_agent_loop(agent_name=name, interval_seconds=interval)


if __name__ == "__main__":
    app()
