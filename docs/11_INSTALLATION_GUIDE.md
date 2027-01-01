# 11 — Installation Guide

## Prerequisites
- **OS:** Windows 10/11 (PowerShell 5.1)
- **Python:** 3.11+ (tested on `3.13.9` / `3.14.2` venv)
- **Node.js:** 20+ (tested on `24.12.0` / `npm 11.6.2`)
- **Docker Desktop:** Running with WSL 2 Linux backend
- **Ollama:** Installed locally (`http://127.0.0.1:11434`) with `qwen2.5-coder:3b` pulled (`ollama pull qwen2.5-coder:3b`)

## Fresh Setup From Clean Source Package
```powershell
# 1. Extract ResolveQ-Source.zip and enter folder
cd ResolveQ

# 2. Backend virtual environment & dependencies
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
cd ..

# 3. Copy safe environment configuration
Copy-Item .env.example .env

# 4. Build hardened Docker sandbox images
docker build -t resolveq-sandbox-python:latest -f sandbox/Dockerfile.python sandbox
# Optional browser-enabled images (requires sandbox/Dockerfile.python-browser & Dockerfile.node;
# locally derived offline from Playwright 1.63.0 + Chromium layers when available):
docker build -t resolveq-sandbox-python-browser:latest -f sandbox/Dockerfile.python-browser .
docker build -t resolveq-sandbox-node:latest -f sandbox/Dockerfile.node .

# 5. (Optional, internal regression fixtures only) Reconstruct all 4 demo repos
# Note: internal demo repos are hidden from the default user UI (pass ?include_internal=true).
.\backend\.venv\Scripts\python.exe demo\init_demo_repos.py
.\backend\.venv\Scripts\python.exe demo\init_shipping_app.py
.\backend\.venv\Scripts\python.exe demo\init_hotel_app.py
.\backend\.venv\Scripts\python.exe demo\init_inventory_app.py
# All init scripts skip existing directories by default to protect local edits (pass --force to recreate).

# 6. Install frontend dependencies
cd frontend
npm install
cd ..

# 7. Launch everything in one click
.\START_RESOLVEQ.bat
```

## Verify Health
Run `CHECK_RESOLVEQ.bat` and confirm `RESULT: READY`. Open `http://127.0.0.1:3001`.
