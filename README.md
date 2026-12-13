# ProjectDock

**Personal Software Infrastructure, Deployment & Lifecycle Automation Platform**

ProjectDock is a centralized control plane and execution platform for discovering, registering, configuring, deploying, monitoring, and recovering independently developed software projects (local Windows services and cloud-hosted applications).

---

## Phase 1 Capabilities (Implemented)
- **Central Control Plane API** (`FastAPI` + `SQLAlchemy 2.0` + `Alembic`)
- **Authentication & RBAC**: Bootstrap admin, PBKDF2-HMAC-SHA256 passwords, HMAC-SHA256 bearer tokens, scoped API tokens (`pd_...`), role checks (`admin`, `operator`, `viewer`), and `audit_events` logging.
- **Secret Protection**: Fernet-encrypted environment secret storage, automatic secret redaction in logs/audit payloads, and read-only `.env` key-name extraction (never reads/stores `.env` values during discovery).
- **Local Project Discovery & Manifest Engine**: Inspects local directories (including multi-component monorepos) to detect languages, frameworks, package managers, build/start commands, dependencies, databases, Dockerfiles/Compose, GitHub Actions, hosting configs, ports, and Git metadata.
- **CLI (`projectdock`)**: `projectdock discover <path>` and `projectdock serve`.

---

## Windows Installation & Local Development Workflow

1. **Clone / Enter Repository**
   ```powershell
   cd C:\Users\madha\ProjectDock
   ```
2. **Run Setup Script**
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
   ```
   This creates `.venv`, installs dependencies, copies `.env.example` to `.env` if missing, and runs `alembic upgrade head`.
3. **Start Control Plane**
   ```powershell
   .\.venv\Scripts\python.exe -m projectdock.cli.main serve --reload
   ```
   API docs available at `http://127.0.0.1:8742/docs`.
4. **Run Tests**
   ```powershell
   .\.venv\Scripts\pytest.exe -v
   ```

---

## Production Deployment Notes
- Set `PROJECTDOCK_ENV=production`
- Set a strong `PROJECTDOCK_SECRET_KEY` and `PROJECTDOCK_ENCRYPTION_KEY` (Fernet key)
- Point `PROJECTDOCK_DATABASE_URL` to PostgreSQL (`postgresql+psycopg://...`)
- Run `alembic upgrade head` before starting `uvicorn projectdock.main:app` behind a TLS reverse proxy.

---

## External Accounts & Credentials (Upcoming Phases)
- **GitHub App / OAuth** (Phase 2): Required for repository webhooks and status checks.
- **Docker Desktop** (Phase 2): Required for local container builds.
- **Cloud Provider Tokens** (Phase 4): Vercel / Cloudflare / Railway / Render / Fly.io API tokens (optional, per-provider).
- **Ollama** (Phase 6): Local `llama3.2:latest` for AI Operations diagnostics.
