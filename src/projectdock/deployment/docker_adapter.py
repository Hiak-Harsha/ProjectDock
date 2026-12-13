"""Docker CLI & local build validation adapter with strict secret redaction."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from projectdock.core.security import redact_secrets


@dataclass
class CommandResult:
    ok: bool
    exit_code: int
    logs: str
    error: str | None = None


def check_docker_daemon() -> tuple[bool, str]:
    """Check if Docker CLI is installed and the daemon is reachable."""
    if not shutil.which("docker"):
        return False, "Docker CLI not found on PATH"
    try:
        proc = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode == 0:
            return True, f"Docker daemon running (v{proc.stdout.strip()})"
        return False, redact_secrets((proc.stderr or proc.stdout).strip() or "Docker daemon unreachable")
    except (subprocess.TimeoutExpired, OSError) as exc:
        return False, str(exc)


def run_build_command(command: str, cwd: str | Path, timeout_seconds: int = 180) -> CommandResult:
    """Execute a build/validation command in a project directory and redact logs."""
    work_dir = Path(cwd)
    if not work_dir.is_dir():
        return CommandResult(ok=False, exit_code=1, logs="", error=f"Working directory not found: {work_dir}")
    try:
        proc = subprocess.run(
            command,
            cwd=str(work_dir),
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        combined = redact_secrets((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else ""))
        return CommandResult(
            ok=(proc.returncode == 0),
            exit_code=proc.returncode,
            logs=combined.strip(),
            error=None if proc.returncode == 0 else f"Command exited with code {proc.returncode}",
        )
    except subprocess.TimeoutExpired:
        return CommandResult(ok=False, exit_code=124, logs="", error=f"Build timed out after {timeout_seconds}s")
    except OSError as exc:
        return CommandResult(ok=False, exit_code=1, logs="", error=str(exc))


def build_docker_image(image_tag: str, context_dir: str | Path, dockerfile: str = "Dockerfile") -> CommandResult:
    """Run `docker build` against a real Docker daemon."""
    ok, msg = check_docker_daemon()
    if not ok:
        return CommandResult(ok=False, exit_code=1, logs=msg, error=f"Docker unavailable: {msg}")
    return run_build_command(f'docker build -t "{image_tag}" -f "{dockerfile}" .', cwd=context_dir, timeout_seconds=300)
