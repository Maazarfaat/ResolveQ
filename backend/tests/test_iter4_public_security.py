"""Iteration 4 Public Access Security & Isolation Regression Tests.

Verifies that when PUBLIC_MODE=true:
- Unauthenticated callers receive 401 on protected endpoints
- Cross-user ownership isolation prevents reading/cancelling/exporting other users' runs
- Historical local records (owner_id=NULL) are invisible to non-admin users
- Normal users receive 403 on recovery approve/reject/execute and local repo registration
- Local/demo repositories are rejected (403) when creating investigations in public mode
- Password hashing (scrypt) and signed HMAC tokens reject tampering/expiry
- Bounded queue & sliding-window rate limiter enforce limits accurately
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.config import settings
from app.services.auth import (
    BoundedExecutionQueue,
    Principal,
    SlidingWindowRateLimiter,
    create_access_token,
    decode_access_token,
    ensure_investigation_access,
    hash_password,
    verify_password,
)

ROOT = Path(__file__).resolve().parents[2]


def test_password_hash_and_signed_token_integrity(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret", "test-secret-key-at-least-24-chars-long")
    pw_hash = hash_password("S3cure!Passphrase")
    assert pw_hash.startswith("scrypt$")
    assert verify_password("S3cure!Passphrase", pw_hash) is True
    assert verify_password("wrong-password", pw_hash) is False

    p = Principal(user_id="u-1", username="alice", role="user")
    tok = create_access_token(p, ttl_seconds=300)
    decoded = decode_access_token(tok)
    assert decoded == p
    # Tampered signature must be rejected
    tampered = tok[:-4] + ("AAAA" if not tok.endswith("AAAA") else "BBBB")
    assert decode_access_token(tampered) is None
    # Expired token must be rejected
    expired = create_access_token(p, ttl_seconds=-5)
    assert decode_access_token(expired) is None


def test_cross_user_ownership_isolation_and_historical_protection(monkeypatch):
    monkeypatch.setattr(settings, "public_mode", True)
    monkeypatch.setattr(settings, "public_showcase_ids", "")

    alice = Principal(user_id="u-alice", username="alice", role="user")
    bob = Principal(user_id="u-bob", username="bob", role="user")
    admin = Principal(user_id="u-admin", username="admin", role="admin")

    alice_inv = SimpleNamespace(id="inv-a", owner_id="u-alice")
    historical_inv = SimpleNamespace(id="inv-hist", owner_id=None)

    # Owner & admin allowed
    ensure_investigation_access(alice_inv, alice)
    ensure_investigation_access(alice_inv, admin)
    ensure_investigation_access(historical_inv, admin)

    # Unauthenticated -> 401
    with pytest.raises(HTTPException) as exc1:
        ensure_investigation_access(alice_inv, None)
    assert exc1.value.status_code == 401

    # Bob cannot access Alice's run or historical local run -> 404 (no existence leak)
    with pytest.raises(HTTPException) as exc2:
        ensure_investigation_access(alice_inv, bob)
    assert exc2.value.status_code == 404

    with pytest.raises(HTTPException) as exc3:
        ensure_investigation_access(historical_inv, alice)
    assert exc3.value.status_code == 404


def test_rate_limiter_and_bounded_queue(monkeypatch):
    rl = SlidingWindowRateLimiter()
    assert rl.allow("k1", limit=2, window_seconds=60.0) is True
    assert rl.allow("k1", limit=2, window_seconds=60.0) is True
    assert rl.allow("k1", limit=2, window_seconds=60.0) is False

    monkeypatch.setattr(settings, "public_mode", True)
    monkeypatch.setattr(settings, "public_max_concurrent", 1)
    monkeypatch.setattr(settings, "public_max_queue", 1)
    q = BoundedExecutionQueue()
    assert q.try_enqueue() is True
    assert q.try_enqueue() is True
    assert q.try_enqueue() is False  # cap = 1 active + 1 queued = 2
    q.cancel_queued()
    assert q.try_enqueue() is True


def test_public_endpoints_enforce_auth_rbac_and_disable_local_repos(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setattr(settings, "public_mode", True)
    monkeypatch.setattr(settings, "auth_secret", "test-secret-key-at-least-24-chars-long")
    monkeypatch.setattr(settings, "public_showcase_ids", "")

    user_tok = create_access_token(Principal(user_id="u-1", username="alice", role="user"))
    client = TestClient(app)

    # Unauthenticated list -> 401
    assert client.get("/api/investigations").status_code == 401
    # Unauthenticated create -> 401
    assert client.post("/api/investigations", json={"repo_slug": "demo", "incident_description": "test bug"}).status_code == 401
    # Public mode hides local repositories
    assert client.get("/api/repositories").json() == {"repositories": []}
    # Non-admin user cannot register local repo -> 403
    assert client.post("/api/repositories/register", headers={"Authorization": f"Bearer {user_tok}"}, json={"local_path": "C:/temp"}).status_code == 403
    # Non-admin user cannot execute or approve recovery -> 403
    assert client.post("/api/investigations/fake/recovery/approve", headers={"Authorization": f"Bearer {user_tok}"}, json={"approver_name": "alice"}).status_code == 403
    assert client.post("/api/investigations/fake/recovery/execute", headers={"Authorization": f"Bearer {user_tok}"}, json={"approver_name": "alice"}).status_code == 403
    # Authenticated user cannot run local/demo repo in public mode -> 403
    assert client.post("/api/investigations", headers={"Authorization": f"Bearer {user_tok}"}, json={"repo_slug": "shop-stable-rollback", "incident_description": "discount error"}).status_code == 403


def test_demo_showcase_is_sanitized_and_labelled_read_only():
    manifest_path = ROOT / "frontend" / "public" / "demo-showcase" / "manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["showcase_only"] is True
    assert "Read-only" in manifest["notice"]
    assert len(manifest["items"]) >= 3
    raw_text = manifest_path.read_text(encoding="utf-8")
    assert "MOHAMMED MAAZ ARFAAT" not in raw_text.upper()
    assert "C:\\Users\\" not in raw_text
