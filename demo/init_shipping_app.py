"""Reproducible generator for shipping-fee-app (ParcelRate Shipping Service).

Reconstructs the genuine 3-commit Git history used in ResolveQ validation:
  v1.0.0 — Stable shipping estimator (base = 5 + 2*weight, express surcharge = +10)
  v1.1.0 — Faulty express surcharge (+20 instead of +10)
  v1.2.0 — Faulty base rate (6*weight) and express surcharge (+20)

Refuses to overwrite an existing repository unless --force is passed.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent / "repos" / "shipping-fee-app"

APP_V100 = '''from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="ParcelRate Shipping Service", version="1.0.0")

class QuoteRequest(BaseModel):
    weight_kg: float
    express: bool = False

@app.get("/health")
def health():
    return {"status": "healthy", "service": "parcelrate", "version": "1.0.0"}

@app.get("/version")
def version():
    return {"version": "1.0.0"}

@app.post("/shipping-quote")
def shipping_quote(req: QuoteRequest):
    if req.weight_kg <= 0:
        raise HTTPException(status_code=400, detail="weight_kg must be positive")
    base = 5.0 + req.weight_kg * 2.0
    surcharge = 10.0 if req.express else 0.0
    total = round(base + surcharge, 2)
    return {"weight_kg": req.weight_kg, "express": req.express, "shipping_fee": total, "version": "1.0.0"}
'''

APP_V110 = APP_V100.replace('version="1.0.0"', 'version="1.1.0"').replace('"version": "1.0.0"', '"version": "1.1.0"').replace(
    "surcharge = 10.0 if req.express else 0.0",
    "surcharge = 20.0 if req.express else 0.0",
)

APP_V120 = APP_V110.replace('version="1.1.0"', 'version="1.2.0"').replace('"version": "1.1.0"', '"version": "1.2.0"').replace(
    "base = 5.0 + req.weight_kg * 2.0",
    "base = 5.0 + req.weight_kg * 6.0",
)


def _git(repo: Path, *args: str) -> None:
    env = os.environ.copy()
    env.update({
        "GIT_AUTHOR_NAME": "ResolveQ Audit Bot",
        "GIT_AUTHOR_EMAIL": "bot@resolveq.local",
        "GIT_COMMITTER_NAME": "ResolveQ Audit Bot",
        "GIT_COMMITTER_EMAIL": "bot@resolveq.local",
    })
    subprocess.run(["git", *args], cwd=str(repo), env=env, check=True, capture_output=True)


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
        ("v1.0.0", APP_V100, "feat: initial shipping fee estimator (v1.0.0)"),
        ("v1.1.0", APP_V110, "chore: bump express surcharge config (v1.1.0)"),
        ("v1.2.0", APP_V120, "refactor: update parcel weight rate calculation (v1.2.0)"),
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
