"""Phase 4 & Phase 6 verification tests: cloud provider metadata, URL verification, AI Operations."""

from __future__ import annotations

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


def test_provider_catalog_honest_limits(auth_client):
    client, headers = auth_client
    resp = client.get("/api/v1/providers", headers=headers)
    assert resp.status_code == 200
    providers = {p["id"]: p for p in resp.json()}
    assert "render" in providers
    assert providers["render"]["sleeps_on_free_tier"] is True
    assert providers["windows-local"]["supports_always_on"] is False
    assert providers["vps-docker"]["supports_always_on"] is True


def test_ai_operations_diagnosis_and_audit_trail(auth_client, tmp_path: Path):
    client, headers = auth_client
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("print('hi')\n", encoding="utf-8")

    disc = client.post(
        "/api/v1/discover",
        headers=headers,
        json={"path": str(tmp_path), "register": True, "name": "AiTargetApi"},
    ).json()
    project_id = disc["registered_project_id"]

    plan = client.post(
        f"/api/v1/projects/{project_id}/deployments/plan",
        headers=headers,
        json={"environment_name": "production"},
    ).json()

    # Trigger a failing build
    py = sys.executable
    client.post(
        f"/api/v1/projects/{project_id}/deployments/{plan['id']}/execute",
        headers=headers,
        json={"build_command_override": f'"{py}" -c "import sys; print(\'ModuleNotFoundError: No module named fastapi\'); sys.exit(1)"'},
    )

    diag = client.post(
        f"/api/v1/ai/diagnose/{project_id}",
        headers=headers,
        json={"use_ollama": False},
    )
    assert diag.status_code == 200
    data = diag.json()
    assert data["provider_used"] == "deterministic"
    tiers = {a["tier"] for a in data["proposed_actions"]}
    assert "read_only" in tiers
    assert "destructive_requires_approval" in tiers

    # Verify audit event recorded
    audits = client.get("/api/v1/audit", headers=headers).json()
    assert any(a["action"] == "ai.diagnose" for a in audits)


def test_cloud_provider_credentials_and_auto_selection(auth_client):
    client, headers = auth_client

    # Register frontend project -> should auto-select vercel and fail honestly when VERCEL_TOKEN is missing
    fe = client.post(
        "/api/v1/projects",
        headers=headers,
        json={
            "name": "MyFrontend",
            "source_type": "github",
            "repo_url": "https://github.com/Hiak-Harsha/ProjectDock",
            "architecture_kind": "frontend_app",
            "execution_target": "cloud",
        },
    ).json()

    missing = client.post(f"/api/v1/projects/{fe['id']}/deploy-cloud", headers=headers, json={})
    assert missing.status_code == 400
    assert "VERCEL_TOKEN" in missing.text

    # Save encrypted Render credentials -> providers endpoint reflects credentials_configured=True without leaking secret
    save = client.put(
        "/api/v1/providers/render/credentials",
        headers=headers,
        json={"secrets": {"RENDER_API_KEY": "rnd_super_secret_123"}},
    )
    assert save.status_code == 200
    assert save.json()["credentials_configured"] is True

    providers = {p["id"]: p for p in client.get("/api/v1/providers", headers=headers).json()}
    assert providers["render"]["credentials_configured"] is True
    assert "rnd_super_secret_123" not in str(providers)
