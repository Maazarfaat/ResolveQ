"""ResolveQ API: System status, profiles, repositories, local registration & demo scenarios."""
from __future__ import annotations

import asyncio
import time
import docker
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import get_ai_provider
from app.config import settings
from app.database import get_db
from app.models.investigation import Investigation, InvestigationStatus, RecoveryStatus
from app.services.auth import Principal, get_optional_principal, require_admin
from app.services.git_service import GitService
from app.services.probe_engine import load_profiles
from app.services.repo_registry import RepoRegistrationError, register_local_repository

router = APIRouter(prefix="/api", tags=["system"])

_DOCKER_CACHE: dict[str, object] = {"ts": 0.0, "ok": False, "img_ready": False}


def _check_docker_sync() -> tuple[bool, bool]:
    now = time.monotonic()
    if now - float(_DOCKER_CACHE["ts"]) < 10.0:
        return bool(_DOCKER_CACHE["ok"]), bool(_DOCKER_CACHE["img_ready"])
    ok = False
    img_ready = False
    try:
        client = docker.from_env(timeout=5)
        ok = bool(client.ping())
        if ok:
            try:
                img = client.images.get(settings.sandbox_python_image)
                img_ready = img.labels.get("resolveq.hardening") == "1"
            except Exception:
                img_ready = False
    except Exception:
        ok = False
    _DOCKER_CACHE["ts"] = now
    _DOCKER_CACHE["ok"] = ok
    _DOCKER_CACHE["img_ready"] = img_ready
    return ok, img_ready


class RegisterRepoRequest(BaseModel):
    local_path: str = Field(..., min_length=2, max_length=500)
    slug: str | None = Field(default=None, max_length=64)
    label: str | None = Field(default=None, max_length=120)
    default_profile_id: str | None = Field(default="auto", max_length=80)


@router.get("/system/status")
async def system_status(
    db: AsyncSession = Depends(get_db),
    principal: Principal | None = Depends(get_optional_principal),
):
    docker_ok, sandbox_image_ready = await asyncio.to_thread(_check_docker_sync)

    # In public mode, unauthenticated callers see only non-sensitive availability flags
    if settings.public_mode and principal is None:
        return {
            "status": "healthy",
            "service": "resolveq-backend",
            "version": settings.app_version,
            "public_mode": True,
            "requires_auth": True,
            "docker_available": docker_ok,
            "sandbox_image_ready": sandbox_image_ready,
            "ai": {"status": "PROTECTED", "ready": False, "provider": "local", "model": "protected", "message": "Sign in to access live status"},
            "metrics": {"total_investigations": 0, "diagnosed_incidents": 0, "verified_recoveries": 0, "prevented_unsafe_rollbacks": 0, "awaiting_approval": 0},
        }

    ai_info = {
        "status": "DISABLED" if not settings.ai_enabled else "UNKNOWN",
        "provider": settings.ai_provider,
        "model": settings.ai_model,
        "ready": False,
        "message": "AI disabled" if not settings.ai_enabled else "",
    }
    if settings.ai_enabled:
        try:
            prov = get_ai_provider()
            ai_info.update(await prov.preflight())
        except Exception as exc:
            ai_info["status"] = "ERROR"
            ai_info["message"] = str(exc)

    total = (await db.execute(select(func.count(Investigation.id)))).scalar_one()
    diagnosed = (await db.execute(
        select(func.count(Investigation.id)).where(Investigation.supported_hypothesis_id.is_not(None))
    )).scalar_one()
    verified_recoveries = (await db.execute(
        select(func.count(Investigation.id)).where(Investigation.recovery_status == RecoveryStatus.ROLLBACK_SUCCESSFUL)
    )).scalar_one()
    blocked_rollbacks = (await db.execute(
        select(func.count(Investigation.id)).where(Investigation.recovery_status == RecoveryStatus.ROLLBACK_BLOCKED)
    )).scalar_one()
    awaiting_approval = (await db.execute(
        select(func.count(Investigation.id)).where(Investigation.status == InvestigationStatus.AWAITING_APPROVAL)
    )).scalar_one()

    return {
        "status": "healthy",
        "service": "resolveq-backend",
        "version": settings.app_version,
        "docker_available": docker_ok,
        "sandbox_image": settings.sandbox_python_image,
        "sandbox_image_ready": sandbox_image_ready,
        "ai": ai_info,
        "metrics": {
            "total_investigations": total,
            "diagnosed_incidents": diagnosed,
            "verified_recoveries": verified_recoveries,
            "prevented_unsafe_rollbacks": blocked_rollbacks,
            "awaiting_approval": awaiting_approval,
        },
        "ports": {
            "backend": settings.backend_port,
            "frontend": settings.frontend_port,
        },
    }


@router.get("/profiles")
async def list_profiles():
    return {
        "profiles": [
            {
                "profile_id": p.profile_id,
                "name": p.name,
                "description": p.description,
                "framework": p.framework,
                "requires_database_health": p.requires_database_health,
                "probe_count": len(p.probes),
                "match_paths": p.match_paths,
            }
            for p in load_profiles()
        ]
    }


@router.get("/repositories")
async def list_repositories(
    include_internal: bool = False,
    principal: Principal | None = Depends(get_optional_principal),
):
    # Never expose local repository paths or approved internal folders in public mode!
    if settings.public_mode:
        return {"repositories": []}
    git = GitService()
    repos = git.list_demo_repositories() if include_internal else git.list_user_repositories()
    managed_info = {}
    for r in repos:
        dp = git.get_managed_deploy_path(r["id"])
        if dp.exists() and (dp / ".git").exists():
            try:
                managed_info[r["id"]] = git.get_head_commit(dp)
            except Exception:
                managed_info[r["id"]] = None
    for r in repos:
        r["managed_deploy_commit"] = managed_info.get(r["id"])
    return {"repositories": repos}


class GitHubInspectRequest(BaseModel):
    url: str = Field(..., min_length=5, max_length=500)
    branch: str | None = Field(default=None, max_length=120)


@router.post("/repositories/inspect-github")
async def inspect_github_repository(payload: GitHubInspectRequest):
    from app.services.git_service import (
        BranchNotFoundError,
        GitServiceError,
        InvalidRepositoryError,
        RepositoryAccessError,
        RepositoryNotFoundError,
    )
    git = GitService()
    try:
        info = await asyncio.to_thread(git.probe_remote_repository, payload.url, payload.branch)
    except InvalidRepositoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except BranchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RepositoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RepositoryAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except GitServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {"repository": info}


@router.post("/repositories/register", status_code=201)
async def register_repo(
    payload: RegisterRepoRequest,
    principal: Principal = Depends(require_admin),
):
    if settings.public_mode:
        raise HTTPException(
            status_code=403,
            detail="Registering local filesystem repositories is disabled in public mode.",
        )
    try:
        entry = register_local_repository(
            slug=payload.slug,
            local_path=payload.local_path,
            label=payload.label,
            default_profile_id=payload.default_profile_id,
        )
    except RepoRegistrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"repository": entry}


@router.get("/demo-scenarios")
async def list_demo_scenarios():
    return {
        "scenarios": [
            {
                "id": "demo_1_diagnosis",
                "title": "Root Cause Investigation",
                "repo_slug": "shop-stable-rollback",
                "profile_id": "storefront_ecommerce",
                "incident_description": "Checkout with SAVE10 for 2x PROD-101 ($100 each) deducts $40.00 instead of $20.00 (total $172.80 instead of $194.40).",
                "expected_behavior": "SAVE10 should apply a 10% discount ($20.00 off $200.00 subtotal), $14.40 tax (8%), and $194.40 total.",
                "auto_evaluate_recovery": True,
                "badge": "Controlled demo",
            },
            {
                "id": "demo_2_conflict",
                "title": "Conflicting Evidence",
                "repo_slug": "shop-stable-rollback",
                "profile_id": "storefront_ecommerce",
                "incident_description": "Orders using SAVE10 return $172.80 instead of $194.40 while runtime diagnostics emit database timeout errors.",
                "expected_behavior": "Verify runtime logs against live request behavior and determine the verified cause of the pricing mismatch.",
                "auto_evaluate_recovery": True,
                "badge": "Controlled demo",
            },
            {
                "id": "demo_3_safe_rollback",
                "title": "Verified Recovery",
                "repo_slug": "shop-stable-rollback",
                "profile_id": "storefront_ecommerce",
                "incident_description": "Current release calculates an incorrect discounted total for SAVE10 orders. Evaluate previous revisions as recovery candidates.",
                "expected_behavior": "Accurate SAVE10 checkout pricing ($194.40 total) with all health and validation checks passing.",
                "auto_evaluate_recovery": True,
                "badge": "Controlled demo",
            },
            {
                "id": "demo_4_unsafe_block",
                "title": "Unsafe Recovery Prevention",
                "repo_slug": "shop-unsafe-candidate",
                "profile_id": "storefront_ecommerce",
                "incident_description": "Current release applies an incorrect discount on SAVE10 orders. Evaluate whether the previous revision is safe to restore.",
                "expected_behavior": "The discount defect must be fixed without introducing regressions in quantity validation or baseline checkout flows.",
                "auto_evaluate_recovery": True,
                "badge": "Controlled demo",
            },
        ]
    }
