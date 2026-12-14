"""Tests for Autonomous Health-Check Scheduler, SSE Log Streaming, and AI Approve & Execute Remediation."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ["PROJECTDOCK_ENV"] = "test"
os.environ["PROJECTDOCK_DATABASE_URL"] = "sqlite:///./test_projectdock.db"
os.environ["PROJECTDOCK_SECRET_KEY"] = "test-secret-key-at-least-64-characters-long-for-hmac-signing-12345"

from projectdock.db.models import Deployment, HealthCheck, Incident, ManagedProcess
from projectdock.db.session import Base, SessionLocal, engine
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


def _create_project(client: TestClient, headers: dict, tmp_path: Path, name: str = "UpgradeApp") -> str:
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("print('ok')\n", encoding="utf-8")
    resp = client.post(
        "/api/v1/discover",
        headers=headers,
        json={"path": str(tmp_path), "register": True, "name": name},
    )
    assert resp.status_code == 200
    return resp.json()["registered_project_id"]


def test_scheduler_status_and_run_due_health_checks(auth_client, tmp_path: Path, monkeypatch):
    client, headers = auth_client
    project_id = _create_project(client, headers, tmp_path)

    # Mock httpx.Client inside monitoring.health so TestClient is unaffected
    class _FakeResp:
        status_code = 200

    class _FakeHttpClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            return _FakeResp()

    monkeypatch.setattr("projectdock.monitoring.health.httpx.Client", _FakeHttpClient)

    # Create two checks: one due (never checked), one recently checked (not due)
    hc_due = client.post(
        "/api/v1/health-checks",
        headers=headers,
        json={"project_id": project_id, "target_url": "http://127.0.0.1:9001/health", "interval_seconds": 60},
    ).json()
    hc_fresh = client.post(
        "/api/v1/health-checks",
        headers=headers,
        json={"project_id": project_id, "target_url": "http://127.0.0.1:9002/health", "interval_seconds": 300},
    ).json()

    with SessionLocal() as db:
        fresh = db.get(HealthCheck, hc_fresh["id"])
        assert fresh is not None
        fresh.last_checked_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        fresh.last_status = "healthy"
        db.commit()

    sched = client.get("/api/v1/monitoring/scheduler/status", headers=headers)
    assert sched.status_code == 200
    assert sched.json()["enabled"] is False  # disabled in test env

    due_resp = client.post("/api/v1/monitoring/health-checks/run-due", headers=headers)
    assert due_resp.status_code == 200
    evaluated_ids = [item["id"] for item in due_resp.json()]
    assert evaluated_ids == [hc_due["id"]]
    assert due_resp.json()[0]["last_status"] == "healthy"

    listed = client.get("/api/v1/health-checks", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 2


def test_sse_process_log_stream(auth_client, tmp_path: Path):
    client, headers = auth_client
    project_id = _create_project(client, headers, tmp_path)

    log_file = tmp_path / "proc.log"
    log_file.write_text("booting service\nlistening on 8080\n", encoding="utf-8")

    proc = client.post(
        "/api/v1/processes",
        headers=headers,
        json={"project_id": project_id, "command": "python main.py", "working_dir": str(tmp_path)},
    ).json()

    with SessionLocal() as db:
        rec = db.get(ManagedProcess, proc["id"])
        assert rec is not None
        rec.log_path = str(log_file)
        db.commit()

    resp = client.get(f"/api/v1/processes/{proc['id']}/logs/stream?once=true", headers=headers)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert "booting service" in resp.text
    assert "listening on 8080" in resp.text
    assert "event: end" in resp.text


def test_ai_approve_and_execute_remediation(auth_client, tmp_path: Path):
    client, headers = auth_client
    project_id = _create_project(client, headers, tmp_path)

    with SessionLocal() as db:
        now = datetime.now(timezone.utc)
        db.add(
            Deployment(
                project_id=project_id,
                environment_name="production",
                provider="render",
                status="healthy",
                branch="main",
                release_tag="v1",
                endpoint_url="https://example.onrender.com",
                build_logs="Build succeeded",
                triggered_by="admin",
                started_at=now - timedelta(minutes=10),
                finished_at=now - timedelta(minutes=9),
            )
        )
        db.add(
            Deployment(
                project_id=project_id,
                environment_name="production",
                provider="render",
                status="failed",
                branch="main",
                release_tag="v2",
                build_logs="ModuleNotFoundError: No module named fastapi",
                failure_reason="Build failed with exit code 1",
                triggered_by="admin",
                started_at=now - timedelta(minutes=2),
                finished_at=now - timedelta(minutes=1),
            )
        )
        db.add(
            Incident(
                project_id=project_id,
                source="health_check",
                severity="critical",
                title="Production down",
                detail="502 Bad Gateway",
                status="open",
                dedup_key=f"hc:{project_id}",
            )
        )
        db.commit()

    # 1. Read-only action succeeds without approval
    r1 = client.post(
        f"/api/v1/ai/execute/{project_id}",
        headers=headers,
        json={"action_type": "inspect_logs", "tier": "read_only", "approved": False},
    )
    assert r1.status_code == 200
    assert "ModuleNotFoundError" in r1.json()["detail"]["deployment_logs"]

    # 2. Low-risk action switches target to windows-local
    r2 = client.post(
        f"/api/v1/ai/execute/{project_id}",
        headers=headers,
        json={"action_type": "plan_local_execution", "tier": "low_risk", "approved": False},
    )
    assert r2.status_code == 200
    assert r2.json()["detail"]["execution_target"] == "windows-local"

    # 3. Destructive action without approval is rejected
    r3_denied = client.post(
        f"/api/v1/ai/execute/{project_id}",
        headers=headers,
        json={"action_type": "rollback_deployment", "tier": "destructive_requires_approval", "approved": False},
    )
    assert r3_denied.status_code == 400

    # 4. Destructive action with explicit approval succeeds, rolls back, and resolves open incident
    r3_ok = client.post(
        f"/api/v1/ai/execute/{project_id}",
        headers=headers,
        json={
            "action_type": "rollback_deployment",
            "tier": "destructive_requires_approval",
            "approved": True,
            "title": "Roll back to previous healthy deployment",
        },
    )
    assert r3_ok.status_code == 200
    assert r3_ok.json()["detail"]["restored_from_release"] == "v1"
    assert r3_ok.json()["detail"]["resolved_incidents"] == 1

    incidents = client.get("/api/v1/incidents", headers=headers).json()
    assert incidents[0]["status"] == "resolved"

    audits = client.get("/api/v1/audit?limit=10", headers=headers).json()
    assert any(a["action"] == "ai.execute_action" for a in audits)
