# 11 — Installation Guide

## Prerequisites

- **OS:** Windows 10/11 (PowerShell 5.1)
- **Python:** 3.11+ (tested on Python 3.13 / 3.14 virtualenv)
- **Node.js:** 20+ (tested on Node.js 24.12.0 / npm 11.6.2)
- **Git:** 2.40+ (tested on Git 2.52.0)
- **Docker Desktop:** Running with WSL 2 Linux backend
- **Ollama:** Installed locally (`http://127.0.0.1:11434`) with the `qwen2.5-coder:3b` model pulled:
  ```powershell
  ollama pull qwen2.5-coder:3b
  ```

## Fresh Setup From Source

```powershell
# 1. Clone the repository and enter the folder
git clone https://github.com/Maazarfaat/ResolveQ.git
cd ResolveQ

# 2. Backend virtual environment & Python dependencies
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
cd ..

# 3. Create local environment configuration from the safe template
Copy-Item .env.example .env

# 4. Install frontend dependencies
cd frontend
npm install
cd ..
```

## Docker Sandbox Image Preparation

### A. Python FastAPI Sandbox (Independent)
`sandbox/Dockerfile.python` builds cleanly with zero external TestQ base-image dependency:

```powershell
docker build -t resolveq-sandbox-python:latest -f sandbox/Dockerfile.python sandbox
```

### B. Browser-Enabled Sandboxes (Important Base-Image Prerequisite)
> **Honest reproducibility note:** In v1.2.0, the two browser-enabled Dockerfiles depend on **locally pre-built TestQ base images** for their Playwright 1.63.0 + Chromium and Node.js 22 layers:
> - `sandbox/Dockerfile.python-browser` uses `FROM testq-sandbox-python:latest`
> - `sandbox/Dockerfile.node` uses `FROM testq-sandbox-node:latest`
>
> Those base images are **not** published on Docker Hub and are **not** bundled inside this repository. If those local base images are available on your machine, build the ResolveQ browser images from the repository root:
> ```powershell
> docker build -t resolveq-sandbox-python-browser:latest -f sandbox/Dockerfile.python-browser .
> docker build -t resolveq-sandbox-node:latest -f sandbox/Dockerfile.node .
> ```
> If you do not have `testq-sandbox-python:latest` or `testq-sandbox-node:latest` locally, you can still run the backend API, frontend UI, FastAPI Mode B investigations (via `resolveq-sandbox-python:latest`), and unit tests — browser-based Mode A/Mode B frontend execution requires supplying compatible Python/Node + Playwright/Chromium base images tagged as above (or updating the `FROM` line to your own Playwright image containing `/opt/testq/venv` and `/opt/testq/browsers`).

## Optional: Initialize Controlled Demo Repositories

Tests and walkthroughs that rely on multi-commit demo Git histories require running the reproducible initialization scripts first (they skip existing directories by default to protect local edits; pass `--force` to recreate):

```powershell
.\backend\.venv\Scripts\python.exe demo\init_demo_repos.py
.\backend\.venv\Scripts\python.exe demo\init_shipping_app.py
.\backend\.venv\Scripts\python.exe demo\init_hotel_app.py
.\backend\.venv\Scripts\python.exe demo\init_inventory_app.py
```

Internal demo repositories are hidden from the default user-facing repository picker (`?include_internal=true` exposes them for testing).

## Starting ResolveQ (Windows)

```powershell
# One-click startup (checks Python/Node/Docker/Ollama, starts backend + frontend, opens browser)
.\START_RESOLVEQ.bat

# Read-only health check (returns READY / DEGRADED / NOT READY)
.\CHECK_RESOLVEQ.bat

# Safely stop ResolveQ-owned processes when idle
.\STOP_RESOLVEQ.bat
```

## Service URLs

- **Frontend UI:** `http://127.0.0.1:3001`
- **Backend API & Docs:** `http://127.0.0.1:8001` (`/health`, `/docs`)
- **Ollama Local Runtime:** `http://127.0.0.1:11434`

## Running Tests & Frontend Build

```powershell
# Backend test suite (ensure no running backend locks resolveq.db if using the same working directory)
cd backend
.\.venv\Scripts\python.exe -m pytest -q tests

# Frontend production build
cd ..\frontend
npm run build
```
