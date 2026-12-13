"""Phase 3 verification tests: local process supervision, crash recovery, health checks, and incidents."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ["PROJECTDOCK_ENV"] = "test"
os.environ["PROJECTDOCK_DATABASE_URL"] = "sqlite:///./test_projectdock.db"
os.environ["PROJECTDOCK_SECRET_KEY"] = "test-secret-key-at-least-64-characters-long-for-hmac-signing-12345"

from projectdock.agent.windows_startup import generate_startup_script
from projectdock.db.session import Base, engine
from projectdock.main import create_app


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def auth_client():
    app = create_app()
    with TestClient(app) as client:
        client.post(
            "/api/v1/auth/bootstrap",
            json={"username": "admin", "email": "admin@example.com", "password": "StrongPassword123!"},
        )
        token = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "StrongPassword123!"},
        ).json()["access_token"]
        yield client, {"Authorization": f"Bearer {token}"}


def test_process_lifecycle_crash_recovery_and_log_redaction(auth_client, tmp_path: Path):
    client, headers = auth_client
    proj = client.post("/api/v1/projects", headers=headers, json={"name": "WorkerApp"}).json()

    # Register a short-lived python process that prints a secret and exits immediately
    (tmp_path / "worker.py").write_text(
        "import sys\nprint('token=ghp_1234567890abcdefghij1234', flush=True)\nsys.exit(1)\n",
        encoding="utf-8",
    )
    py = sys.executable
    cmd = f'"{py}" worker.py'
    proc = client.post(
        "/api/v1/processes",
        headers=headers,
        json={
            "project_id": proj["id"],
            "command": cmd,
            "working_dir": str(tmp_path),
            "restart_policy": "on-failure",
            "max_restarts": 2,
            "auto_start_on_boot": True,
        },
    ).json()

    # Start process
    started = client.post(f"/api/v1/processes/{proc['id']}/start", headers=headers)
    assert started.status_code == 200
    assert started.json()["status"] == "running"
    assert started.json()["pid"] is not None

    # Wait for it to exit, then supervise -> should auto-restart
    time.sleep(1.5)
    sup = client.post(f"/api/v1/processes/{proc['id']}/supervise", headers=headers)
    assert sup.status_code == 200
    assert sup.json()["restart_count"] == 1
    assert sup.json()["status"] == "running"

    # Wait for restarted process to flush stdout, then verify logs have secret redacted
    time.sleep(0.5)
    logs = client.get(f"/api/v1/processes/{proc['id']}/logs", headers=headers).json()["logs"]
    assert "ghp_1234567890abcdefghij1234" not in logs
    assert "[REDACTED" in logs

    # Stop cleanly
    stopped = client.post(f"/api/v1/processes/{proc['id']}/stop", headers=headers)
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "stopped"


def test_health_check_incident_deduplication_and_agent_heartbeat(auth_client):
    client, headers = auth_client
    proj = client.post("/api/v1/projects", headers=headers, json={"name": "CloudSvc"}).json()

    # Register log notification channel
    ch = client.post(
        "/api/v1/notifications/channels",
        headers=headers,
        json={"name": "console-log", "channel_type": "log"},
    )
    assert ch.status_code == 201

    # Unreachable port -> health check should fail and open exactly 1 incident after threshold=2
    hc = client.post(
        "/api/v1/health-checks",
        headers=headers,
        json={
            "project_id": proj["id"],
            "environment_name": "production",
            "target_url": "http://127.0.0.1:59999/health",
            "failure_threshold": 2,
        },
    ).json()

    r1 = client.post(f"/api/v1/health-checks/{hc['id']}/run", headers=headers).json()
    assert r1["last_status"] == "unhealthy"
    assert r1["consecutive_failures"] == 1
    assert len(client.get("/api/v1/incidents", headers=headers).json()) == 0

    r2 = client.post(f"/api/v1/health-checks/{hc['id']}/run", headers=headers).json()
    assert r2["consecutive_failures"] == 2
    incidents = client.get("/api/v1/incidents", headers=headers).json()
    assert len(incidents) == 1
    assert incidents[0]["status"] == "open"

    # 3rd failure must NOT create duplicate incident
    client.post(f"/api/v1/health-checks/{hc['id']}/run", headers=headers)
    assert len(client.get("/api/v1/incidents", headers=headers).json()) == 1

    # Agent heartbeat
    hb = client.post(
        "/api/v1/agents/heartbeat",
        headers=headers,
        json={"name": "win-laptop", "hostname": "MADHAV-PC", "cpu_percent": 12.5, "memory_percent": 45.0, "disk_percent": 60.0},
    )
    assert hb.status_code == 200
    assert hb.json()["status"] == "online"

    # Windows startup script generation
    script = generate_startup_script(".")
    assert "agent-run" in script


def test_one_click_launch_local_from_project(auth_client, tmp_path: Path):
    client, headers = auth_client
    (tmp_path / "requirements.txt").write_text("fastapi\nuvicorn\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")

    disc = client.post(
        "/api/v1/discover",
        headers=headers,
        json={"path": str(tmp_path), "register": True, "name": "OneClickSvc"},
    ).json()
    pid = disc["registered_project_id"]

    # Mock/override start command to a lightweight python sleep so test doesn't bind port 8000 if occupied
    # First test that launch-local infers uvicorn command or fails cleanly if port 8000 is busy;
    # here we test inference + ManagedProcess creation via launch-local
    launch = client.post(f"/api/v1/projects/{pid}/launch-local", headers=headers)
    assert launch.status_code in (200, 409)
    procs = client.get("/api/v1/processes", headers=headers).json()
    assert len(procs) == 1
    assert "uvicorn" in procs[0]["command"]
    if launch.status_code == 200:
        client.post(f"/api/v1/processes/{procs[0]['id']}/stop", headers=headers)
