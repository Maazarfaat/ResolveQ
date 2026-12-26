"""Reproducible generator for hotel-booking-app (StayBook Hotel Rate API).

Reconstructs the genuine 3-commit Git history used in ResolveQ validation:
  v1.0.0 — Stable booking calculator (weekend_fee = weekend_nights * 30.0)
  v1.1.0 — Faulty weekend surcharge (weekend_nights * 60.0)
  v1.2.0 — Faulty weekend peak pricing (weekend_nights * 90.0)

Refuses to overwrite an existing repository unless --force is passed.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent / "repos" / "hotel-booking-app"

APP_V100 = '''from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="StayBook Hotel Rate API", version="1.0.0")

class BookingQuote(BaseModel):
    nights: int
    weekend_nights: int = 0
    room_rate: float = 120.0

@app.get("/health")
def health():
    return {"status": "ok", "version": "1.0.0"}

@app.get("/version")
def version():
    return {"version": "1.0.0"}

@app.post("/booking-quote")
def booking_quote(req: BookingQuote):
    if req.nights < 1:
        raise HTTPException(status_code=400, detail="nights must be >= 1")
    if req.weekend_nights < 0 or req.weekend_nights > req.nights:
        raise HTTPException(status_code=400, detail="invalid weekend_nights")
    stay_subtotal = req.nights * req.room_rate
    weekend_fee = req.weekend_nights * 30.0
    total = round(stay_subtotal + weekend_fee, 2)
    return {
        "nights": req.nights,
        "weekend_nights": req.weekend_nights,
        "stay_subtotal": round(stay_subtotal, 2),
        "weekend_fee": round(weekend_fee, 2),
        "total_amount": total,
        "version": "1.0.0",
    }
'''

APP_V110 = APP_V100.replace('version="1.0.0"', 'version="1.1.0"').replace('"version": "1.0.0"', '"version": "1.1.0"').replace(
    "weekend_fee = req.weekend_nights * 30.0",
    "weekend_fee = req.weekend_nights * 60.0",
)

APP_V120 = APP_V110.replace('version="1.1.0"', 'version="1.2.0"').replace('"version": "1.1.0"', '"version": "1.2.0"').replace(
    "weekend_fee = req.weekend_nights * 60.0",
    "weekend_fee = req.weekend_nights * 90.0",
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
        ("v1.0.0", APP_V100, "feat: initial hotel booking calculator (v1.0.0)"),
        ("v1.1.0", APP_V110, "chore: adjust weekend surcharge rate (v1.1.0)"),
        ("v1.2.0", APP_V120, "refactor: weekend peak pricing update (v1.2.0)"),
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
