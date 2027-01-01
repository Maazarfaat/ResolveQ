"""ResolveQ FastAPI Backend Entry Point."""
from __future__ import annotations

import asyncio
import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.auth import router as auth_router
from app.api.investigations import router as investigations_router
from app.api.recovery import router as recovery_router
from app.api.system import router as system_router
from app.config import settings
from app.database import async_session, init_db
from app.services.auth import rate_limiter, seed_configured_users
from app.worker.control import controls
from app.worker.recovery import recover_interrupted_investigations


def setup_logging() -> None:
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)
    settings.log_path.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    root = logging.getLogger()
    if not root.handlers:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(formatter)
        root.addHandler(sh)
        fh = logging.FileHandler(settings.log_path / "resolveq.log", encoding="utf-8")
        fh.setFormatter(formatter)
        root.addHandler(fh)
    root.setLevel(log_level)
    for noisy in ("httpcore", "httpx", "docker", "urllib3", "git"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    setup_logging()
    logger = logging.getLogger("resolveq")
    logger.info("ResolveQ Backend starting on %s:%s", settings.host, settings.backend_port)
    await init_db()
    async with async_session() as db:
        await seed_configured_users(db)
    await recover_interrupted_investigations()
    try:
        yield
    finally:
        active = list(controls.values())
        for ctrl in active:
            ctrl.cancel()
        if active:
            await asyncio.gather(*(c.done.wait() for c in active))
        logger.info("ResolveQ Backend stopped")


app = FastAPI(
    title="ResolveQ",
    description="Verifiable Multi-Agent Code & Incident Resolution — Investigate. Verify. Recover.",
    version=settings.app_version,
    lifespan=lifespan,
)

def _build_allowed_origins() -> list[str]:
    origins = [
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        f"http://localhost:{settings.frontend_port}",
        f"http://127.0.0.1:{settings.frontend_port}",
    ]
    extra = getattr(settings, "cors_allowed_origins", "") or ""
    for raw in extra.split(","):
        origin = raw.strip().rstrip("/")
        # Explicitly reject wildcard origins to avoid unrestricted CORS!
        if origin and origin != "*" and origin.startswith(("http://", "https://")):
            if origin not in origins:
                origins.append(origin)
    return origins


app.add_middleware(
    CORSMiddleware,
    allow_origins=_build_allowed_origins(),
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    if settings.public_mode and request.url.path.startswith("/api/") and request.method != "OPTIONS":
        client_ip = request.headers.get("CF-Connecting-IP") or (request.client.host if request.client else "unknown")
        if not rate_limiter.allow(f"api:{client_ip}", limit=settings.rate_limit_requests_per_min, window_seconds=60.0):
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded. Please slow down."})
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


app.include_router(auth_router)
app.include_router(system_router)
app.include_router(investigations_router)
app.include_router(recovery_router)


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "service": "resolveq-backend",
        "version": settings.app_version,
        "ai_model": settings.ai_model,
        "ai_enabled": settings.ai_enabled,
    }


@app.get("/")
async def root():
    return {
        "name": "ResolveQ",
        "tagline": "Investigate. Verify. Recover.",
        "problem_statement": "PS-07: Verifiable Multi-Agent Code & Incident Resolution",
        "version": settings.app_version,
        "docs": "/docs",
    }
