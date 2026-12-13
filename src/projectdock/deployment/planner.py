"""Architecture-aware deployment planner and portable config generator."""

from __future__ import annotations

from dataclasses import dataclass, field

from projectdock.deployment.docker_adapter import check_docker_daemon
from projectdock.schemas.manifest import ProjectManifest


@dataclass
class GeneratedArtifacts:
    dockerfile: str | None = None
    docker_compose: str | None = None
    ci_workflow: str | None = None


@dataclass
class DeploymentPlan:
    project_slug: str
    environment: str
    strategy: str
    provider: str
    health_check_path: str
    ports: list[int] = field(default_factory=list)
    build_commands: list[str] = field(default_factory=list)
    start_commands: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    artifacts: GeneratedArtifacts = field(default_factory=GeneratedArtifacts)

    def to_dict(self) -> dict:
        return {
            "project_slug": self.project_slug,
            "environment": self.environment,
            "strategy": self.strategy,
            "provider": self.provider,
            "health_check_path": self.health_check_path,
            "ports": self.ports,
            "build_commands": self.build_commands,
            "start_commands": self.start_commands,
            "steps": self.steps,
            "warnings": self.warnings,
            "artifacts": {
                "dockerfile": self.artifacts.dockerfile,
                "docker_compose": self.artifacts.docker_compose,
                "ci_workflow": self.artifacts.ci_workflow,
            },
        }


def _generate_dockerfile(manifest: ProjectManifest) -> str | None:
    if manifest.architecture_kind in {"desktop_utility", "cli_tool"}:
        return None
    if "Python" in manifest.languages:
        port = manifest.ports[0] if manifest.ports else 8000
        start_cmd = manifest.start_commands[0] if manifest.start_commands else "uvicorn main:app --host 0.0.0.0 --port 8000"
        return (
            "FROM python:3.12-slim\n"
            "WORKDIR /app\n"
            "COPY . .\n"
            "RUN if [ -f requirements.txt ]; then pip install --no-cache-dir -r requirements.txt; fi\n"
            f"EXPOSE {port}\n"
            f'CMD ["sh", "-c", "{start_cmd}"]\n'
        )
    if "TypeScript" in manifest.languages or "JavaScript" in manifest.languages:
        port = manifest.ports[0] if manifest.ports else 3000
        return (
            "FROM node:22-alpine\n"
            "WORKDIR /app\n"
            "COPY package*.json ./\n"
            "RUN npm ci\n"
            "COPY . .\n"
            "RUN npm run build\n"
            f"EXPOSE {port}\n"
            'CMD ["npm", "run", "start"]\n'
        )
    return None


def _generate_compose(manifest: ProjectManifest) -> str | None:
    if manifest.architecture_kind in {"desktop_utility", "cli_tool"}:
        return None
    port = manifest.ports[0] if manifest.ports else 8000
    return (
        "services:\n"
        f"  {manifest.slug}:\n"
        "    build: .\n"
        "    ports:\n"
        f'      - "{port}:{port}"\n'
        "    restart: unless-stopped\n"
    )


def _generate_ci_workflow(manifest: ProjectManifest) -> str:
    if "Python" in manifest.languages:
        test_step = "pytest"
        setup_step = "actions/setup-python@v5\n        with:\n          python-version: '3.12'"
        install_step = "pip install -r requirements.txt pytest || pip install -e .[dev]"
    else:
        test_step = "npm test -- --if-present"
        setup_step = "actions/setup-node@v4\n        with:\n          node-version: '22'"
        install_step = "npm ci"

    return (
        "name: ProjectDock CI\n"
        "on:\n"
        "  push:\n"
        "    branches: [main]\n"
        "  pull_request:\n"
        "jobs:\n"
        "  validate:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        f"      - uses: {setup_step}\n"
        f"      - run: {install_step}\n"
        f"      - run: {test_step}\n"
    )


def build_deployment_plan(manifest: ProjectManifest, environment: str = "development") -> DeploymentPlan:
    """Create a deterministic DeploymentPlan from a ProjectManifest."""
    warnings: list[str] = []
    if environment == "local" or manifest.architecture_kind in {"desktop_utility", "cli_tool"}:
        strategy = "windows-local-process"
        provider = "windows-local"
    elif manifest.docker.has_compose:
        strategy = "docker-compose"
        provider = "local-docker"
    elif manifest.docker.has_dockerfile or manifest.architecture_kind in {"api_service", "fullstack_app", "frontend_app"}:
        docker_ok, _ = check_docker_daemon()
        if docker_ok or environment in {"staging", "production"} or manifest.docker.has_dockerfile:
            strategy = "docker-container"
            provider = "local-docker"
        else:
            strategy = "windows-local-process"
            provider = "windows-local"
            warnings.append("Docker daemon is not running; using Windows local execution for development.")
    else:
        strategy = "local-build-only"
        provider = "windows-local"
        warnings.append("No Dockerfile or known web/API framework detected; using local build validation.")

    if environment == "production" and provider == "local-docker":
        warnings.append("Local Docker is not 24/7 cloud hosting; configure a cloud adapter for always-on production.")

    steps = [
        "Validate source directory / repository checkout",
        "Verify environment variable keys (never exposing secret values)",
        f"Run build validation ({', '.join(manifest.build_commands) or 'dependency/syntax check'})",
        f"Execute deployment strategy: {strategy}",
        "Verify health check endpoint and record release history",
    ]

    artifacts = GeneratedArtifacts(
        dockerfile=None if manifest.docker.has_dockerfile else _generate_dockerfile(manifest),
        docker_compose=None if manifest.docker.has_compose else _generate_compose(manifest),
        ci_workflow=None if manifest.cicd.workflows else _generate_ci_workflow(manifest),
    )

    return DeploymentPlan(
        project_slug=manifest.slug,
        environment=environment,
        strategy=strategy,
        provider=provider,
        health_check_path="/health" if manifest.architecture_kind in {"api_service", "fullstack_app"} else "/",
        ports=manifest.ports,
        build_commands=manifest.build_commands,
        start_commands=manifest.start_commands,
        steps=steps,
        warnings=warnings,
        artifacts=artifacts,
    )
