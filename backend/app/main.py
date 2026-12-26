"""ResolveQ FastAPI Backend Entry Point."""
from __future__ import annotations

import asyncio
import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.investigations import router as investigations_router
from app.api.recovery import router as recovery_router
from app.api.system import router as system_router
from app.config import settings
from app.database import init_db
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

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        f"http://localhost:{settings.frontend_port}",
        f"http://127.0.0.1:{settings.frontend_port}",
    ],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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
