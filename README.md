# ProjectDock

**Personal Software Infrastructure, Deployment & Lifecycle Automation Platform**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-141413?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Next.js 15](https://img.shields.io/badge/Next.js-15-141413?style=flat-square&logo=next.js&logoColor=white)](https://nextjs.org/)
[![SQLAlchemy 2.0](https://img.shields.io/badge/SQLAlchemy-2.0-D9480F?style=flat-square)](https://www.sqlalchemy.org/)
[![Tauri v2](https://img.shields.io/badge/Desktop-Tauri%20v2-141413?style=flat-square&logo=tauri&logoColor=white)](https://v2.tauri.app/)

![ProjectDock Architecture Overview](./docs/images/projectdock-hero.jpg)

ProjectDock is a centralized software infrastructure and lifecycle management platform for independently developed applications—especially software built with AI coding agents. It eliminates repetitive manual work by providing a single control plane to **discover, register, configure, build, deploy, supervise, monitor, diagnose, and recover** both local Windows applications and cloud-hosted services.

---

## Why ProjectDock?

Applications built with AI coding tools often work on `localhost`, then break or disappear when terminals close, environments drift, or hosting sleeps. ProjectDock solves this without locking your projects into a proprietary host:

1. **Centralized Identity & Manifests**: Every project gets a structured operational record (`ProjectManifest`) and environment matrix (`local`, `development`, `staging`, `production`).
2. **Hybrid Execution (Cloud + Local)**: Web apps and APIs deploy to cloud providers (`Render`, `Vercel`, `Docker`), while desktop tools and local backends run detached on Windows without keeping terminals open.
3. **Deterministic Core, Bounded AI**: Process supervision, health checks, HMAC webhooks, builds, and rollbacks are 100% deterministic; local Ollama (`llama3.2:latest`) assists with root-cause diagnosis under strict 3-tier permission gates.
4. **Zero Secret Leakage & Portability**: Environment secrets and provider tokens are Fernet-encrypted, logs are automatically redacted, and projects never depend on ProjectDock to run.

---

## System Architecture

```mermaid
flowchart TB
    UI["Next.js 15 Dashboard (:3000)<br/>Ctrl+K Command Palette · 7 Operational Views"]
    DESK["Tauri v2 Windows Companion<br/>System Tray · Quick Launcher"]
    CLI["ProjectDock CLI<br/>discover · plan · serve · agent-run"]

    API["FastAPI Control Plane (:8742 /api/v1)<br/>PBKDF2 + HMAC Auth · RBAC · Fernet Vault · Audit Log"]

    UI --> API
    DESK --> API
    CLI --> API

    subgraph Core["Control Plane Engines"]
        DISC["Read-Only Discovery & Manifest Engine"]
        DEP["Deployment Planner, Docker Adapter & Rollback"]
        MON["HTTP Health Checks & Deduplicated Incidents"]
        AI["AI Operations Agent (Ollama + Deterministic Fallback)"]
    end

    API --> Core
    DB[("SQLAlchemy 2.0 + Alembic<br/>SQLite Dev / PostgreSQL Prod")]
    Core --> DB

    subgraph Execution["Hybrid Execution Targets"]
        GH["GitHub REST API &<br/>HMAC-SHA256 Webhooks"]
        CLOUD["Cloud Deployers<br/>Render · Vercel · Provider Catalog"]
        WIN["Windows Local Agent<br/>Detached Processes · psutil · Boot Startup"]
    end

    DEP --> GH
    DEP --> CLOUD
    MON --> WIN
```

---

## Implemented Capabilities (Phases 1–6)

| Phase | Subsystem | Key Features |
|---|---|---|
| **Phase 1** | **Control Plane & Discovery** | Bootstrap admin + RBAC (`admin`, `operator`, `viewer`), HMAC bearer & `pd_...` API tokens, Fernet secret vault, read-only local project scanner (languages, frameworks, monorepo components, databases, `.env` key names only, Docker, CI/CD, Git), and versioned `ProjectManifest`. |
| **Phase 2** | **Deployment & GitHub** | Architecture-aware `DeploymentPlan` + portable `Dockerfile` / `docker-compose.yml` / GitHub Actions CI previews, Docker CLI build validation, release history, 1-click rollback, GitHub repo registration, HMAC-SHA256 webhook receiver, and branch `DeploymentPolicy` gates. |
| **Phase 3** | **Windows Local Agent & Monitoring** | Detached background process supervision (`CREATE_NO_WINDOW`), port-conflict detection, `psutil` CPU/RAM/disk metrics, automatic crash recovery (`on-failure`/`always`), Windows logon Scheduled Task registration, 1-click `launch-local`, HTTP health checks, deduplicated incidents, and notification channels. |
| **Phase 4** | **Cloud Deployers & Dashboard** | Real Render (`v1/services`) and Vercel (`v13/deployments`) REST API deployers, encrypted `ProviderCredential` vault, honest provider catalog (sleep policies, free-tier limits, costs), and Next.js 15 + TypeScript Control Plane Dashboard. |
| **Phase 5** | **Desktop Companion** | Tauri v2 Windows system-tray application (`desktop/`) with quick project start/stop controls and local agent status. |
| **Phase 6** | **AI Operations Agent** | Local Ollama (`llama3.2:latest`) failure diagnosis with `<untrusted_data>` prompt-injection delimiters, automatic deterministic rule-engine fallback, 3-tier action classification (`read_only`, `low_risk`, `destructive_requires_approval`), and audit logging. |

---

## Repository Structure

```text
ProjectDock/
├── dashboard/                  # Next.js 15 + TypeScript Control Plane UI
│   └── src/app/
│       ├── layout.tsx          # Instrument Serif + Inter + JetBrains Mono typography
│       ├── globals.css         # Architectural light-mode theme tokens
│       └── page.tsx            # 7 operational views + Ctrl+K Command Palette
├── desktop/                    # Tauri v2 Windows System Tray Companion
│   ├── src/index.html          # Companion UI
│   └── src-tauri/              # Rust tray icon & window host
├── docs/images/                # Documentation diagrams
├── migrations/                 # Alembic database migrations (0001 -> 0004)
├── scripts/
│   └── setup.ps1               # Windows one-command setup script
├── src/projectdock/
│   ├── agent/                  # Windows process supervisor, runner loop, logon task
│   ├── ai/                     # Ollama + deterministic failure diagnosis agent
│   ├── api/routes/             # auth, projects, deployments, github, monitoring, operations
│   ├── cli/                    # Typer CLI (projectdock)
│   ├── core/                   # Pydantic settings, PBKDF2, HMAC tokens, Fernet, redaction
│   ├── db/                     # SQLAlchemy 2.0 ORM models & session
│   ├── deployment/             # Planner, Docker adapter, Render/Vercel deployers, rollback
│   ├── discovery/              # Read-only local project scanner
│   ├── integrations/           # GitHub REST client & webhook verifier
│   ├── monitoring/             # HTTP health checks & deduplicated incident engine
│   └── schemas/                # Typed Pydantic API & ProjectManifest schemas
├── tests/                      # Automated pytest suite (Phases 1–6)
├── .env.example                # Environment template
├── alembic.ini                 # Alembic configuration
└── pyproject.toml              # Package metadata & dependencies
```

---

## Quick Start (Windows)

### 1. Run Setup Script
```powershell
cd C:\Users\madha\ProjectDock
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
```
This creates `.venv`, installs `projectdock` and dependencies, copies `.env.example` to `.env`, and runs `alembic upgrade head`.

### 2. Start the Control Plane, Dashboard & Local Agent
```powershell
# Terminal 1: FastAPI Control Plane (http://127.0.0.1:8742/docs)
.\.venv\Scripts\python.exe -m projectdock.cli.main serve --reload

# Terminal 2: Next.js Dashboard (http://127.0.0.1:3000)
cd dashboard
npm install
npm run dev

# Terminal 3: Windows Local Execution Agent
.\.venv\Scripts\python.exe -m projectdock.cli.main agent-run --interval 15
```

### 3. Bootstrap Your Admin Account (One-Time)
```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8742/api/v1/auth/bootstrap" `
  -ContentType "application/json" `
  -Body '{"username":"yourname","email":"you@example.com","password":"YourStrongPassword123!"}'
```
Then open **`http://127.0.0.1:3000`**, sign in, and press **`Ctrl+K`** or click **+ Register Project**.

### 4. Optional: Auto-Start Local Agent on Windows Login
```powershell
.\.venv\Scripts\python.exe -c "from projectdock.agent.windows_startup import register_windows_startup_task; print(register_windows_startup_task(project_root=r'C:\Users\madha\ProjectDock'))"
```

---

## CLI Reference

```powershell
# Inspect a local directory and print its ProjectManifest JSON (read-only)
.\.venv\Scripts\projectdock.exe discover C:\path\to\project

# Generate a deployment plan + Dockerfile / Compose / CI workflow preview
.\.venv\Scripts\projectdock.exe plan C:\path\to\project --env development

# Start the Control Plane API server
.\.venv\Scripts\projectdock.exe serve --host 127.0.0.1 --port 8742

# Run one supervision + heartbeat cycle, or continuous agent daemon
.\.venv\Scripts\projectdock.exe agent-tick
.\.venv\Scripts\projectdock.exe agent-run --interval 15
```

---

## Key REST API Endpoints (`/api/v1`)

- **Auth & RBAC**: `POST /auth/bootstrap`, `POST /auth/login`, `POST /auth/users`, `POST /auth/tokens`, `GET /auth/me`
- **Discovery & Registry**: `POST /discover`, `GET /projects`, `GET /projects/{id}/manifest`, `PUT /projects/{id}/environments`
- **Deployments & Rollback**: `POST /projects/{id}/deployments/plan`, `POST /projects/{id}/deployments/{dep_id}/execute`, `POST /projects/{id}/deployments/{dep_id}/rollback`, `PUT /projects/{id}/policies`
- **1-Click Cloud & Local Launch**: `POST /projects/{id}/deploy-cloud`, `POST /projects/{id}/launch-local`, `PUT /providers/{provider_id}/credentials`, `GET /providers`
- **GitHub**: `POST /github/register`, `PUT /projects/{id}/github`, `POST /github/webhook`, `GET /github/events`
- **Monitoring & AI Ops**: `POST /agents/heartbeat`, `POST /processes`, `POST /processes/{id}/start|stop|supervise`, `POST /health-checks/{id}/run`, `GET /incidents`, `POST /ai/diagnose/{id}`, `GET /audit`

---

## Security & Secret Protection

- **Password & Token Security**: Passwords hashed with PBKDF2-HMAC-SHA256 (`310,000` iterations); bearer tokens signed with HMAC-SHA256; API tokens (`pd_...`) stored as SHA-256 hashes.
- **Encrypted Credential Vault**: Environment secrets and cloud provider tokens (`RENDER_API_KEY`, `VERCEL_TOKEN`) are encrypted at rest with Fernet (`PROJECTDOCK_ENCRYPTION_KEY`) and never returned in plaintext.
- **Log & Discovery Redaction**: Build logs, process logs, and audit payloads automatically redact common token/password patterns; local `.env` discovery extracts variable names only.
- **Webhook Verification**: GitHub webhooks require valid `X-Hub-Signature-256` HMAC-SHA256 signatures.

---

## Testing & Verification

```powershell
# Run full backend test suite (Phases 1–6)
.\.venv\Scripts\pytest.exe -v

# Verify dashboard TypeScript & production build
cd dashboard
npm run build
```

---

## Production Deployment & External Credentials

- **Database**: Set `PROJECTDOCK_DATABASE_URL` to PostgreSQL (`postgresql+psycopg://...`) and run `alembic upgrade head`.
- **Security**: Set `PROJECTDOCK_ENV=production`, a strong 64+ char `PROJECTDOCK_SECRET_KEY`, and a Fernet `PROJECTDOCK_ENCRYPTION_KEY`.
- **Optional External Credentials**:
  - `RENDER_API_KEY` / `VERCEL_TOKEN`: Saved via **Settings → Cloud Provider Credentials** for 1-click cloud deployments.
  - `PROJECTDOCK_GITHUB_TOKEN` / `PROJECTDOCK_GITHUB_WEBHOOK_SECRET`: For private GitHub repositories and webhook verification.
  - **Ollama** (`llama3.2:latest` at `http://127.0.0.1:11434`): Optional local AI diagnostics (automatically falls back to deterministic rules when offline).
  - **Rust / Cargo**: Required only to compile the native Windows `.exe` for the Tauri desktop companion (`cd desktop; cargo tauri dev`).
