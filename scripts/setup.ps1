$ErrorActionPreference = "Stop"

Write-Host "Setting up ProjectDock..." -ForegroundColor Cyan

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example (update secrets before production use)." -ForegroundColor Yellow
}

.\.venv\Scripts\alembic.exe upgrade head
Write-Host "ProjectDock Phase 1 setup complete." -ForegroundColor Green
