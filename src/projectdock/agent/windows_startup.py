"""Windows Startup & Scheduled Task integration for ProjectDock Local Agent."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def generate_startup_script(project_root: str | Path, control_plane_url: str = "http://127.0.0.1:8742") -> str:
    """Generate a PowerShell launcher that starts the ProjectDock Local Agent hidden."""
    root = Path(project_root).resolve()
    py = Path(sys.executable).resolve()
    return (
        f'$env:PROJECTDOCK_CONTROL_PLANE_URL = "{control_plane_url}"\n'
        f'Start-Process -WindowStyle Hidden -FilePath "{py}" '
        f'-ArgumentList "-m projectdock.cli.main agent-run" -WorkingDirectory "{root}"\n'
    )


def register_windows_startup_task(
    task_name: str = "ProjectDockLocalAgent",
    project_root: str | Path = ".",
    control_plane_url: str = "http://127.0.0.1:8742",
) -> tuple[bool, str]:
    """Register a Windows logon scheduled task (non-elevated user context)."""
    if os.name != "nt":
        return False, "Windows startup registration is only supported on Windows"

    root = Path(project_root).resolve()
    script_path = root / "scripts" / "start_agent_hidden.ps1"
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_path.write_text(generate_startup_script(root, control_plane_url), encoding="utf-8")

    cmd = [
        "schtasks",
        "/Create",
        "/TN",
        task_name,
        "/TR",
        f'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{script_path}"',
        "/SC",
        "ONLOGON",
        "/F",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if proc.returncode == 0:
        return True, f"Registered Windows Scheduled Task '{task_name}' on user logon"
    return False, (proc.stderr or proc.stdout).strip() or "Failed to register scheduled task"
