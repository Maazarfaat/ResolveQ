"""Create a controlled 4th-domain FastAPI app: inventory-manager-app (Phase 6F).

Genuine 4-commit Git history (NOT connected to any hardcoded engine rule):
  v1.0.0 — Stable inventory allocation, validation, and reorder check
  v1.1.0 — Unsafe candidate: allocation correct, removes negative-quantity validation (regression!)
  v1.2.0 — Faulty: double-deducts allocated quantity + harmless misleading DB timeout log
  v1.3.0 — Head (faulty): minor label update; double-deduction & misleading log remain

Run independently; ResolveQ discovers routes via OpenAPI and tests via user-supplied probes.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parent / "repos" / "inventory-manager-app"

APP_V100 = '''from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="StockPilot Inventory Manager", version="1.0.0")

INVENTORY = {
    "SKU-A": {"name": "Industrial Sensor", "stock": 50, "reorder_point": 10, "unit_cost": 25.0},
    "SKU-B": {"name": "Control Valve", "stock": 20, "reorder_point": 5, "unit_cost": 80.0},
}

class AllocationRequest(BaseModel):
    sku: str
    quantity: int

@app.get("/health")
def health():
    return {"status": "ok", "db_connected": True, "service": "inventory-manager"}

@app.get("/version")
def version():
    return {"version": "1.0.0", "service": "inventory-manager"}

@app.get("/items")
def list_items():
    return {"items": INVENTORY, "db_connected": True}

@app.get("/diagnostics/logs")
def diagnostic_logs():
    return {"logs": [{"level": "info", "source": "stockpilot", "message": "Inventory service initialized"}]}

@app.post("/allocate")
def allocate(req: AllocationRequest):
    if req.sku not in INVENTORY:
        raise HTTPException(status_code=404, detail="Unknown SKU")
    if req.quantity <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be positive")
    item = INVENTORY[req.sku]
    if req.quantity > item["stock"]:
        raise HTTPException(status_code=409, detail="Insufficient stock")
    remaining = item["stock"] - req.quantity
    total_cost = round(req.quantity * item["unit_cost"], 2)
    return {
        "sku": req.sku,
        "requested_quantity": req.quantity,
        "allocated_quantity": req.quantity,
        "remaining_stock": remaining,
        "total_cost": total_cost,
        "needs_reorder": remaining <= item["reorder_point"],
        "request_trace": {"db_connected": True, "cache_fallback_used": False},
    }
'''

APP_V110 = APP_V100.replace('version="1.0.0"', 'version="1.1.0"').replace('"version": "1.0.0"', '"version": "1.1.0"').replace(
    '    if req.quantity <= 0:\n        raise HTTPException(status_code=400, detail="Quantity must be positive")\n',
    ''
)

APP_V120 = '''from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="StockPilot Inventory Manager", version="1.2.0")

INVENTORY = {
    "SKU-A": {"name": "Industrial Sensor", "stock": 50, "reorder_point": 10, "unit_cost": 25.0},
    "SKU-B": {"name": "Control Valve", "stock": 20, "reorder_point": 5, "unit_cost": 80.0},
}

_LOGS = [
    {"level": "error", "source": "db.pool", "message": "Connection timeout to inventory replica; fallback to cached stock snapshot"},
]

class AllocationRequest(BaseModel):
    sku: str
    quantity: int

@app.get("/health")
def health():
    return {"status": "ok", "db_connected": True, "service": "inventory-manager"}

@app.get("/version")
def version():
    return {"version": "1.2.0", "service": "inventory-manager"}

@app.get("/items")
def list_items():
    return {"items": INVENTORY, "db_connected": True}

@app.get("/diagnostics/logs")
def diagnostic_logs():
    return {"logs": _LOGS}

@app.post("/allocate")
def allocate(req: AllocationRequest):
    if req.sku not in INVENTORY:
        raise HTTPException(status_code=404, detail="Unknown SKU")
    if req.quantity <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be positive")
    item = INVENTORY[req.sku]
    if req.quantity > item["stock"]:
        raise HTTPException(status_code=409, detail="Insufficient stock")
    # Defect: erroneously doubles the deducted allocation quantity
    deducted = req.quantity * 2
    remaining = item["stock"] - deducted
    total_cost = round(req.quantity * item["unit_cost"], 2)
    return {
        "sku": req.sku,
        "requested_quantity": req.quantity,
        "allocated_quantity": deducted,
        "remaining_stock": remaining,
        "total_cost": total_cost,
        "needs_reorder": remaining <= item["reorder_point"],
        "request_trace": {"db_connected": True, "cache_fallback_used": False},
    }
'''

APP_V130 = APP_V120.replace('version="1.2.0"', 'version="1.3.0"').replace('"version": "1.2.0"', '"version": "1.3.0"').replace(
    'StockPilot Inventory Manager', 'StockPilot Inventory Manager API'
)


def _git(repo: Path, *args: str) -> None:
    env = os.environ.copy()
    env.update({
        "GIT_AUTHOR_NAME": "ResolveQ Validation Bot",
        "GIT_AUTHOR_EMAIL": "bot@resolveq.local",
        "GIT_COMMITTER_NAME": "ResolveQ Validation Bot",
        "GIT_COMMITTER_EMAIL": "bot@resolveq.local",
    })
    subprocess.run(["git", *args], cwd=str(repo), env=env, check=True, capture_output=True)


import sys


def build_repo(force: bool = False) -> None:
    if BASE.exists():
        if not force:
            print(f"SKIPPED: {BASE} already exists (pass --force to recreate).")
            return
        def _rm(fn, p, _):
            os.chmod(p, 0o700)
            fn(p)
        shutil.rmtree(BASE, onerror=_rm)
    BASE.mkdir(parents=True, exist_ok=True)
    (BASE / "requirements.txt").write_text("fastapi\nuvicorn\npydantic\n", encoding="utf-8")
    (BASE / "testq.json").write_text(
        json.dumps({"framework": "fastapi", "entry": "main:app", "port": 8000}, indent=2),
        encoding="utf-8",
    )

    _git(BASE, "init", "-b", "main")
    for tag, code, msg in [
        ("v1.0.0", APP_V100, "feat: initial inventory manager with stock allocation and validation (v1.0.0)"),
        ("v1.1.0", APP_V110, "refactor: streamline allocation handler (v1.1.0)"),
        ("v1.2.0", APP_V120, "feat: add allocation multiplier and replica logging (v1.2.0)"),
        ("v1.3.0", APP_V130, "chore: update API metadata title (v1.3.0)"),
    ]:
        (BASE / "main.py").write_text(code, encoding="utf-8")
        _git(BASE, "add", ".")
        _git(BASE, "commit", "-m", msg)
        _git(BASE, "tag", tag)

    log = subprocess.run(["git", "log", "--oneline", "--decorate"], cwd=str(BASE), check=True, capture_output=True, text=True)
    print("CREATED:", BASE)
    print(log.stdout.strip())


if __name__ == "__main__":
    build_repo(force="--force" in sys.argv)
