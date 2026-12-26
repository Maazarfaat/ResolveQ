"""Controlled local repository registration & compatibility checker (Phase 5F).

Allows operators to register additional approved local FastAPI Git repositories
while preventing directory traversal, symlink escapes, and access outside the
approved parent workspace roots. Never modifies original repositories.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from app.config import APP_ROOT, settings
from app.services.project_detector import DetectionError, detect_project

REGISTRY_FILE = APP_ROOT / "approved_repos.json"
SAFE_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{1,63}$")

# Approved base directories that registered local repositories must reside within.
APPROVED_ROOTS: list[Path] = [
    settings.demo_repo_path.resolve(),
    APP_ROOT.resolve(),
    APP_ROOT.parent.resolve(),
]


class RepoRegistrationError(ValueError):
    pass


def _load_registry() -> dict[str, dict[str, Any]]:
    if not REGISTRY_FILE.exists():
        return {}
    try:
        data = json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_registry(data: dict[str, dict[str, Any]]) -> None:
    tmp = REGISTRY_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(REGISTRY_FILE)


def validate_approved_local_path(raw_path: str) -> Path:
    if not raw_path or not raw_path.strip():
        raise RepoRegistrationError("Repository path is required.")
    candidate = Path(raw_path.strip()).expanduser()
    if candidate.is_symlink():
        raise RepoRegistrationError("Symlink repository paths are rejected.")
    resolved = candidate.resolve()
    # Explicitly refuse pointing into TestQ or .git internals
    if "testq" in {p.lower() for p in resolved.parts}:
        raise RepoRegistrationError("Registering the original TestQ directory is prohibited.")
    if not any(resolved.is_relative_to(root) for root in APPROVED_ROOTS):
        raise RepoRegistrationError(
            "Local repository must reside inside an approved workspace root "
            f"({', '.join(str(r) for r in APPROVED_ROOTS)})."
        )
    if not resolved.is_dir():
        raise RepoRegistrationError(f"Directory does not exist: {resolved}")
    if not (resolved / ".git").exists():
        raise RepoRegistrationError("Directory is not a Git repository (.git missing).")
    return resolved


def inspect_compatibility(repo_path: Path) -> dict[str, Any]:
    try:
        cfg = detect_project(repo_path)
        return {
            "compatible": True,
            "framework": cfg.framework,
            "language": cfg.language,
            "expected_port": cfg.expected_port,
            "detected_files": cfg.detected_files,
            "reason": f"Compatible {cfg.language}/{cfg.framework} application detected.",
        }
    except DetectionError as exc:
        return {
            "compatible": False,
            "framework": None,
            "language": None,
            "expected_port": None,
            "detected_files": [],
            "reason": str(exc),
        }


def register_local_repository(
    *,
    slug: str | None,
    local_path: str,
    label: str | None = None,
    default_profile_id: str | None = None,
) -> dict[str, Any]:
    resolved = validate_approved_local_path(local_path)
    safe_slug = (slug or resolved.name).strip().lower()
    safe_slug = re.sub(r"[^a-z0-9_-]+", "-", safe_slug).strip("-")
    if not SAFE_SLUG_RE.fullmatch(safe_slug):
        raise RepoRegistrationError(f"Invalid repository identifier: {safe_slug}")
    compat = inspect_compatibility(resolved)
    if not compat["compatible"]:
        raise RepoRegistrationError(f"Repository incompatible with ResolveQ sandbox: {compat['reason']}")

    reg = _load_registry()
    entry = {
        "id": safe_slug,
        "name": safe_slug,
        "label": (label or resolved.name).strip(),
        "path": str(resolved),
        "default_profile_id": default_profile_id or "auto",
        "compatibility": compat,
    }
    reg[safe_slug] = entry
    _save_registry(reg)
    return entry


def list_registered_repositories() -> dict[str, dict[str, Any]]:
    return _load_registry()


def get_registered_path(slug: str) -> Path | None:
    entry = _load_registry().get(slug)
    if not entry:
        return None
    path = Path(entry["path"]).resolve()
    if path.is_dir() and (path / ".git").exists():
        return path
    return None
