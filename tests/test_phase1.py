"""Phase 1 verification tests: security, auth/RBAC, discovery, registry, environments, and audit."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Configure test environment before importing app/settings
os.environ["PROJECTDOCK_ENV"] = "test"
os.environ["PROJECTDOCK_DATABASE_URL"] = "sqlite:///./test_projectdock.db"
os.environ["PROJECTDOCK_SECRET_KEY"] = "test-secret-key-at-least-64-characters-long-for-hmac-signing-12345"

from projectdock.core.security import decrypt_secrets, encrypt_secrets, redact_secrets
from projectdock.db.session import Base, engine
from projectdock.discovery.scanner import discover_local_project
from projectdock.main import create_app


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


def test_secret_encryption_and_redaction():
    encrypted = encrypt_secrets({"API_KEY": "super-secret-value-123", "DB_PASS": "hunter2"})
    assert "super-secret-value-123" not in encrypted
    decrypted = decrypt_secrets(encrypted)
    assert decrypted == {"API_KEY": "super-secret-value-123", "DB_PASS": "hunter2"}

    raw_log = "Connecting with token=ghp_1234567890abcdefghij1234 and Authorization: Bearer abcdefghijklmnop"
    cleaned = redact_secrets(raw_log)
    assert "ghp_1234567890abcdefghij1234" not in cleaned
    assert "abcdefghijklmnop" not in cleaned
    assert "[REDACTED" in cleaned


def test_auth_bootstrap_rbac_and_api_token(client: TestClient):
    # Unauthenticated access rejected
    assert client.get("/api/v1/projects").status_code == 401

    # Bootstrap admin
    r = client.post(
        "/api/v1/auth/bootstrap",
        json={"username": "madhav", "email": "madhav@example.com", "password": "StrongPassword123!"},
    )
    assert r.status_code == 201
    assert r.json()["role"] == "admin"

    # Second bootstrap rejected
    r2 = client.post(
        "/api/v1/auth/bootstrap",
        json={"username": "other", "email": "other@example.com", "password": "StrongPassword123!"},
    )
    assert r2.status_code == 409

    # Login
    login_resp = client.post("/api/v1/auth/login", json={"username": "madhav", "password": "StrongPassword123!"})
    assert login_resp.status_code == 200
    admin_token = login_resp.json()["access_token"]
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # Create viewer user
    viewer_resp = client.post(
        "/api/v1/auth/users",
        headers=admin_headers,
        json={"username": "viewer1", "email": "viewer@example.com", "password": "ViewerPassword123!", "role": "viewer"},
    )
    assert viewer_resp.status_code == 201
    viewer_login = client.post("/api/v1/auth/login", json={"username": "viewer1", "password": "ViewerPassword123!"})
    viewer_headers = {"Authorization": f"Bearer {viewer_login.json()['access_token']}"}

    # Viewer cannot create projects
    forbidden = client.post("/api/v1/projects", headers=viewer_headers, json={"name": "BlockedProject"})
    assert forbidden.status_code == 403

    # Admin creates API token and authenticates with X-API-Token
    tok_resp = client.post("/api/v1/auth/tokens", headers=admin_headers, json={"name": "local-agent"})
    assert tok_resp.status_code == 201
    raw_api_token = tok_resp.json()["token"]
    assert raw_api_token.startswith("pd_")

    me_resp = client.get("/api/v1/auth/me", headers={"X-API-Token": raw_api_token})
    assert me_resp.status_code == 200
    assert me_resp.json()["username"] == "madhav"


def test_local_discovery_fullstack_sample_and_no_secret_leak(tmp_path: Path):
    # Create a synthetic fullstack repo with .env containing a real-looking secret
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "requirements.txt").write_text("fastapi==0.115.0\nuvicorn\npsycopg[binary]\n", encoding="utf-8")
    (backend / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")

    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text(
        '{"name":"web","scripts":{"dev":"vite","build":"vite build"},"dependencies":{"react":"^19.0.0","vite":"^6.0.0"}}',
        encoding="utf-8",
    )

    (tmp_path / "docker-compose.yml").write_text("services:\n  api:\n    build: ./backend\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET_KEY=do_not_ever_leak_this_value\nPORT=8000\n", encoding="utf-8")

    manifest = discover_local_project(tmp_path, project_name="SampleFullstack")
    assert manifest.architecture_kind == "fullstack_app"
    assert manifest.recommended_execution_target == "cloud"
    assert "Python" in manifest.languages
    assert "JavaScript" in manifest.languages
    assert "FastAPI" in manifest.frameworks
    assert "React + Vite" in manifest.frameworks
    assert "postgresql" in manifest.databases
    assert manifest.docker.has_compose is True
    assert "backend/Dockerfile" in manifest.docker.dockerfiles

    # Env var names extracted, secret value NEVER present in manifest JSON
    env_names = {e.name for e in manifest.env_vars}
    assert {"SECRET_KEY", "PORT"}.issubset(env_names)
    assert "do_not_ever_leak_this_value" not in manifest.model_dump_json()


def test_discover_and_register_real_existing_repo(client: TestClient):
    # Bootstrap and login
    client.post(
        "/api/v1/auth/bootstrap",
        json={"username": "admin", "email": "admin@example.com", "password": "StrongPassword123!"},
    )
    token = client.post("/api/v1/auth/login", json={"username": "admin", "password": "StrongPassword123!"}).json()[
        "access_token"
    ]
    headers = {"Authorization": f"Bearer {token}"}

    # Discover and register SessionVault (real local project)
    session_vault_path = Path(r"C:\Users\madha\SessionVault")
    if session_vault_path.exists():
        resp = client.post(
            "/api/v1/discover",
            headers=headers,
            json={"path": str(session_vault_path), "register": True},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["registered_project_id"] is not None
        assert "Python" in data["manifest"]["languages"]

        proj_id = data["registered_project_id"]
        manifest_resp = client.get(f"/api/v1/projects/{proj_id}/manifest", headers=headers)
        assert manifest_resp.status_code == 200
        assert manifest_resp.json()["slug"] == "sessionvault"

        # Upsert environment with secrets; response must return only secret_keys, never values
        env_resp = client.put(
            f"/api/v1/projects/{proj_id}/environments",
            headers=headers,
            json={
                "name": "local",
                "execution_mode": "local",
                "provider": "windows-local",
                "port": 8750,
                "secrets": {"GITHUB_TOKEN": "ghp_secret_value_12345678901234567890"},
            },
        )
        assert env_resp.status_code == 200
        assert env_resp.json()["secret_keys"] == ["GITHUB_TOKEN"]
        assert "ghp_secret_value" not in env_resp.text

        # Audit log recorded
        audit_resp = client.get("/api/v1/audit", headers=headers)
        assert audit_resp.status_code == 200
        actions = [e["action"] for e in audit_resp.json()]
        assert "project.register" in actions
        assert "environment.upsert" in actions
