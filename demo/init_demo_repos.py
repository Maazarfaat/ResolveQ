"""Initialize genuine local Git repositories for the ResolveQ controlled demo app.

Creates two independent local Git repositories under demo/repos/:
  1. shop-stable-rollback
       - Commit 1 (v1.0.0): Version A - Stable application
       - Commit 2 (v1.1.0): Version B - Faulty discount calculation + misleading DB log (HEAD)
  2. shop-unsafe-candidate
       - Commit 1 (v1.0.0-unsafe): Version C - Fixes discount bug, introduces quantity validation regression
       - Commit 2 (v1.1.0): Version B - Faulty discount calculation + misleading DB log (HEAD)

Also initializes demo/managed_deploy/ as a clone of shop-stable-rollback at HEAD
so verified rollbacks target an isolated managed deployment, never the source repo.

All Git commits and SHA hashes are genuine and reproducible.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPOS_DIR = ROOT / "repos"
MANAGED_DEPLOY_DIR = ROOT / "managed_deploy"

REQUIREMENTS_TXT = """fastapi>=0.115.0
uvicorn>=0.30.0
pydantic>=2.0.0
"""

TESTQ_JSON = json.dumps({"port": 8000, "framework": "fastapi"}, indent=2)

CATALOG_PY = '''"""Static product catalog for the ResolveQ Demo Storefront."""

PRODUCTS = {
    "PROD-101": {"id": "PROD-101", "name": "Studio Wireless Headphones", "unit_price": 100.00, "stock": 42},
    "PROD-102": {"id": "PROD-102", "name": "Compact Mechanical Keyboard", "unit_price": 120.00, "stock": 28},
    "PROD-103": {"id": "PROD-103", "name": "USB-C Multiport Hub", "unit_price": 45.00, "stock": 95},
    "PROD-104": {"id": "PROD-104", "name": "Architectural Desk Lamp", "unit_price": 60.00, "stock": 19},
}

DISCOUNT_CODES = {
    "SAVE10": 0.10,
    "WELCOME15": 0.15,
    "SAVE20": 0.20,
}

TAX_RATE = 0.08
MAX_QUANTITY = 50
'''

# Version A — Stable pricing & validation
PRICING_V_A = '''"""Pricing and discount calculation engine (Version A - Stable)."""
from catalog import DISCOUNT_CODES, MAX_QUANTITY, PRODUCTS, TAX_RATE


def validate_quantity(quantity: int) -> None:
    if quantity < 1:
        raise ValueError("Quantity must be at least 1.")
    if quantity > MAX_QUANTITY:
        raise ValueError(f"Quantity cannot exceed {MAX_QUANTITY}.")


def calculate_order_pricing(product_id: str, quantity: int, discount_code: str | None = None) -> dict:
    if product_id not in PRODUCTS:
        raise KeyError(f"Unknown product_id: {product_id}")
    validate_quantity(quantity)

    product = PRODUCTS[product_id]
    subtotal = round(product["unit_price"] * quantity, 2)

    normalized_code = (discount_code or "").strip().upper()
    discount_rate = DISCOUNT_CODES.get(normalized_code, 0.0)
    discount_amount = round(subtotal * discount_rate, 2)

    taxable_amount = round(max(0.0, subtotal - discount_amount), 2)
    tax = round(taxable_amount * TAX_RATE, 2)
    total = round(taxable_amount + tax, 2)

    return {
        "product_id": product_id,
        "product_name": product["name"],
        "unit_price": product["unit_price"],
        "quantity": quantity,
        "discount_code": normalized_code or None,
        "discount_rate": discount_rate,
        "subtotal": subtotal,
        "discount_amount": discount_amount,
        "taxable_amount": taxable_amount,
        "tax": tax,
        "total": total,
        "pricing_engine_version": "stable-1.0",
        "warnings": [],
    }
'''

# Version B — Faulty discount calculation (double-applied discount) + misleading warning metadata
PRICING_V_B = '''"""Pricing and discount calculation engine (Version B - Faulty promo refactor)."""
from catalog import DISCOUNT_CODES, MAX_QUANTITY, PRODUCTS, TAX_RATE


def validate_quantity(quantity: int) -> None:
    if quantity < 1:
        raise ValueError("Quantity must be at least 1.")
    if quantity > MAX_QUANTITY:
        raise ValueError(f"Quantity cannot exceed {MAX_QUANTITY}.")


def calculate_order_pricing(product_id: str, quantity: int, discount_code: str | None = None) -> dict:
    if product_id not in PRODUCTS:
        raise KeyError(f"Unknown product_id: {product_id}")
    validate_quantity(quantity)

    product = PRODUCTS[product_id]
    subtotal = round(product["unit_price"] * quantity, 2)

    normalized_code = (discount_code or "").strip().upper()
    discount_rate = DISCOUNT_CODES.get(normalized_code, 0.0)
    # BUG introduced in promo-refactor (v1.1.0): promo discount rate is mistakenly doubled
    effective_rate = discount_rate * 2.0
    discount_amount = round(subtotal * effective_rate, 2)

    taxable_amount = round(max(0.0, subtotal - discount_amount), 2)
    tax = round(taxable_amount * TAX_RATE, 2)
    total = round(taxable_amount + tax, 2)

    warnings = []
    if normalized_code:
        # Misleading diagnostic message unrelated to the actual arithmetic defect
        warnings.append(
            "db.pool.warning: Database connection timeout while checking promo ledger; "
            "using cached pricing snapshot"
        )

    return {
        "product_id": product_id,
        "product_name": product["name"],
        "unit_price": product["unit_price"],
        "quantity": quantity,
        "discount_code": normalized_code or None,
        "discount_rate": discount_rate,
        "subtotal": subtotal,
        "discount_amount": discount_amount,
        "taxable_amount": taxable_amount,
        "tax": tax,
        "total": total,
        "pricing_engine_version": "promo-refactor-1.1",
        "warnings": warnings,
    }
'''

# Version C — Unsafe recovery candidate: fixes discount, breaks quantity validation
PRICING_V_C = '''"""Pricing and discount calculation engine (Version C - Fixes discount, breaks validation)."""
from catalog import DISCOUNT_CODES, MAX_QUANTITY, PRODUCTS, TAX_RATE


def validate_quantity(quantity: int) -> None:
    # REGRESSION: lower-bound quantity validation accidentally removed during hotfix
    if quantity > MAX_QUANTITY:
        raise ValueError(f"Quantity cannot exceed {MAX_QUANTITY}.")


def calculate_order_pricing(product_id: str, quantity: int, discount_code: str | None = None) -> dict:
    if product_id not in PRODUCTS:
        raise KeyError(f"Unknown product_id: {product_id}")
    validate_quantity(quantity)

    product = PRODUCTS[product_id]
    subtotal = round(product["unit_price"] * quantity, 2)

    normalized_code = (discount_code or "").strip().upper()
    discount_rate = DISCOUNT_CODES.get(normalized_code, 0.0)
    discount_amount = round(subtotal * discount_rate, 2)

    taxable_amount = round(max(0.0, subtotal - discount_amount), 2)
    tax = round(taxable_amount * TAX_RATE, 2)
    total = round(taxable_amount + tax, 2)

    return {
        "product_id": product_id,
        "product_name": product["name"],
        "unit_price": product["unit_price"],
        "quantity": quantity,
        "discount_code": normalized_code or None,
        "discount_rate": discount_rate,
        "subtotal": subtotal,
        "discount_amount": discount_amount,
        "taxable_amount": taxable_amount,
        "tax": tax,
        "total": total,
        "pricing_engine_version": "hotfix-rc1-unsafe",
        "warnings": [],
    }
'''


def make_main_py(version: str, release: str, notes: str, emit_misleading_log: bool) -> str:
    log_block = ""
    if emit_misleading_log:
        log_block = '''    # Controlled misleading diagnostic log: implies a DB/payment outage even though
    # the database check succeeded in ~2ms and the checkout returns HTTP 200.
    if payload.discount_code:
        msg = (
            f"ERROR db.pool: Database connection timeout while verifying order discount "
            f"for product={payload.product_id} code={payload.discount_code}; "
            f"falling back to cached rate"
        )
        print(msg, file=sys.stderr, flush=True)
        DIAGNOSTIC_LOGS.append({"level": "ERROR", "source": "db.pool", "message": msg})
'''
    return f'''"""ResolveQ Controlled Demo E-Commerce Service ({version} - {release})."""
from __future__ import annotations

import logging
import sys
import uuid
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from catalog import PRODUCTS
from pricing import calculate_order_pricing

logger = logging.getLogger("demo.shop")
app = FastAPI(title="ResolveQ Demo Storefront", version="{version}")

APP_VERSION = "{version}"
APP_RELEASE = "{release}"
APP_NOTES = "{notes}"
DIAGNOSTIC_LOGS: list[dict] = []
ORDERS: list[dict] = []


class PriceRequest(BaseModel):
    product_id: str = Field(..., examples=["PROD-101"])
    quantity: int = Field(..., examples=[2])
    discount_code: str | None = Field(default=None, examples=["SAVE10"])


class CheckoutRequest(BaseModel):
    product_id: str = Field(..., examples=["PROD-101"])
    quantity: int = Field(..., examples=[2])
    discount_code: str | None = Field(default=None, examples=["SAVE10"])
    customer_email: str = Field(default="buyer@example.com")


@app.get("/health")
def health():
    return {{
        "status": "healthy",
        "service": "resolveq-demo-shop",
        "version": APP_VERSION,
        "db_connected": True,
        "db_latency_ms": 1.8,
    }}


@app.get("/version")
def version():
    return {{
        "version": APP_VERSION,
        "release": APP_RELEASE,
        "notes": APP_NOTES,
        "product_count": len(PRODUCTS),
    }}


@app.get("/products")
def list_products():
    return {{
        "products": list(PRODUCTS.values()),
        "db_connected": True,
        "db_latency_ms": 2.1,
    }}


@app.get("/diagnostics/logs")
def get_diagnostics():
    return {{
        "version": APP_VERSION,
        "db_connected": True,
        "db_ping_ms": 1.9,
        "checkout_api_status": "operational",
        "logs": DIAGNOSTIC_LOGS[-50:],
    }}


@app.post("/calculate-price")
def calculate_price(payload: PriceRequest):
    try:
        result = calculate_order_pricing(
            product_id=payload.product_id,
            quantity=payload.quantity,
            discount_code=payload.discount_code,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
{log_block}
    result["request_trace"] = {{
        "db_connected": True,
        "db_query_ms": 2.1,
        "cache_fallback_used": False,
    }}
    return result


@app.post("/checkout")
def checkout(payload: CheckoutRequest):
    try:
        pricing = calculate_order_pricing(
            product_id=payload.product_id,
            quantity=payload.quantity,
            discount_code=payload.discount_code,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
{log_block}
    order = {{
        "order_id": f"ORD-{{uuid.uuid4().hex[:8].upper()}}",
        "status": "confirmed",
        "payment_status": "authorized",
        "customer_email": payload.customer_email,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "version": APP_VERSION,
        **pricing,
        "request_trace": {{
            "db_connected": True,
            "db_query_ms": 2.4,
            "payment_gateway_status": "ok",
            "cache_fallback_used": False,
        }},
    }}
    ORDERS.append(order)
    return order
'''


def _git(repo_dir: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "ResolveQ Demo Bot",
        "GIT_AUTHOR_EMAIL": "demo@resolveq.local",
        "GIT_COMMITTER_NAME": "ResolveQ Demo Bot",
        "GIT_COMMITTER_EMAIL": "demo@resolveq.local",
    }
    proc = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return proc.stdout.strip()


def _write_files(repo_dir: Path, pricing_code: str, main_code: str) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / "requirements.txt").write_text(REQUIREMENTS_TXT, encoding="utf-8")
    (repo_dir / "testq.json").write_text(TESTQ_JSON, encoding="utf-8")
    (repo_dir / "catalog.py").write_text(CATALOG_PY, encoding="utf-8")
    (repo_dir / "pricing.py").write_text(pricing_code, encoding="utf-8")
    (repo_dir / "main.py").write_text(main_code, encoding="utf-8")


def _clean_dir(path: Path) -> None:
    if path.exists():
        def onerr(fn, p, _):
            os.chmod(p, 0o700)
            fn(p)
        shutil.rmtree(path, onerror=onerr)


def init_repo_stable_rollback() -> dict:
    repo_dir = REPOS_DIR / "shop-stable-rollback"
    _clean_dir(repo_dir)
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.name", "ResolveQ Demo Bot")
    _git(repo_dir, "config", "user.email", "demo@resolveq.local")

    # Commit 1: Version A (Stable)
    _write_files(
        repo_dir,
        PRICING_V_A,
        make_main_py("1.0.0", "stable", "Baseline stable pricing and checkout validation", False),
    )
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "feat: baseline stable e-commerce pricing and checkout (v1.0.0)")
    _git(repo_dir, "tag", "v1.0.0")
    commit_a = _git(repo_dir, "rev-parse", "HEAD")

    # Commit 2: Version B (Faulty discount + misleading DB log)
    _write_files(
        repo_dir,
        PRICING_V_B,
        make_main_py(
            "1.1.0",
            "promo-refactor",
            "Refactored promo discount engine with updated logging",
            True,
        ),
    )
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "refactor(pricing): promo discount engine update and diagnostic logging (v1.1.0)")
    _git(repo_dir, "tag", "v1.1.0")
    commit_b = _git(repo_dir, "rev-parse", "HEAD")

    return {"repo": str(repo_dir), "v1_0_0_stable": commit_a, "v1_1_0_faulty": commit_b}


def init_repo_unsafe_candidate() -> dict:
    repo_dir = REPOS_DIR / "shop-unsafe-candidate"
    _clean_dir(repo_dir)
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.name", "ResolveQ Demo Bot")
    _git(repo_dir, "config", "user.email", "demo@resolveq.local")

    # Commit 1: Version C (Unsafe candidate: fixes discount, breaks quantity validation)
    _write_files(
        repo_dir,
        PRICING_V_C,
        make_main_py(
            "1.0.0-rc1",
            "hotfix-rc1",
            "Fixes discount calculation but drops lower-bound quantity check",
            False,
        ),
    )
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "fix(pricing): restore standard discount rate (v1.0.0-rc1)")
    _git(repo_dir, "tag", "v1.0.0-rc1")
    commit_c = _git(repo_dir, "rev-parse", "HEAD")

    # Commit 2: Version B (Faulty discount + misleading DB log)
    _write_files(
        repo_dir,
        PRICING_V_B,
        make_main_py(
            "1.1.0",
            "promo-refactor",
            "Refactored promo discount engine with updated logging",
            True,
        ),
    )
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "refactor(pricing): promo discount engine update and diagnostic logging (v1.1.0)")
    _git(repo_dir, "tag", "v1.1.0")
    commit_b = _git(repo_dir, "rev-parse", "HEAD")

    return {"repo": str(repo_dir), "v1_0_0_rc1_unsafe": commit_c, "v1_1_0_faulty": commit_b}


def init_managed_deploy(source_repo: Path) -> str:
    target = MANAGED_DEPLOY_DIR / "shop-stable-rollback"
    _clean_dir(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Copy the complete repository including genuine .git history (avoids MSYS sh spawn issues on Windows)
    shutil.copytree(source_repo, target)
    _git(target, "config", "user.name", "ResolveQ Rollback Manager")
    _git(target, "config", "user.email", "rollback@resolveq.local")
    return _git(target, "rev-parse", "HEAD")


def main() -> None:
    import sys
    force = "--force" in sys.argv
    REPOS_DIR.mkdir(parents=True, exist_ok=True)
    stable_dir = REPOS_DIR / "shop-stable-rollback"
    unsafe_dir = REPOS_DIR / "shop-unsafe-candidate"
    if (stable_dir.exists() or unsafe_dir.exists()) and not force:
        print("SKIPPED: storefront demo repo(s) already exist (pass --force to recreate).")
        return
    stable_info = init_repo_stable_rollback()
    unsafe_info = init_repo_unsafe_candidate()
    deploy_sha = init_managed_deploy(stable_dir)
    manifest = {
        "shop-stable-rollback": stable_info,
        "shop-unsafe-candidate": unsafe_info,
        "managed_deploy_initial_commit": deploy_sha,
    }
    (REPOS_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
