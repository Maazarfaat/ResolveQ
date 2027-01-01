"""ResolveQ Authentication API (Iteration 4 — Public Mode Auth & Session Info)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models.investigation import UserAccount
from app.services.auth import (
    Principal,
    create_access_token,
    rate_limiter,
    require_principal,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=80)
    password: str = Field(..., min_length=1, max_length=200)


@router.get("/mode")
async def auth_mode():
    return {
        "public_mode": settings.public_mode,
        "requires_auth": settings.public_mode,
        "local_repos_enabled": not settings.public_mode,
        "max_concurrent": settings.public_max_concurrent,
    }


@router.post("/login")
async def login(payload: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)):
    client_ip = request.client.host if request.client else "unknown"
    if not rate_limiter.allow(f"login:{client_ip}", limit=12, window_seconds=60.0):
        raise HTTPException(status_code=429, detail="Too many login attempts. Please wait a minute.")

    user = (
        await db.execute(
            select(UserAccount).where(UserAccount.username == payload.username.strip())
        )
    ).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    principal = Principal(user_id=user.id, username=user.username, role=user.role)
    token = create_access_token(principal)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": settings.auth_token_ttl_seconds,
        "user": {
            "id": user.id,
            "username": user.username,
            "role": user.role,
        },
    }


@router.get("/me")
async def me(principal: Principal = Depends(require_principal)):
    return {
        "id": principal.user_id,
        "username": principal.username,
        "role": principal.role,
        "public_mode": settings.public_mode,
    }
