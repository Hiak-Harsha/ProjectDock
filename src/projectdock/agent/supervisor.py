"""Windows/local process supervisor with port-conflict detection, crash recovery, and log redaction."""

from __future__ import annotations

import os
import socket
import subprocess
from pathlib import Path

import psutil

from projectdock.core.security import redact_secrets
from projectdock.db.models import ManagedProcess


def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    """Return True if a TCP port is already bound on `host`."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def collect_host_metrics() -> dict[str, object]:
    """Collect real CPU, memory, and disk utilization using psutil."""
    disk_root = "C:\\" if os.name == "nt" else "/"
    return {
        "hostname": socket.gethostname(),
        "os_name": os.name,
        "cpu_percent": float(psutil.cpu_percent(interval=0.1)),
        "memory_percent": float(psutil.virtual_memory().percent),
        "disk_percent": float(psutil.disk_usage(disk_root).percent),
    }


def is_pid_running(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        proc = psutil.Process(pid)
        return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def start_managed_process(proc_record: ManagedProcess, log_dir: str | Path = "logs") -> tuple[bool, str]:
    """Start a managed background process detached from any terminal."""
    if proc_record.pid and is_pid_running(proc_record.pid):
        return True, f"Process already running (PID {proc_record.pid})"

    if proc_record.port and is_port_in_use(proc_record.port):
        return False, f"Port conflict detected: port {proc_record.port} is already in use"

    work_dir = Path(proc_record.working_dir)
    if not work_dir.is_dir():
        return False, f"Working directory does not exist: {work_dir}"

    log_root = Path(log_dir)
    log_root.mkdir(parents=True, exist_ok=True)
    log_file = Path(proc_record.log_path) if proc_record.log_path else (log_root / f"proc_{proc_record.id}.log")
    proc_record.log_path = str(log_file)

    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW

    handle = open(log_file, "a", encoding="utf-8")
    try:
        child = subprocess.Popen(
            proc_record.command,
            cwd=str(work_dir),
            shell=True,
            stdout=handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=creationflags,
        )
    except OSError as exc:
        handle.close()
        proc_record.status = "crashed"
        return False, str(exc)
    handle.close()

    proc_record.pid = child.pid
    proc_record.status = "running"
    return True, f"Started process PID {child.pid}"


def stop_managed_process(proc_record: ManagedProcess, timeout: float = 5.0) -> tuple[bool, str]:
    """Gracefully terminate a managed process and its children."""
    if not proc_record.pid or not is_pid_running(proc_record.pid):
        proc_record.pid = None
        proc_record.status = "stopped"
        return True, "Process was not running"

    try:
        parent = psutil.Process(proc_record.pid)
        children = parent.children(recursive=True)
        for child in children:
            child.terminate()
        parent.terminate()
        _, alive = psutil.wait_procs([parent, *children], timeout=timeout)
        for p in alive:
            p.kill()
        proc_record.pid = None
        proc_record.status = "stopped"
        return True, "Process stopped cleanly"
    except psutil.NoSuchProcess:
        proc_record.pid = None
        proc_record.status = "stopped"
        return True, "Process already exited"
    except psutil.AccessDenied as exc:
        return False, f"Access denied stopping process: {exc}"


def check_and_recover_process(proc_record: ManagedProcess, log_dir: str | Path = "logs") -> tuple[str, str]:
    """Inspect process health and apply restart policy if it crashed."""
    if proc_record.status == "stopped" or proc_record.status == "paused":
        return proc_record.status, "Process intentionally inactive"

    if is_pid_running(proc_record.pid):
        proc_record.status = "running"
        return "running", f"PID {proc_record.pid} healthy"

    # Process died unexpectedly
    proc_record.pid = None
    proc_record.status = "crashed"

    should_restart = (
        proc_record.restart_policy in {"always", "on-failure"}
        and proc_record.restart_count < proc_record.max_restarts
    )
    if should_restart:
        ok, msg = start_managed_process(proc_record, log_dir=log_dir)
        if ok:
            proc_record.restart_count += 1
            return "restarted", f"Auto-restarted ({proc_record.restart_count}/{proc_record.max_restarts}): {msg}"
        return "crashed", f"Auto-restart failed: {msg}"

    return "crashed", "Process crashed and restart policy exhausted or disabled"


def read_process_logs(proc_record: ManagedProcess, tail_lines: int = 100) -> str:
    """Read tail of process log file with secret redaction."""
    if not proc_record.log_path:
        return ""
    path = Path(proc_record.log_path)
    if not path.is_file():
        return ""
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    return redact_secrets("\n".join(lines[-tail_lines:]))
