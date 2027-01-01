"""ResolveQ Authentication, RBAC, Ownership, Rate-Limiting & Bounded Queue (Iteration 4).

Uses strictly Python standard library cryptography (scrypt + HMAC-SHA256) with zero
extra package dependencies:
- When settings.public_mode is False (default): local single-operator mode behaves identically
  to previous releases with zero breaking changes.
- When settings.public_mode is True:
  - Every protected endpoint requires a verified Bearer token (401 otherwise).
  - Separate 'user' and 'admin' roles (403 on unauthorized recovery/admin actions).
  - Strict investigation ownership isolation (users only see/manage their own runs).
  - Approved local / demo:// repositories are disabled; only public GitHub URLs allowed.
  - Per-IP/per-user rate limiting and bounded queue (default max 1 concurrent investigation).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.investigation import UserAccount

_EPHEMERAL_SECRET = secrets.token_urlsafe(48)
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1


@dataclass(frozen=True)
class Principal:
    user_id: str
    username: str
    role: str  # "user" | "admin"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


LOCAL_PRINCIPAL = Principal(user_id="local-operator", username="local-operator", role="admin")


def _signing_key() -> bytes:
    configured = (settings.auth_secret or "").strip()
    secret = configured if len(configured) >= 16 else _EPHEMERAL_SECRET
    return secret.encode("utf-8")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32
    )
    return "scrypt$" + base64.b64encode(salt).decode("ascii") + "$" + base64.b64encode(digest).decode("ascii")


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_access_token(principal: Principal, ttl_seconds: int | None = None) -> str:
    now = int(time.time())
    payload = {
        "sub": principal.user_id,
        "usr": principal.username,
        "role": principal.role,
        "iat": now,
        "exp": now + int(ttl_seconds or settings.auth_token_ttl_seconds),
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    sig = hmac.new(_signing_key(), b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
    return f"{b64}.{sig_b64}"


def decode_access_token(token: str) -> Principal | None:
    if not token or "." not in token:
        return None
    parts = token.split(".", 1)
    if len(parts) != 2:
        return None
    b64, sig_b64 = parts
    try:
        expected_sig = hmac.new(_signing_key(), b64.encode("ascii"), hashlib.sha256).digest()
        expected_b64 = base64.urlsafe_b64encode(expected_sig).rstrip(b"=").decode("ascii")
        if not hmac.compare_digest(sig_b64, expected_b64):
            return None
        padded = b64 + "=" * ((4 - len(b64) % 4) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(payload.get("exp") or 0) < int(time.time()):
            return None
        role = str(payload.get("role") or "user")
        if role not in ("user", "admin"):
            return None
        uid = str(payload.get("sub") or "")
        usr = str(payload.get("usr") or "")
        if not uid or not usr:
            return None
        return Principal(user_id=uid, username=usr, role=role)
    except Exception:
        return None


def _extract_token(request: Request) -> str | None:
    auth_hdr = request.headers.get("Authorization") or ""
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip() or None
    # Allow SSE EventSource token query parameter (EventSource cannot set custom headers)
    q_tok = request.query_params.get("access_token")
    if q_tok:
        return q_tok.strip() or None
    return None


def get_optional_principal(request: Request) -> Principal | None:
    if not settings.public_mode:
        return LOCAL_PRINCIPAL
    tok = _extract_token(request)
    if not tok:
        return None
    return decode_access_token(tok)


def require_principal(request: Request) -> Principal:
    p = get_optional_principal(request)
    if p is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return p


def require_admin(request: Request) -> Principal:
    p = require_principal(request)
    if not p.is_admin:
        raise HTTPException(status_code=403, detail="Administrator permission required.")
    return p


def _showcase_allowlist() -> set[str]:
    raw = settings.public_showcase_ids or ""
    return {x.strip() for x in raw.split(",") if x.strip()}


def ensure_investigation_access(
    inv: Any,
    principal: Principal | None,
    *,
    allow_showcase_read: bool = False,
) -> None:
    """Enforce strict ownership isolation on every investigation, evidence, report & recovery route."""
    if not settings.public_mode:
        return
    if allow_showcase_read and str(inv.id) in _showcase_allowlist():
        return
    if principal is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    if principal.is_admin:
        return
    if inv.owner_id and str(inv.owner_id) == principal.user_id:
        return
    # Return 404 to prevent leaking existence of other users' / historical local investigations
    raise HTTPException(status_code=404, detail="Investigation not found")


async def seed_configured_users(db: AsyncSession) -> None:
    """Idempotently seed admin/demo accounts when configured via environment variables."""
    pairs = [
        (settings.admin_username.strip(), settings.admin_password, "admin"),
        (settings.demo_user_username.strip(), settings.demo_user_password, "user"),
    ]
    for username, password, role in pairs:
        if not username or not password:
            continue
        existing = (
            await db.execute(select(UserAccount).where(UserAccount.username == username))
        ).scalar_one_or_none()
        if existing is None:
            db.add(UserAccount(
                username=username,
                password_hash=hash_password(password),
                role=role,
                is_active=True,
            ))
    await db.commit()


# ---------------------------------------------------------------------------
# Thread-safe Sliding-Window Rate Limiter & Bounded Investigation Queue
# ---------------------------------------------------------------------------

class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, limit: int, window_seconds: float) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._hits[key]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                return False
            dq.append(now)
            return True


rate_limiter = SlidingWindowRateLimiter()


class BoundedExecutionQueue:
    """Limits concurrent live Docker investigations & caps queued backlog."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = 0
        self._queued = 0
        self._sem: asyncio.Semaphore | None = None

    def _get_sem(self) -> asyncio.Semaphore:
        if self._sem is None:
            self._sem = asyncio.Semaphore(max(1, settings.public_max_concurrent))
        return self._sem

    def try_enqueue(self) -> bool:
        if not settings.public_mode:
            return True
        with self._lock:
            if (self._active + self._queued) >= (settings.public_max_concurrent + settings.public_max_queue):
                return False
            self._queued += 1
            return True

    def cancel_queued(self) -> None:
        if not settings.public_mode:
            return
        with self._lock:
            self._queued = max(0, self._queued - 1)

    async def acquire(self) -> None:
        if not settings.public_mode:
            return
        sem = self._get_sem()
        await sem.acquire()
        with self._lock:
            self._queued = max(0, self._queued - 1)
            self._active += 1

    def release(self) -> None:
        if not settings.public_mode:
            return
        with self._lock:
            self._active = max(0, self._active - 1)
        if self._sem is not None:
            self._sem.release()

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "active": self._active,
                "queued": self._queued,
                "max_concurrent": settings.public_max_concurrent,
                "max_queue": settings.public_max_queue,
            }


execution_queue = BoundedExecutionQueue()
