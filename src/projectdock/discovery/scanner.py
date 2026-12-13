"""Read-only local project discovery and manifest generation engine."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from projectdock.schemas.manifest import (
    CiCdInfo,
    ComponentSpec,
    DockerInfo,
    EnvVarSpec,
    GitInfo,
    HostingInfo,
    ProjectManifest,
)

_SENSITIVE_VAR_KEYWORDS = ("SECRET", "TOKEN", "KEY", "PASSWORD", "PASSWD", "AUTH", "PRIVATE", "DATABASE_URL")
_HOSTING_CONFIG_MAP = {
    "vercel.json": "vercel",
    "fly.toml": "fly.io",
    "render.yaml": "render",
    "railway.toml": "railway",
    "railway.json": "railway",
    "wrangler.toml": "cloudflare",
    "wrangler.jsonc": "cloudflare",
}
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", "dist", "build", ".pytest_cache"}


def slugify(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", name.strip().lower()).strip("-")
    return cleaned or "project"


def _parse_requirements_txt(path: Path) -> list[str]:
    deps: list[str] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        pkg = re.split(r"[=<>!~;\[]", line, maxsplit=1)[0].strip()
        if pkg:
            deps.append(pkg)
    return deps


def _parse_pyproject_toml(path: Path) -> tuple[list[str], str | None]:
    data = tomllib.loads(path.read_text(encoding="utf-8", errors="ignore"))
    deps: list[str] = []
    project_tbl = data.get("project", {})
    for raw in project_tbl.get("dependencies", []):
        pkg = re.split(r"[=<>!~;\[\s]", str(raw), maxsplit=1)[0].strip()
        if pkg:
            deps.append(pkg)
    poetry_deps = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
    for pkg in poetry_deps:
        if pkg.lower() != "python":
            deps.append(str(pkg))
    pkg_mgr = "poetry" if poetry_deps else ("uv" if (path.parent / "uv.lock").exists() else "pip")
    return deps, pkg_mgr


def _parse_package_json(path: Path) -> tuple[list[str], dict[str, str], str]:
    data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    deps = list((data.get("dependencies") or {}).keys()) + list((data.get("devDependencies") or {}).keys())
    scripts = {str(k): str(v) for k, v in (data.get("scripts") or {}).items()}
    parent = path.parent
    if (parent / "pnpm-lock.yaml").exists():
        pkg_mgr = "pnpm"
    elif (parent / "yarn.lock").exists():
        pkg_mgr = "yarn"
    elif (parent / "bun.lockb").exists() or (parent / "bun.lock").exists():
        pkg_mgr = "bun"
    else:
        pkg_mgr = "npm"
    return deps, scripts, pkg_mgr


def _detect_env_vars(root: Path) -> list[EnvVarSpec]:
    """Extract ONLY variable names (never values) from env files."""
    seen: dict[str, EnvVarSpec] = {}
    for fname in (".env.example", ".env.template", ".env.sample", ".env"):
        fpath = root / fname
        if not fpath.is_file():
            continue
        for line in fpath.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key = stripped.split("=", 1)[0].strip()
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
                continue
            if key not in seen:
                upper = key.upper()
                seen[key] = EnvVarSpec(
                    name=key,
                    required=(fname != ".env"),
                    source_file=fname,
                    is_sensitive=any(tok in upper for tok in _SENSITIVE_VAR_KEYWORDS),
                )
    return list(seen.values())


def _detect_git_info(root: Path) -> GitInfo:
    git_dir = root / ".git"
    if not git_dir.exists():
        return GitInfo(is_git_repo=False)

    remote_url: str | None = None
    default_branch = "main"
    config_file = git_dir / "config"
    if config_file.is_file():
        text = config_file.read_text(encoding="utf-8", errors="ignore")
        match = re.search(r'\[remote "origin"\][^\[]*?url\s*=\s*(.+)', text, re.DOTALL)
        if match:
            remote_url = match.group(1).splitlines()[0].strip()

    head_file = git_dir / "HEAD"
    if head_file.is_file():
        head_text = head_file.read_text(encoding="utf-8", errors="ignore").strip()
        if head_text.startswith("ref: refs/heads/"):
            default_branch = head_text.removeprefix("ref: refs/heads/").strip()

    return GitInfo(is_git_repo=True, remote_url=remote_url, default_branch=default_branch)


def _scan_component(comp_dir: Path, rel_path: str) -> ComponentSpec | None:
    languages: list[str] = []
    frameworks: list[str] = []
    pkg_managers: list[str] = []
    build_cmds: list[str] = []
    start_cmds: list[str] = []
    deps: list[str] = []
    ports: list[int] = []
    role: str = "unknown"

    # Python detection
    pyproject = comp_dir / "pyproject.toml"
    req_txt = comp_dir / "requirements.txt"
    if pyproject.is_file() or req_txt.is_file() or any(comp_dir.glob("*.py")):
        languages.append("Python")
        if pyproject.is_file():
            p_deps, p_mgr = _parse_pyproject_toml(pyproject)
            deps.extend(p_deps)
            if p_mgr:
                pkg_managers.append(p_mgr)
        if req_txt.is_file():
            deps.extend(_parse_requirements_txt(req_txt))
            if "pip" not in pkg_managers:
                pkg_managers.append("pip")

        lower_deps = {d.lower() for d in deps}
        if "fastapi" in lower_deps:
            frameworks.append("FastAPI")
            role = "backend"
            start_cmds.append("uvicorn main:app --host 0.0.0.0 --port 8000")
            ports.append(8000)
        elif "django" in lower_deps:
            frameworks.append("Django")
            role = "backend"
            start_cmds.append("python manage.py runserver 0.0.0.0:8000")
            ports.append(8000)
        elif "flask" in lower_deps:
            frameworks.append("Flask")
            role = "backend"
            start_cmds.append("flask run --host 0.0.0.0 --port 5000")
            ports.append(5000)
        elif "streamlit" in lower_deps:
            frameworks.append("Streamlit")
            role = "frontend"
            start_cmds.append("streamlit run app.py")
            ports.append(8501)
        elif "typer" in lower_deps or "click" in lower_deps:
            role = "cli"

    # Node / TypeScript / JS detection
    pkg_json = comp_dir / "package.json"
    if pkg_json.is_file():
        n_deps, scripts, n_mgr = _parse_package_json(pkg_json)
        deps.extend(n_deps)
        if n_mgr not in pkg_managers:
            pkg_managers.append(n_mgr)
        if (comp_dir / "tsconfig.json").is_file() or "typescript" in {d.lower() for d in n_deps}:
            if "TypeScript" not in languages:
                languages.append("TypeScript")
        elif "JavaScript" not in languages:
            languages.append("JavaScript")

        lower_n_deps = {d.lower() for d in n_deps}
        if "next" in lower_n_deps:
            frameworks.append("Next.js")
            role = "frontend"
            ports.append(3000)
        elif "react" in lower_n_deps and "vite" in lower_n_deps:
            frameworks.append("React + Vite")
            role = "frontend"
            ports.append(5173)
        elif "react" in lower_n_deps:
            frameworks.append("React")
            role = "frontend"
            ports.append(3000)
        elif "express" in lower_n_deps or "fastify" in lower_n_deps or "@nestjs/core" in lower_n_deps:
            frameworks.append("Node API")
            if role == "unknown":
                role = "backend"
            ports.append(3000)

        if "build" in scripts:
            build_cmds.append(f"{n_mgr} run build")
        if "start" in scripts:
            start_cmds.append(f"{n_mgr} run start")
        elif "dev" in scripts:
            start_cmds.append(f"{n_mgr} run dev")

    # PowerShell / Windows utility detection
    if not languages and any(comp_dir.glob("*.ps1")):
        languages.append("PowerShell")
        role = "desktop"

    # Rust / Go detection
    if (comp_dir / "Cargo.toml").is_file():
        languages.append("Rust")
        pkg_managers.append("cargo")
        build_cmds.append("cargo build --release")
        if role == "unknown":
            role = "cli"
    if (comp_dir / "go.mod").is_file():
        languages.append("Go")
        pkg_managers.append("go")
        build_cmds.append("go build ./...")
        if role == "unknown":
            role = "backend"

    if not languages and not deps:
        return None

    return ComponentSpec(
        name=comp_dir.name if rel_path != "." else "root",
        role=role,  # type: ignore[arg-type]
        path=rel_path,
        languages=list(dict.fromkeys(languages)),
        frameworks=list(dict.fromkeys(frameworks)),
        package_managers=list(dict.fromkeys(pkg_managers)),
        build_commands=list(dict.fromkeys(build_cmds)),
        start_commands=list(dict.fromkeys(start_cmds)),
        dependencies=list(dict.fromkeys(deps))[:50],
        ports=list(dict.fromkeys(ports)),
    )


def discover_local_project(directory: str | Path, project_name: str | None = None) -> ProjectManifest:
    """Inspect a local directory (read-only) and generate a ProjectManifest."""
    root = Path(directory).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Directory does not exist: {root}")

    name = project_name or root.name
    slug = slugify(name)
    git_info = _detect_git_info(root)

    # Scan root and common component subdirectories
    components: list[ComponentSpec] = []
    root_comp = _scan_component(root, ".")
    if root_comp:
        components.append(root_comp)

    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name in _SKIP_DIRS or child.name.startswith("."):
            continue
        if child.name.lower() in {"backend", "frontend", "frontend-app", "api", "web", "app", "server", "client", "worker", "cli", "mcp"}:
            sub_comp = _scan_component(child, child.name)
            if sub_comp:
                components.append(sub_comp)

    # Aggregate metadata across components
    languages = list(dict.fromkeys(lang for c in components for lang in c.languages))
    frameworks = list(dict.fromkeys(fw for c in components for fw in c.frameworks))
    pkg_managers = list(dict.fromkeys(pm for c in components for pm in c.package_managers))
    build_cmds = list(dict.fromkeys(cmd for c in components for cmd in c.build_commands))
    start_cmds = list(dict.fromkeys(cmd for c in components for cmd in c.start_commands))
    deps = list(dict.fromkeys(d for c in components for d in c.dependencies))[:60]
    ports = list(dict.fromkeys(p for c in components for p in c.ports))

    # Database detection
    databases: list[str] = []
    lower_deps = {d.lower() for d in deps}
    if any(k in lower_deps for k in ("psycopg", "psycopg2", "psycopg2-binary", "asyncpg", "pg")):
        databases.append("postgresql")
    if "redis" in lower_deps or "celery" in lower_deps or "ioredis" in lower_deps:
        databases.append("redis")
    if "pymongo" in lower_deps or "mongoose" in lower_deps:
        databases.append("mongodb")
    if list(root.glob("*.sqlite*")) or list(root.glob("*.db")) or "aiosqlite" in lower_deps:
        databases.append("sqlite")

    # Docker detection
    dockerfiles = [p.name for p in root.iterdir() if p.is_file() and p.name.lower().startswith("dockerfile")]
    for c in components:
        if c.path != "." and (root / c.path / "Dockerfile").is_file():
            dockerfiles.append(f"{c.path}/Dockerfile")
    compose_files = [
        fname for fname in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")
        if (root / fname).is_file()
    ]
    docker_info = DockerInfo(
        has_dockerfile=bool(dockerfiles),
        dockerfiles=dockerfiles,
        has_compose=bool(compose_files),
        compose_files=compose_files,
        has_dockerignore=(root / ".dockerignore").is_file(),
    )

    # CI/CD detection
    workflows_dir = root / ".github" / "workflows"
    workflows = (
        [f".github/workflows/{p.name}" for p in sorted(workflows_dir.glob("*.y*ml"))]
        if workflows_dir.is_dir()
        else []
    )
    cicd_info = CiCdInfo(provider="github_actions" if workflows else None, workflows=workflows)

    # Hosting detection
    hosting_providers: list[str] = []
    hosting_configs: list[str] = []
    for cfg_name, provider in _HOSTING_CONFIG_MAP.items():
        if (root / cfg_name).is_file():
            hosting_configs.append(cfg_name)
            if provider not in hosting_providers:
                hosting_providers.append(provider)
    hosting_info = HostingInfo(detected_providers=hosting_providers, config_files=hosting_configs)

    # Determine architecture_kind & execution_target
    roles = {c.role for c in components}
    if "frontend" in roles and "backend" in roles:
        arch_kind = "fullstack_app"
        exec_target = "cloud"
    elif "backend" in roles:
        arch_kind = "api_service"
        exec_target = "cloud"
    elif "frontend" in roles:
        arch_kind = "frontend_app"
        exec_target = "cloud"
    elif "desktop" in roles:
        arch_kind = "desktop_utility"
        exec_target = "local"
    elif "cli" in roles:
        arch_kind = "cli_tool"
        exec_target = "local"
    else:
        arch_kind = "unknown"
        exec_target = "local"

    source_type = "docker" if docker_info.has_compose or docker_info.has_dockerfile else "local"

    return ProjectManifest(
        name=name,
        slug=slug,
        source_type=source_type,  # type: ignore[arg-type]
        local_path=str(root),
        repo_url=git_info.remote_url,
        architecture_kind=arch_kind,  # type: ignore[arg-type]
        recommended_execution_target=exec_target,  # type: ignore[arg-type]
        languages=languages,
        frameworks=frameworks,
        package_managers=pkg_managers,
        build_commands=build_cmds,
        start_commands=start_cmds,
        dependencies=deps,
        components=components,
        databases=databases,
        env_vars=_detect_env_vars(root),
        ports=ports,
        docker=docker_info,
        cicd=cicd_info,
        hosting=hosting_info,
        git=git_info,
    )
