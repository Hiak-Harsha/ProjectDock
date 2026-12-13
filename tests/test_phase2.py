"""Phase 2 verification tests: GitHub integration, webhooks, deployment planner, build validation, rollback."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ["PROJECTDOCK_ENV"] = "test"
os.environ["PROJECTDOCK_DATABASE_URL"] = "sqlite:///./test_projectdock.db"
os.environ["PROJECTDOCK_SECRET_KEY"] = "test-secret-key-at-least-64-characters-long-for-hmac-signing-12345"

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


def test_register_real_github_repo_and_webhook_policy(auth_client):
    client, headers = auth_client

    # Register real public GitHub repo
    reg = client.post(
        "/api/v1/github/register",
        headers=headers,
        json={"repo": "https://github.com/Hiak-Harsha/ProjectDock", "execution_target": "cloud"},
    )
    assert reg.status_code == 201
    project_id = reg.json()["id"]
    assert reg.json()["slug"] == "projectdock"

    # Configure webhook secret & strict production policy
    conn_resp = client.put(
        f"/api/v1/projects/{project_id}/github",
        headers=headers,
        json={"repo_full_name": "Hiak-Harsha/ProjectDock", "default_branch": "main", "webhook_secret": "whsec_test_123"},
    )
    assert conn_resp.status_code == 200
    assert conn_resp.json()["has_webhook_secret"] is True

    pol_resp = client.put(
        f"/api/v1/projects/{project_id}/policies",
        headers=headers,
        json={"environment_name": "production", "branch_pattern": "main", "auto_deploy": False, "require_approval": True},
    )
    assert pol_resp.status_code == 200

    body = json.dumps({
        "ref": "refs/heads/main",
        "after": "abcdef1234567890",
        "repository": {"full_name": "Hiak-Harsha/ProjectDock"},
        "sender": {"login": "Hiak-Harsha"},
    }).encode("utf-8")

    # Invalid signature must be rejected
    bad_sig = client.post(
        "/api/v1/github/webhook",
        content=body,
        headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": "sha256=deadbeef"},
    )
    assert bad_sig.status_code == 401

    # Valid signature accepted, gated from auto-deploying to production
    sig = "sha256=" + hmac.new(b"whsec_test_123", body, hashlib.sha256).hexdigest()
    ok_hook = client.post(
        "/api/v1/github/webhook",
        content=body,
        headers={"X-GitHub-Event": "push", "X-GitHub-Delivery": "deliv-1", "X-Hub-Signature-256": sig},
    )
    assert ok_hook.status_code == 200
    assert ok_hook.json()["signature_verified"] is True
    assert "approval_required" in ok_hook.json()["action_taken"]

    # Deployment created in staging (planned), NOT production
    deps = client.get(f"/api/v1/projects/{project_id}/deployments", headers=headers).json()
    assert len(deps) == 1
    assert deps[0]["environment_name"] == "staging"
    assert deps[0]["status"] == "planned"


def test_deployment_plan_build_failure_and_rollback(auth_client, tmp_path: Path):
    client, headers = auth_client

    # Create sample Python project
    (tmp_path / "requirements.txt").write_text("fastapi\nuvicorn\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("print('ok')\n", encoding="utf-8")

    disc = client.post(
        "/api/v1/discover",
        headers=headers,
        json={"path": str(tmp_path), "register": True, "name": "SampleApi"},
    )
    assert disc.status_code == 200
    project_id = disc.json()["registered_project_id"]

    # Plan deployment
    plan_resp = client.post(
        f"/api/v1/projects/{project_id}/deployments/plan",
        headers=headers,
        json={"environment_name": "development"},
    )
    assert plan_resp.status_code == 201
    dep1_id = plan_resp.json()["id"]
    plan_data = json.loads(plan_resp.json()["plan_json"])
    assert plan_data["artifacts"]["dockerfile"] is not None
    assert plan_data["artifacts"]["ci_workflow"] is not None

    # Execute healthy build validation
    py = sys.executable
    exec1 = client.post(
        f"/api/v1/projects/{project_id}/deployments/{dep1_id}/execute",
        headers=headers,
        json={"build_command_override": f'"{py}" -m py_compile main.py'},
    )
    assert exec1.status_code == 200
    assert exec1.json()["status"] == "healthy"
    assert exec1.json()["release_tag"] == "v1"

    # Execute failing build with secret in output -> must fail & redact secret
    plan2 = client.post(
        f"/api/v1/projects/{project_id}/deployments/plan",
        headers=headers,
        json={"environment_name": "development"},
    ).json()
    exec2 = client.post(
        f"/api/v1/projects/{project_id}/deployments/{plan2['id']}/execute",
        headers=headers,
        json={"build_command_override": f'"{py}" -c "import sys; print(\'token=ghp_1234567890abcdefghij1234\'); sys.exit(2)"'},
    )
    assert exec2.status_code == 200
    assert exec2.json()["status"] == "failed"
    assert "ghp_1234567890abcdefghij1234" not in exec2.json()["build_logs"]
    assert "[REDACTED" in exec2.json()["build_logs"]

    # Rollback to healthy v1
    rb = client.post(
        f"/api/v1/projects/{project_id}/deployments/{dep1_id}/rollback",
        headers=headers,
    )
    assert rb.status_code == 201
    assert rb.json()["status"] == "healthy"
    assert rb.json()["release_tag"] == "v3"
